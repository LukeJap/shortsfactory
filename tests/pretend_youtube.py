"""A stand-in for Google and YouTube on this PC, for the upload tests.

It follows the rules in Google's pages (resumable uploads, sign-in with PKCE)
and can be told to misbehave: ``trouble`` holds what to do to the next requests.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

SCOPES = ("https://www.googleapis.com/auth/youtube.upload "
          "https://www.googleapis.com/auth/youtube.readonly")


class PretendYouTube:
    def __init__(self):
        self.videos: dict[str, dict] = {}
        self.contents: dict[str, bytes] = {}
        self.sessions: dict[str, dict] = {}
        self.trouble: list[str] = []
        self.scope = SCOPES
        self.channels = [{"id": "UC1", "snippet": {"title": "Test Channel"}}]
        self.key_works = True
        self.clock_off = timedelta(0)
        self.puts: list[str] = []
        self.revoked: list[str] = []
        self.challenge = ""
        self.keys_given = 0
        self.live_key = ""
        self.refuse_start: tuple[int, str] | None = None
        pretend = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def date_time_string(self, timestamp=None):
                return format_datetime(datetime.now(timezone.utc) + pretend.clock_off, usegmt=True)

            def _handle(self):
                pretend.answer(self)

            do_GET = do_POST = do_PUT = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ---------------------------------------------------------------

    def answer(self, ask):
        address = urlsplit(ask.path)
        data = ask.rfile.read(int(ask.headers.get("Content-Length") or 0))
        what = self.trouble.pop(0) if self.trouble else ""
        if what == "drop":  # the internet goes before anything is kept
            ask.close_connection = True
            ask.connection.close()
            return
        if what.isdigit():
            return self._say(ask, int(what), {"error": {"code": int(what)}})
        if address.path == "/token":
            return self._keys(ask, {k: v[0] for k, v in parse_qs(data.decode()).items()})
        if address.path == "/revoke":
            self.revoked.append(data.decode())
            return self._say(ask, 200, {})
        if ask.headers.get("Authorization") != f"Bearer {self.live_key}" or not self.live_key:
            return self._no(ask, 401, "authError")
        if address.path == "/channels":
            return self._say(ask, 200, {"items": self.channels})
        if address.path == "/videos":
            wanted = parse_qs(address.query)["id"][0].split(",")
            return self._say(ask, 200, {
                "items": [self.videos[name] for name in wanted if name in self.videos]
            })
        if address.path == "/upload" and ask.command == "POST":
            if self.refuse_start:
                return self._no(ask, *self.refuse_start)
            assert parse_qs(address.query) == {
                "uploadType": ["resumable"], "part": ["snippet,status"]
            }
            name = f"s{len(self.sessions) + 1}"
            self.sessions[name] = {
                "body": json.loads(data), "size": int(ask.headers["X-Upload-Content-Length"]),
                "have": b"", "video": None,
            }
            return self._say(ask, 200, None, {"Location": f"{self.base}/session/{name}"})
        if address.path.startswith("/session/"):
            return self._piece(ask, address.path.rpartition("/")[2], data, what)
        return self._no(ask, 404, "notFound")

    def _piece(self, ask, name, data, what):
        session = self.sessions.get(name)
        if session is None:
            return self._no(ask, 404, "notFound")
        said = ask.headers["Content-Range"]
        self.puts.append(said)
        if session["video"] is None and not said.startswith("bytes */"):
            first, last, size = map(int, re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", said).groups())
            assert size == session["size"] and last - first + 1 == len(data)
            assert last + 1 == size or len(data) % (256 * 1024) == 0
            if what == "half":  # part of the piece arrives, then the line drops
                data = data[: 256 * 1024]
            if first == len(session["have"]):
                session["have"] += data
            if len(session["have"]) == session["size"]:
                session["video"] = self._publish(session)
            if what in ("half", "lost answer", "gone"):
                if what == "gone":
                    del self.sessions[name]
                ask.close_connection = True
                ask.connection.close()
                return
        if session["video"] is not None:
            return self._say(ask, 201, session["video"])
        have = len(session["have"])
        self._say(ask, 308, None, {"Range": f"bytes=0-{have - 1}"} if have else {})

    def _publish(self, session) -> dict:
        body = session["body"]
        name = f"video{len(self.videos) + 1}"
        status = {"privacyStatus": "public", "uploadStatus": "uploaded", **body.get("status", {})}
        at = status.get("publishAt")
        if at and datetime.fromisoformat(at) <= datetime.now(timezone.utc) + self.clock_off:
            status["privacyStatus"] = "public"  # a time that has passed publishes at once
        self.videos[name] = {"id": name, "snippet": body["snippet"], "status": status}
        self.contents[name] = session["have"]
        return self.videos[name]

    def _keys(self, ask, said):
        if said["grant_type"] == "authorization_code":
            proof = hashlib.sha256(said["code_verifier"].encode()).digest()
            right = base64.urlsafe_b64encode(proof).rstrip(b"=").decode() == self.challenge
            if said["code"] != "the-code" or not right:
                return self._say(ask, 400, {"error": "invalid_grant"})
        elif not self.key_works or said["refresh_token"] != "lasting":
            return self._say(ask, 400, {"error": "invalid_grant"})
        self.keys_given += 1
        self.live_key = f"key{self.keys_given}"
        self._say(ask, 200, {
            "access_token": self.live_key, "expires_in": 3599, "scope": self.scope,
            "token_type": "Bearer", "refresh_token": "lasting",
        })

    def _no(self, ask, code, reason):
        self._say(ask, code, {"error": {"code": code, "errors": [{"reason": reason}]}})

    def _say(self, ask, code, body, headers=None):
        data = b"" if body is None else json.dumps(body).encode()
        ask.send_response(code)
        for name, value in (headers or {}).items():
            ask.send_header(name, value)
        ask.send_header("Content-Length", str(len(data)))
        ask.end_headers()
        ask.wfile.write(data)
