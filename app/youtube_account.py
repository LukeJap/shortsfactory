"""Signing in to YouTube, and staying signed in.

Google's page opens in the normal browser. The answer comes back to a tiny web
page this app opens on this PC for a moment. The app never sees a password. It
gets a key that can upload videos and see which channel it is, nothing more:
it can't delete, edit or publish. The key is kept locked (secret_box.py).
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

import secret_box
from pipeline_paths import WORK_DIR
from safe_io import read_json_or_empty, write_json_atomic

# In a folder of its own: a batch puts the files directly in output/ back.
FOLDER = WORK_DIR / "youtube"
SIGN_IN_PAGE = "https://accounts.google.com/o/oauth2/v2/auth"
KEYS = "https://oauth2.googleapis.com/token"
TAKE_BACK = "https://oauth2.googleapis.com/revoke"
CHANNELS = "https://youtube.googleapis.com/youtube/v3/channels"
CAN_UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
CAN_LOOK = "https://www.googleapis.com/auth/youtube.readonly"
WAIT_SECONDS = 300  # for someone to finish on Google's page
NET_SECONDS = 30


class YouTubeProblem(Exception):
    """In words for the window. ``stop`` means the other videos would fail too."""

    def __init__(self, words: str, *, stop: bool = False, sign_in: bool = False):
        super().__init__(words)
        self.stop = stop or sign_in
        self.sign_in = sign_in


def _account_file() -> Path:
    return FOLDER / "account.json"


# ------------------------------------------------- the file from Google


def read_client_file(path: Path) -> dict:
    """The file Google gives you when you set the app up on their site."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise YouTubeProblem("That file couldn't be read. Pick the one Google downloaded.") from exc
    if isinstance(data, dict) and "web" in data:
        raise YouTubeProblem(
            'That one is for a website. On Google\'s page, choose "Desktop app" and download again.'
        )
    client = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(client, dict) or not client.get("client_id"):
        raise YouTubeProblem("That isn't the file from Google. Its name starts with client_secret.")
    # Only these two. Addresses are never taken from a file.
    return {"id": str(client["client_id"]), "secret": str(client.get("client_secret") or "")}


# ------------------------------------------------------- the account


@dataclass
class Account:
    client: dict
    refresh_key: str
    channel_id: str = ""
    channel: str = ""
    _key: str = ""
    _until: float = 0.0
    # How far this PC's clock is behind the internet's. A slow clock could
    # otherwise ask for a time that has passed, which publishes at once.
    clock_behind: timedelta = timedelta(0)

    def now(self) -> datetime:
        return datetime.now(timezone.utc) + self.clock_behind

    def save(self) -> None:
        hidden = json.dumps({"client": self.client, "refresh_key": self.refresh_key})
        write_json_atomic(_account_file(), {
            "channel": self.channel, "channel_id": self.channel_id,
            "locked": secret_box.lock(hidden),
        })

    def key(self, fresh: bool = False) -> str:
        """The short-lived key each request needs. It lasts about an hour."""
        if fresh or not self._key or time.monotonic() > self._until:
            answer = _ask_for_keys({
                "client_id": self.client["id"], "client_secret": self.client["secret"],
                "grant_type": "refresh_token", "refresh_token": self.refresh_key,
            })
            self.use(answer)
        return self._key

    def use(self, answer: dict) -> None:
        self._key = str(answer["access_token"])
        self._until = time.monotonic() + max(60, int(answer.get("expires_in") or 3600) - 120)

    def request(self, method: str, url: str, *, headers: dict | None = None, **more):
        """One request, asking for a new key once if the old one ran out."""
        for fresh in (False, True):
            answer = send(
                method, url,
                headers={"Authorization": f"Bearer {self.key(fresh)}", **(headers or {})}, **more,
            )
            self._set_clock(answer)
            if answer.status_code != 401:
                break
        return answer

    def _set_clock(self, answer) -> None:
        try:
            said = parsedate_to_datetime(answer.headers["Date"])
        except (KeyError, TypeError, ValueError):
            return
        behind = said - datetime.now(timezone.utc)
        self.clock_behind = behind if abs(behind) > timedelta(minutes=1) else timedelta(0)

    def find_channel(self) -> None:
        answer = self.request("GET", CHANNELS, params={"part": "snippet", "mine": "true"})
        if answer.status_code != 200:
            raise problem_from(answer)
        found = answer.json().get("items") or []
        if not found:
            raise YouTubeProblem(
                "That Google account has no YouTube channel. Sign in again and pick the "
                "account your channel is on.", sign_in=True,
            )
        self.channel_id = str(found[0]["id"])
        self.channel = str(found[0]["snippet"]["title"])


def _hidden() -> dict:
    """A damaged file, or one from another PC, counts as nothing saved."""
    try:
        return json.loads(secret_box.unlock(read_json_or_empty(_account_file())["locked"]))
    except (KeyError, TypeError, ValueError, OSError):
        return {}


def load() -> Account | None:
    """Who is signed in, or None."""
    hidden, saved = _hidden(), read_json_or_empty(_account_file())
    if not hidden.get("refresh_key"):
        return None
    return Account(
        hidden["client"], hidden["refresh_key"],
        str(saved.get("channel_id") or ""), str(saved.get("channel") or ""),
    )


def saved_client() -> dict | None:
    """The Google file is only picked once. It stays after signing out."""
    return _hidden().get("client") or None


def sign_out(account: Account) -> None:
    """Forgets the key here, and tells Google to cancel it."""
    Account(account.client, "").save()
    try:
        send("POST", TAKE_BACK, data={"token": account.refresh_key})
    except YouTubeProblem:
        pass  # no internet: it is forgotten here either way


# ------------------------------------------------- talking to Google


def send(method: str, url: str, **more):
    more.setdefault("timeout", NET_SECONDS)
    more.setdefault("allow_redirects", False)
    try:
        return requests.request(method, url, **more)
    except requests.RequestException as exc:
        # Never the exception's own text: it can hold the address with a key in it.
        raise NoInternet() from exc


class NoInternet(YouTubeProblem):
    def __init__(self):
        super().__init__("YouTube couldn't be reached. Check the internet and try again.", stop=True)


def reason_of(answer) -> str:
    """Google's own short name for what went wrong, such as quotaExceeded."""
    try:
        error = answer.json().get("error")
    except (ValueError, AttributeError):
        return ""
    if isinstance(error, dict):
        details = error.get("errors") or [{}]
        return str(details[0].get("reason") or error.get("status") or "")
    return str(error or "")


REASONS = {
    "quotaExceeded": ("Today's limit for uploads from an app is used up. "
                      "It starts again at midnight Pacific time.", True),
    "uploadLimitExceeded": ("YouTube says your channel has uploaded all it can for now. "
                            "Try again tomorrow.", True),
    "youtubeSignupRequired": ("That Google account has no YouTube channel.", True),
    "accessNotConfigured": ("YouTube isn't switched on for your Google project yet. "
                            'Enable "YouTube Data API v3" there, wait a few minutes and try again.',
                            True),
    "invalidPublishAt": ("YouTube didn't accept the publish time.", False),
    "invalidTitle": ("YouTube didn't accept the title.", False),
    "invalidDescription": ("YouTube didn't accept the description.", False),
}


def problem_from(answer) -> YouTubeProblem:
    reason = reason_of(answer)
    if answer.status_code == 401 and reason != "youtubeSignupRequired":
        return YouTubeProblem("Your YouTube sign-in has ended. Sign in again.", sign_in=True)
    if reason in REASONS:
        words, stop = REASONS[reason]
        return YouTubeProblem(words, stop=stop)
    said = f"{answer.status_code} {reason}".strip()
    return YouTubeProblem(f"YouTube said no ({said}).", stop=answer.status_code == 403)


def _ask_for_keys(what: dict) -> dict:
    answer = send("POST", KEYS, data={name: value for name, value in what.items() if value})
    if answer.status_code == 200:
        return answer.json()
    if answer.status_code >= 500:
        raise NoInternet()
    reason = reason_of(answer)
    if reason == "invalid_grant":
        raise YouTubeProblem("Your YouTube sign-in has ended. Sign in again.", sign_in=True)
    raise YouTubeProblem(
        f"Google didn't accept the sign-in ({reason or answer.status_code}). "
        "Pick the file from Google again.", sign_in=True,
    )


# --------------------------------------------------------- signing in

DONE_PAGE = """<!doctype html><meta charset="utf-8"><title>ShortsFactory</title>
<body style="background:#000;color:#f2f4e6;font:20px sans-serif;padding:80px">{words}"""


def _plain(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_in(client: dict, cancelled: threading.Event | None = None,
            open_page=webbrowser.open, wait: float = WAIT_SECONDS) -> Account:
    """Opens Google's page and waits for the answer. Saves nothing by itself."""
    state, proof = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    came: dict = {}

    class Answer(BaseHTTPRequestHandler):
        timeout = 5

        def do_GET(self):  # noqa: N802
            asked = {name: value[0] for name, value in parse_qs(urlsplit(self.path).query).items()}
            # Browsers also ask for an icon, and any page could knock here.
            ours = secrets.compare_digest(asked.get("state", ""), state)
            if ours and ("code" in asked or "error" in asked):
                came.update(asked)
            words = ("All done here. You can close this tab and go back to ShortsFactory."
                     if ours and "code" in asked else "Nothing was connected. You can close this tab.")
            self.send_response(200 if ours else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(DONE_PAGE.format(words=words).encode())

        def log_message(self, *_args):
            pass  # its log would hold the code

    with HTTPServer(("127.0.0.1", 0), Answer) as door:
        door.timeout = 0.25
        back = f"http://127.0.0.1:{door.server_port}"
        open_page(SIGN_IN_PAGE + "?" + urlencode({
            "client_id": client["id"], "redirect_uri": back, "response_type": "code",
            "scope": f"{CAN_UPLOAD} {CAN_LOOK}", "state": state,
            "code_challenge": _plain(hashlib.sha256(proof.encode()).digest()),
            "code_challenge_method": "S256", "access_type": "offline",
            # Asks which account every time, and always gives a lasting key.
            "prompt": "consent select_account",
        }))
        until = time.monotonic() + wait
        while not came:
            if cancelled is not None and cancelled.is_set():
                raise YouTubeProblem("Signing in was cancelled.")
            if time.monotonic() > until:
                raise YouTubeProblem("Signing in took too long. Try again.")
            door.handle_request()

    if "code" not in came:
        said = came.get("error", "")
        raise YouTubeProblem(
            "You didn't allow it on Google's page, so nothing was connected."
            if said == "access_denied" else f"Google stopped the sign-in ({said})."
        )
    keys = _ask_for_keys({
        "client_id": client["id"], "client_secret": client["secret"], "code": came["code"],
        "code_verifier": proof, "grant_type": "authorization_code", "redirect_uri": back,
    })
    allowed = str(keys.get("scope") or "").split()
    if CAN_UPLOAD not in allowed or CAN_LOOK not in allowed:
        raise YouTubeProblem(
            "One of the boxes on Google's page wasn't ticked. Sign in again and tick both."
        )
    if not keys.get("refresh_token"):
        raise YouTubeProblem("Google didn't give a lasting sign-in. Try once more.")
    account = Account(client, str(keys["refresh_token"]))
    account.use(keys)
    account.find_channel()
    return account
