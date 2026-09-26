import re
from pathlib import Path

import pytest
import analyze


@pytest.fixture(autouse=True)
def _no_real_titling_call(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise RuntimeError("titling disabled in tests")

    monkeypatch.setattr(analyze, "call_ollama_clip_titler", unavailable)


def _window(start, end, text):
    return analyze.CandidateWindow(start=start, end=end, text=text)


def test_window_ranker_uses_shared_request_timeout(monkeypatch):
    observed = {}

    def fake_request_json(url, payload=None, timeout=10):
        observed["url"] = url
        observed["payload"] = payload
        observed["timeout"] = timeout
        return {"response": '{"selections": []}'}

    monkeypatch.setattr(analyze, "request_json", fake_request_json)

    assert analyze.call_ollama_window_ranker(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        "rank these windows",
        window_ids=["W001", "W002"],
        selection_count=2,
    ) == {"selections": []}
    assert observed["timeout"] == analyze.REQUEST_TIMEOUT_SECONDS
    assert observed["payload"]["options"]["temperature"] == 0
    schema = observed["payload"]["format"]
    assert schema["properties"]["selections"]["minItems"] == 2
    assert schema["properties"]["selections"]["maxItems"] == 2
    assert schema["properties"]["selections"]["items"]["properties"]["window_id"]["enum"] == [
        "W001",
        "W002",
    ]


def test_window_ranker_timeout_explains_that_ollama_took_too_long(monkeypatch):
    def timed_out(*_args, **_kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(analyze, "request_json", timed_out)

    try:
        analyze.call_ollama_window_ranker(
            "http://127.0.0.1:11434",
            "llama3.1:8b",
            "rank",
            window_ids=["W001"],
            selection_count=1,
        )
    except RuntimeError as exc:
        assert str(exc) == "Ollama took too long to rank the clip candidates. Please try again."
    else:
        raise AssertionError("Expected the window-ranker timeout to be surfaced.")


def test_window_ranker_prompt_uses_global_context_and_rejects_intro_material():
    transcript = analyze.TranscriptData(
        text=(
            "[00:00:00 - 00:00:20] Theme music and title sequence. "
            "[00:01:00 - 00:01:20] Maya discovers the missing key and the door opens."
        ),
        segments=[],
    )
    prompt = analyze.build_window_ranking_prompt(
        transcript,
        [
            _window(0, 20, "Theme music and title sequence."),
            _window(60, 80, "Maya discovers the missing key and the door opens."),
        ],
        target_clip_count=1,
    )

    assert "SOURCE CONTEXT" in prompt
    assert "Theme music and title sequence" in prompt
    assert "opening themes, title sequences, credits, recaps" in prompt
    assert "specific event or payoff" in prompt


def test_ranked_windows_keep_simple_schema_and_prefer_distinct_moments():
    setup = _window(20, 40, "Maya arrives at the warehouse.")
    overlapping_setup = _window(25, 45, "Maya arrives and looks around the warehouse.")
    payoff = _window(80, 100, "Maya finds the key, opens the door, and everyone cheers.")
    later_scene = _window(140, 160, "The robot spills paint and the team reacts.")
    result = {
        "selections": [
            {"window_id": "W003", "score": 94, "reason": "door opens"},
            {"window_id": "W001", "score": 78, "reason": "arrival"},
            {"window_id": "W002", "score": 77, "reason": "same arrival"},
            {"window_id": "W004", "score": 82, "reason": "paint spill"},
        ]
    }

    parsed = analyze.ranked_windows_from_result(
        result,
        [setup, overlapping_setup, payoff, later_scene],
    )
    selected = analyze.select_distinct_ranked_windows(parsed, target_clip_count=3)

    assert [window for window, _score, _reason in selected] == [payoff, setup, later_scene]


def test_ranked_windows_keep_usable_lower_scored_real_scenes():
    weak_but_real_scene = _window(20, 40, "Maya searches the empty warehouse.")
    result = {
        "selections": [
            {
                "window_id": "W001",
                "score": 68,
                "reason": "Maya searches the warehouse.",
            }
        ]
    }

    assert analyze.ranked_windows_from_result(result, [weak_but_real_scene]) == [
        (weak_but_real_scene, 68, "Maya searches the warehouse.")
    ]


def test_backfill_prompt_excludes_already_selected_window_ids():
    transcript = analyze.TranscriptData(text="A source transcript.", segments=[])
    windows = [
        _window(0, 20, "Theme title card."),
        _window(20, 40, "Maya finds a key."),
        _window(40, 60, "The door opens."),
    ]

    prompt = analyze.build_window_ranking_prompt(
        transcript,
        windows,
        target_clip_count=1,
        excluded_window_ids={"W001", "W002"},
        response_count_override=1,
    )

    assert "Theme title card." not in prompt
    assert "Maya finds a key." not in prompt
    assert "The door opens." in prompt
    assert "Do not omit weaker-but-usable real scenes" in prompt


def test_beats_merge_segments_closer_than_the_gap_threshold():
    segments = [
        analyze.TranscriptSegment(start=0.0, end=2.0, text="Setup line one."),
        analyze.TranscriptSegment(start=2.3, end=4.0, text="continues right after."),
        analyze.TranscriptSegment(start=4.7, end=6.0, text="A new beat starts here."),
    ]

    beats = analyze.build_beats(segments)

    assert len(beats) == 2
    assert beats[0].start == 0.0
    assert beats[0].end == 4.0
    assert "Setup line one. continues right after." == beats[0].text
    assert beats[0].ends_with_terminal_punctuation is True
    assert beats[1].ends_with_terminal_punctuation is True


def test_candidates_stay_within_the_variable_length_bounds():
    segments = []
    t = 0.0
    for index in range(20):
        segments.append(
            analyze.TranscriptSegment(start=t, end=t + 2.0, text=f"Beat number {index} happens now.")
        )
        t += 4.0

    windows = analyze.generate_valid_windows(segments)

    assert windows
    assert all(
        analyze.MIN_CLIP_SECONDS <= window.duration_seconds <= analyze.MAX_CLIP_SECONDS
        for window in windows
    )


def test_candidates_never_start_or_end_mid_sentence():
    segments = [
        analyze.TranscriptSegment(start=0.0, end=4.0, text="Setup line one."),
        analyze.TranscriptSegment(start=6.0, end=9.0, text="Setup line two"),
        analyze.TranscriptSegment(start=11.0, end=15.0, text="continues after a pause."),
        analyze.TranscriptSegment(start=17.0, end=21.0, text="Escalation happens now."),
        analyze.TranscriptSegment(
            start=23.0, end=34.0, text="The payoff lands here for everyone in the room."
        ),
    ]

    beats = analyze.build_beats(segments)
    windows = analyze.generate_valid_windows(segments)

    # beats[1] ("Setup line two") does not end on terminal punctuation, so no
    # candidate may end there, and no candidate may start on beats[2]
    # ("continues after a pause.") -- that would be a mid-sentence start.
    assert beats[1].ends_with_terminal_punctuation is False
    assert windows
    assert all(window.end != beats[1].end for window in windows)
    assert all(window.start != beats[2].start for window in windows)


def test_candidate_count_stays_bounded_on_a_long_synthetic_transcript():
    segments = []
    t = 0.0
    for index in range(150):
        segments.append(
            analyze.TranscriptSegment(start=t, end=t + 2.0, text=f"Beat number {index} happens now.")
        )
        t += 4.0

    beats = analyze.build_beats(segments)
    windows = analyze.generate_valid_windows(segments)

    assert len(beats) == 150
    assert len(windows) <= len(analyze.CANDIDATE_DURATION_TARGETS) * len(beats)
    assert len(windows) < len(beats) ** 2


def test_candidates_cover_the_final_beat_of_the_source():
    segments = []
    t = 0.0
    for index in range(60):
        segments.append(
            analyze.TranscriptSegment(start=t, end=t + 2.0, text=f"Beat number {index} happens now.")
        )
        t += 4.0

    beats = analyze.build_beats(segments)
    windows = analyze.generate_valid_windows(segments)

    assert any(window.end == beats[-1].end for window in windows)


def test_dedupe_collapses_near_identical_candidates():
    segments = [
        analyze.TranscriptSegment(start=0.0, end=0.1, text="Hi."),
        analyze.TranscriptSegment(start=2.0, end=3.0, text="Hello there now."),
        analyze.TranscriptSegment(start=5.0, end=8.0, text="Escalation continues for a while here."),
        analyze.TranscriptSegment(
            start=22.0,
            end=26.0,
            text="The payoff finally lands for everyone watching this scene unfold.",
        ),
    ]

    windows = analyze.generate_valid_windows(segments)

    # beats[0] (0.0) and beats[1] (2.0) both qualify as starts for the same
    # payoff end, within CANDIDATE_DEDUPE_TOLERANCE_SECONDS of each other --
    # only one may survive.
    assert len(windows) >= 2
    for index, first in enumerate(windows):
        for second in windows[index + 1 :]:
            start_close = (
                abs(first.start - second.start) <= analyze.CANDIDATE_DEDUPE_TOLERANCE_SECONDS
            )
            end_close = abs(first.end - second.end) <= analyze.CANDIDATE_DEDUPE_TOLERANCE_SECONDS
            assert not (start_close and end_close)


def _uniform_segments(count: int, spacing: float = 4.0, length: float = 2.0):
    return [
        analyze.TranscriptSegment(
            start=index * spacing,
            end=index * spacing + length,
            text=f"Beat number {index} happens now.",
        )
        for index in range(count)
    ]


def test_candidates_spread_across_duration_buckets_from_one_start_region():
    windows = analyze.generate_valid_windows(_uniform_segments(60))

    first_start = [window for window in windows if window.start == 0.0]
    assert any(window.duration_seconds < 30 for window in first_start)
    assert any(window.duration_seconds > 70 for window in first_start)


def test_start_beat_after_a_short_gap_produces_no_candidates():
    segments = _uniform_segments(40, spacing=3.0)  # 1.0s gaps < start gap

    windows = analyze.generate_valid_windows(segments)

    assert windows
    assert all(window.start == 0.0 for window in windows)


def test_first_beat_of_the_source_is_always_eligible_as_a_start():
    windows = analyze.generate_valid_windows(_uniform_segments(30))

    assert any(window.start == 0.0 for window in windows)


def test_distinct_selection_never_falls_back_to_overlapping_exact_minutes():
    first = _window(0, 60, "First complete scene.")
    overlapping = _window(15, 75, "A variation of the first scene.")
    later = _window(90, 150, "A later complete scene.")

    selected = analyze.select_distinct_ranked_windows(
        [(first, 95, "first"), (overlapping, 94, "overlap"), (later, 80, "later")],
        target_clip_count=3,
    )

    assert [window for window, _score, _reason in selected] == [first, later]


def _stub_single_scorer(monkeypatch, calls=None):
    """Per-candidate scorer that judges by the window's own 'Scene N' text."""

    def fake_single(_host, _model, prompt):
        if calls is not None:
            calls.append(prompt)
        match = re.search(r"Scene (\d+)", prompt)
        value = ((int(match.group(1)) if match else 0) * 7) % 25
        return {field: value for field in analyze.RUBRIC_FIELDS}

    monkeypatch.setattr(analyze, "call_ollama_single_scorer", fake_single)


def test_long_sources_are_ranked_in_chronological_batches_then_finalized(monkeypatch):
    transcript = analyze.TranscriptData(text="Source context", segments=[])
    windows = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(40)]
    calls = []

    def fake_ranker(_host, _model, _prompt, *, window_ids, selection_count, detailed=False):
        calls.append((window_ids, selection_count))
        return {
            "selections": [
                {"window_id": window_id, "score": 90 - index, "reason": window_id}
                for index, window_id in enumerate(window_ids[:selection_count])
            ]
        }

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", fake_ranker)
    single_calls = []
    _stub_single_scorer(monkeypatch, single_calls)

    ranked = analyze.rank_exact_minute_windows(
        "http://127.0.0.1:11434", "llama3.1:8b", transcript, windows, target_clip_count=3
    )

    # Five cheap chronological batches, then one request per shortlisted window.
    assert len(calls) == 5
    assert [len(window_ids) for window_ids, _count in calls] == [8, 8, 8, 8, 8]
    assert [count for _window_ids, count in calls] == [2, 2, 2, 2, 2]
    assert len(single_calls) == 10
    assert len(ranked) == 3
    assert all(
        analyze.MIN_CLIP_SECONDS <= window.duration_seconds <= analyze.MAX_CLIP_SECONDS
        for window, _score, _reason in ranked
    )


def test_first_stage_timeout_retries_once_with_smaller_sub_batches(monkeypatch):
    transcript = analyze.TranscriptData(text="Source context", segments=[])
    windows = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(16)]
    calls = []

    def fake_ranker(_host, _model, _prompt, *, window_ids, selection_count, detailed=False):
        calls.append((len(window_ids), selection_count))
        if len(calls) == 1:
            raise analyze.WindowRankingTimeout("timed out")
        return {
            "selections": [
                {"window_id": window_id, "score": 90 - index, "reason": window_id}
                for index, window_id in enumerate(window_ids[:selection_count])
            ]
        }

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", fake_ranker)
    _stub_single_scorer(monkeypatch)

    ranked = analyze.rank_exact_minute_windows(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        transcript,
        windows,
        target_clip_count=2,
    )

    assert calls == [(8, 2), (4, 1), (4, 1), (8, 2)]
    assert len(ranked) == 2


def test_first_stage_prompts_use_compact_context(monkeypatch):
    transcript = analyze.TranscriptData(text="episode context " * 2000, segments=[])
    windows = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(16)]
    prompts = []

    def fake_ranker(_host, _model, prompt, *, window_ids, selection_count, detailed=False):
        prompts.append(prompt)
        return {
            "selections": [
                {"window_id": window_id, "score": 80 - index, "reason": window_id}
                for index, window_id in enumerate(window_ids[:selection_count])
            ]
        }

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", fake_ranker)
    single_calls = []
    _stub_single_scorer(monkeypatch, single_calls)

    analyze.rank_exact_minute_windows(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        transcript,
        windows,
        target_clip_count=2,
    )

    assert len(prompts) == 2
    assert all(len(prompt) < 9_000 for prompt in prompts)
    # Per-candidate prompts carry no episode context at all -- the fixed
    # rubric/calibration text is a few hundred chars; a real leak of the
    # ~34,000-char transcript would blow well past this.
    assert single_calls and all(len(prompt) < 3_000 for prompt in single_calls)


def test_rank_request_returns_partial_results_above_minimum_count(monkeypatch, capsys):
    transcript = analyze.TranscriptData(text="Context", segments=[])
    windows = [_window(0, 60, "A complete scene."), _window(60, 120, "Another scene.")]
    monkeypatch.setattr(
        analyze,
        "call_ollama_window_ranker",
        lambda *_args, **_kwargs: {
            "selections": [{"window_id": "W001", "score": 90, "reason": "scene"}]
        },
    )

    ranked = analyze.rank_window_request(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        transcript,
        windows,
        2,
        request_label="test batch",
        context_max_chars=100,
        minimum_count=1,
    )

    assert len(ranked) == 1
    assert "WARNING" in capsys.readouterr().out


def test_rank_request_raises_shortfall_below_minimum_count(monkeypatch):
    transcript = analyze.TranscriptData(text="Context", segments=[])
    windows = [_window(0, 60, "A complete scene."), _window(60, 120, "Another scene.")]
    monkeypatch.setattr(
        analyze,
        "call_ollama_window_ranker",
        lambda *_args, **_kwargs: {
            "selections": [{"window_id": "W001", "score": 90, "reason": "scene"}]
        },
    )

    try:
        analyze.rank_window_request(
            "http://127.0.0.1:11434",
            "llama3.1:8b",
            transcript,
            windows,
            2,
            request_label="test batch",
            context_max_chars=100,
            minimum_count=2,
        )
    except analyze.WindowRankingShortfall as exc:
        assert "returned 1 valid selections" in str(exc)
        assert "expected 2" in str(exc)
        assert exc.request_label == "test batch"
        assert exc.requested == 2
        assert exc.returned == 1
    else:
        raise AssertionError("Expected a below-minimum ranking result to raise WindowRankingShortfall.")


def _segment(start, end, text):
    return analyze.TranscriptSegment(start=start, end=end, text=text)


def test_snap_boundary_moves_to_nearby_segment_edge_within_leeway():
    segments = [_segment(10.0, 57.0, "a"), _segment(61.5, 90.0, "b")]

    # 60.0 is 1.5s from the next segment's start (61.5) -- inside leeway.
    assert analyze.snap_boundary_to_segment_edge(60.0, segments) == 61.5


def test_snap_boundary_ignores_edges_outside_leeway():
    segments = [_segment(10.0, 40.0, "a"), _segment(70.0, 90.0, "b")]

    # Nearest edges are 30s and 10s away -- both well outside the default
    # leeway, so the mechanical boundary must be left alone.
    assert analyze.snap_boundary_to_segment_edge(60.0, segments) == 60.0


def test_snap_window_moves_end_to_sentence_boundary_and_updates_text():
    segments = [
        _segment(0.0, 30.0, "Setup line."),
        _segment(30.0, 57.5, "The reveal lands here."),
        _segment(61.0, 90.0, "Next scene begins."),
    ]
    window = analyze.CandidateWindow(
        start=0.0, end=60.0, text="Setup line. The reveal lands here."
    )

    snapped = analyze.snap_window_to_sentence_boundaries(window, segments)

    # 60.0 is nearer to the next segment's start (61.0, 1.0s away) than to
    # the end of "The reveal lands here." (57.5, 2.5s away) -- the closer
    # edge wins, landing the cut right as the next line begins rather than
    # lopping 2.5s off the reveal sentence.
    assert snapped.end == 61.0
    assert snapped.start == 0.0
    # The clip runs up to (not including) 61.0, so it still ends exactly
    # on the reveal line -- the next scene's own text starts at 61.0 and
    # is correctly excluded, not bled into this clip's description.
    assert "The reveal lands here." in snapped.text
    assert "Next scene begins." not in snapped.text


def test_snap_window_leaves_boundary_alone_without_nearby_segments():
    segments = [_segment(0.0, 20.0, "a"), _segment(90.0, 110.0, "b")]
    window = analyze.CandidateWindow(start=20.0, end=80.0, text="middle")

    snapped = analyze.snap_window_to_sentence_boundaries(window, segments)

    assert snapped == window


def test_candidate_clips_apply_leeway_only_when_segments_are_supplied():
    segments = [
        _segment(0.0, 30.0, "Setup."),
        _segment(30.0, 57.0, "Payoff line."),
        _segment(61.5, 90.0, "Next scene."),
    ]
    window = analyze.CandidateWindow(start=0.0, end=60.0, text="Setup. Payoff line.")
    ranked = [(window, 91, "payoff")]

    without_segments = analyze.candidate_clips_from_ranked_windows(ranked, {})
    assert without_segments[0]["duration_seconds"] == 60.0

    with_segments = analyze.candidate_clips_from_ranked_windows(ranked, {}, segments=segments)
    assert with_segments[0]["end_timestamp"] == analyze.format_timestamp(61.5)
    assert with_segments[0]["duration_seconds"] == 61.5


def test_first_stage_batch_returns_empty_list_when_retry_also_empty(monkeypatch):
    transcript = analyze.TranscriptData(text="Source context", segments=[])
    batch = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(8)]

    def always_empty(_host, _model, _prompt, *, window_ids, selection_count, detailed=False):
        return {"selections": []}

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", always_empty)

    ranked = analyze.rank_first_stage_batch(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        transcript,
        batch,
        selection_count=2,
        batch_number=1,
        batch_total=1,
    )

    assert ranked == []


def test_exact_minute_windows_survive_one_empty_batch_out_of_four(monkeypatch):
    transcript = analyze.TranscriptData(text="Source context", segments=[])
    windows = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(32)]
    failing_scenes = {f"Scene {index}" for index in range(8, 16)}

    def fake_ranker(_host, _model, prompt, *, window_ids, selection_count, detailed=False):
        if any(scene in prompt for scene in failing_scenes):
            return {"selections": []}
        return {
            "selections": [
                {"window_id": window_id, "score": 90 - index, "reason": window_id}
                for index, window_id in enumerate(window_ids[:selection_count])
            ]
        }

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", fake_ranker)

    ranked = analyze.rank_exact_minute_windows(
        "http://127.0.0.1:11434", "llama3.1:8b", transcript, windows, target_clip_count=3
    )

    assert len(ranked) == 3
    assert all(
        analyze.MIN_CLIP_SECONDS <= window.duration_seconds <= analyze.MAX_CLIP_SECONDS
        for window, _score, _reason in ranked
    )
    for index, (window, _score, _reason) in enumerate(ranked):
        for other_window, _other_score, _other_reason in ranked[index + 1 :]:
            overlap = max(
                0.0, min(window.end, other_window.end) - max(window.start, other_window.start)
            )
            assert overlap == 0.0


def test_rank_request_logs_raw_response_when_no_selections_parse(monkeypatch, capsys):
    transcript = analyze.TranscriptData(text="Context", segments=[])
    windows = [_window(0, 60, "A complete scene.")]

    def fake_request_json(url, payload=None, timeout=10):
        return {"response": '{"selections": [{"window_id": "W999", "score": 1, "reason": "bad id"}]}'}

    monkeypatch.setattr(analyze, "request_json", fake_request_json)

    ranked = analyze.rank_window_request(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        transcript,
        windows,
        1,
        request_label="test batch",
        context_max_chars=100,
        minimum_count=0,
    )

    assert ranked == []
    output = capsys.readouterr().out
    assert "raw model response" in output
    assert "W999" in output


def test_window_ranker_unparseable_response_surfaces_raw_text(monkeypatch):
    def fake_request_json(url, payload=None, timeout=10):
        return {"response": "not json at all, garbled model output"}

    monkeypatch.setattr(analyze, "request_json", fake_request_json)

    try:
        analyze.call_ollama_window_ranker(
            "http://127.0.0.1:11434",
            "llama3.1:8b",
            "rank",
            window_ids=["W001"],
            selection_count=1,
        )
    except RuntimeError as exc:
        assert "garbled model output" in str(exc)
    else:
        raise AssertionError("Expected unparseable JSON to raise with the raw text attached.")


def test_window_ranker_payload_sets_context_window_and_keep_alive(monkeypatch):
    observed = {}

    def fake_request_json(url, payload=None, timeout=10):
        observed["payload"] = payload
        return {"response": '{"selections": []}'}

    monkeypatch.setattr(analyze, "request_json", fake_request_json)

    analyze.call_ollama_window_ranker(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        "rank these windows",
        window_ids=["W001", "W002"],
        selection_count=2,
    )

    assert observed["payload"]["keep_alive"] == "10m"
    assert observed["payload"]["options"]["num_ctx"] == analyze.RANKING_NUM_CTX
    assert observed["payload"]["options"]["num_predict"] == analyze.ranking_num_predict(2)


def test_num_predict_scales_and_num_ctx_grows_only_for_long_prompts():
    assert analyze.ranking_num_predict(12) == 256 + 120 * 12
    assert analyze.ranking_num_predict(12) > analyze.ranking_num_predict(2)
    assert analyze.ranking_num_ctx(2_000, analyze.ranking_num_predict(2)) == 8192
    assert analyze.ranking_num_ctx(22_664, analyze.ranking_num_predict(12)) == 8192
    assert analyze.ranking_num_ctx(500_000, 1_000) == 8192


def _selections_json(count):
    import json as _json

    return _json.dumps(
        {
            "selections": [
                {"window_id": f"W{i:03d}", "score": 90 - i, "reason": 'quote "x" }{ here'}
                for i in range(1, count + 1)
            ]
        },
        indent=2,
    )


def _ranker_with_response(monkeypatch, text, count):
    monkeypatch.setattr(analyze, "request_json", lambda *a, **k: {"response": text})
    return analyze.call_ollama_window_ranker(
        "http://127.0.0.1:11434",
        "llama3.1:8b",
        "rank",
        window_ids=[f"W{i:03d}" for i in range(1, 13)],
        selection_count=count,
    )


def test_truncated_ranking_response_recovers_complete_selections(monkeypatch):
    full = _selections_json(12)
    cut = full.index('"W012"') + 20
    result = _ranker_with_response(monkeypatch, full[:cut], 12)

    assert [item["window_id"] for item in result["selections"]] == [
        f"W{i:03d}" for i in range(1, 12)
    ]
    assert result["selections"][0]["reason"] == 'quote "x" }{ here'


def test_well_formed_ranking_response_is_unchanged_by_salvage(monkeypatch):
    import json as _json

    full = _selections_json(3)
    result = _ranker_with_response(monkeypatch, full, 3)

    assert dict(result) == _json.loads(full)


def test_ranking_response_truncated_before_first_object_still_raises(monkeypatch):
    full = _selections_json(3)
    cut = full.index('"score"')

    with pytest.raises(RuntimeError, match="not valid JSON"):
        _ranker_with_response(monkeypatch, full[:cut], 3)


def _detailed_selection(window_id, h, s, p, k, title="", hook=""):
    return {
        "window_id": window_id,
        "hook_strength": h,
        "self_contained": s,
        "payoff": p,
        "peak": k,
        "title": title,
        "hook": hook,
    }


def test_rubric_sub_scores_sum_in_python_and_highest_total_wins():
    windows = [
        _window(0, 30, "Krabs signs the booth rental agreement."),
        _window(60, 90, "Plankton shares the secret recipe."),
    ]
    result = {
        "selections": [
            _detailed_selection("W001", 10, 10, 10, 10),
            {**_detailed_selection("W002", 25, 20, 22, 18), "score": 5},
        ]
    }

    ranked = analyze.ranked_windows_from_result(result, windows)
    ranked.sort(key=lambda item: -item[1])

    assert [score for _w, score, _r in ranked] == [85, 40]
    assert ranked[0][0] is windows[1]


def _ranked_pair():
    first = _window(0, 30, "You both signed the booth rental agreement. Ninety nine percent.")
    second = _window(60, 90, "Free chewed food? You fed me that all the time as a kid!")
    return [(first, 90, ""), (second, 80, "")]


def test_titling_pass_applies_grounded_titles_and_rejects_generic_ones(monkeypatch):
    calls = []

    def fake_titler(_host, _model, prompt, *, window_ids):
        calls.append((prompt, window_ids))
        if len(window_ids) == 1:
            # The retry: still generic, so window 2 stays unusable.
            return {
                "selections": [
                    {"window_id": "W001", "title": "Interesting moment here", "hook": "Wait for it"}
                ]
            }
        return {
            "selections": [
                {
                    "window_id": "W001",
                    "title": "Who rents the booth?",
                    "hook": "You both signed it",
                },
                {"window_id": "W002", "title": "In this episode, a snack", "hook": "Wait for it"},
            ]
        }

    monkeypatch.setattr(analyze, "call_ollama_clip_titler", fake_titler)

    titled = analyze.title_selected_clips("h", "m", _ranked_pair())

    # First call covers both clips; the retry covers only the rejected one.
    assert len(calls) == 2
    assert calls[0][1] == ["W001", "W002"]
    assert calls[1][1] == ["W001"]
    assert titled[0][2].title == "Who rents the booth?"
    assert titled[0][2].hook == "You both signed it"
    assert titled[1][2].title == ""
    assert titled[1][2].hook == ""
    clips = analyze.candidate_clips_from_ranked_windows(titled, {})
    assert clips[0]["title"] == "Who rents the booth?"
    assert clips[0]["title_source"] == "model"
    # Task 17: window 2's title was generic and its hook ungrounded, and the
    # retry failed too, so the title is the explicit placeholder, never a
    # transcript excerpt ("Free chewed food" -- the old, buggy fallback).
    # Round 7: it is now the *generic* rejection that forces this, since an
    # ungrounded-but-specific title is kept (see the tests below).
    assert clips[1]["title"] == analyze.UNTITLED_CLIP_TITLE
    assert clips[1]["title_source"] == "placeholder"


def test_failed_or_timed_out_titling_falls_back_to_a_placeholder_never_a_quote(monkeypatch):
    for error in (RuntimeError("boom"), analyze.WindowRankingTimeout("slow")):
        def failing_titler(*_args, _error=error, **_kwargs):
            raise _error

        monkeypatch.setattr(analyze, "call_ollama_clip_titler", failing_titler)
        ranked = _ranked_pair()

        titled = analyze.title_selected_clips("h", "m", ranked)
        clips = analyze.candidate_clips_from_ranked_windows(titled, {})

        assert titled == ranked
        # Task 17 defect 1: when titling fails outright, title and hook are
        # both empty -- the title must be the explicit placeholder, never
        # grounded_title_from_text()'s transcript excerpt (the old behavior
        # was "You both signed the booth rental agreement", a mid-sentence
        # fragment of the clip's own dialogue).
        assert clips[0]["title"] == analyze.UNTITLED_CLIP_TITLE


def test_titling_response_survives_truncation_salvage(monkeypatch):
    import json as _json

    payload = {
        "selections": [
            {"window_id": "W001", "title": "First title", "hook": "First hook"},
            {"window_id": "W002", "title": "Second title", "hook": "Second hook"},
        ]
    }
    text = _json.dumps(payload, indent=2)
    text = text[: text.index('"W002"') + 15]
    monkeypatch.setattr(analyze, "request_json", lambda *a, **k: {"response": text})

    result = analyze.post_for_selections(
        "h",
        "m",
        "p",
        analyze.titling_json_schema(["W001", "W002"]),
        num_predict=400,
        selection_count=2,
        purpose="clip-titling",
    )

    assert result["selections"][0]["title"] == "First title"
    assert result["selections"][0]["hook"] == "First hook"


def test_titling_prompt_contains_only_the_selected_clips():
    prompt = analyze.build_titling_prompt([w for w, _s, _r in _ranked_pair()])

    assert "booth rental agreement. Ninety nine" in prompt
    assert "W001" in prompt and "W002" in prompt and "W003" not in prompt


def test_detailed_schema_has_only_rubric_fields():
    schema = analyze.window_ranking_json_schema(["W001"], 1, detailed=True)
    props = schema["properties"]["selections"]["items"]["properties"]

    assert set(props) == {"window_id", "hook_strength", "self_contained", "payoff", "peak"}


def test_request_timeout_scales_with_num_predict_and_never_drops_below_180():
    assert analyze.ranking_timeout(100) == analyze.REQUEST_TIMEOUT_SECONDS == 180
    assert analyze.ranking_timeout(3136) == 3136 // 5 + 60


def test_final_pass_gets_at_most_24_candidates_chosen_by_first_stage_score(monkeypatch):
    transcript = analyze.TranscriptData(text="Source", segments=[])
    windows = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(80)]
    calls = []

    def fake_ranker(_host, _model, _prompt, *, window_ids, selection_count, detailed=False):
        calls.append((len(window_ids), selection_count, detailed))
        return {
            "selections": [
                {"window_id": window_id, "score": 90 - index, "reason": window_id}
                for index, window_id in enumerate(window_ids[:selection_count])
            ]
        }

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", fake_ranker)
    single_calls = []
    _stub_single_scorer(monkeypatch, single_calls)

    analyze.rank_exact_minute_windows("h", "m", transcript, windows, target_clip_count=6)

    assert all(detailed is False for _n, _c, detailed in calls)
    assert 0 < len(single_calls) <= analyze.FINAL_POOL_MAX_CANDIDATES


def test_duration_quota_limits_long_clips_to_half():
    ranked = [(_window(i * 100, i * 100 + 80, f"long {i}"), 90 - i, "") for i in range(4)] + [
        (_window(500 + i * 100, 500 + i * 100 + 30, f"short {i}"), 50 - i, "") for i in range(4)
    ]

    selected = analyze.select_distinct_ranked_windows(ranked, 4, source_duration=1000)

    assert len(selected) == 4
    assert sum(1 for w, _s, _r in selected if w.duration_seconds > 70) <= 2


def test_region_quota_allows_at_most_two_per_region_when_alternatives_exist():
    ranked = [
        (_window(0, 20, "a"), 95, ""),
        (_window(30, 50, "b"), 94, ""),
        (_window(60, 80, "c"), 93, ""),
        (_window(400, 420, "d"), 50, ""),
    ]

    selected = analyze.select_distinct_ranked_windows(ranked, 3, source_duration=600)

    starts = [w.start for w, _s, _r in selected]
    assert len(selected) == 3
    assert sum(1 for start in starts if start < 200) <= 2
    assert 400 in starts


def test_backfill_relaxes_quotas_but_not_overlap_to_reach_target():
    ranked = [
        (_window(0, 20, "a"), 95, ""),
        (_window(10, 30, "overlaps a"), 94, ""),
        (_window(40, 60, "b"), 93, ""),
        (_window(80, 100, "c"), 92, ""),
    ]

    selected = analyze.select_distinct_ranked_windows(ranked, 3, source_duration=600)

    assert [w.start for w, _s, _r in selected] == [0, 40, 80]


def _titled_reason(title="", hook="", sub_scores=None):
    reason = analyze.RankedReason("")
    reason.title = title
    reason.hook = hook
    reason.sub_scores = sub_scores or {}
    return reason


def test_clip_candidates_carry_no_reason_template_when_a_hook_exists():
    ranked = [
        (
            _window(0, 30, "You both signed the booth rental agreement."),
            88,
            _titled_reason("Who signed the booth deal?", "A contract nobody read."),
        )
    ]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})

    assert clips[0]["hook"] == "A contract nobody read."
    assert clips[0]["reason"] == ""
    assert "anchored by" not in str(clips[0]).lower()


def test_rejected_hook_is_left_empty_never_a_transcript_quote():
    windows = [
        _window(0, 30, "You both signed the booth rental agreement. Ninety nine percent."),
        _window(60, 90, "Stop fighting. Hey, honey partner, would you like a sample?"),
    ]
    ranked = [(window, 80, "") for window in windows]
    ranked[1] = (windows[1], 70, _titled_reason("A sample turns into a brawl"))

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})

    for clip, window in zip(clips, windows):
        assert clip["hook"] == ""
        assert not analyze.is_quote_of_clip(clip["hook"], window)


def test_rubric_sub_scores_are_persisted_on_each_candidate_clip():
    sub_scores = {"hook_strength": 21, "self_contained": 19, "payoff": 23, "peak": 22}
    ranked = [
        (_window(0, 30, "You both signed it."), 85, _titled_reason(sub_scores=sub_scores)),
        (_window(60, 90, "Free food."), 40, ""),
    ]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})

    for field, value in sub_scores.items():
        assert clips[0][field] == value
    assert not any(field in clips[1] for field in analyze.RUBRIC_FIELDS)


def _trim_pool(starts_scores, region_count=6, source=600.0):
    pool = [(_window(start, start + 30, f"w{start}"), score, "") for start, score in starts_scores]
    return analyze.trim_shortlist_by_region(pool, region_count, source)


def test_trim_keeps_every_region_that_has_candidates_and_honors_the_cap():
    # 40 strong candidates in the first half, 6 weak ones in the last region.
    early = [(index * 10.0, 90 - index % 5) for index in range(40)]
    late = [(520.0 + index * 10.0, 20) for index in range(6)]

    kept = _trim_pool(early + late)

    assert len(kept) == analyze.FINAL_POOL_MAX_CANDIDATES
    assert any(window.start >= 500 for window, _s, _r in kept)
    assert [w.start for w, _s, _r in kept] == sorted(w.start for w, _s, _r in kept)


def test_trim_fills_the_pool_when_all_candidates_sit_in_one_region():
    kept = _trim_pool([(index * 2.0, 50 + index % 7) for index in range(40)])

    assert len(kept) == analyze.FINAL_POOL_MAX_CANDIDATES


def test_trim_leaves_a_small_shortlist_untouched():
    kept = _trim_pool([(0.0, 50), (300.0, 60)])

    assert len(kept) == 2


def test_cli_clip_line_shows_title_and_hook_not_the_reason(monkeypatch, capsys):
    ranked = [
        (
            _window(0, 30, "You both signed the booth rental agreement."),
            88,
            _titled_reason("Who signed the booth deal?", "A contract nobody read."),
        )
    ]
    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})
    line = analyze.format_clip_log_lines(clips[0], {})

    assert "Booth" in line[0] or "booth" in line[0].lower()
    assert "score 88" in line[0]
    assert line[1].strip().startswith("hook:")
    assert "anchored by" not in " ".join(line).lower()


def test_hook_that_is_a_substring_of_the_clip_transcript_is_rejected():
    window = _window(0, 30, "That won't cover the feed we gave the mule, you cheat.")

    assert analyze.is_quote_of_clip("That won't cover the feed we gave the mule", window)
    assert analyze.is_quote_of_clip("that WON'T cover the feed we gave the mule!", window)
    assert not analyze.is_quote_of_clip("A mule's feed bill sinks the deal", window)
    assert analyze._accepted_title_and_hook(
        {"title": "Who pays for feed?", "hook": "we gave the mule"}, window
    ) == ("Who pays for feed?", "")


# ---- Task 17: titles/hooks that quote the clip ----------------------------

def test_you_want_a_refund_pair_is_rejected():
    # The exact failing pair from the first real batch (BRIEF_task17): the
    # transcript carries a trailing "?" the accepted hook doesn't -- the
    # normalization guard must strip punctuation and case on both sides
    # before the substring test, not just lowercase one side.
    window = _window(0, 30, "... You want a refund? Nobody offers free sample money back. ...")

    assert analyze.is_quote_of_clip("You want a refund", window)
    assert analyze._accepted_title_and_hook(
        {"title": "Who wants a refund?", "hook": "You want a refund"}, window
    ) == ("Who wants a refund?", "")


def test_a_quoting_title_is_rejected_same_as_a_quoting_hook():
    # Only the hook was guarded against quoting the clip; a model-written
    # title of the same shape (specific, no trailing period, 4+ words) went
    # straight through unchecked.
    window = _window(0, 30, "Hey, honey partner, would you like a free sample today?")

    assert analyze._accepted_title_and_hook(
        {"title": "Hey, honey partner, would you like a", "hook": "A free item comes with strings attached"},
        window,
    ) == ("", "A free item comes with strings attached")


# ---- Round 6, item 1: a guarded term blocks a title/hook before it's ever
# grounded, quote-checked, or logged with its own text --------------------

def test_a_blocked_term_in_a_title_is_rejected_and_recorded_without_leaking(monkeypatch, tmp_path):
    import caption_term_guard

    monkeypatch.setattr(analyze, "load_guarded_terms", lambda: ["xyzterm"])
    monkeypatch.setattr(caption_term_guard, "INCIDENT_LOG_PATH", tmp_path / "incident.txt")
    window = _window(0, 30, "A vendor hands a customer a sample of the xyzterm brand snack.")

    title, hook = analyze._accepted_title_and_hook(
        {"title": "The Xyzterm Sample Scandal", "hook": "A vendor hands out a strange sample"},
        window,
        "clip.mp4 [0-30]",
    )

    assert title == ""
    logged = (tmp_path / "incident.txt").read_text(encoding="utf-8")
    assert "xyzterm" in logged.lower()
    assert "clip.mp4 [0-30]" in logged
    assert "field='title'" in logged


def test_a_blocked_term_in_a_hook_is_rejected_independently_of_the_title(monkeypatch, tmp_path):
    import caption_term_guard

    monkeypatch.setattr(analyze, "load_guarded_terms", lambda: ["xyzterm"])
    monkeypatch.setattr(caption_term_guard, "INCIDENT_LOG_PATH", tmp_path / "incident.txt")
    window = _window(0, 30, "A vendor hands a customer a sample of the xyzterm brand snack.")

    title, hook = analyze._accepted_title_and_hook(
        {"title": "A Strange Free Sample", "hook": "The xyzterm brand causes a scene"},
        window,
        "clip.mp4 [0-30]",
    )

    assert title == "A Strange Free Sample"
    assert hook == ""
    logged = (tmp_path / "incident.txt").read_text(encoding="utf-8")
    assert "field='hook'" in logged


def test_a_blocked_title_logs_only_the_guard_rejection_not_a_second_spurious_one(
    monkeypatch, capsys
):
    # Advisor review, round 6: blanking model_title fell through to the
    # word-count check below, which then logged a second, misleading
    # "word count: '' (0 words...)" rejection for a title that was never
    # actually word-count-rejected -- exactly the misleading-log failure
    # class round 4 was written to fix.
    monkeypatch.setattr(analyze, "load_guarded_terms", lambda: ["xyzterm"])
    window = _window(0, 30, "A vendor hands a customer a sample of the xyzterm brand snack.")

    analyze._accepted_title_and_hook(
        {"title": "The Xyzterm Sample Scandal", "hook": "A vendor hands out a strange sample"},
        window,
        "clip.mp4 [0-30]",
    )

    out = capsys.readouterr().out
    assert out.count("title rejected") == 1
    assert "blocked term" in out
    assert "word count" not in out


def test_a_clean_title_and_hook_are_unaffected_by_the_guard(monkeypatch):
    monkeypatch.setattr(analyze, "load_guarded_terms", lambda: ["xyzterm"])
    window = _window(0, 30, "A vendor hands a customer a free sample of the snack.")

    assert analyze._accepted_title_and_hook(
        {"title": "A Free Sample Scandal", "hook": "A vendor hands out a strange sample"},
        window,
        "clip.mp4 [0-30]",
    ) == ("A Free Sample Scandal", "A vendor hands out a strange sample")


def test_snap_widened_window_re_triggers_the_quote_guard():
    """Task 17 defect 2, root cause: the guard runs once in
    title_selected_clips(), against the mechanical (pre-snap) window.
    snap_window_to_sentence_boundaries() can then move either edge by up to
    CLIP_BOUNDARY_LEEWAY_SECONDS to land on a sentence edge, pulling in a
    line neither check ever saw. This is exactly how "You want a refund" (a
    real accepted hook, not a quote of the mechanical window it was checked
    against) reached a finished batch.json as a verbatim quote of the
    snapped clip that actually shipped.
    """
    segments = [
        _segment(0.0, 24.0, "A vendor hands over a free sample."),
        _segment(24.0, 27.0, "Just a refund!"),
        _segment(27.5, 30.0, "You want a refund?"),
        _segment(30.0, 33.0, "Talk to that guy."),
    ]
    # The mechanical window used for ranking/titling ends at 29.0 -- close
    # enough to the next few sentence edges (all within
    # CLIP_BOUNDARY_LEEWAY_SECONDS) that snapping lands on 30.0, not on the
    # window's own original end. is_quote_of_clip() correctly finds no match
    # against this pre-snap text.
    raw_window = _window(0.0, 29.0, "A vendor hands over a free sample. Just a refund!")
    hook = "You want a refund"
    assert not analyze.is_quote_of_clip(hook, raw_window)

    ranked = [(raw_window, 77, _titled_reason(title="A vendor's pitch goes wrong", hook=hook))]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {}, segments=segments)

    assert clips[0]["end_timestamp"] == analyze.format_timestamp(30.0)
    # The snapped end pulls "You want a refund?" into the shipped
    # window/description -- exactly where the hook now becomes a quote.
    assert "You want a refund?" in clips[0]["description"]
    assert clips[0]["hook"] == ""
    assert clips[0]["title"] == "A vendor's pitch goes wrong"


def test_no_title_or_hook_ever_quotes_the_final_shipped_window():
    segments = [
        _segment(0.0, 24.0, "A vendor hands over a free sample."),
        _segment(24.0, 27.0, "Just a refund!"),
        _segment(27.5, 30.0, "You want a refund?"),
        _segment(30.0, 33.0, "Talk to that guy."),
    ]
    raw_window = _window(0.0, 29.0, "A vendor hands over a free sample. Just a refund!")
    ranked = [(raw_window, 77, _titled_reason(hook="You want a refund"))]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {}, segments=segments)

    snapped = analyze.snap_window_to_sentence_boundaries(raw_window, segments)
    for clip in clips:
        for field in ("title", "hook"):
            assert not analyze.is_quote_of_clip(clip[field], snapped)


def test_title_ending_in_a_period_or_outside_the_word_range_is_rejected():
    # TITLE_MIN_WORDS-TITLE_MAX_WORDS (docs/briefs/brief-signature-style-
    # followups.md item 4): a title has to fit the persistent on-screen
    # title layer, so both a single word and a full sentence are rejected,
    # not just a trailing period.
    assert not analyze.is_valid_title("Who pays for the feed.")
    assert not analyze.is_valid_title("Feed")
    assert not analyze.is_valid_title("Who really pays for the feed?")
    assert analyze.is_valid_title("Toast is ready")
    assert analyze.is_valid_title("Who really pays here?")


def test_shorten_title_to_word_limit_reproduces_round3_live_failures():
    # docs/briefs/brief-signature-style-round3.md item 2: these are the
    # exact two hook-derived "titles" the live test produced (truncated
    # mid-clause by the old character-based fallback) -- both read as
    # sentence fragments, not titles. Round 4: dropping the leading article
    # also dropped the sentence's only capital letter ("free sample turns"),
    # which is fixed below -- these now assert the capitalized form.
    assert (
        analyze.shorten_title_to_word_limit(
            "A free sample turns into a shocking revelation about a beloved treat"
        )
        == "Free sample turns"
    )
    assert (
        analyze.shorten_title_to_word_limit(
            "A desperate search for a refund turns into a wild underwater adventure"
        )
        == "Desperate search"
    )


def test_shorten_title_to_word_limit_leaves_a_compliant_phrase_untouched():
    assert analyze.shorten_title_to_word_limit("Feud for Food") == "Feud for Food"
    assert analyze.shorten_title_to_word_limit("You want a refund") == "You want a refund"


def test_shorten_title_to_word_limit_capitalizes_a_lowercase_result():
    # Round 4: a hook is always a full sentence, so its only capital letter
    # sits on the leading article -- dropping that article (the len >
    # max_words branch above) must not leave the title lowercase.
    assert analyze.shorten_title_to_word_limit("banana peel causes chaos") == "Banana peel causes chaos"
    # Applied to whatever the rest of the function produces, not only to
    # the article-drop case -- a title is never meant to start lowercase.
    assert analyze.shorten_title_to_word_limit("already fine") == "Already fine"
    # Already-capitalized input is untouched (no double-processing).
    assert analyze.shorten_title_to_word_limit("Already Fine") == "Already Fine"


def test_shares_content_word_matches_across_a_plural():
    # Round 4 live repro: the model wrote "BBQ Donut Scandal Uncovered" for
    # a clip whose transcript only ever says "donuts" -- a title always
    # paraphrases, so exact-string matching rejected a title that was
    # genuinely grounded in the clip.
    assert analyze._shares_content_word(
        "BBQ Donut Scandal Uncovered",
        "would you like a free sample of one of my Texas BBQ donuts",
    )


def test_shares_content_word_still_requires_a_real_match():
    assert not analyze._shares_content_word(
        "Lost at Sea", "you want a refund talk to that guy"
    )


def test_grounded_ranker_text_keeps_a_plural_grounded_title():
    window = analyze.CandidateWindow(
        start=0.0, end=48.0, text="would you like a free sample of my Texas BBQ donuts"
    )
    assert (
        analyze.grounded_ranker_text("BBQ Donut Scandal Uncovered", window)
        == "BBQ Donut Scandal Uncovered"
    )


def test_shorten_title_to_word_limit_never_returns_more_than_max_words():
    result = analyze.shorten_title_to_word_limit(
        "one two three four five six seven eight", max_words=4
    )
    assert len(result.split()) <= 4


def test_shorten_title_to_word_limit_handles_empty_input():
    assert analyze.shorten_title_to_word_limit("") == ""
    assert analyze.shorten_title_to_word_limit("   ") == ""


def test_band_quota_returns_two_clips_of_45s_or_longer_when_pool_allows():
    ranked = [(_window(i * 100, i * 100 + 25, f"short {i}"), 90 - i, "") for i in range(6)] + [
        (_window(700 + i * 100, 700 + i * 100 + 50, f"mid {i}"), 40 - i, "") for i in range(3)
    ]

    selected = analyze.select_distinct_ranked_windows(ranked, 4, source_duration=1000)

    assert len(selected) == 4
    assert sum(1 for w, _s, _r in selected if w.duration_seconds >= 45) >= 2
    assert sum(1 for w, _s, _r in selected if w.duration_seconds < 30) <= 2


def test_pool_guard_shrinks_candidates_and_never_raises_num_ctx(monkeypatch):
    transcript = analyze.TranscriptData(text="Source", segments=[])
    long_text = "word " * 400
    pool = [(_window(i * 60, i * 60 + 60, long_text), 90 - i, "") for i in range(26)]

    monkeypatch.setattr(analyze, "RANKING_NUM_CTX", 5000)

    kept = analyze.shrink_pool_to_context(transcript, pool, 10)

    assert 0 < len(kept) < len(pool)
    assert min(score for _w, score, _r in kept) > min(score for _w, score, _r in pool)
    assert analyze.ranking_num_ctx(10_000_000, 5_000) == 8192


def test_target_of_ten_clips_produces_ten_regions():
    ranked = [(_window(i * 60, i * 60 + 40, f"w{i}"), 90 - i, "") for i in range(20)]

    selected = analyze.select_distinct_ranked_windows(ranked, 10, source_duration=1200)

    assert len(selected) == 10
    assert analyze.DEFAULT_CLIP_COUNT == 10


# ---- Task 6: positional scoring bias -------------------------------------

def test_detailed_example_block_is_not_a_descending_ranking():
    import json as _json
    import re as _re

    body = analyze.DETAILED_EXAMPLE_BLOCK
    entries = _json.loads(body[body.index("{"):])["selections"]
    totals = [sum(entry[f] for f in analyze.RUBRIC_FIELDS) for entry in entries]

    assert totals[1] > totals[0]
    # The dimensions disagree with each other inside and across entries.
    for field in analyze.RUBRIC_FIELDS:
        assert entries[0][field] != entries[1][field]
    assert max(entries[0][f] for f in analyze.RUBRIC_FIELDS) > 2 * min(
        entries[0][f] for f in analyze.RUBRIC_FIELDS
    )
    assert _re.search(r"arbitrary", body)


def test_final_pass_scores_one_candidate_per_request_independent_of_seed(monkeypatch):
    transcript = analyze.TranscriptData(text="Source context", segments=[])
    windows = [_window(i * 100, i * 100 + 60, f"Scene {i}") for i in range(8)]
    monkeypatch.setattr(analyze, "title_selected_clips", lambda _h, _m, ranked: ranked)

    results, orders = {}, {}
    for seed in (1, 2, 3):
        prompts = []
        _stub_single_scorer(monkeypatch, prompts)
        ranked = analyze.rank_exact_minute_windows(
            "h", "m", transcript, windows, target_clip_count=3, seed=seed
        )
        assert len(prompts) == len(windows)
        results[seed] = [(w.start, score) for w, score, _r in ranked]
        orders[seed] = [re.search(r"Scene (\d+)", p).group(1) for p in prompts]

    assert results[1] == results[2] == results[3]
    assert not (orders[1] == orders[2] == orders[3])
    again, _ = analyze.shuffled_for_final_pass(windows, 1)
    assert again == analyze.shuffled_for_final_pass(windows, 1)[0]
    assert again != windows


def test_failed_single_request_scores_that_candidate_zero_and_continues(monkeypatch):
    logs = []
    monkeypatch.setattr(analyze, "log", logs.append)
    windows = [_window(i * 100, i * 100 + 60, f"Scene {i}") for i in range(4)]

    def flaky(_host, _model, prompt):
        if "Scene 2" in prompt:
            raise RuntimeError("boom")
        if "Scene 3" in prompt:
            return {"self_contained": 5}  # missing payoff/peak -- incomplete
        return {field: 10 for field in analyze.MODEL_RUBRIC_FIELDS}

    monkeypatch.setattr(analyze, "call_ollama_single_scorer", flaky)

    scored = dict(
        (w.start, (score, r.sub_scores))
        for w, score, r in analyze.score_windows_individually("h", "m", windows, seed=1)
    )

    # 10 + 10 + 10 from the model, plus the Python-computed hook_strength(2)
    # for the one-word "Scene N" opening line.
    assert scored[0][0] == 32 and scored[100][0] == 32
    assert scored[200] == (0, {}) and scored[300] == (0, {})
    assert sum("WARNING" in line for line in logs) >= 2


def test_single_scorer_num_ctx_is_small_and_independent_of_pool(monkeypatch):
    seen = []
    monkeypatch.setattr(
        analyze,
        "request_json",
        lambda url, payload=None, timeout=10: seen.append(payload) or {
            "response": '{"hook_strength":1,"self_contained":2,"payoff":3,"peak":4}'
        },
    )

    for text in ("short", "long text " * 400):
        result = analyze.call_ollama_single_scorer(
            "http://h", "m", analyze.build_single_window_prompt(_window(0, 30, text))
        )
        assert result["peak"] == 4

    assert [p["options"]["num_ctx"] for p in seen] == [analyze.SINGLE_SCORE_NUM_CTX] * 2
    assert analyze.SINGLE_SCORE_NUM_CTX <= 2048
    assert all(p["options"]["temperature"] == 0 and p["keep_alive"] for p in seen)
    assert "window_id" not in seen[0]["format"]["properties"]


# ---- Task 8: anchored rubric + first-stage tie-break ---------------------

def test_rubric_dimensions_each_have_four_band_descriptors():
    block = analyze.SINGLE_SCORE_RUBRIC_BLOCK
    for field in analyze.MODEL_RUBRIC_FIELDS:
        assert field in block
    # hook_strength is scored in Python now, not by the model.
    assert "hook_strength" not in block
    # Every dimension's band ranges: 0-5, 6-12, 13-19, 20-25.
    for band in ("0-5", "6-12", "13-19", "20-25"):
        assert block.count(band) == len(analyze.MODEL_RUBRIC_FIELDS)


def test_calibration_block_is_byte_identical_across_candidates():
    windows = [_window(0, 30, "First clip text"), _window(500, 560, "A very different clip")]

    prompts = [analyze.build_single_window_prompt(window) for window in windows]

    assert analyze.SINGLE_SCORE_CALIBRATION_BLOCK in prompts[0]
    assert analyze.SINGLE_SCORE_CALIBRATION_BLOCK in prompts[1]
    assert prompts[0] != prompts[1]  # the clip text still differs


# ---- Task 9: hook_strength/peak bands + in-distribution calibration ------

# ---- Task 10: hook_strength scored deterministically in Python -----------

def test_hook_strength_matches_documented_scores_for_each_first_line():
    # The model returned a constant 20 across three different band wordings
    # (see BRIEF_clip_discovery_task10.md) -- length/question-form/filler
    # checks are mechanical, so Python scores them instead.
    assert analyze.hook_strength("Oh!") == 2
    assert analyze.hook_strength("Ah.") == 2
    assert analyze.hook_strength("Fuse!") == 2
    assert analyze.hook_strength("Toast is ready!") == 8
    assert analyze.hook_strength("I'm okay, ma.") == 8
    assert analyze.hook_strength("Yeah, that checks out.") == 4
    assert analyze.hook_strength("You want a refund?") == 20


def test_hook_strength_empty_first_line_scores_zero():
    assert analyze.hook_strength("") == 0
    assert analyze.hook_strength("   ") == 0
    assert analyze.hook_strength(None) == 0


def test_single_window_schema_has_three_fields_but_persisted_candidate_has_four():
    schema = analyze.single_window_json_schema()
    assert set(schema["properties"]) == set(analyze.MODEL_RUBRIC_FIELDS)
    assert "hook_strength" not in schema["properties"]

    windows = [_window(0, 30, "Toast is ready! Everyone come sit down.")]
    sub_scores = {"hook_strength": 8, "self_contained": 19, "payoff": 23, "peak": 22}
    ranked = [(windows[0], 72, _titled_reason(sub_scores=sub_scores))]
    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})

    assert set(analyze.RUBRIC_FIELDS) - set(clips[0]) == set()


def test_hook_strength_added_to_total_only_when_model_fields_are_complete(monkeypatch):
    windows = [_window(0, 30, "Toast is ready! Everyone come sit down.")]

    monkeypatch.setattr(
        analyze,
        "call_ollama_single_scorer",
        lambda *_a: {"self_contained": 10, "payoff": 10, "peak": 10},
    )
    (_window_out, score, reason) = analyze.score_windows_individually(
        "h", "m", windows, seed=1
    )[0]

    assert reason.sub_scores["hook_strength"] == analyze.hook_strength("Toast is ready!")
    assert score == 30 + reason.sub_scores["hook_strength"]
    assert 0 <= score <= 100


def test_first_spoken_line_isolates_the_opening_sentence():
    # Window text is one run-on paragraph with no line breaks, so "the first
    # line" is otherwise undefined for the model -- it reads ahead and scores
    # the whole opening beat instead of the opening utterance. A live A/B
    # test confirmed this: "Ah! Hey! Watch where you're walking..." scored
    # hook_strength=20 without an isolated field and 5 with one.
    assert analyze.first_spoken_line("Ah! Hey! Watch where you're walking!") == "Ah!"
    assert analyze.first_spoken_line("Fuse! Oh no! I'm so sorry!") == "Fuse!"
    assert (
        analyze.first_spoken_line("Hey, honey, would you like a sample?")
        == "Hey, honey, would you like a sample?"
    )
    assert analyze.first_spoken_line("no terminal punctuation here") == (
        "no terminal punctuation here"
    )


def test_prompt_carries_an_isolated_first_line_field(monkeypatch):
    window = _window(0, 30, "Ah! Hey! Watch where you're walking, you goof!")
    prompt = analyze.build_single_window_prompt(window)
    assert "FIRST LINE: Ah!" in prompt
    # The FIRST LINE field must appear before the full CLIP text. It no
    # longer drives a model judgment (hook_strength moved to Python in task
    # 10) but is still isolated here for that Python scoring to read.
    assert prompt.index("FIRST LINE:") < prompt.index("CLIP (")


def test_peak_top_band_requires_exceeding_the_shows_own_baseline():
    block = analyze.SINGLE_SCORE_RUBRIC_BLOCK
    peak_block = block.rsplit("peak (0-25)", 1)[1]
    # A clip full of raised voices must not auto-qualify for the top band --
    # the mid band explicitly claims "ordinary" raised-voice conflict so the
    # top band is reserved for something beyond the show's normal tone.
    assert "ordinary for this show" in peak_block
    assert "baseline" in peak_block


def test_mid_calibration_anchor_sits_inside_the_real_score_distribution():
    block = analyze.SINGLE_SCORE_CALIBRATION_BLOCK
    # The old WEAK anchor (total 19) sat far outside real candidate scores
    # (75-86), which compressed every real clip against the STRONG anchor.
    # The replacement anchor must be real, in-distribution content, not an
    # invented extreme, and must not reintroduce a sub-15 floor collapse.
    assert "MID example (total 28)" in block
    assert "WEAK example" not in block
    assert "invented extreme" in block
    # hook_strength moved to Python in task 10 -- the model-facing
    # calibration examples must no longer carry a hook_strength line.
    assert "hook_strength" not in block
    assert "payoff=6" in block


def test_tied_rubric_totals_break_by_first_stage_score(monkeypatch):
    transcript = analyze.TranscriptData(text="Source context", segments=[])
    windows = [_window(index * 60, index * 60 + 60, f"Scene {index}") for index in range(16)]
    monkeypatch.setattr(analyze, "title_selected_clips", lambda _h, _m, ranked: ranked)

    batch_calls = []

    def fake_ranker(_host, _model, _prompt, *, window_ids, selection_count, detailed=False):
        batch_calls.append(window_ids)
        if len(batch_calls) == 1:
            # windows[0], windows[1]: low first-stage score for the tied window.
            selections = [("W001", 20), ("W002", 10)]
        else:
            # windows[8], windows[9]: high first-stage score for the tied window.
            selections = [("W001", 90), ("W002", 10)]
        return {
            "selections": [
                {"window_id": window_id, "score": score, "reason": window_id}
                for window_id, score in selections
            ]
        }

    def fake_single(_host, _model, prompt):
        match = re.search(r"Scene (\d+)", prompt)
        index = int(match.group(1))
        value = 20 if index in (0, 8) else 1
        return {field: value for field in analyze.RUBRIC_FIELDS}

    monkeypatch.setattr(analyze, "call_ollama_window_ranker", fake_ranker)
    monkeypatch.setattr(analyze, "call_ollama_single_scorer", fake_single)

    ranked = analyze.rank_exact_minute_windows(
        "h", "m", transcript, windows, target_clip_count=2
    )

    # windows[0] and windows[8] tie on rubric total (62). windows[8] has the
    # higher first-stage score (90 vs 20) despite starting later, so it must
    # rank first -- proving the tie-break uses first-stage score rather than
    # falling straight through to start time.
    starts = [window.start for window, _score, _reason in ranked]
    assert starts == [480.0, 0.0]


def test_shuffled_ids_map_back_to_the_true_windows():
    windows = [_window(i * 100, i * 100 + 60, f"Scene {i}") for i in range(6)]
    order, _seed = analyze.shuffled_for_final_pass(windows, 5)
    result = {
        "selections": [
            _detailed_selection(f"W{i:03d}", i, i, i, i) for i in range(1, 7)
        ]
    }

    ranked = analyze.ranked_windows_from_result(result, order)

    assert [w for w, _s, _r in ranked] == order
    assert sorted(w.start for w, _s, _r in ranked) == [w.start for w in windows]


def test_sub_scores_survive_normalization_into_analysis_candidates():
    windows = [_window(0, 30, "You both signed it.")]
    sub_scores = {"hook_strength": 21, "self_contained": 19, "payoff": 23, "peak": 22}
    ranked = [(windows[0], 85, _titled_reason(sub_scores=sub_scores))]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})
    normalized = analyze.normalize_candidate_clips(clips, windows, {})

    for field, value in sub_scores.items():
        assert normalized[0][field] == value


def test_persistent_emoji_survives_normalization_into_analysis_candidates():
    # Round 3, item 6 live-tested as "2/3 clip(s) matched" in analyze.py's
    # own log, but every clip's batch metadata showed persistent_emoji:
    # None -- normalize_candidate_clip() rebuilds the candidate dict from
    # an explicit field list (the same failure mode RENDER_SETTINGS_KEYS
    # hit in the first signature-style brief) and silently dropped it.
    windows = [_window(0, 30, "The fire spread fast.")]
    reason = _titled_reason(title="Free Sample", hook="It caught fire.")
    reason.persistent_emoji = {
        "emoji": "talktowall",
        "asset_path": "assets/emoji/talktowall.png",
        "asset_description": "talktowall",
    }
    ranked = [(windows[0], 85, reason)]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})
    assert clips[0]["persistent_emoji"] == reason.persistent_emoji

    normalized = analyze.normalize_candidate_clips(clips, windows, {})
    assert normalized[0]["persistent_emoji"] == reason.persistent_emoji


def test_persistent_emoji_absent_when_no_match_survives_as_absent():
    windows = [_window(0, 30, "Nothing here matches anything.")]
    ranked = [(windows[0], 85, _titled_reason(title="Nothing Here", hook="A quiet day."))]

    clips = analyze.candidate_clips_from_ranked_windows(ranked, {})
    assert "persistent_emoji" not in clips[0]

    normalized = analyze.normalize_candidate_clips(clips, windows, {})
    assert "persistent_emoji" not in normalized[0]


def test_detailed_request_without_sub_scores_logs_a_warning(monkeypatch):
    logs = []
    monkeypatch.setattr(analyze, "log", logs.append)
    monkeypatch.setattr(
        analyze,
        "call_ollama_window_ranker",
        lambda *a, **k: {"selections": [{"window_id": "W001", "score": 80, "reason": "x"}]},
    )
    transcript = analyze.TranscriptData(text="ctx", segments=[])

    analyze.rank_window_request(
        "h", "m", transcript, [_window(0, 30, "Scene 1")], 1,
        request_label="final", context_max_chars=1000, detailed=True,
    )

    assert any("without any" in line and "WARNING" in line for line in logs)


# ---- Signature style, round 3, item 6: per-clip persistent emoji ----------

def test_build_persistent_emoji_shortlist_counts_and_excludes_blocklist():
    text = "The fire spread fast. Everyone was on fire about it, honestly on fire."
    shortlist = analyze.build_persistent_emoji_shortlist(text)
    fire_entries = [e for e in shortlist if e["emoji"] == analyze_emoji_map()["fire"]]
    assert len(fire_entries) == 1
    assert fire_entries[0]["match_count"] == 3

    blocked = analyze.build_persistent_emoji_shortlist(
        text, blocklist=frozenset({"1f525"})
    )
    assert not any(e["emoji"] == analyze_emoji_map()["fire"] for e in blocked)


def analyze_emoji_map():
    from make_captions import EMOJI_MAP

    return EMOJI_MAP


def test_build_persistent_emoji_shortlist_prefers_local_asset_over_glyph(monkeypatch):
    import make_captions

    fake_asset = {
        "path": make_captions.ROOT / "assets" / "emoji" / "talktowall.png",
        "description": "talktowall",
        "description_words": {"talktowall"},
        "trigger_words": {"fire"},
    }
    monkeypatch.setattr(make_captions, "LOCAL_ASSET_CACHE", [fake_asset])

    shortlist = analyze.build_persistent_emoji_shortlist("The fire spread fast.")
    assert shortlist[0]["kind"] == "local"
    assert shortlist[0]["asset_description"] == "talktowall"


def test_build_persistent_emoji_shortlist_empty_for_no_matches():
    assert analyze.build_persistent_emoji_shortlist("Nothing here matches anything.") == []


def test_build_persistent_emoji_prompt_has_no_worked_example():
    shortlist = [{"emoji": "x", "asset_description": "fire reaction"}]
    prompt = analyze.build_persistent_emoji_prompt("A hook line.", shortlist)
    assert "1. fire reaction" in prompt
    assert "A hook line." in prompt
    # No {"index": ...} or similarly shaped worked example anywhere.
    assert "{" not in prompt and "}" not in prompt


def test_call_ollama_persistent_emoji_pick_degrades_on_any_failure(monkeypatch):
    monkeypatch.setattr(
        analyze,
        "request_json",
        lambda *a, **k: (_ for _ in ()).throw(TimeoutError("slow")),
    )
    assert analyze.call_ollama_persistent_emoji_pick("h", "m", "prompt", 3) is None


def test_call_ollama_persistent_emoji_pick_rejects_out_of_range_index(monkeypatch):
    monkeypatch.setattr(
        analyze,
        "request_json",
        lambda *a, **k: {"response": '{"index": 9}'},
    )
    assert analyze.call_ollama_persistent_emoji_pick("h", "m", "prompt", 3) is None


def test_call_ollama_persistent_emoji_pick_returns_a_valid_index(monkeypatch):
    monkeypatch.setattr(
        analyze,
        "request_json",
        lambda *a, **k: {"response": '{"index": 2}'},
    )
    assert analyze.call_ollama_persistent_emoji_pick("h", "m", "prompt", 3) == 2


def test_choose_persistent_emoji_for_clip_none_when_shortlist_empty(monkeypatch):
    monkeypatch.setattr(
        analyze, "call_ollama_persistent_emoji_pick", lambda *a, **k: 1
    )
    assert (
        analyze.choose_persistent_emoji_for_clip(
            "h", "m", "hook", "nothing matches anything here"
        )
        is None
    )


def test_choose_persistent_emoji_for_clip_degrades_to_shortlist_top(monkeypatch):
    monkeypatch.setattr(
        analyze, "call_ollama_persistent_emoji_pick", lambda *a, **k: None
    )
    choice = analyze.choose_persistent_emoji_for_clip(
        "h", "m", "hook", "The fire spread fast and everyone loved it."
    )
    assert choice is not None
    assert choice["emoji"] == analyze_emoji_map()["fire"]


def test_add_persistent_emoji_to_selected_clips_skips_when_mode_is_not_auto(monkeypatch):
    monkeypatch.setattr(
        "visual_emphasis.load_render_settings",
        lambda: {"persistent_emoji": {"mode": "fixed"}},
    )
    called = []
    monkeypatch.setattr(
        analyze,
        "choose_persistent_emoji_for_clip",
        lambda *a, **k: called.append(1),
    )
    ranked = [(_window(0, 30, "The fire spread."), 90, _titled_reason(title="X", hook="Y"))]
    result = analyze.add_persistent_emoji_to_selected_clips("h", "m", ranked)
    assert result == ranked
    assert called == []


def test_add_persistent_emoji_to_selected_clips_defaults_to_fixed_when_absent(monkeypatch):
    monkeypatch.setattr("visual_emphasis.load_render_settings", lambda: {})
    ranked = [(_window(0, 30, "The fire spread."), 90, _titled_reason(title="X", hook="Y"))]
    result = analyze.add_persistent_emoji_to_selected_clips("h", "m", ranked)
    assert result == ranked


def test_add_persistent_emoji_to_selected_clips_attaches_a_choice_when_auto(monkeypatch):
    monkeypatch.setattr(
        "visual_emphasis.load_render_settings",
        lambda: {"persistent_emoji": {"mode": "auto"}},
    )
    monkeypatch.setattr(
        analyze,
        "choose_persistent_emoji_for_clip",
        lambda *a, **k: {"emoji": "X", "asset_path": "", "asset_description": ""},
    )
    ranked = [(_window(0, 30, "The fire spread."), 90, _titled_reason(title="T", hook="H"))]
    result = analyze.add_persistent_emoji_to_selected_clips("h", "m", ranked)
    _window0, _score, reason = result[0]
    assert reason.persistent_emoji == {"emoji": "X", "asset_path": "", "asset_description": ""}
    # Title/hook/sub_scores must survive this pass untouched.
    assert reason.title == "T" and reason.hook == "H"


def _pool(monkeypatch, entries):
    import make_captions

    monkeypatch.setattr(
        make_captions,
        "fallback_reaction_pool",
        lambda blocklist=None: [
            e for e in entries if Path(e["asset_path"]).stem not in (blocklist or ())
        ],
    )


def _pool_entry(stem):
    return {
        "emoji": stem, "asset_path": f"assets/emoji/{stem}.png",
        "asset_description": stem, "asset_type": "local",
    }


def test_neutral_persistent_emoji_fallback_draws_from_the_runtime_pool(monkeypatch):
    # Round 7, item 2: no hard-coded list -- the pool is whatever reaction
    # assets exist minus the blocklist, keyed by clip position.
    stems = [f"{i}-asset" for i in range(6)]
    _pool(monkeypatch, [_pool_entry(s) for s in stems])

    picks = [analyze.neutral_persistent_emoji_fallback(frozenset(), i) for i in range(6)]
    assert all(p["asset_path"].startswith("assets/emoji/") for p in picks)
    assert len({p["asset_path"] for p in picks}) == 6  # variety across positions

    blocked = analyze.neutral_persistent_emoji_fallback(frozenset({"0-asset"}), 0)
    assert "0-asset" not in blocked["asset_path"]


def test_neutral_persistent_emoji_fallback_is_none_for_an_empty_pool(monkeypatch):
    _pool(monkeypatch, [_pool_entry("0-asset")])
    assert analyze.neutral_persistent_emoji_fallback(frozenset({"0-asset"}), 0) is None
    assert analyze.neutral_persistent_emoji_fallback(frozenset({"0-asset"}), 5) is None


def test_add_persistent_emoji_to_selected_clips_uses_reaction_assets_on_no_match(monkeypatch):
    # Round 5, item 2 live finding: an empty shortlist (no transcript match)
    # must not fall through to the profile's single fixed glyph (1f63f in the
    # round-4 verification render). Round 7: it draws a reaction asset.
    monkeypatch.setattr(
        "visual_emphasis.load_render_settings",
        lambda: {"persistent_emoji": {"mode": "auto", "emoji": "\U0001f63f"}},
    )
    monkeypatch.setattr(analyze, "choose_persistent_emoji_for_clip", lambda *a, **k: None)
    _pool(monkeypatch, [_pool_entry("0-asset"), _pool_entry("1-asset")])
    ranked = [
        (_window(0, 30, "no keyword matches here"), 90, _titled_reason(title="T", hook="H"))
    ]
    result = analyze.add_persistent_emoji_to_selected_clips("h", "m", ranked)
    _window0, _score, reason = result[0]
    assert reason.persistent_emoji["asset_path"].startswith("assets/emoji/")
    assert reason.persistent_emoji["emoji"] != "\U0001f63f"


def test_empty_pool_disables_the_persistent_emoji_and_logs_it(monkeypatch, capsys):
    monkeypatch.setattr(
        "visual_emphasis.load_render_settings",
        lambda: {"persistent_emoji": {"mode": "auto", "emoji": "\U0001f63f"}},
    )
    monkeypatch.setattr(analyze, "choose_persistent_emoji_for_clip", lambda *a, **k: None)
    _pool(monkeypatch, [])
    ranked = [(_window(0, 30, "no keyword matches"), 90, _titled_reason(title="T", hook="H"))]

    result = analyze.add_persistent_emoji_to_selected_clips("h", "m", ranked)

    choice = result[0][2].persistent_emoji
    assert choice["disabled"] is True
    assert not choice.get("emoji")  # never a fixed glyph
    out = capsys.readouterr().out
    assert "persistent emoji disabled for this clip" in out
    assert "disabled" in out.split("Persistent emoji pass completed")[-1]


def test_persistent_emoji_summary_log_is_ascii_safe_for_a_glyph_choice(monkeypatch, capsys):
    # Round 6 live run: a glyph choice (a shortlist entry matched from the
    # transcript) is raw text, and logging one crashed analyze.py on the
    # batch runner's cp1252 pipe.
    import visual_emphasis

    monkeypatch.setattr(
        visual_emphasis,
        "load_render_settings",
        lambda: {"persistent_emoji": {"mode": "auto"}},
    )
    monkeypatch.setattr(
        analyze,
        "choose_persistent_emoji_for_clip",
        lambda *a, **k: {"emoji": "\U0001f610", "asset_path": "", "asset_description": ""},
    )
    ranked = [(_window(0, 30, "hello there"), 80, _titled_reason(title="Some Title", hook="A hook"))]

    analyze.add_persistent_emoji_to_selected_clips("host", "model", ranked)

    out = capsys.readouterr().out
    assert out.isascii()
    assert "1f610" in out


# ---- Round 7, item 1: grounding is advisory for a title --------------------

def test_stemmer_folds_possessives_and_plurals_the_old_rule_missed():
    # Round 6 live repro: "Plankton's Peace Plan" vs a clip saying "Plankton".
    # The round-4 trailing-"s" strip turned "plankton's" into "plankton'".
    assert analyze._shares_content_word("Plankton's Peace Plan", "Plankton and Krabs make peace")
    assert analyze._shares_content_word("Refunded again", "you want a refund")
    assert analyze._shares_content_word("Stopped cold", "stop right there")
    assert analyze._shares_content_word("Buried stories", "a story about treasure")


def test_short_content_words_count_and_stopwords_do_not():
    # Round 6 live repro: "Lost at Sea" against a clip saying "sea floor" was
    # rejected by the 4-character floor.
    assert analyze._shares_content_word("Lost at Sea", "money on the sea floor")
    # Long function words are not content ("that", "with", "your").
    assert not analyze._shares_content_word("That with your", "that is what you did with it")
    assert analyze._content_words_stemmed("the and you") == set()


def test_an_ungrounded_but_valid_model_title_is_kept_and_flagged(capsys):
    window = _window(0, 30, "Rock-a-bye, money, on the sea floor! My money's gone!")

    title, hook, note = analyze._evaluate_title_and_hook(
        {"title": "Krusty Krab Ripoff", "hook": "A fortune vanishes underwater"}, window
    )

    assert title == "Krusty Krab Ripoff"
    assert note == "ungrounded"
    out = capsys.readouterr().out
    assert "title kept" in out
    # "rejected" is reserved for titles actually thrown away.
    assert "title rejected" not in out


def test_a_grounded_title_carries_no_note():
    window = _window(0, 30, "Rock-a-bye, money, on the sea floor! My money's gone!")

    assert analyze._evaluate_title_and_hook(
        {"title": "Lost at Sea", "hook": "A fortune vanishes underwater"}, window
    )[::2] == ("Lost at Sea", "")


def test_grounding_relaxation_does_not_relax_the_other_title_rejections():
    window = _window(0, 30, "Rock-a-bye, money, on the sea floor! My money's gone!")

    generic = analyze._evaluate_title_and_hook({"title": "Interesting moment", "hook": ""}, window)
    too_long = analyze._evaluate_title_and_hook(
        {"title": "A very long rambling title here", "hook": ""}, window
    )
    quote = analyze._evaluate_title_and_hook({"title": "on the sea floor", "hook": ""}, window)
    empty = analyze._evaluate_title_and_hook({"title": "", "hook": ""}, window)

    assert [generic[0], too_long[0], quote[0], empty[0]] == ["", "", "", ""]


def test_hook_grounding_is_unchanged_by_the_title_relaxation():
    window = _window(0, 30, "Rock-a-bye, money, on the sea floor! My money's gone!")

    assert analyze._accepted_title_and_hook(
        {"title": "Lost at Sea", "hook": "Completely unrelated sentence about cheese"}, window
    ) == ("Lost at Sea", "")


def test_candidate_records_title_provenance_for_every_source():
    window = _window(0, 30, "Rock-a-bye, money, on the sea floor! My money's gone!")

    def clip_for(title, hook, note=""):
        reason = _titled_reason(title=title, hook=hook)
        reason.title_note = note
        return analyze.candidate_clips_from_ranked_windows([(window, 80, reason)], {})[0]

    model = clip_for("Krusty Krab Ripoff", "A fortune vanishes underwater", "ungrounded")
    assert (model["title_source"], model["title_note"]) == ("model", "ungrounded")

    trimmed = clip_for("", "A desperate search for a refund turns into a wild adventure")
    assert trimmed["title_source"] == "hook-trim"

    whole = clip_for("", "Money vanishes underwater")
    assert whole["title_source"] == "hook"

    assert clip_for("", "")["title_source"] == "placeholder"
