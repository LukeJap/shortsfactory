"""
CaptionPreviewMixin: the draggable caption-block position override in the
placement editor. Shows a single box (the currently-active transcript
line, or a placeholder) at the caption's current anchor point, draggable
within the same safe floor/ceiling render.py's real burn-in respects
(clamp_caption_drag_position()) -- so a drag can never land somewhere the
render would silently reject/reposition. Right-click resets to the
computed default (see DEFAULT_CAPTION_POSITION_X/Y below).
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QLabel

from caption_groups import caption_border, caption_groups
from make_captions import FONT_SIZE, caption_color_tag, caption_size
from visual_emphasis import classify_word
from ..outlined_text import OutlinedTextLabel, Run
from recap_media.caption_alignment import ASS_SIDE_MARGIN, DEFAULT_ASS_MARGIN_V
from render import (
    CAPTION_SAFE_MARGIN_BOTTOM,
    CAPTION_SAFE_MARGIN_LEFT,
    CAPTION_SAFE_MARGIN_RIGHT,
    OUTPUT_HEIGHT,
    OUTPUT_WIDTH,
    clamp_caption_drag_position,
)
from .resize_geometry import (
    CORNER_NAMES,
    corner_handle_rects,
    corner_point,
    format_scale_readout,
    uniform_scale_ratio,
)


CAPTION_SCALE_MIN = 0.7
CAPTION_SCALE_MAX = 1.6

CAPTION_CORNER_CURSORS = {
    "nw": Qt.CursorShape.SizeFDiagCursor,
    "se": Qt.CursorShape.SizeFDiagCursor,
    "ne": Qt.CursorShape.SizeBDiagCursor,
    "sw": Qt.CursorShape.SizeBDiagCursor,
}


def coerce_caption_scale(value) -> float:

    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0

    return max(CAPTION_SCALE_MIN, min(CAPTION_SCALE_MAX, number))


# Matches today's *actual* default caption placement with no override.
# Correction (signature-style briefs, round 3): a Dialogue line's own
# per-event MarginV always wins over the style, so it wins over render.py's
# force_style too -- make_captions.py now derives its Dialogue-line MarginV
# from these same render.py constants (via caption_anchor_y_px() /
# effective_caption_margin_v()) rather than the other way around. Importing
# them directly from render.py here, rather than duplicating the numbers,
# is what keeps the two in sync either way.
DEFAULT_CAPTION_POSITION_X = (
    CAPTION_SAFE_MARGIN_LEFT
    + (OUTPUT_WIDTH - CAPTION_SAFE_MARGIN_RIGHT)
) / 2 / OUTPUT_WIDTH
DEFAULT_CAPTION_POSITION_Y = 1.0 - (CAPTION_SAFE_MARGIN_BOTTOM / OUTPUT_HEIGHT)

PLACEHOLDER_CAPTION_TEXT = "Sample caption text"


def coerce_caption_fraction(value) -> float:

    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0

    return max(0.0, min(1.0, number))


class CaptionPreviewMixin:

    def _previewing_recap(self) -> bool:

        return bool(getattr(self, "recap_editor_asset_plan_path", None))


    def current_caption_position(self) -> tuple[float, float]:

        position_x = getattr(self, "caption_position_x", None)
        position_y = getattr(self, "caption_position_y", None)

        if (position_x is None or position_y is None) and self._previewing_recap():
            # Recap captions have their own, lower, resting place.
            return (0.5, 1.0 - DEFAULT_ASS_MARGIN_V / OUTPUT_HEIGHT)
        if position_x is None or position_y is None:
            return (DEFAULT_CAPTION_POSITION_X, DEFAULT_CAPTION_POSITION_Y)

        # Re-clamp on every read, not just on drag -- a value saved before
        # the drag range was tightened (or edited directly in
        # render_settings.json) gets pulled back into the safe zone the
        # next time it's displayed, instead of silently staying stuck
        # somewhere the render would otherwise refuse to honor.
        return clamp_caption_drag_position(
            coerce_caption_fraction(position_x),
            coerce_caption_fraction(position_y),
        )


    def current_caption_scale(self) -> float:

        scale = getattr(self, "caption_scale", None)
        if scale is None:
            return 1.0
        return coerce_caption_scale(scale)


    def reset_caption_position(self):

        self.caption_position_x = None
        self.caption_position_y = None
        self.caption_scale = None
        self.save_render_settings()
        if hasattr(self, "player"):
            self.update_caption_preview_overlay(self.player.position())


    def representative_caption_segment(self, position_ms: int) -> dict | None:
        """
        The source_transcript_segments entry active at position_ms, or
        None -- the same segment representative_caption_text() derives its
        displayed string from, exposed as the raw dict so a caller (the
        double-click-to-correct handler) can key a correction off its
        start_ms/end_ms without a second, possibly-inconsistent search.
        """

        segments = getattr(self, "source_transcript_segments", [])
        corrections = getattr(self, "transcript_corrections", {})
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            if not (
                segment.get("start_ms", 0)
                <= position_ms
                <= segment.get("end_ms", 0)
            ):
                continue
            segment_key = (
                segment.get("start_ms", 0),
                segment.get("end_ms", 0),
            )
            text = str(
                corrections.get(
                    segment_key,
                    segment.get("text", ""),
                )
            ).strip()
            if text:
                return segment

        return None


    def representative_caption_text(self, position_ms: int) -> str:

        segment = self.representative_caption_segment(position_ms)
        if segment is None:
            return PLACEHOLDER_CAPTION_TEXT

        corrections = getattr(self, "transcript_corrections", {})
        segment_key = (
            segment.get("start_ms", 0),
            segment.get("end_ms", 0),
        )
        text = str(
            corrections.get(
                segment_key,
                segment.get("text", ""),
            )
        ).strip()

        return text or PLACEHOLDER_CAPTION_TEXT


    def open_caption_corrector(self, position_ms: int):

        segment = self.representative_caption_segment(position_ms)
        if segment is None:
            return

        try:
            segment_key = (
                int(segment.get("start_ms", 0)),
                int(segment.get("end_ms", 0)),
            )
        except (TypeError, ValueError):
            return

        self.correct_transcript_segment(segment_key)


    def _caption_words(self, position_ms: int) -> list[dict]:
        """The clip's words with any corrected lines, timed in seconds."""

        start_ms, end_ms = int(getattr(self, "start_ms", 0)), int(getattr(self, "end_ms", 0))
        whole_clip = start_ms <= position_ms <= end_ms
        corrections = getattr(self, "transcript_corrections", {})
        cut_lines = getattr(self, "manual_cut_segments", set())
        words: list[dict] = []
        for segment in getattr(self, "source_transcript_segments", []):
            if not isinstance(segment, dict):
                continue
            first, last = segment.get("start_ms", 0), segment.get("end_ms", 0)
            if (first, last) in cut_lines:
                continue
            if whole_clip:
                if last <= start_ms or first >= end_ms:
                    continue
            elif not first <= position_ms <= last:
                continue
            corrected = str(corrections.get((first, last), "")).strip()
            if corrected:
                tokens = corrected.split()
                step = (last - first) / 1000 / max(1, len(tokens))
                words.extend(
                    {"word": token, "start": first / 1000 + i * step,
                     "end": first / 1000 + (i + 1) * step}
                    for i, token in enumerate(tokens)
                )
            else:
                words.extend(segment.get("words") or [])
        if not whole_clip:
            return words
        return [
            word for word in words
            if float(word.get("end", 0)) * 1000 > start_ms
            and float(word.get("start", 0)) * 1000 < end_ms
        ]


    def caption_preview_runs(self, position_ms: int) -> list[Run]:
        """The words the final video shows at this moment, styled as it styles them."""

        scale = self.current_caption_scale()
        plain = max(1, round(FONT_SIZE * scale))
        if self._previewing_recap():
            segment = self.representative_caption_segment(position_ms)
            text = self.representative_caption_text(position_ms) if segment else ""
            return [Run(word, plain) for word in text.split()]

        now = position_ms / 1000
        energy = self.current_edit_energy()
        cut_out = [
            (start / 1000, end / 1000) for start, end in getattr(self, "manual_cut_segments", set())
        ]
        for group in caption_groups(self._caption_words(position_ms), cut_out):
            if not float(group[0]["start"]) <= now < float(group[-1]["end"]):
                continue
            spoken = max(i for i, word in enumerate(group) if i == 0 or float(word["start"]) <= now)
            runs = []
            for i, word in enumerate(group):
                text = str(word.get("word", "") or "").strip()
                if not text:
                    continue
                look = classify_word(word, energy)
                level = str(look.get("level", "NORMAL"))
                bgr = caption_color_tag(look, i == spoken).split("&H")[1].strip("&").zfill(6)
                outline, shadow = caption_border(level)
                runs.append(Run(
                    text, caption_size(level, energy, scale),
                    f"#{bgr[4:6]}{bgr[2:4]}{bgr[0:2]}", outline, shadow,
                ))
            return runs
        return []


    def _place_caption_label(self, position_x: float, position_y: float):
        """ASS anchors captions by the bottom centre of the text itself."""

        canvas_x, canvas_y, canvas_width, canvas_height = self.preview_canvas_rect()
        label = self.caption_preview_label
        label.move(
            canvas_x + round(position_x * canvas_width) - label.width() // 2,
            canvas_y + round(position_y * canvas_height) - label.height() + label.bottom_padding,
        )


    def ensure_caption_preview_label(self):

        if hasattr(self, "caption_preview_label"):
            return

        label = OutlinedTextLabel(self.preview_overlay_host())
        label.setObjectName("CaptionPreviewOverlay")
        label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            False,
        )
        label.setMouseTracking(True)
        label.setCursor(Qt.CursorShape.OpenHandCursor)
        label.setToolTip("Drag to move the captions. Double-click to fix the words.")
        label.setStyleSheet(
            "QLabel#CaptionPreviewOverlay { background: transparent; border: none; padding: 0px; }"
        )
        label.hide()
        self.caption_preview_label = label

        self.caption_resize_handles = {}
        for corner in CORNER_NAMES:
            handle = QLabel(self.preview_overlay_host())
            handle.setObjectName("CaptionResizeHandle")
            handle.setCursor(CAPTION_CORNER_CURSORS[corner])
            handle.hide()
            self.caption_resize_handles[corner] = handle

        self.caption_resize_readout = QLabel("", self.preview_overlay_host())
        self.caption_resize_readout.setObjectName("CaptionResizeReadout")
        self.caption_resize_readout.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )
        self.caption_resize_readout.hide()

        self.caption_resize_hovering = False
        self.caption_resize_dragging = False


    def update_caption_preview_overlay(self, position_ms: int):

        if not hasattr(self, "video_widget"):
            return

        self.ensure_caption_preview_label()
        label = self.caption_preview_label

        runs = self.caption_preview_runs(position_ms)
        if not runs:
            # Nothing is said here. While paused, keep something to drag.
            if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.hide_caption_preview_overlay()
                return
            size = max(1, round(FONT_SIZE * self.current_caption_scale()))
            runs = [Run(word, size, "#B8B8B8") for word in PLACEHOLDER_CAPTION_TEXT.split()]

        label.set_runs(
            runs,
            scale=self.preview_canvas_rect()[2] / OUTPUT_WIDTH,
            wrap_width=OUTPUT_WIDTH - (
                2 * ASS_SIDE_MARGIN if self._previewing_recap()
                else CAPTION_SAFE_MARGIN_LEFT + CAPTION_SAFE_MARGIN_RIGHT
            ),
            snug=True,
        )
        self._place_caption_label(*self.current_caption_position())
        label.show()

        # Restore the Program Monitor's stable stack after a time-based
        # caption refresh: effects below the persistent title, captions
        # above it, and the optional mock platform UI above everything.
        if hasattr(self, "update_persistent_title_preview"):
            self.update_persistent_title_preview()

        self.layout_caption_resize_handles()


    def hide_caption_preview_overlay(self):

        if hasattr(self, "caption_preview_label"):
            self.caption_preview_label.hide()
        self.hide_caption_resize_handles()


    def hide_caption_resize_handles(self):

        for handle in getattr(self, "caption_resize_handles", {}).values():
            handle.hide()
        if hasattr(self, "caption_resize_readout"):
            self.caption_resize_readout.hide()


    def layout_caption_resize_handles(self):

        if not hasattr(self, "caption_resize_handles"):
            return

        # Reentrancy guard: show()/raise_() below can synchronously
        # deliver an Enter event for the widget that just appeared under
        # the cursor, which re-enters this method via
        # set_caption_resize_hover() before this call has returned. That
        # nested call used to run the same show()/raise_() calls again,
        # which could re-trigger the same Enter delivery indefinitely.
        if getattr(self, "_laying_out_caption_resize_handles", False):
            return
        self._laying_out_caption_resize_handles = True
        try:
            label = self.caption_preview_label
            if not label.isVisible():
                self.hide_caption_resize_handles()
                return

            geometry = label.geometry()
            rects = corner_handle_rects(
                geometry.x(), geometry.y(), geometry.width(), geometry.height()
            )
            for corner, rect in rects.items():
                self.caption_resize_handles[corner].setGeometry(rect)

            active = (
                getattr(self, "caption_resize_hovering", False)
                or getattr(self, "caption_resize_dragging", False)
            )
            for handle in self.caption_resize_handles.values():
                if active:
                    handle.raise_()
                    handle.show()
                else:
                    handle.hide()
        finally:
            self._laying_out_caption_resize_handles = False


    def set_caption_resize_hover(self, hovering: bool):

        if not hasattr(self, "caption_resize_handles"):
            return
        if self.caption_resize_hovering == hovering:
            return
        self.caption_resize_hovering = hovering
        self.layout_caption_resize_handles()


    def caption_resize_handle_at(self, event, watched):

        for corner, handle in getattr(
            self, "caption_resize_handles", {}
        ).items():
            if not handle.isVisible():
                continue
            hit = watched is handle
            if watched in (self.video_widget, self.preview_overlay_host()):
                try:
                    hit = handle.geometry().contains(
                        self.preview_event_point(event, watched)
                    )
                except Exception:
                    hit = False
            if hit:
                return corner
        return None


    def begin_caption_resize_drag(self, event, watched) -> bool:

        corner = self.caption_resize_handle_at(event, watched)
        if corner is None:
            return False

        label = self.caption_preview_label
        geometry = label.geometry()

        # The caption box is always repositioned from a single fixed
        # bottom-center anchor point regardless of size (see
        # update_caption_preview_overlay()), so that anchor -- not the
        # geometric opposite corner -- is what a resize drag should stay
        # pinned to.
        anchor_point = (
            geometry.x() + geometry.width() // 2,
            geometry.y() + geometry.height() - label.bottom_padding,
        )
        start_point = corner_point(
            corner, geometry.x(), geometry.y(), geometry.width(), geometry.height()
        )

        # anchor_point/start_point above are in video_widget-local
        # coordinates; the live drag ratio is compared against the
        # mouse's *global* screen position on every move, so it needs
        # its own global-mapped copies of these two points -- comparing
        # a local point against a global one produces a meaningless
        # (usually huge) distance, which is what made a resize jump
        # straight to the max clamp on the first pixel of movement and
        # then get stuck there (every subsequent move recomputed the
        # same bogus ratio from the same mismatched pair).
        global_anchor = self.preview_overlay_host().mapToGlobal(
            QPoint(anchor_point[0], anchor_point[1])
        )
        global_start = self.preview_overlay_host().mapToGlobal(
            QPoint(start_point[0], start_point[1])
        )

        self.caption_resize_dragging = True
        self.caption_resize_handle = corner
        self.caption_resize_anchor = (global_anchor.x(), global_anchor.y())
        self.caption_resize_start_point = (global_start.x(), global_start.y())
        self.caption_resize_start_scale = self.current_caption_scale()
        return True


    def update_caption_resize_drag(self, event):

        if not getattr(self, "caption_resize_dragging", False):
            return

        mouse = event.globalPosition().toPoint()
        anchor_x, anchor_y = self.caption_resize_anchor
        start_x, start_y = self.caption_resize_start_point

        ratio = uniform_scale_ratio(
            anchor_x, anchor_y, start_x, start_y, mouse.x(), mouse.y()
        )
        new_scale = coerce_caption_scale(
            self.caption_resize_start_scale * ratio
        )

        self.caption_scale = round(new_scale, 2)
        self.update_caption_preview_overlay(self.player.position())

        label = self.caption_preview_label
        readout = self.caption_resize_readout
        readout.setText(format_scale_readout(new_scale))
        readout.adjustSize()
        readout.move(
            label.x() + label.width() // 2 - readout.width() // 2,
            max(0, label.y() - readout.height() - 4),
        )
        readout.raise_()
        readout.show()


    def finish_caption_resize_drag(self):

        if not getattr(self, "caption_resize_dragging", False):
            return

        self.caption_resize_dragging = False
        if hasattr(self, "caption_resize_readout"):
            self.caption_resize_readout.hide()
        self.save_render_settings()


    def begin_caption_preview_drag(self, event, watched) -> bool:

        label = getattr(self, "caption_preview_label", None)
        if label is None or not label.isVisible():
            return False

        hit = watched is label
        if watched in (self.video_widget, self.preview_overlay_host()):
            try:
                hit = label.geometry().contains(
                    self.preview_event_point(event, watched)
                )
            except Exception:
                hit = False

        if not hit:
            return False

        self.caption_preview_dragging = True
        self.caption_preview_drag_origin = event.globalPosition().toPoint()
        (
            self.caption_preview_drag_start_x,
            self.caption_preview_drag_start_y,
        ) = self.current_caption_position()
        label.setCursor(Qt.CursorShape.ClosedHandCursor)
        return True


    def update_caption_preview_drag(self, event):

        if not getattr(self, "caption_preview_dragging", False):
            return

        canvas_x, canvas_y, canvas_width, canvas_height = (
            self.preview_canvas_rect()
        )

        delta = event.globalPosition().toPoint() - self.caption_preview_drag_origin

        raw_x = (
            self.caption_preview_drag_start_x
            + delta.x() / max(1, canvas_width)
        )
        raw_y = (
            self.caption_preview_drag_start_y
            + delta.y() / max(1, canvas_height)
        )

        position_x, position_y = clamp_caption_drag_position(
            coerce_caption_fraction(raw_x),
            coerce_caption_fraction(raw_y),
        )

        self.caption_position_x = round(position_x, 3)
        self.caption_position_y = round(position_y, 3)

        self._place_caption_label(position_x, position_y)


    def finish_caption_preview_drag(self):

        if not getattr(self, "caption_preview_dragging", False):
            return

        self.caption_preview_dragging = False
        if hasattr(self, "caption_preview_label"):
            self.caption_preview_label.setCursor(
                Qt.CursorShape.OpenHandCursor
            )

        self.save_render_settings()
