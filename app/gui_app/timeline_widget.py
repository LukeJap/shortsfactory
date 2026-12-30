"""
The custom multi-lane timeline/editor canvas (SuggestionSlider) -- by far
the most bespoke widget in the app, not a stock Qt component. Handles the
source clip trim handles, AI clip-hunter suggestion ranges, and the
stacked event lanes (transcript cuts, captions, smart motion, visual FX,
emoji, SFX, and voiceover), plus zoom/pan (including trackpad
horizontal scroll), drag-to-trim, and the app-wide custom Qt signals the
rest of the GUI listens to for timeline interaction. Largest file in the
gui_app package.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QPoint
from PySide6.QtGui import QFont, QPainter, QPen, QPolygon
from PySide6.QtWidgets import QSizePolicy, QSlider

from . import theme
from .helpers import format_clock, format_precise_time
from .panels.waves import wave_tile


class SuggestionSlider(QSlider):
    """
    Editor timeline with:
    - clickable AI suggestion ranges
    - selected clip range overlay
    - draggable IN / OUT handles
    """

    suggestionClicked = Signal(
        int,
        int,
        int,
        int,
    )

    selectionChanged = Signal(
        int,
        int,
    )

    viewportChanged = Signal(
        int,
        int,
    )

    assetClipSelected = Signal(
        str,
        str,
    )

    assetClipChanged = Signal(
        str,
        object,
    )

    # Reserve a small breathing room below the last lane. The lane stack
    # itself remains defined exclusively by ``lane_geometry``.
    LANE_STACK_BOTTOM_PADDING = 8
    LEFT_MARGIN = 104
    RIGHT_MARGIN = 24
    # Top to bottom: lane, the name beside it, its height.
    LANES = (
        ("source", "Video", 56),
        ("visual", "Visuals", 38),
        ("sfx", "Sound", 38),
        ("emoji", "Emoji", 38),
        ("voiceover", "Narrator", 38),
    )
    # These two only take up room when there is something in them.
    OPTIONAL_LANES = {
        "visual": {"RECAP_VISUAL_FX", "RECAP_MOTION"},
        "voiceover": {"VOICEOVER"},
    }

    assetClipDoubleClicked = Signal(
        str,
        str,
    )

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)

        self.suggested_ranges: list[
            tuple[int, int, int]
        ] = []

        self.selected_suggestion_index: int | None = None

        self.selection_start = 0
        self.selection_end = 0

        self.dragging_handle: str | None = None
        self.dragging_source_clip = False
        self.source_clip_selected = False
        self.source_clip_drag_anchor = 0
        self.source_clip_drag_start = 0
        self.source_clip_drag_end = 0
        self.scrubbing_playhead = False
        self.asset_clips: list[dict] = []
        self.selected_asset_clip_id: str | None = None
        self.hovered_asset_clip_id: str | None = None
        self.dragging_asset_clip = False
        self.dragging_asset_part: str | None = None
        self.asset_drag_anchor = 0
        self.asset_drag_start = 0
        self.asset_drag_end = 0

        # Master render-time include/exclude toggle for the EMOJI lane
        # (see gui_app/mixins/settings.py's emoji_toggled()) -- dims every
        # EMOJI clip regardless of its own per-clip "active" flag, without
        # touching selection/drag/double-click interaction.
        self.emoji_feature_enabled = True

        self.handle_radius = 8
        self.minimum_selection_ms = 500
        self.minimum_asset_clip_ms = 80
        self.minimum_visible_ms = 5000
        self.viewport_start = 0
        self.viewport_end = 0
        self.manual_viewport_navigation = False

        # Layered editor overlays.
        self.manual_cut_ranges: list[tuple[int, int]] = []
        self.edited_transcript_ranges: list[tuple[int, int]] = []
        self.scene_cut_positions: list[int] = []
        self.motion_ranges: list[tuple[int, int]] = []
        self.fx_ranges: list[tuple[int, int]] = []
        self.graphic_ranges: list[tuple[int, int]] = []
        self.caption_impact_ranges: list[tuple[int, int]] = []
        self.shown_lanes = {"source", "sfx", "emoji"}
        self._lanes: dict[str, int] | None = None

        self.setMouseTracking(
            True
        )

        # Exactly as tall as its lanes, so spare room goes to the panels above.
        self.setFixedHeight(self.required_lane_stack_height())
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

        self.setFocusPolicy(
            Qt.FocusPolicy.StrongFocus
        )

    def setRange(
        self,
        minimum: int,
        maximum: int,
    ):

        super().setRange(
            minimum,
            maximum,
        )

        if maximum <= 0:
            self.viewport_start = 0
            self.viewport_end = 0
        elif (
            self.viewport_end <= self.viewport_start
            or self.viewport_end > maximum
        ):
            self.fit_source(
                emit_signal=False,
            )
        else:
            self.clamp_viewport(
                emit_signal=False,
            )

        self.update()

    def source_duration(self) -> int:

        return max(
            0,
            self.maximum()
            - self.minimum(),
        )

    def visible_duration(self) -> int:

        if self.viewport_end <= self.viewport_start:
            return max(
                1,
                self.source_duration(),
            )

        return max(
            1,
            self.viewport_end
            - self.viewport_start,
        )

    def usable_rect(self) -> tuple[int, int, int]:

        left = self.LEFT_MARGIN
        right = max(
            left + 1,
            self.width()
            - self.RIGHT_MARGIN,
        )
        width = max(
            1,
            right
            - left,
        )
        return left, right, width

    def lane_geometry(
        self,
    ) -> dict[str, int]:

        if self._lanes is not None:
            return self._lanes
        ruler_top, ruler_bottom, gap = 0, 32, 6
        lanes = {"ruler_top": ruler_top, "ruler_bottom": ruler_bottom}
        top = ruler_bottom + gap
        for name, _label, height in self.LANES:
            shown = name in self.shown_lanes
            lanes[f"{name}_top"] = top
            lanes[f"{name}_height"] = height if shown else 0
            if shown:
                top += height + gap
        lanes["lane_bottom"] = top - gap
        self._lanes = lanes  # asked for hundreds of times in one repaint
        return lanes

    def refresh_shown_lanes(self):
        """Give a lane room only while it has something in it."""

        kinds = {str(clip.get("kind", "") or "").upper() for clip in self.asset_clips}
        shown = {name for name, _label, _height in self.LANES} - set(self.OPTIONAL_LANES)
        shown |= {name for name, uses in self.OPTIONAL_LANES.items() if uses & kinds}
        if self.motion_ranges or self.fx_ranges or self.graphic_ranges:
            shown.add("visual")
        if shown != self.shown_lanes:
            self.shown_lanes = shown
            self._lanes = None
            self.setFixedHeight(self.required_lane_stack_height())
        self.update()

    def lane_rect(self, lane_name: str) -> tuple[int, int]:
        """Return a named lane's shared vertical bounds."""

        normalized = lane_name.strip().lower()
        if normalized not in {"source", "visual", "sfx", "emoji", "voiceover"}:
            raise ValueError(f"unknown timeline lane: {lane_name}")
        lanes = self.lane_geometry()
        return lanes[f"{normalized}_top"], lanes[f"{normalized}_height"]

    def required_lane_stack_height(self) -> int:
        """Return the minimum height that keeps every timeline lane visible."""

        return (
            self.lane_geometry()["lane_bottom"]
            + self.LANE_STACK_BOTTOM_PADDING
        )

    def emit_viewport_changed(self):

        self.viewportChanged.emit(
            int(
                self.viewport_start
            ),
            int(
                self.viewport_end
            ),
        )

    def clamp_viewport(
        self,
        emit_signal: bool = True,
    ):

        duration = self.source_duration()

        if duration <= 0:
            self.viewport_start = 0
            self.viewport_end = 0
            if emit_signal:
                self.emit_viewport_changed()
            self.update()
            return

        visible = min(
            max(
                self.minimum_visible_ms,
                self.visible_duration(),
            ),
            duration,
        )

        start = max(
            0,
            min(
                int(
                    self.viewport_start
                ),
                duration
                - visible,
            ),
        )

        self.viewport_start = start
        self.viewport_end = start + visible

        if emit_signal:
            self.emit_viewport_changed()

        self.update()

    def set_viewport(
        self,
        start_ms: int,
        end_ms: int,
        manual: bool = False,
        emit_signal: bool = True,
    ):

        duration = self.source_duration()

        if duration <= 0:
            self.viewport_start = 0
            self.viewport_end = 0
        else:
            start_ms = int(
                start_ms
            )
            end_ms = int(
                end_ms
            )

            visible = max(
                self.minimum_visible_ms,
                end_ms
                - start_ms,
            )
            visible = min(
                visible,
                duration,
            )

            start_ms = max(
                0,
                min(
                    start_ms,
                    duration
                    - visible,
                ),
            )

            self.viewport_start = start_ms
            self.viewport_end = start_ms + visible

        if manual:
            self.manual_viewport_navigation = True

        if emit_signal:
            self.emit_viewport_changed()

        self.update()

    def fit_source(
        self,
        emit_signal: bool = True,
    ):

        self.manual_viewport_navigation = False
        self.viewport_start = 0
        self.viewport_end = self.source_duration()

        if emit_signal:
            self.emit_viewport_changed()

        self.update()

    def fit_selection(
        self,
    ):

        if self.selection_end <= self.selection_start:
            self.fit_source()
            return

        selection_duration = (
            self.selection_end
            - self.selection_start
        )

        padding = max(
            2000,
            int(
                selection_duration
                * 0.18
            ),
        )

        self.set_viewport(
            self.selection_start
            - padding,
            self.selection_end
            + padding,
            manual=False,
        )

    def zoom_around(
        self,
        anchor_ms: int,
        anchor_ratio: float,
        factor: float,
        manual: bool = True,
    ):

        duration = self.source_duration()

        if duration <= 0:
            return

        old_visible = self.visible_duration()
        new_visible = int(
            round(
                old_visible
                * factor
            )
        )
        new_visible = max(
            min(
                self.minimum_visible_ms,
                duration,
            ),
            min(
                duration,
                new_visible,
            ),
        )

        anchor_ratio = max(
            0.0,
            min(
                1.0,
                anchor_ratio,
            ),
        )

        new_start = int(
            round(
                anchor_ms
                - new_visible
                * anchor_ratio
            )
        )

        self.set_viewport(
            new_start,
            new_start
            + new_visible,
            manual=manual,
        )

    def set_zoom_fraction(
        self,
        fraction: float,
    ):

        duration = self.source_duration()

        if duration <= 0:
            return

        fraction = max(
            0.0,
            min(
                1.0,
                fraction,
            ),
        )

        min_visible = min(
            self.minimum_visible_ms,
            duration,
        )

        visible = int(
            round(
                duration
                - (
                    duration
                    - min_visible
                )
                * fraction
            )
        )

        center = (
            self.viewport_start
            + self.visible_duration()
            / 2
        )

        self.set_viewport(
            int(
                center
                - visible
                / 2
            ),
            int(
                center
                + visible
                / 2
            ),
            manual=True,
        )

    def zoom_fraction(
        self,
    ) -> float:

        duration = self.source_duration()

        if duration <= 0:
            return 0.0

        min_visible = min(
            self.minimum_visible_ms,
            duration,
        )

        if duration <= min_visible:
            return 0.0

        return max(
            0.0,
            min(
                1.0,
                (
                    duration
                    - self.visible_duration()
                )
                / (
                    duration
                    - min_visible
                ),
            ),
        )

    def horizontal_pan(
        self,
        delta_ms: int,
        manual: bool = True,
    ):

        self.set_viewport(
            self.viewport_start
            + int(
                delta_ms
            ),
            self.viewport_end
            + int(
                delta_ms
            ),
            manual=manual,
        )

    def reveal_time(
        self,
        value_ms: int,
        padding_ratio: float = 0.16,
        manual: bool = False,
    ):

        duration = self.source_duration()

        if duration <= 0:
            return

        value_ms = max(
            0,
            min(
                duration,
                int(
                    value_ms
                ),
            ),
        )

        visible = self.visible_duration()
        padding = int(
            visible
            * padding_ratio
        )

        if (
            self.viewport_start
            + padding
            <= value_ms
            <= self.viewport_end
            - padding
        ):
            return

        if value_ms < self.viewport_start + padding:
            start = value_ms - padding
        else:
            start = value_ms - visible + padding

        self.set_viewport(
            start,
            start + visible,
            manual=manual,
        )

    def reveal_range(
        self,
        start_ms: int,
        end_ms: int,
        padding_ratio: float = 0.18,
        manual: bool = False,
    ):

        if end_ms <= start_ms:
            self.reveal_time(
                start_ms,
                manual=manual,
            )
            return

        visible = self.visible_duration()
        duration = end_ms - start_ms

        if (
            start_ms >= self.viewport_start
            and end_ms <= self.viewport_end
            and duration <= visible
            * 0.75
        ):
            return

        if duration > visible * 0.75:
            padding = max(
                2000,
                int(
                    duration
                    * padding_ratio
                ),
            )
            self.set_viewport(
                start_ms
                - padding,
                end_ms
                + padding,
                manual=manual,
            )
            return

        center = (
            start_ms
            + end_ms
        ) // 2
        self.set_viewport(
            center
            - visible // 2,
            center
            + visible // 2,
            manual=manual,
        )

    def follow_playhead(
        self,
        value_ms: int,
    ):

        if self.manual_viewport_navigation:
            return

        duration = self.source_duration()

        if (
            duration <= 0
            or self.visible_duration() >= duration
        ):
            return

        visible = self.visible_duration()
        soft_end = self.viewport_start + int(
            visible
            * 0.82
        )
        soft_start = self.viewport_start + int(
            visible
            * 0.06
        )

        if value_ms > soft_end:
            new_start = value_ms - int(
                visible
                * 0.42
            )
            self.set_viewport(
                new_start,
                new_start
                + visible,
                manual=False,
            )
        elif value_ms < soft_start:
            new_start = value_ms - int(
                visible
                * 0.18
            )
            self.set_viewport(
                new_start,
                new_start
                + visible,
                manual=False,
            )

    def clear_suggestions(self):

        self.suggested_ranges = []
        self.selected_suggestion_index = None

        self.setCursor(
            Qt.CursorShape.ArrowCursor
        )

        self.update()

    def set_suggestions(
        self,
        suggestions: list[tuple[int, int, int]],
    ):

        self.suggested_ranges = suggestions

        if suggestions:
            self.selected_suggestion_index = 0
        else:
            self.selected_suggestion_index = None

        self.update()

    def set_selected_suggestion(
        self,
        index: int | None,
    ):

        self.selected_suggestion_index = index
        self.update()

    def set_selection_range(
        self,
        start_ms: int,
        end_ms: int,
        emit_signal: bool = False,
    ):

        maximum = max(
            0,
            self.maximum(),
        )

        start_ms = max(
            0,
            min(
                int(start_ms),
                maximum,
            ),
        )

        end_ms = max(
            start_ms,
            min(
                int(end_ms),
                maximum,
            ),
        )

        self.selection_start = start_ms
        self.selection_end = end_ms
        self.source_clip_selected = (
            end_ms
            > start_ms
        )

        self.update()

        if emit_signal:
            self.selectionChanged.emit(
                self.selection_start,
                self.selection_end,
            )

    def value_to_x(
        self,
        value: int,
    ) -> float:

        duration = self.source_duration()

        if duration <= 0:
            return 10.0

        left, right, width = self.usable_rect()

        ratio = max(
            0.0,
            min(
                1.0,
                (
                    int(
                        value
                    )
                    - self.viewport_start
                )
                / self.visible_duration(),
            ),
        )

        return (
            left
            + width * ratio
        )

    def x_to_value(
        self,
        x: float,
    ) -> int:

        duration = self.source_duration()

        if duration <= 0:
            return 0

        left, right, width = self.usable_rect()

        ratio = (
            (x - left)
            / width
        )

        ratio = max(
            0.0,
            min(
                1.0,
                ratio,
            ),
        )

        return int(
            round(
                self.viewport_start
                + self.visible_duration()
                * ratio
            )
        )

    def range_to_geometry(
        self,
        start_ms: int,
        end_ms: int,
    ) -> tuple[float, float] | None:

        if end_ms <= self.viewport_start or start_ms >= self.viewport_end:
            return None

        visible_start = max(
            start_ms,
            self.viewport_start,
        )
        visible_end = min(
            end_ms,
            self.viewport_end,
        )

        if visible_end <= visible_start:
            return None

        return (
            self.value_to_x(
                visible_start
            ),
            self.value_to_x(
                visible_end
            ),
        )

    def suggestion_geometry(
        self,
        index: int,
    ) -> tuple[float, float, float, float] | None:

        if (
            index < 0
            or index >= len(self.suggested_ranges)
        ):
            return None

        start_ms, end_ms, score = (
            self.suggested_ranges[index]
        )

        geometry = self.range_to_geometry(
            start_ms,
            end_ms,
        )

        if geometry is None:
            return None

        x1, x2 = geometry

        width = max(
            5.0,
            x2 - x1,
        )

        lanes = self.lane_geometry()
        return (
            x1,
            float(lanes["source_top"] + 8),
            width,
            float(lanes["source_height"] - 16),
        )

    def suggestion_at_position(
        self,
        x: float,
        y: float,
    ) -> int | None:

        for index in reversed(
            range(len(self.suggested_ranges))
        ):

            geometry = self.suggestion_geometry(
                index
            )

            if geometry is None:
                continue

            x1, marker_y, width, height = geometry

            if (
                x1 - 6 <= x <= x1 + width + 6
                and marker_y - 5
                <= y
                <= marker_y + height + 6
            ):
                return index

        return None

    def wider_than_suggestion_at(self, x: float, y: float) -> bool:
        """The current clip surrounds a suggested one here (the whole video is
        the clip until one is picked), so a click means the suggestion."""

        index = self.suggestion_at_position(x, y)
        if index is None:
            return False
        start, end, _score = self.suggested_ranges[index]
        return (
            self.selection_start <= start
            and end <= self.selection_end
            and (start, end) != (self.selection_start, self.selection_end)
        )

    def source_clip_geometry(
        self,
    ) -> tuple[float, float, float, float] | None:

        if self.selection_end <= self.selection_start:
            return None

        geometry = self.range_to_geometry(
            self.selection_start,
            self.selection_end,
        )

        if geometry is None:
            return None

        x1, x2 = geometry
        lanes = self.lane_geometry()
        top = lanes["source_top"]
        height = lanes["source_height"]

        return (
            x1,
            float(top),
            max(
                4.0,
                x2 - x1,
            ),
            float(height),
        )

    def source_clip_part_at_position(
        self,
        x: float,
        y: float,
    ) -> str | None:

        geometry = self.source_clip_geometry()

        if geometry is None:
            return None

        clip_x, clip_y, clip_width, clip_height = geometry

        if not (
            clip_x - 8
            <= x
            <= clip_x + clip_width + 8
            and clip_y - 4
            <= y
            <= clip_y + clip_height + 4
        ):
            return None

        edge_width = max(
            8.0,
            min(
                18.0,
                clip_width * 0.16,
            ),
        )

        if x <= clip_x + edge_width:
            return "start"

        if x >= clip_x + clip_width - edge_width:
            return "end"

        return "body"

    def clip_time_bounds_ms(
        self,
        clip: dict,
    ) -> tuple[int, int]:

        try:
            start_ms = int(
                round(
                    float(
                        clip.get(
                            "start",
                            0.0,
                        )
                        or 0.0
                    )
                    * 1000
                )
            )
        except (
            TypeError,
            ValueError,
        ):
            start_ms = 0

        try:
            end_ms = int(
                round(
                    float(
                        clip.get(
                            "end",
                            start_ms / 1000,
                        )
                        or start_ms / 1000
                    )
                    * 1000
                )
            )
        except (
            TypeError,
            ValueError,
        ):
            end_ms = start_ms

        return start_ms, max(
            start_ms + self.minimum_asset_clip_ms,
            end_ms,
        )

    def asset_clip_stack_row(
        self,
        clip: dict,
        kind: str,
        max_rows: int = 3,
    ) -> tuple[int, int]:

        clip_id = str(
            clip.get(
                "id",
                "",
            )
            or ""
        )
        visual_kinds = {"RECAP_VISUAL_FX", "RECAP_MOTION"}
        siblings = [
            candidate
            for candidate in self.asset_clips
            if isinstance(
                candidate,
                dict,
            )
            and (
                str(candidate.get("kind", "") or "").upper() in visual_kinds
                if kind == "VISUALS"
                else str(candidate.get("kind", "") or "").upper() == kind
            )
            and not bool(
                candidate.get(
                    "deleted",
                    False,
                )
            )
        ]

        if len(siblings) <= 1:
            return 0, 1

        siblings.sort(
            key=lambda candidate: (
                self.clip_time_bounds_ms(
                    candidate
                )[0],
                self.clip_time_bounds_ms(
                    candidate
                )[1],
                str(
                    candidate.get(
                        "id",
                        "",
                    )
                    or ""
                ),
            )
        )

        target_start, target_end = self.clip_time_bounds_ms(
            clip
        )
        overlapping = [
            candidate
            for candidate in siblings
            if (
                self.clip_time_bounds_ms(
                    candidate
                )[0]
                < target_end
                and self.clip_time_bounds_ms(
                    candidate
                )[1]
                > target_start
            )
        ]

        if len(overlapping) <= 1:
            return 0, 1

        rows_end = [-1] * max_rows
        row_by_id: dict[str, int] = {}

        for candidate in siblings:
            start_ms, end_ms = self.clip_time_bounds_ms(
                candidate
            )
            candidate_id = str(
                candidate.get(
                    "id",
                    "",
                )
                or ""
            )

            row = None
            for row_index, row_end in enumerate(
                rows_end
            ):
                if start_ms >= row_end:
                    row = row_index
                    break

            if row is None:
                row = min(
                    range(
                        len(
                            rows_end
                        )
                    ),
                    key=lambda index: rows_end[index],
                )

            rows_end[row] = max(
                rows_end[row],
                end_ms,
            )
            row_by_id[candidate_id] = row

        return (
            row_by_id.get(
                clip_id,
                0,
            ),
            min(
                max_rows,
                max(
                    2,
                    len(
                        overlapping
                    ),
                ),
            ),
        )


    def asset_clip_lane(
        self,
        clip: dict,
    ) -> tuple[int, int] | None:

        kind = str(
            clip.get(
                "kind",
                "",
            )
            or ""
        ).upper()
        lanes = self.lane_geometry()

        if kind == "SFX":
            return self._stacked_asset_lane(
                clip,
                kind,
                lanes["sfx_top"],
                lanes["sfx_height"],
                max_rows=2,
            )

        if kind == "EMOJI":
            return self._stacked_asset_lane(
                clip,
                kind,
                lanes["emoji_top"],
                lanes["emoji_height"],
                max_rows=2,
            )

        if kind in {"RECAP_VISUAL_FX", "RECAP_MOTION"}:
            return self._stacked_asset_lane(
                clip,
                "VISUALS",
                lanes["visual_top"],
                lanes["visual_height"],
                max_rows=2,
            )

        if kind == "VOICEOVER":
            return self._stacked_asset_lane(
                clip,
                kind,
                lanes["voiceover_top"],
                lanes["voiceover_height"],
                max_rows=2,
            )

        return None

    def _stacked_asset_lane(
        self,
        clip: dict,
        kind: str,
        lane_top: int,
        lane_height: int,
        max_rows: int,
    ) -> tuple[int, int]:

        row, row_count = self.asset_clip_stack_row(
            clip,
            kind,
            max_rows=max_rows,
        )
        inset = 3
        usable_height = max(1, lane_height - inset * 2)

        if row_count <= 1:
            return (
                lane_top + inset,
                usable_height,
            )

        gap = 2
        row_height = max(1, int((usable_height - gap * (row_count - 1)) / row_count))
        row = min(
            row,
            row_count - 1,
        )
        return (
            lane_top
            + inset
            + row
            * (
                row_height
                + gap
            ),
            row_height,
        )


    def asset_clip_geometry(
        self,
        clip: dict,
    ) -> tuple[float, float, float, float] | None:

        lane = self.asset_clip_lane(
            clip
        )
        if lane is None:
            return None

        start_ms, end_ms = self.clip_time_bounds_ms(
            clip
        )
        geometry = self.range_to_geometry(
            start_ms,
            end_ms,
        )
        if geometry is None:
            return None

        x1, x2 = geometry
        lane_y, lane_height = lane
        return (
            x1,
            float(
                lane_y
            ),
            max(
                6.0,
                x2 - x1,
            ),
            float(
                lane_height
            ),
        )

    def asset_clip_part_at_position(
        self,
        x: float,
        y: float,
    ) -> tuple[str, str, str] | None:

        for clip in reversed(
            self.asset_clips
        ):
            if not isinstance(
                clip,
                dict,
            ):
                continue

            clip_id = str(
                clip.get(
                    "id",
                    "",
                )
                or ""
            )
            if not clip_id:
                continue

            geometry = self.asset_clip_geometry(
                clip
            )
            if geometry is None:
                continue

            clip_x, clip_y, clip_width, clip_height = geometry
            if not (
                clip_x - 8
                <= x
                <= clip_x + clip_width + 8
                and clip_y - 4
                <= y
                <= clip_y + clip_height + 4
            ):
                continue

            edge_width = max(
                8.0,
                min(
                    16.0,
                    clip_width * 0.22,
                ),
            )
            if x <= clip_x + edge_width:
                part = "start"
            elif x >= clip_x + clip_width - edge_width:
                part = "end"
            else:
                part = "body"

            return (
                str(
                    clip.get(
                        "kind",
                        "",
                    )
                    or ""
                ).upper(),
                clip_id,
                part,
            )

        return None

    def asset_clip_by_id(
        self,
        clip_id: str,
    ) -> dict | None:

        normalized = str(
            clip_id
            or ""
        )
        for clip in self.asset_clips:
            if str(
                clip.get(
                    "id",
                    "",
                )
                or ""
            ) == normalized:
                return clip
        return None

    def mark_asset_clip_manual(
        self,
        clip: dict,
    ):

        clip["manual_override"] = True
        clip["locked"] = True
        clip["origin"] = (
            clip.get(
                "origin",
                "manual",
            )
            or "manual"
        )

    def apply_asset_clip_drag(
        self,
        clip: dict,
        new_start_ms: int,
        new_end_ms: int,
    ):

        new_start_ms = max(
            0,
            int(
                new_start_ms
            ),
        )
        new_end_ms = max(
            new_start_ms + self.minimum_asset_clip_ms,
            int(
                new_end_ms
            ),
        )

        maximum = max(
            0,
            self.maximum(),
        )
        if maximum > 0:
            duration = new_end_ms - new_start_ms
            if new_end_ms > maximum:
                new_end_ms = maximum
                new_start_ms = max(
                    0,
                    new_end_ms - duration,
                )

        clip["start"] = round(
            new_start_ms / 1000,
            3,
        )
        clip["end"] = round(
            new_end_ms / 1000,
            3,
        )
        clip["duration"] = round(
            max(
                0,
                new_end_ms - new_start_ms,
            )
            / 1000,
            3,
        )
        self.mark_asset_clip_manual(
            clip
        )
        self.assetClipChanged.emit(
            str(
                clip.get(
                    "kind",
                    "",
                )
                or ""
            ).upper(),
            dict(
                clip
            ),
        )

    def handle_at_position(
        self,
        x: float,
        y: float,
    ) -> str | None:

        if self.selection_end <= self.selection_start:
            return None

        lanes = self.lane_geometry()
        handle_top = lanes["ruler_bottom"] - 10
        handle_bottom = lanes["lane_bottom"]

        if (
            self.viewport_start
            <= self.selection_start
            <= self.viewport_end
        ):
            start_x = self.value_to_x(
                self.selection_start
            )

            if (
                abs(x - start_x)
                <= self.handle_radius + 5
                and handle_top
                <= y
                <= handle_bottom
            ):
                return "start"

        if (
            self.viewport_start
            <= self.selection_end
            <= self.viewport_end
        ):
            end_x = self.value_to_x(
                self.selection_end
            )

            if (
                abs(x - end_x)
                <= self.handle_radius + 5
                and handle_top
                <= y
                <= handle_bottom
            ):
                return "end"

        return None

    def mousePressEvent(self, event):
        """
        Hit-tests in priority order and starts whichever drag interaction
        matches, falling through to plain playhead scrubbing if nothing
        else is hit: (1) an editor asset clip body
        or trim handle, (2) the source clip's own trim handles/body,
        (3) a legacy handle_at_position() hit, (4) an AI clip-hunter
        suggestion range (clicking one loads it as the selection),
        (5) otherwise, start scrubbing the playhead at the clicked
        position. Each branch sets whichever self.dragging_*/scrubbing_*
        flag the corresponding mouseMoveEvent/mouseReleaseEvent handlers
        check.
        """

        position = event.position()

        asset_hit = self.asset_clip_part_at_position(
            position.x(),
            position.y(),
        )

        if asset_hit is not None:
            kind, clip_id, part = asset_hit
            clip = self.asset_clip_by_id(
                clip_id
            )
            if clip is None:
                return

            self.selected_asset_clip_id = clip_id
            self.dragging_asset_clip = True
            self.dragging_asset_part = part
            self.asset_drag_anchor = self.x_to_value(
                position.x()
            )
            self.asset_drag_start, self.asset_drag_end = (
                self.clip_time_bounds_ms(
                    clip
                )
            )
            self.source_clip_selected = False
            self.assetClipSelected.emit(
                kind,
                clip_id,
            )
            self.setCursor(
                Qt.CursorShape.SizeHorCursor
                if part in {
                    "start",
                    "end",
                }
                else Qt.CursorShape.ClosedHandCursor
            )
            self.update()
            event.accept()
            return

        source_part = self.source_clip_part_at_position(
            position.x(),
            position.y(),
        )

        if (
            source_part == "body"
            and self.wider_than_suggestion_at(position.x(), position.y())
        ):
            source_part = None

        if source_part is not None:

            self.selected_asset_clip_id = None
            self.source_clip_selected = True
            self.assetClipSelected.emit("SOURCE", "")

            if source_part in {
                "start",
                "end",
            }:
                self.dragging_handle = source_part
            else:
                self.dragging_source_clip = True
                self.source_clip_drag_anchor = self.x_to_value(
                    position.x()
                )
                self.source_clip_drag_start = self.selection_start
                self.source_clip_drag_end = self.selection_end

            self.setCursor(
                Qt.CursorShape.SizeHorCursor
                if source_part
                in {
                    "start",
                    "end",
                }
                else Qt.CursorShape.ClosedHandCursor
            )

            self.update()
            event.accept()
            return

        handle = self.handle_at_position(
            position.x(),
            position.y(),
        )

        if handle is not None:

            self.selected_asset_clip_id = None
            self.source_clip_selected = True
            self.assetClipSelected.emit("SOURCE", "")
            self.dragging_handle = handle

            self.setCursor(
                Qt.CursorShape.SizeHorCursor
            )

            self.update()
            event.accept()
            return

        suggestion_index = (
            self.suggestion_at_position(
                position.x(),
                position.y(),
            )
        )

        if suggestion_index is not None:

            self.selected_asset_clip_id = None
            self.assetClipSelected.emit("", "")

            start_ms, end_ms, score = (
                self.suggested_ranges[
                    suggestion_index
                ]
            )

            self.selected_suggestion_index = (
                suggestion_index
            )

            self.set_selection_range(
                start_ms,
                end_ms,
            )

            self.update()

            self.suggestionClicked.emit(
                suggestion_index + 1,
                start_ms,
                end_ms,
                score,
            )

            event.accept()
            return

        new_value = self.x_to_value(
            position.x()
        )

        self.source_clip_selected = False
        self.selected_asset_clip_id = None
        self.assetClipSelected.emit("", "")
        self.manual_viewport_navigation = False
        self.scrubbing_playhead = True
        self.setSliderDown(
            True
        )
        self.setValue(
            new_value
        )
        self.sliderMoved.emit(
            new_value
        )

        event.accept()

    def mouseMoveEvent(self, event):

        position = event.position()

        if not self.dragging_asset_clip:
            asset_hit = self.asset_clip_part_at_position(
                position.x(),
                position.y(),
            )
            hovered_id = asset_hit[1] if asset_hit is not None else None
            if hovered_id != self.hovered_asset_clip_id:
                self.hovered_asset_clip_id = hovered_id
                self.update()

        if self.dragging_asset_clip:
            clip = self.asset_clip_by_id(
                self.selected_asset_clip_id
                or ""
            )
            if clip is None:
                self.dragging_asset_clip = False
                self.dragging_asset_part = None
                event.accept()
                return

            new_value = self.x_to_value(
                position.x()
            )

            if self.dragging_asset_part == "body":
                delta = new_value - self.asset_drag_anchor
                duration = self.asset_drag_end - self.asset_drag_start
                new_start = self.asset_drag_start + delta
                new_end = new_start + duration
            elif self.dragging_asset_part == "start":
                new_start = min(
                    new_value,
                    self.asset_drag_end
                    - self.minimum_asset_clip_ms,
                )
                new_end = self.asset_drag_end
            elif self.dragging_asset_part == "end":
                new_start = self.asset_drag_start
                new_end = max(
                    new_value,
                    self.asset_drag_start
                    + self.minimum_asset_clip_ms,
                )
            else:
                event.accept()
                return

            self.apply_asset_clip_drag(
                clip,
                int(
                    new_start
                ),
                int(
                    new_end
                ),
            )
            self.update()
            event.accept()
            return

        if self.dragging_source_clip:

            new_value = self.x_to_value(
                position.x()
            )

            delta = (
                new_value
                - self.source_clip_drag_anchor
            )

            duration = (
                self.source_clip_drag_end
                - self.source_clip_drag_start
            )

            maximum = max(
                0,
                self.maximum(),
            )

            new_start = max(
                0,
                min(
                    self.source_clip_drag_start
                    + delta,
                    maximum
                    - duration,
                ),
            )

            new_end = new_start + duration

            self.selection_start = int(
                new_start
            )
            self.selection_end = int(
                new_end
            )
            self.selected_suggestion_index = None

            self.selectionChanged.emit(
                self.selection_start,
                self.selection_end,
            )

            self.update()
            event.accept()
            return

        if self.dragging_handle is not None:

            new_value = self.x_to_value(
                position.x()
            )

            if self.dragging_handle == "start":

                new_value = min(
                    new_value,
                    self.selection_end
                    - self.minimum_selection_ms,
                )

                new_value = max(
                    0,
                    new_value,
                )

                self.selection_start = (
                    new_value
                )

            elif self.dragging_handle == "end":

                new_value = max(
                    new_value,
                    self.selection_start
                    + self.minimum_selection_ms,
                )

                new_value = min(
                    self.maximum(),
                    new_value,
                )

                self.selection_end = (
                    new_value
                )

            self.selected_suggestion_index = None

            self.selectionChanged.emit(
                self.selection_start,
                self.selection_end,
            )

            self.update()

            event.accept()
            return

        if self.scrubbing_playhead:
            new_value = self.x_to_value(
                position.x()
            )
            self.setValue(
                new_value
            )
            self.sliderMoved.emit(
                new_value
            )
            self.reveal_time(
                new_value,
                manual=False,
            )
            event.accept()
            return

        handle = self.handle_at_position(
            position.x(),
            position.y(),
        )

        asset_hit = self.asset_clip_part_at_position(
            position.x(),
            position.y(),
        )
        source_part = self.source_clip_part_at_position(
            position.x(),
            position.y(),
        )

        if asset_hit is not None and asset_hit[2] in {
            "start",
            "end",
        }:
            self.setCursor(
                Qt.CursorShape.SizeHorCursor
            )

        elif asset_hit is not None:
            self.setCursor(
                Qt.CursorShape.OpenHandCursor
            )

        elif (
            source_part in {
                "start",
                "end",
            }
            or handle is not None
        ):

            self.setCursor(
                Qt.CursorShape.SizeHorCursor
            )

        elif source_part == "body":

            self.setCursor(
                Qt.CursorShape.OpenHandCursor
            )

        elif (
            self.suggestion_at_position(
                position.x(),
                position.y(),
            )
            is not None
        ):

            self.setCursor(
                Qt.CursorShape.PointingHandCursor
            )

        else:

            self.setCursor(
                Qt.CursorShape.ArrowCursor
            )

        super().mouseMoveEvent(
            event
        )

    def leaveEvent(self, event):

        if self.hovered_asset_clip_id is not None:
            self.hovered_asset_clip_id = None
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):

        if self.dragging_asset_clip:
            clip = self.asset_clip_by_id(
                self.selected_asset_clip_id
                or ""
            )
            self.dragging_asset_clip = False
            self.dragging_asset_part = None
            self.setCursor(
                Qt.CursorShape.ArrowCursor
            )
            if clip is not None:
                self.assetClipChanged.emit(
                    str(
                        clip.get(
                            "kind",
                            "",
                        )
                        or ""
                    ).upper(),
                    dict(
                        clip
                    ),
                )
            event.accept()
            return

        if self.dragging_source_clip:

            self.dragging_source_clip = False

            self.setCursor(
                Qt.CursorShape.ArrowCursor
            )

            self.selectionChanged.emit(
                self.selection_start,
                self.selection_end,
            )

            event.accept()
            return

        if self.dragging_handle is not None:

            self.dragging_handle = None

            self.setCursor(
                Qt.CursorShape.ArrowCursor
            )

            self.selectionChanged.emit(
                self.selection_start,
                self.selection_end,
            )

            event.accept()
            return

        if self.scrubbing_playhead:
            self.scrubbing_playhead = False
            self.setSliderDown(
                False
            )
            self.sliderReleased.emit()
            event.accept()
            return

        super().mouseReleaseEvent(
            event
        )

    def mouseDoubleClickEvent(self, event):

        position = event.position()
        asset_hit = self.asset_clip_part_at_position(
            position.x(),
            position.y(),
        )
        if asset_hit is not None:
            kind, clip_id, _part = asset_hit
            self.selected_asset_clip_id = clip_id
            self.assetClipSelected.emit(
                kind,
                clip_id,
            )
            self.assetClipDoubleClicked.emit(
                kind,
                clip_id,
            )
            event.accept()
            return

        super().mouseDoubleClickEvent(
            event
        )

    def wheelEvent(self, event):
        """
        Ctrl+wheel zooms the timeline; Shift+wheel pans it; a plain
        trackpad horizontal swipe (no modifier, horizontal delta
        dominant) also pans, via the same horizontal_pan() as Shift+wheel;
        a plain vertical scroll (no modifier) is left unhandled
        (event.ignore()) so it doesn't interfere with whatever a parent
        widget does with vertical scroll input.
        """

        modifiers = event.modifiers()
        delta = event.angleDelta().y()

        if delta == 0:
            delta = event.angleDelta().x()

        if (
            modifiers
            & Qt.KeyboardModifier.ControlModifier
        ):
            left, right, width = self.usable_rect()
            pointer_x = event.position().x()
            anchor_ratio = max(
                0.0,
                min(
                    1.0,
                    (
                        pointer_x
                        - left
                    )
                    / width,
                ),
            )
            anchor_value = self.x_to_value(
                pointer_x
            )
            notch_count = max(
                1,
                abs(
                    delta
                )
                / 120,
            )
            factor = (
                0.86
                if delta > 0
                else 1.16
            ) ** notch_count
            self.zoom_around(
                anchor_value,
                anchor_ratio,
                factor,
                manual=True,
            )
            event.accept()
            return

        if (
            modifiers
            & Qt.KeyboardModifier.ShiftModifier
        ):
            direction = -1 if delta > 0 else 1
            self.horizontal_pan(
                int(
                    self.visible_duration()
                    * 0.14
                    * direction
                ),
                manual=True,
            )
            event.accept()
            return

        # Plain two-finger trackpad horizontal scroll (no modifier key)
        # pans the timeline directly, without needing to hold Shift.
        # Distinguished from an ordinary vertical scroll by the horizontal
        # component being the dominant one, so a normal vertical scroll
        # over the timeline still falls through to event.ignore() below.
        horizontal_delta = event.angleDelta().x()

        if (
            not modifiers
            and horizontal_delta != 0
            and abs(horizontal_delta)
            >= abs(
                event.angleDelta().y()
            )
        ):
            direction = -1 if horizontal_delta > 0 else 1
            self.horizontal_pan(
                int(
                    self.visible_duration()
                    * 0.14
                    * direction
                ),
                manual=True,
            )
            event.accept()
            return

        event.ignore()

    def set_manual_cut_ranges(
        self,
        ranges: list[tuple[int, int]],
    ):

        self.manual_cut_ranges = [
            (int(start), int(end))
            for start, end in ranges
            if int(end) > int(start)
        ]

        self.update()


    def set_edited_transcript_ranges(
        self,
        ranges: list[tuple[int, int]],
    ):

        self.edited_transcript_ranges = [
            (int(start), int(end))
            for start, end in ranges
            if int(end) > int(start)
        ]

        self.update()


    def set_scene_cut_positions(
        self,
        positions: list[int],
    ):

        self.scene_cut_positions = [
            int(position)
            for position in positions
            if self.minimum()
            <= int(position)
            <= self.maximum()
        ]

        self.update()


    def set_motion_ranges(
        self,
        ranges: list[tuple[int, int]],
    ):

        self.motion_ranges = [
            (int(start), int(end))
            for start, end in ranges
            if int(end) > int(start)
        ]

        self.refresh_shown_lanes()


    def set_fx_ranges(
        self,
        ranges: list[tuple[int, int]],
    ):

        self.fx_ranges = [
            (int(start), int(end))
            for start, end in ranges
            if int(end) > int(start)
        ]

        self.refresh_shown_lanes()


    def set_graphic_ranges(
        self,
        ranges: list[tuple[int, int]],
    ):

        self.graphic_ranges = [
            (int(start), int(end))
            for start, end in ranges
            if int(end) > int(start)
        ]

        self.refresh_shown_lanes()


    def set_caption_impact_ranges(
        self,
        ranges: list[tuple[int, int]],
    ):

        self.caption_impact_ranges = [
            (int(start), int(end))
            for start, end in ranges
            if int(end) > int(start)
        ]

        self.update()


    def set_asset_clips(
        self,
        clips: list[dict],
    ):

        self.asset_clips = [
            dict(
                clip
            )
            for clip in clips
            if isinstance(
                clip,
                dict,
            )
            and not bool(
                clip.get(
                    "deleted",
                    False,
                )
            )
        ]

        if (
            self.selected_asset_clip_id
            and self.asset_clip_by_id(
                self.selected_asset_clip_id
            )
            is None
        ):
            self.selected_asset_clip_id = None

        self.refresh_shown_lanes()


    def set_selected_asset_clip(
        self,
        clip_id: str | None,
    ):

        self.selected_asset_clip_id = (
            str(
                clip_id
                or ""
            )
            or None
        )
        self.update()


    def clear_editor_overlays(self):

        self.manual_cut_ranges = []
        self.edited_transcript_ranges = []
        self.scene_cut_positions = []
        self.motion_ranges = []
        self.fx_ranges = []
        self.graphic_ranges = []
        self.caption_impact_ranges = []
        self.asset_clips = []
        self.selected_asset_clip_id = None

        self.refresh_shown_lanes()


    def major_tick_interval(self) -> int:

        visible_seconds = max(
            1,
            self.visible_duration()
            / 1000,
        )
        left, right, width = self.usable_rect()

        candidates = [
            0.25,
            0.5,
            1,
            2,
            5,
            10,
            15,
            30,
            60,
            120,
            300,
            600,
            900,
            1800,
            3600,
        ]

        for seconds in candidates:
            tick_count = visible_seconds / seconds
            if tick_count <= max(
                2,
                width / 82,
            ):
                return int(
                    seconds
                    * 1000
                )

        return 3600000

    CLIP_COLORS = {"SFX": "sound", "EMOJI": "emoji", "VOICEOVER": "narrator"}

    def draw_range(self, painter, start_ms, end_ms, y, height, color, min_width=2):
        geometry = self.range_to_geometry(int(start_ms), int(end_ms))
        if geometry is not None:
            x1, x2 = geometry
            painter.fillRect(int(x1), int(y), max(min_width, int(x2 - x1)), int(height), color)

    def draw_asset_clip(self, painter: QPainter, clip: dict):

        geometry = self.asset_clip_geometry(clip)
        if geometry is None:
            return
        x, y, width, height = (int(value) for value in geometry)
        kind = str(clip.get("kind", "") or "").upper()
        clip_id = str(clip.get("id", "") or "")
        selected = bool(clip_id) and clip_id == self.selected_asset_clip_id
        hovered = bool(clip_id) and clip_id == self.hovered_asset_clip_id
        active = clip.get("active", True) is not False
        if kind == "EMOJI" and not self.emoji_feature_enabled:
            active = False

        color = self.CLIP_COLORS.get(kind, "visual")
        painter.fillRect(x, y, width, height, theme.color(color, 255 if active else 70))
        if selected or hovered or kind == "VOICEOVER":
            edge = "ink" if selected or hovered else "main"
            thick = 3 if selected else 2
            painter.setPen(QPen(theme.color(edge), thick))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = thick // 2
            painter.drawRect(x + inset, y + inset, width - thick, height - thick)

        if width >= 34:
            words = str(clip.get("label") or "")
            if kind == "EMOJI":
                words = f"{clip.get('emoji') or ''} {words}".strip()
            if not active:
                words = f"Off: {words}"
            painter.setPen(theme.color("clip_ink" if active else "soft"))
            painter.setFont(self._clip_font)
            if kind == "EMOJI" and painter.fontMetrics().horizontalAdvance(words) > width - 16:
                words = str(clip.get("emoji") or words)
            painter.drawText(
                x + 10,
                y,
                width - 16,
                height,
                Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(
                    words, Qt.TextElideMode.ElideRight, width - 16
                ),
            )

    def _paint_ruler(self, painter: QPainter, lanes: dict[str, int]):

        interval = self.major_tick_interval()
        minor = max(100, interval // 5)
        bottom = lanes["ruler_bottom"]
        painter.setFont(theme.font(12))
        last_label_right = -1000
        tick = self.viewport_start // minor * minor
        while tick <= self.viewport_end:
            if tick >= self.viewport_start:
                x = int(self.value_to_x(tick))
                major = tick % interval == 0
                painter.setPen(theme.color("track"))
                painter.drawLine(x, bottom - (8 if major else 4), x, bottom)
                if major:
                    words = (
                        format_precise_time(tick) if interval < 1000 else format_clock(tick)
                    )
                    wide = painter.fontMetrics().horizontalAdvance(words)
                    if x - wide // 2 > last_label_right + 12:
                        painter.setPen(theme.color("soft"))
                        painter.drawText(x - wide // 2, bottom - 20, words)
                        last_label_right = x + wide // 2
            tick += minor

    def _paint_video_lane(self, painter: QPainter, lanes: dict[str, int]):

        top, height = lanes["source_top"], lanes["source_height"]
        for index in range(len(self.suggested_ranges)):
            block = self.suggestion_geometry(index)
            if block is not None:
                painter.fillRect(*(int(value) for value in block), theme.color("video_edge"))

        block = self.source_clip_geometry()
        if block is not None:
            x, y, width, tall = (int(value) for value in block)
            painter.fillRect(x, y, width, tall, theme.color("video"))
            if theme.colors().video_waves:
                tile = wave_tile(150, tall, 11, self.devicePixelRatioF())
                painter.drawTiledPixmap(x, y, width, tall, tile)
            # The suggestions show through while the clip is still everything.
            for index, (start, end, _score) in enumerate(self.suggested_ranges):
                inside = self.selection_start <= start and end <= self.selection_end
                if inside and (start, end) != (self.selection_start, self.selection_end):
                    painter.fillRect(
                        *(int(value) for value in self.suggestion_geometry(index) or (0, 0, 0, 0)),
                        theme.color("video_edge"),
                    )
            grip = min(8, max(3, width // 4))
            painter.fillRect(x, y, grip, tall, theme.color("video_edge"))
            painter.fillRect(x + width - grip, y, grip, tall, theme.color("video_edge"))
            if self.source_clip_selected:
                painter.setPen(QPen(theme.color("ink"), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(x + 1, y + 1, width - 2, tall - 2)

        # Cut lines are holes in the clip; other notes are a thin strip under it.
        for start, end in self.manual_cut_ranges:
            self.draw_range(painter, start, end, top, height, theme.color("bg", 225))
            self.draw_range(painter, start, end, top + height - 4, 4, theme.color("action"))
        for start, end in self.edited_transcript_ranges:
            self.draw_range(painter, start, end, top + height - 5, 5, theme.color("visual"))
        for start, end in self.caption_impact_ranges:
            self.draw_range(painter, start, end, top + height - 5, 5, theme.color("sound"), 4)
        painter.setPen(theme.color("on_video", 90))
        for position in self.scene_cut_positions:
            if self.viewport_start <= position <= self.viewport_end:
                x = int(self.value_to_x(position))
                painter.drawLine(x, top + height - 12, x, top + height)

    def _paint_clip_edges(self, painter: QPainter, lanes: dict[str, int]):
        """Where the clip starts and ends, carried down through the lanes."""

        left, right, _width = self.usable_rect()
        for name, value in (("start", self.selection_start), ("end", self.selection_end)):
            if not self.viewport_start <= value <= self.viewport_end:
                continue
            x = int(self.value_to_x(value))
            painter.setPen(theme.color("main"))
            painter.drawLine(x, lanes["source_top"], x, lanes["lane_bottom"])
            if self.dragging_handle == name:
                words = format_precise_time(value)
                painter.setFont(self._clip_font)
                wide = painter.fontMetrics().horizontalAdvance(words) + 16
                box_x = max(left, min(x + 8, right - wide))
                painter.fillRect(
                    box_x, lanes["source_top"] + 14, wide, 28, theme.color("ink")
                )
                painter.setPen(theme.color("bg"))
                painter.drawText(
                    box_x, lanes["source_top"] + 14, wide, 28,
                    Qt.AlignmentFlag.AlignCenter, words,
                )

    def paintEvent(self, event):
        del event
        painter = QPainter(self)
        left, _right, width = self.usable_rect()
        lanes = self.lane_geometry()
        self._clip_font = theme.font(13, QFont.Weight.DemiBold)

        painter.setFont(theme.font(14, QFont.Weight.DemiBold))
        for name, words, _height in self.LANES:
            top, height = lanes[f"{name}_top"], lanes[f"{name}_height"]
            if height:
                painter.fillRect(left, top, width, height, theme.color("well"))
                painter.setPen(theme.color("soft"))
                painter.drawText(
                    24, top, left - 32, height, Qt.AlignmentFlag.AlignVCenter, words
                )

        if self.source_duration() <= 0:
            return

        self._paint_ruler(painter, lanes)
        self._paint_video_lane(painter, lanes)

        for ranges in (self.motion_ranges, self.fx_ranges, self.graphic_ranges):
            for start, end in ranges:
                self.draw_range(
                    painter, start, end, lanes["visual_top"] + 3,
                    lanes["visual_height"] - 6, theme.color("visual", 150),
                )
        for clip in self.asset_clips:
            self.draw_asset_clip(painter, clip)
        if self.selection_end > self.selection_start:
            self._paint_clip_edges(painter, lanes)

        playhead = self.value()
        if self.viewport_start <= playhead <= self.viewport_end:
            x = int(self.value_to_x(playhead))
            action = theme.color("playhead")
            top = lanes["ruler_bottom"] - 15
            painter.fillRect(x - 3, lanes["source_top"], 7, lanes["source_height"], theme.color("video"))
            painter.fillRect(x - 1, top + 8, 3, lanes["lane_bottom"] - top - 8, action)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(action)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.drawPolygon(
                QPolygon(
                    [
                        QPoint(x - 7, top),
                        QPoint(x + 8, top),
                        QPoint(x + 8, top + 9),
                        QPoint(x, top + 17),
                        QPoint(x - 7, top + 9),
                    ]
                )
            )
