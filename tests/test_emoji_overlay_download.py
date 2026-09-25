"""Round 6, item 2 (docs/briefs/brief-signature-style-round6.md): a deleted
cached emoji PNG must stay deleted, not silently re-fetch from the Twemoji
CDN on the next render. download_emoji() is the one enforcement point that
can make that true."""

import emoji_overlay


def _blocked_codepoint():
    # Any entry works; the identity/filename math is exercised elsewhere.
    return emoji_overlay.DEFAULT_EMOJI_BLOCKLIST[0]


def test_download_emoji_refuses_a_blocked_codepoint_without_a_network_call(monkeypatch, tmp_path):
    monkeypatch.setattr(emoji_overlay, "EMOJI_DIR", tmp_path)

    def _fail_if_called(*args, **kwargs):
        raise AssertionError("download_emoji must not touch the network for a blocked codepoint")

    monkeypatch.setattr(emoji_overlay.urllib.request, "urlopen", _fail_if_called)

    result = emoji_overlay.download_emoji(f"\\U000{_blocked_codepoint()}")

    assert result is None


def test_download_emoji_refuses_a_blocked_codepoint_even_when_already_cached(monkeypatch, tmp_path):
    # This is the actual "deletion is cosmetic" bug: a PNG that is still
    # sitting in assets/emoji/ (never deleted, or blocklisted after being
    # cached) must not keep being served just because it already exists on
    # disk -- the cache-hit branch must not run before this check.
    monkeypatch.setattr(emoji_overlay, "EMOJI_DIR", tmp_path)
    codepoint = _blocked_codepoint()
    cached = tmp_path / f"{codepoint}.png"
    cached.write_bytes(b"already cached")

    result = emoji_overlay.download_emoji(f"\\U000{codepoint}")

    assert result is None


def test_download_emoji_honors_allow_blocked_for_a_fixed_mode_override(monkeypatch, tmp_path):
    # Advisor review, round 6: a persistent_emoji.mode "fixed" glyph on the
    # retirement list is a deliberate per-run instruction (round 5, item 2)
    # -- round 6 item 2's unconditional check must not silently defeat it.
    monkeypatch.setattr(emoji_overlay, "EMOJI_DIR", tmp_path)

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"fake png bytes"

    monkeypatch.setattr(
        emoji_overlay.urllib.request, "urlopen", lambda request, timeout=15: _FakeResponse()
    )

    codepoint = _blocked_codepoint()
    blocked_but_allowed = emoji_overlay.download_emoji(
        f"\\U000{codepoint}", allow_blocked=True
    )
    assert blocked_but_allowed is not None
    assert blocked_but_allowed.exists()

    # And the default (every caller except the fixed-mode persistent event)
    # is still blocked.
    (tmp_path / f"{codepoint}.png").unlink()
    assert emoji_overlay.download_emoji(f"\\U000{codepoint}") is None


def test_prepare_emoji_events_delivers_a_fixed_mode_blocked_persistent_emoji(monkeypatch, tmp_path):
    # The actual end-to-end regression the advisor flagged: without
    # allow_blocked threaded through prepare_emoji_events(), this event
    # would pass find_emoji()'s blocklist (it never goes through it) only
    # to be silently dropped one stage later by download_emoji(), via the
    # existing "if not path: continue" -- exactly the class of bug the
    # round-3 comment two lines above this event's construction in
    # make_captions.py already warns about.
    monkeypatch.setattr(emoji_overlay, "EMOJI_DIR", tmp_path)

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"fake png bytes"

    monkeypatch.setattr(
        emoji_overlay.urllib.request, "urlopen", lambda request, timeout=15: _FakeResponse()
    )

    codepoint = _blocked_codepoint()
    persistent_event = {
        "start": 0.0,
        "end": 30.0,
        "emoji": f"\\U000{codepoint}",
        "origin": "persistent",
        "allow_blocked": True,
    }

    prepared = emoji_overlay.prepare_emoji_events([persistent_event])

    assert len(prepared) == 1
    assert prepared[0]["path"].exists()


def test_download_emoji_still_fetches_an_unblocked_codepoint(monkeypatch, tmp_path):
    monkeypatch.setattr(emoji_overlay, "EMOJI_DIR", tmp_path)

    class _FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"fake png bytes"

    monkeypatch.setattr(
        emoji_overlay.urllib.request, "urlopen", lambda request, timeout=15: _FakeResponse()
    )

    result = emoji_overlay.download_emoji(r"\U0001f600")  # grinning face -- not on the list

    assert result is not None
    assert result.exists()
    assert result.read_bytes() == b"fake png bytes"
