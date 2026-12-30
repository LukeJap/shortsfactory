"""
AIClipHunterMixin: the "Find Best Clips" flow. Kicks off transcription
(if needed) then analyze.py as a subprocess to score candidate clip
windows, renders the resulting candidate cards in the right panel, and
handles selecting one into the timeline.
"""

from __future__ import annotations

import json
import sys

from PySide6.QtCore import QProcess

from ..constants import (
    LONG_SOURCE_CLIP_COUNT,
    LONG_SOURCE_MIN_MINUTES,
    ROOT,
    SHORT_SOURCE_CLIP_COUNT,
)
from ..helpers import (
    format_clock,
    is_generic_editor_text,
    timestamp_to_seconds,
    transcript_excerpt,
)
import project_store
from pipeline_paths import WORK_DIR


class AIClipHunterMixin:

    def reset_clip_cards(self):

        if not hasattr(
            self,
            "clip_cards",
        ):
            return

        for index, card in enumerate(
            self.clip_cards
        ):

            card.set_clip("", "", "")

            card.setEnabled(
                False
            )

            card.setVisible(
                False
            )

            card.setProperty(
                "selected",
                False,
            )

            card.style().unpolish(
                card
            )

            card.style().polish(
                card
            )




    def refresh_clip_card_selection(
        self,
        selected_index: int | None,
    ):

        for index, card in enumerate(
            self.clip_cards
        ):

            is_selected = (
                selected_index is not None
                and index == selected_index
            )

            if card.property("selected") == is_selected:
                continue

            card.setProperty(
                "selected",
                is_selected,
            )

            card.style().unpolish(
                card
            )

            card.style().polish(
                card
            )

            card.update()


    def populate_clip_cards(self):

        for index, card in enumerate(
            self.clip_cards
        ):

            if index >= len(
                self.ai_candidates
            ):

                card.setVisible(
                    False
                )

                continue

            candidate = (
                self.ai_candidates[index]
            )

            start_ms = int(
                candidate.get(
                    "start_ms",
                    0,
                )
            )

            end_ms = int(
                candidate.get(
                    "end_ms",
                    0,
                )
            )

            score = int(
                candidate.get(
                    "score",
                    0,
                )
            )

            hook = str(
                candidate.get(
                    "hook",
                    "",
                )
                or ""
            ).strip()

            reason = str(
                candidate.get(
                    "reason",
                    "",
                )
                or ""
            ).strip()

            description = str(
                candidate.get(
                    "description",
                    "",
                )
                or ""
            ).strip()

            # A generic hook is dropped, never replaced by a transcript quote.
            if is_generic_editor_text(
                hook
            ):
                hook = ""

            # Keep cards compact enough to feel like an editor,
            # not a wall of AI-generated text.
            quote = transcript_excerpt(
                description,
                max_words=12,
            )

            # A non-generic model reason is tooltip-only material now; the
            # title and hook carry the card.
            tooltip_reason = (
                ""
                if not reason or is_generic_editor_text(reason)
                else reason
            )

            title = str(
                candidate.get(
                    "title",
                    "",
                )
                or ""
            ).strip()
            if not title or is_generic_editor_text(title):
                title = hook or quote or "Transcript moment"

            if len(title) > 54:

                title = title[:51].rstrip() + "..."

            duration = max(
                0,
                end_ms
                - start_ms,
            ) / 1000

            card.set_clip(
                title,
                f"{format_clock(start_ms)} to {format_clock(end_ms)}, {duration:.0f} seconds",
                str(score),
            )

            card.setToolTip(
                f"{hook or title}\n\n{description}".strip()
                + (f"\n\nWhy it was picked: {tooltip_reason}" if tooltip_reason else "")
            )

            card.setEnabled(
                True
            )

            card.setVisible(
                True
            )

        self.refresh_clip_card_selection(
            0
            if self.ai_candidates
            else None
        )

        self.refresh_find_clips_button()
        self.request_clip_pictures()


    def select_ai_card(
        self,
        card_index: int,
    ):

        if (
            card_index < 0
            or card_index >= len(
                self.ai_candidates
            )
        ):
            return

        candidate = (
            self.ai_candidates[
                card_index
            ]
        )

        self.select_ai_suggestion(
            int(
                candidate["rank"]
            ),
            int(
                candidate["start_ms"]
            ),
            int(
                candidate["end_ms"]
            ),
            int(
                candidate["score"]
            ),
        )


    def select_ai_suggestion(
        self,
        rank: int,
        start_ms: int,
        end_ms: int,
        score: int,
    ):

        self.start_ms = start_ms
        self.end_ms = end_ms

        self.timeline.set_selected_suggestion(
            rank - 1
        )

        self.timeline.set_selection_range(
            start_ms,
            end_ms,
        )

        if (
            self.timeline.maximum() > 120000
            and end_ms
            - start_ms
            < self.timeline.maximum()
            * 0.25
        ):
            self.timeline.fit_selection()
        else:
            self.reveal_timeline_range(
                start_ms,
                end_ms,
            )

        self.refresh_clip_card_selection(
            rank - 1
        )

        self.update_selection_label()
        self.selected_sfx_clip_id = None
        self.selected_emoji_clip_id = None
        self.open_clip_edits_for_selection()
        self.refresh_editor_asset_timeline()

        if hasattr(
            self,
            "plan_visuals_button",
        ):
            self.plan_visuals_button.setEnabled(
                bool(
                    self.source_transcript_segments
                    and self.end_ms > self.start_ms
                )
            )

        self.seek_video(
            start_ms
        )

        self.suggestions_label.setText("")

        self.render_log.append(
            f"Selected AI clip #{rank}: "
            f"{start_ms / 1000:.2f}s → "
            f"{end_ms / 1000:.2f}s "
            f"({score}/100)"
        )


    def append_analysis_log(
        self,
        data: str,
    ):

        if not data:
            return

        self.render_log.moveCursor(
            self.render_log.textCursor().MoveOperation.End
        )

        self.render_log.insertPlainText(
            data
        )

        scrollbar = (
            self.render_log.verticalScrollBar()
        )

        scrollbar.setValue(
            scrollbar.maximum()
        )


    def read_analysis_output(self):

        data = (
            self.analysis_process
            .readAllStandardOutput()
            .data()
            .decode(
                "utf-8",
                errors="replace",
            )
        )

        self.append_analysis_log(
            data
        )


    def read_analysis_error(self):

        data = (
            self.analysis_process
            .readAllStandardError()
            .data()
            .decode(
                "utf-8",
                errors="replace",
            )
        )

        self.append_analysis_log(
            data
        )


    def find_best_clips(self):

        # Round 7, item 5: a Make Clips batch owns the pipeline's fixed
        # working files; nothing else may start while it runs.
        if self.batch_is_running():
            return

        if not self.video_path:
            return

        if (
            self.analysis_process.state()
            != QProcess.ProcessState.NotRunning
        ):
            return

        self.render_log.clear()

        self.render_log.append(
            "Finding strong Short candidates..."
        )

        self.render_log.append(
            ""
        )

        self.render_log.append(
            f"Source: {self.video_path.name}"
        )

        transcription_quality = self.current_transcription_quality()

        self.render_log.append(
            f"Transcription quality: {transcription_quality}"
        )

        self.render_log.append(
            "Stage 1/2: Transcribing the full source video..."
        )

        self.find_clips_button.setEnabled(
            False
        )

        self.find_clips_button.setText("Finding clips…")

        self.generate_button.setEnabled(
            False
        )

        self.timeline.clear_suggestions()

        self.suggestions_label.setText("")

        self.pending_find_best_after_preload = False

        if self.cached_transcript_ready_for_current_source():
            self.load_source_transcript()
            self.render_log.append(
                "Stage 1/2: Reusing the prepared transcript."
            )
            self.start_clip_analyzer()
            return

        if (
            self.transcript_preload_process.state()
            != QProcess.ProcessState.NotRunning
            and self.transcript_preload_source
            == str(self.video_path)
            and self.transcript_preload_quality
            == transcription_quality
        ):
            self.pending_find_best_after_preload = True
            self.render_log.append(
                "Stage 1/2: Waiting for background transcript preload..."
            )
            self.transcript_status_label.setText("Writing down what is said…")
            return

        subtitles_script = (
            ROOT
            / "app"
            / "subtitles.py"
        )

        self.analysis_stage = (
            "transcribe"
        )
        self.analysis_source = self.video_path

        self.analysis_process.start(
            sys.executable,
            [
                str(subtitles_script),
                "--quality",
                transcription_quality,
                str(self.video_path),
            ],
        )


    def start_clip_analyzer(self):

        if not self.video_path:
            return

        analyzer_script = (
            ROOT
            / "app"
            / "analyze.py"
        )

        transcript_path = (
            WORK_DIR
            / "subtitles.json"
        )

        self.render_log.append(
            ""
        )

        self.render_log.append(
            "Stage 2/2: Ranking the strongest clip windows with local AI..."
        )

        self.analysis_stage = (
            "analyze"
        )
        self.analysis_source = self.video_path

        source_duration_ms = max(
            0,
            self.player.duration(),
        )

        target_clip_count = (
            LONG_SOURCE_CLIP_COUNT
            if source_duration_ms >= LONG_SOURCE_MIN_MINUTES * 60 * 1000
            else SHORT_SOURCE_CLIP_COUNT
        )

        self.render_log.append(
            f"Requesting {target_clip_count} clip candidates "
            f"for a {source_duration_ms / 60000:.1f}-minute source."
        )

        self.analysis_process.start(
            sys.executable,
            [
                str(analyzer_script),

                "--video",
                str(self.video_path),

                "--transcript",
                str(transcript_path),

                "--clip-discovery-only",

                "--max-clips",
                str(target_clip_count),
            ],
        )


    def load_clip_suggestions(self):

        analysis_path = (
            WORK_DIR
            / "analysis.json"
        )

        if not analysis_path.exists():

            raise FileNotFoundError(
                f"Analysis file not found: {analysis_path}"
            )

        with analysis_path.open(
            "r",
            encoding="utf-8",
        ) as f:

            data = json.load(f)

        analysis = data.get(
            "analysis",
            data,
        )

        self.load_source_transcript()
        if getattr(self, "project", None) is not None:
            self.project["analysis"] = analysis
        self.show_clip_suggestions(analysis)
        self.render_log.append(
            ""
        )
        self.render_log.append(
            f"✓ Found {len(self.ai_candidates)} clip candidates."
        )
        self.render_log.append(
            "The highest-ranked range has been selected automatically. "
            "Click any purple range to switch candidates."
        )


    def show_clip_suggestions(self, analysis: dict, *, seek: bool = True):

        candidates = analysis.get(
            "candidate_clips",
            [],
        )

        suggestions = []

        self.ai_candidates = []

        for rank, candidate in enumerate(
            candidates,
            start=1,
        ):

            start_seconds = timestamp_to_seconds(
                candidate.get(
                    "start_timestamp",
                    "",
                )
            )

            end_seconds = timestamp_to_seconds(
                candidate.get(
                    "end_timestamp",
                    "",
                )
            )

            if (
                start_seconds is None
                or end_seconds is None
                or end_seconds <= start_seconds
            ):
                continue

            score = int(
                candidate.get(
                    "score",
                    0,
                )
                or 0
            )

            start_ms = int(
                round(
                    start_seconds * 1000
                )
            )

            end_ms = int(
                round(
                    end_seconds * 1000
                )
            )

            suggestions.append(
                (
                    start_ms,
                    end_ms,
                    score,
                )
            )

            self.ai_candidates.append(
                {
                    "rank": rank,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "score": score,
                    "title": str(
                        candidate.get(
                            "title",
                            "",
                        )
                        or ""
                    ).strip(),
                    "hook": str(
                        candidate.get(
                            "hook",
                            "",
                        )
                        or ""
                    ).strip(),
                    "description": str(
                        candidate.get(
                            "description",
                            "",
                        )
                        or ""
                    ).strip(),
                    "reason": str(
                        candidate.get(
                            "reason",
                            "",
                        )
                        or ""
                    ).strip(),
                }
            )

        if not suggestions:

            self.timeline.clear_suggestions()

            self.ai_candidates = []

            self.reset_clip_cards()

            self.suggestions_label.setText(
                "No good clips were found in this episode. Set your own start and end on the timeline."
            )

            return

        self.timeline.set_suggestions(
            suggestions
        )

        self.timeline.set_selected_suggestion(
            0
        )

        self.populate_clip_cards()

        self.suggestions_label.setText(
            f"{len(self.ai_candidates)} clips found. The best one is at the top."
        )

        # Automatically select the highest-ranked suggestion while still
        # showing all candidate ranges on the timeline.
        best_start, best_end, best_score = suggestions[0]

        self.start_ms = best_start
        self.end_ms = best_end

        self.timeline.set_selection_range(
            best_start,
            best_end,
        )

        if (
            self.timeline.maximum() > 120000
            and best_end
            - best_start
            < self.timeline.maximum()
            * 0.25
        ):
            self.timeline.fit_selection()

        self.update_selection_label()
        self.selected_sfx_clip_id = None
        self.selected_emoji_clip_id = None
        self.open_clip_edits_for_selection()
        self.refresh_editor_asset_timeline()

        if seek:
            self.seek_video(
                best_start
            )


    def finish_analysis_for_another_source(self):
        """Another episode was opened while clips were being found: keep the
        result with the episode it belongs to and leave this one alone."""

        stage, self.analysis_stage = self.analysis_stage, None
        self.find_clips_button.setEnabled(self.video_path is not None)
        self.refresh_find_clips_button()
        self.generate_button.setEnabled(self.video_path is not None)
        name = self.analysis_source.name
        if stage != "analyze":
            self.render_log.append(f"Clip search for {name} stopped: another video was opened.")
            return
        try:
            data = json.loads((WORK_DIR / "analysis.json").read_text(encoding="utf-8"))
            project = project_store.load_project(self.analysis_source)
            project["analysis"] = data.get("analysis", data)
            project_store.save_project(project)
        except (OSError, ValueError) as exc:
            self.render_log.append(f"Could not keep the clips found for {name}: {exc}")
            return
        self.render_log.append(f"Clips are ready for {name}. Open it again to see them.")


    def analysis_finished(
        self,
        exit_code: int,
        exit_status,
    ):

        if exit_code != 0:

            self.analysis_stage = None

            self.find_clips_button.setEnabled(
                self.video_path is not None
            )

            self.refresh_find_clips_button()

            self.generate_button.setEnabled(
                self.video_path is not None
            )

            said = self.render_log.toPlainText()[-1500:]
            self.suggestions_label.setText(
                "Finding clips needs Ollama, and it didn't start. Open Details to see what to do."
                if "Finding clips needs Ollama" in said
                else "Finding clips didn't work. Open Details to see why."
            )

            self.render_log.append(
                ""
            )

            self.render_log.append(
                f"✕ CLIP DISCOVERY FAILED (exit code {exit_code})"
            )

            return

        if self.analysis_source != self.video_path:
            self.finish_analysis_for_another_source()
            return

        if self.analysis_stage == "transcribe":

            self.start_clip_analyzer()

            return

        if self.analysis_stage == "analyze":

            self.analysis_stage = None

            try:

                self.load_clip_suggestions()

            except Exception as exc:

                self.render_log.append(
                    ""
                )

                self.render_log.append(
                    f"Could not display clip suggestions: {exc}"
                )

            self.find_clips_button.setEnabled(
                self.video_path is not None
            )

            self.refresh_find_clips_button()

            self.generate_button.setEnabled(
                self.video_path is not None
            )

