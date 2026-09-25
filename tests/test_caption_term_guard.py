import pytest

import caption_term_guard as guard


def test_find_guarded_term_matches_whole_word_case_insensitively():
    assert guard.find_guarded_term("Hey NEIGHBOR you had me", terms=["neighbor"]) == "neighbor"
    assert guard.find_guarded_term("hey there", terms=["neighbor"]) is None


def test_find_guarded_term_does_not_match_a_substring_of_another_word():
    # "neighbor" must not fire on "neighborhood" -- whole-word only.
    assert guard.find_guarded_term("welcome to the neighborhood", terms=["neighbor"]) is None


def test_find_guarded_term_with_no_terms_never_matches():
    assert guard.find_guarded_term("anything at all", terms=[]) is None


def test_check_caption_text_passes_through_when_clean():
    guard.check_caption_text(
        "hey neighbor", clip_label="clip.mp4 [0-10]", cue_start=1.0, cue_end=2.0, terms=["blocked"]
    )  # must not raise


def test_check_caption_text_raises_on_a_hit_without_leaking_the_term(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "INCIDENT_LOG_PATH", tmp_path / "incident.txt")
    with pytest.raises(guard.CaptionGuardViolation) as excinfo:
        guard.check_caption_text(
            "a xyzterm word appears here",
            clip_label="s17e9b.mp4 [51.1-99.06]",
            cue_start=4.0,
            cue_end=5.0,
            terms=["xyzterm"],
        )
    message = str(excinfo.value)
    # The clip and timestamp are safe to print in a shared terminal/log.
    assert "s17e9b.mp4 [51.1-99.06]" in message
    assert "4.00s-5.00s" in message
    # The matched term and the cue text itself must never appear in the
    # exception message -- that's the whole point of this guard.
    assert "xyzterm" not in message
    assert "a xyzterm word appears here" not in message


def test_check_caption_text_writes_the_full_detail_to_the_incident_file(tmp_path, monkeypatch):
    incident_path = tmp_path / "incident.txt"
    monkeypatch.setattr(guard, "INCIDENT_LOG_PATH", incident_path)
    with pytest.raises(guard.CaptionGuardViolation):
        guard.check_caption_text(
            "a xyzterm word appears here",
            clip_label="clip.mp4 [0-10]",
            cue_start=4.0,
            cue_end=5.0,
            terms=["xyzterm"],
        )
    # Unlike the exception message, the incident file is deliberately opened
    # by a human debugging the failure, so it does carry the full text.
    logged = incident_path.read_text(encoding="utf-8")
    assert "xyzterm" in logged
    assert "a xyzterm word appears here" in logged


def test_check_generated_text_passes_through_when_clean():
    guard.check_generated_text(
        "a clean title", clip_label="clip.mp4", field="title", terms=["blocked"]
    )  # must not raise


def test_check_generated_text_raises_on_a_hit_without_leaking_the_term(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "INCIDENT_LOG_PATH", tmp_path / "incident.txt")
    with pytest.raises(guard.CaptionGuardViolation) as excinfo:
        guard.check_generated_text(
            "Xyzterm Shocking Reveal",
            clip_label="clip.mp4 [0-10]",
            field="persistent_title",
            terms=["xyzterm"],
        )
    message = str(excinfo.value)
    assert "clip.mp4 [0-10]" in message
    assert "persistent_title" in message
    assert "xyzterm" not in message
    assert "Xyzterm Shocking Reveal" not in message


def test_check_generated_text_writes_field_and_location_to_the_incident_file(tmp_path, monkeypatch):
    incident_path = tmp_path / "incident.txt"
    monkeypatch.setattr(guard, "INCIDENT_LOG_PATH", incident_path)
    with pytest.raises(guard.CaptionGuardViolation):
        guard.check_generated_text(
            "Xyzterm Shocking Reveal",
            clip_label="clip.mp4",
            field="output_filename",
            location="02_xyzterm-shocking-reveal.mp4",
            terms=["xyzterm"],
        )
    logged = incident_path.read_text(encoding="utf-8")
    assert "field='output_filename'" in logged
    assert "02_xyzterm-shocking-reveal.mp4" in logged
    assert "xyzterm" in logged
    assert "Xyzterm Shocking Reveal" in logged


def test_record_guarded_term_incident_never_raises():
    # The reject-and-regenerate callers (analyze.py) must be able to record
    # an incident and keep going -- this is the non-raising half of the
    # guard that makes that possible.
    guard.record_guarded_term_incident(
        clip_label="clip.mp4",
        field="title",
        location="",
        text="Xyzterm Shocking Reveal",
        matched_term="xyzterm",
    )  # must not raise


def test_load_guarded_terms_reads_the_real_term_file():
    # Not asserting the term list's contents (that would print it into test
    # output/CI logs -- exactly what this guard exists to avoid) -- only
    # that the shipped file loads as a non-empty, lowercased list.
    terms = guard.load_guarded_terms()
    assert terms
    assert all(term == term.lower() for term in terms)
