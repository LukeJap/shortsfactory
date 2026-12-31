import json

import semantic_edit


def test_semantic_ai_timeout_defaults_to_short_render_fallback(monkeypatch):
    monkeypatch.delenv(
        semantic_edit.SEMANTIC_AI_TIMEOUT_ENV,
        raising=False,
    )

    assert semantic_edit.semantic_ai_timeout_seconds() == 30.0


def test_semantic_ai_timeout_uses_environment_override(monkeypatch):
    monkeypatch.setenv(
        semantic_edit.SEMANTIC_AI_TIMEOUT_ENV,
        "7.5",
    )

    assert semantic_edit.semantic_ai_timeout_seconds() == 7.5


def test_semantic_ai_timeout_has_safe_minimum(monkeypatch):
    monkeypatch.setenv(
        semantic_edit.SEMANTIC_AI_TIMEOUT_ENV,
        "0",
    )

    assert semantic_edit.semantic_ai_timeout_seconds() == 1.0


def test_semantic_ai_preflight_uses_short_connectivity_timeout(monkeypatch):
    captured = {}

    class DummyResponse:
        def raise_for_status(self):
            return None

    def fake_get(url, *, timeout):
        captured["url"] = url
        captured["timeout"] = timeout
        return DummyResponse()

    monkeypatch.setattr(
        semantic_edit.requests,
        "get",
        fake_get,
    )

    assert semantic_edit.semantic_ai_preflight_warning() is None
    assert captured["url"].endswith("/api/tags")
    assert captured["timeout"] == 1.0


def test_call_ollama_uses_semantic_timeout(monkeypatch):
    captured = {}

    class DummyResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "response": '{"proposed_cuts": []}'
            }

    def fake_post(
        url,
        *,
        json,
        timeout,
    ):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return DummyResponse()

    monkeypatch.setenv(
        semantic_edit.SEMANTIC_AI_TIMEOUT_ENV,
        "6.25",
    )
    monkeypatch.setattr(
        semantic_edit.requests,
        "post",
        fake_post,
    )

    assert semantic_edit.call_ollama("hello") == {
        "proposed_cuts": []
    }
    assert captured["timeout"] == 6.25
    assert captured["json"]["prompt"] == "hello"


def _repeats(text):
    words = [
        {"word": word, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, word in enumerate(text.split())
    ]
    return [
        " ".join(text.split()[cut["start_word_index"] : cut["end_word_index"] + 1])
        for cut in semantic_edit.repeated_speech(words)
    ]


def test_only_a_phrase_said_twice_in_a_row_or_a_filler_is_offered_for_cutting():
    assert _repeats("Means what? Means what? What does that mean") == ["Means what?"]
    assert _repeats("um so I think, so I think it works") == ["um", "so I think,"]
    assert _repeats("I like it and he said I like it too") == []


def test_chants_and_answers_are_left_alone():
    assert _repeats("we want patties we want patties we want patties") == []
    assert _repeats("no no no") == []
    assert _repeats("uh -uh no thanks") == []


def test_a_clip_that_never_repeats_itself_does_not_start_the_ai(tmp_path, monkeypatch):
    words = [{"word": word, "start": i, "end": i + 0.5} for i, word in enumerate("hello there my friend".split())]
    monkeypatch.setattr(semantic_edit, "INPUT_PATH", tmp_path / "subtitles.json", raising=False)
    monkeypatch.setattr(semantic_edit, "SUBTITLES_PATH", tmp_path / "subtitles.json", raising=False)
    monkeypatch.setattr(semantic_edit, "OUTPUT_PATH", tmp_path / "plan.json")
    (tmp_path / "subtitles.json").write_text(json.dumps({"words": words}), encoding="utf-8")

    def never(*_args, **_kwargs):
        raise AssertionError("the AI was asked")

    monkeypatch.setattr(semantic_edit, "ensure_running", never)
    monkeypatch.setattr(semantic_edit.requests, "post", never)

    assert semantic_edit.main() == 0
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["approved_cuts"] == []
