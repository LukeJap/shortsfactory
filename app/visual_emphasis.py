"""
Shared pure decision-logic library for the "how emphatic should this
look" question across the pipeline: the canonical LOW/PUNCHY/MAXIMUM
edit-energy tiers (ENERGY_PROFILES) that captions, smart motion, and
visual FX all read from; render_settings.json read/write helpers
(load_render_settings()/write_render_settings(), the shared settings
file most pipeline stages consult); word-level caption emphasis
classification (classify_word()); and content_rect_from_settings() for
reading back the (currently always full-canvas) visible-content
rectangle. No ffmpeg/subprocess work lives here, only functions pure
enough to unit test directly -- see tests/test_visual_emphasis.py.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from safe_io import write_text_atomic

try:
    from .canvas_config import OUTPUT_HEIGHT, OUTPUT_WIDTH
except ImportError:
    from canvas_config import OUTPUT_HEIGHT, OUTPUT_WIDTH

try:
    from .pipeline_paths import (
        RENDER_SETTINGS_PATH,
        SMART_MOTION_PLAN_PATH,
        TEMPORAL_EDIT_PLAN_PATH,
        VISUAL_EDIT_PLAN_PATH,
        VISUAL_FX_PLAN_PATH,
    )
except ImportError:
    from pipeline_paths import (
        RENDER_SETTINGS_PATH,
        SMART_MOTION_PLAN_PATH,
        TEMPORAL_EDIT_PLAN_PATH,
        VISUAL_EDIT_PLAN_PATH,
        VISUAL_FX_PLAN_PATH,
    )


ENERGY_LEVELS = {
    "LOW",
    "PUNCHY",
    "MAXIMUM",
}

DEFAULT_ENERGY = "PUNCHY"

AUTO_CUT_AGGRESSION_BY_ENERGY = {
    "LOW": 25,
    "PUNCHY": 50,
    "MAXIMUM": 75,
}

SFX_MODES = {
    "AUTO",
    "OFF",
}

DEFAULT_SFX_MODE = "AUTO"

ENERGY_PROFILES: dict[str, dict[str, Any]] = {
    "LOW": {
        "caption_emphasis_threshold": 6.5,
        "caption_impact_threshold": 9.0,
        "caption_extreme_threshold": 999.0,
        "max_motion_events": 2,
        "motion_spacing": 7.0,
        "motion_duration": 1.0,
        "motion_zoom_levels": [1.045, 1.06, 1.04],
        "emoji_max_events": 1,
        "max_filter_events": 2,
        "auto_cut_min_gap": 1.35,
        "auto_cut_keep_gap": 0.55,
        "auto_cut_min_spacing": 2.00,
        "auto_cut_max_removal_ratio": 0.15,
        "semantic_min_duration": 0.60,
        "semantic_min_words": 2,
        "semantic_min_confidence": 0.93,
        "semantic_verify_confidence": 0.93,
        "base_look": "polished",
    },
    "PUNCHY": {
        "caption_emphasis_threshold": 3.0,
        "caption_impact_threshold": 7.0,
        "caption_extreme_threshold": 11.5,
        "max_motion_events": 4,
        "motion_spacing": 4.75,
        "motion_duration": 1.2,
        "motion_zoom_levels": [1.10, 1.14, 1.09, 1.12],
        "emoji_max_events": 3,
        "max_filter_events": 4,
        "auto_cut_min_gap": 1.15,
        "auto_cut_keep_gap": 0.42,
        "auto_cut_min_spacing": 1.50,
        "auto_cut_max_removal_ratio": 0.22,
        "semantic_min_duration": 0.45,
        "semantic_min_words": 2,
        "semantic_min_confidence": 0.88,
        "semantic_verify_confidence": 0.90,
        "base_look": "viral_pop",
    },
    "MAXIMUM": {
        "caption_emphasis_threshold": 2.5,
        "caption_impact_threshold": 6.0,
        "caption_extreme_threshold": 8.5,
        "max_motion_events": 8,
        "motion_spacing": 2.35,
        "motion_duration": 1.35,
        "motion_zoom_levels": [1.12, 1.16, 1.10, 1.14, 1.18, 1.20],
        "emoji_max_events": 4,
        "max_filter_events": 7,
        "max_hero_moments": 3,
        "auto_cut_min_gap": 0.90,
        "auto_cut_keep_gap": 0.30,
        "auto_cut_min_spacing": 0.90,
        "auto_cut_max_removal_ratio": 0.35,
        "semantic_min_duration": 0.30,
        "semantic_min_words": 1,
        "semantic_min_confidence": 0.84,
        "semantic_verify_confidence": 0.86,
        "base_look": "maximum_overdrive",
    },
}

NEGATION_WORDS = {
    "never",
    "no",
    "nobody",
    "none",
    "nothing",
    "without",
}

IMPACT_WORDS = {
    "always",
    "best",
    "crazy",
    "dead",
    "died",
    "dying",
    "exactly",
    "huge",
    "insane",
    "million",
    "millions",
    "omg",
    "really",
    "worst",
}

EMPHASIS_WORDS = {
    "actually",
    "afraid",
    "angry",
    "awkward",
    "bad",
    "big",
    "but",
    "confused",
    "danger",
    "dangerous",
    "different",
    "embarrassed",
    "fake",
    "fast",
    "finally",
    "first",
    "funny",
    "good",
    "how",
    "happy",
    "important",
    "literally",
    "love",
    "money",
    "okay",
    "old",
    "only",
    "ow",
    "problem",
    "rich",
    "right",
    "sad",
    "scared",
    "secret",
    "strange",
    "surprise",
    "surprising",
    "true",
    "wait",
    "what",
    "when",
    "where",
    "who",
    "weird",
    "why",
    "wild",
    "wow",
    "wrong",
}

MONEY_WORDS = {
    "dollar",
    "dollars",
    "billion",
    "billions",
    "million",
    "millions",
    "thousand",
    "thousands",
}

COLD_WORDS = {
    "afraid",
    "cold",
    "dark",
    "dead",
    "died",
    "dying",
    "sad",
    "scared",
    "strange",
    "weird",
}

WARM_WORDS = {
    "best",
    "excited",
    "finally",
    "funny",
    "good",
    "happy",
    "love",
    "right",
    "true",
    "yes",
}

NEGATIVE_WORDS = NEGATION_WORDS | {
    "bad",
    "danger",
    "dangerous",
    "problem",
    "trouble",
    "wrong",
    "worst",
}

CHAOS_WORDS = {
    "chaos",
    "confused",
    "crazy",
    "insane",
    "omg",
    "strange",
    "surprise",
    "what",
    "why",
    "wild",
    "wow",
}

FAIL_WORDS = {
    "awkward",
    "bad",
    "embarrassed",
    "failure",
    "problem",
    "wrong",
    "worst",
}

CREEPY_WORDS = {
    "afraid",
    "cold",
    "creepy",
    "dark",
    "eerie",
    "scared",
    "strange",
    "weird",
}

HYPE_WORDS = {
    "always",
    "best",
    "excited",
    "finally",
    "good",
    "happy",
    "huge",
    "love",
    "really",
    "right",
    "true",
    "wild",
    "wow",
}

NOSTALGIA_WORDS = {
    "memory",
    "nostalgia",
    "old",
    "remember",
    "retro",
    "years",
}

REACTION_WORDS = {
    "no",
    "oh",
    "ow",
    "really",
    "wait",
    "what",
    "who",
    "wow",
    "yes",
}

NUMBER_RE = re.compile(
    r"^\$?\d[\d,]*(?:\.\d+)?(?:%|k|m|b)?$",
    re.IGNORECASE,
)

ORDINAL_RE = re.compile(
    r"^\d+(?:st|nd|rd|th)$",
    re.IGNORECASE,
)

YEAR_RE = re.compile(
    r"^(?:18|19|20)\d{2}$"
)


def normalize_energy(
    value: Any,
) -> str:

    energy = str(
        value
        or DEFAULT_ENERGY
    ).upper()

    if energy not in ENERGY_LEVELS:
        return DEFAULT_ENERGY

    return energy


def normalize_sfx_mode(
    value: Any,
) -> str:

    mode = str(
        value
        or DEFAULT_SFX_MODE
    ).upper()

    if mode not in SFX_MODES:
        return DEFAULT_SFX_MODE

    return mode


def energy_profile(
    energy: Any,
) -> dict[str, Any]:

    return ENERGY_PROFILES[
        normalize_energy(
            energy
        )
    ]


def coerce_auto_cut_aggression(value: Any) -> int:
    """Normalize the saved 0-100 AutoCut aggression setting."""

    if isinstance(value, str):
        legacy_energy = value.strip().upper()
        if legacy_energy in AUTO_CUT_AGGRESSION_BY_ENERGY:
            return AUTO_CUT_AGGRESSION_BY_ENERGY[legacy_energy]
    try:
        return min(100, max(0, int(round(float(value)))))
    except (TypeError, ValueError, OverflowError):
        return AUTO_CUT_AGGRESSION_BY_ENERGY[DEFAULT_ENERGY]


def auto_cut_aggression_from_energy(energy: Any) -> int:
    return AUTO_CUT_AGGRESSION_BY_ENERGY[normalize_energy(energy)]


def migrate_legacy_edit_preset_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Replace retired preset/toggle controls with their slider equivalents."""

    payload = dict(settings)
    legacy = str(payload.pop("edit_energy", "") or "").strip().upper()
    if legacy in AUTO_CUT_AGGRESSION_BY_ENERGY:
        migrated_value = AUTO_CUT_AGGRESSION_BY_ENERGY[legacy]
        payload.setdefault("auto_cut_aggression", migrated_value)
        payload.setdefault("visual_fx_strength", migrated_value)

    legacy_auto_cuts = payload.pop("auto_cuts_enabled", None)
    if (
        legacy_auto_cuts is not None
        and str(legacy_auto_cuts).strip().lower() in {"false", "0", ""}
    ):
        payload.setdefault("auto_cut_aggression", 0)

    legacy_filters = payload.pop("filters_enabled", None)
    if (
        legacy_filters is not None
        and str(legacy_filters).strip().lower() in {"false", "0", ""}
    ):
        payload.setdefault("fx_intensity", 0.0)

    return payload


def auto_cut_energy_for_aggression(aggression: Any) -> str:
    value = coerce_auto_cut_aggression(aggression)
    if value <= 37:
        return "LOW"
    if value <= 62:
        return "PUNCHY"
    return "MAXIMUM"


def _interpolate_auto_cut_setting(
    aggression: int,
    anchors: tuple[tuple[int, float], ...],
) -> float:
    for (left_aggression, left_value), (right_aggression, right_value) in zip(
        anchors,
        anchors[1:],
    ):
        if aggression <= right_aggression:
            ratio = (aggression - left_aggression) / max(
                1,
                right_aggression - left_aggression,
            )
            return left_value + ((right_value - left_value) * ratio)
    return anchors[-1][1]


def auto_cut_aggression_settings(aggression: Any) -> dict[str, float | int]:
    """Interpolate existing AutoCut settings, with bounded 100% headroom."""

    value = coerce_auto_cut_aggression(aggression)
    return {
        "auto_cut_min_gap": _interpolate_auto_cut_setting(
            value,
            ((0, 1.35), (25, 1.35), (50, 1.15), (75, 0.90), (100, 0.65)),
        ),
        "auto_cut_keep_gap": _interpolate_auto_cut_setting(
            value,
            ((0, 0.55), (25, 0.55), (50, 0.42), (75, 0.30), (100, 0.18)),
        ),
        "auto_cut_min_spacing": _interpolate_auto_cut_setting(
            value,
            ((0, 2.00), (25, 2.00), (50, 1.50), (75, 0.90), (100, 0.65)),
        ),
        "auto_cut_max_removal_ratio": _interpolate_auto_cut_setting(
            value,
            ((0, 0.0), (25, 0.15), (50, 0.22), (75, 0.35), (100, 0.45)),
        ),
        "semantic_min_duration": _interpolate_auto_cut_setting(
            value,
            ((0, 0.60), (25, 0.60), (50, 0.45), (75, 0.30), (100, 0.20)),
        ),
        "semantic_min_words": int(
            round(
                _interpolate_auto_cut_setting(
                    value,
                    ((0, 2.0), (25, 2.0), (50, 2.0), (75, 1.0), (100, 1.0)),
                )
            )
        ),
        "semantic_min_confidence": _interpolate_auto_cut_setting(
            value,
            ((0, 0.93), (25, 0.93), (50, 0.88), (75, 0.84), (100, 0.78)),
        ),
        "semantic_verify_confidence": _interpolate_auto_cut_setting(
            value,
            ((0, 0.93), (25, 0.93), (50, 0.90), (75, 0.86), (100, 0.80)),
        ),
    }


def auto_cut_profile(aggression: Any) -> dict[str, Any]:
    """Return the existing cut profile adjusted only by AutoCut aggression."""

    value = coerce_auto_cut_aggression(aggression)
    profile = dict(energy_profile(auto_cut_energy_for_aggression(value)))
    profile.update(auto_cut_aggression_settings(value))
    return profile


def read_json(
    path: Path,
) -> dict[str, Any]:

    try:
        data = json.loads(
            path.read_text(
                encoding="utf-8",
            )
        )
    except (
        OSError,
        json.JSONDecodeError,
    ):
        return {}

    return (
        data
        if isinstance(
            data,
            dict,
        )
        else {}
    )


def load_render_settings() -> dict[str, Any]:

    settings = migrate_legacy_edit_preset_settings(read_json(RENDER_SETTINGS_PATH))

    settings["sfx_mode"] = normalize_sfx_mode(
        settings.get(
            "sfx_mode",
            DEFAULT_SFX_MODE,
        )
    )

    return settings


def write_render_settings(
    settings: dict[str, Any],
) -> None:

    payload = migrate_legacy_edit_preset_settings(settings)

    payload["sfx_mode"] = normalize_sfx_mode(
        payload.get(
            "sfx_mode",
            DEFAULT_SFX_MODE,
        )
    )

    RENDER_SETTINGS_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    write_text_atomic(
        RENDER_SETTINGS_PATH,
        json.dumps(
            payload,
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
    )


def content_rect_from_settings(
    settings: dict[str, Any],
) -> tuple[int, int, int, int]:
    """
    render_base_video() (app/render.py) crops to fill the 1080x1920 canvas
    by default (no letterboxing), and persists the content rect (currently
    always the full canvas) into render_settings.json. This helper exists
    so stages that draw/zoom/position relative to the video read that
    persisted rect instead of assuming the raw canvas size -- if
    letterboxing is ever reintroduced, those stages need no changes. Falls
    back to the full canvas if the fields are absent, e.g. an older
    render_settings.json from before this existed.
    """

    return (
        int(
            settings.get(
                "content_x",
                0,
            )
        ),
        int(
            settings.get(
                "content_y",
                0,
            )
        ),
        int(
            settings.get(
                "content_width",
                OUTPUT_WIDTH,
            )
        ),
        int(
            settings.get(
                "content_height",
                OUTPUT_HEIGHT,
            )
        ),
    )


def clean_word(
    value: str,
) -> str:

    return re.sub(
        r"[^a-zA-Z0-9'$%.,]",
        "",
        value,
    ).lower()


def word_text(
    word: dict[str, Any] | str,
) -> str:

    if isinstance(
        word,
        dict,
    ):
        return str(
            word.get(
                "word",
                "",
            )
            or ""
        ).strip()

    return str(
        word
        or ""
    ).strip()


def numberish(
    cleaned: str,
) -> bool:

    value = cleaned.replace(
        ",",
        "",
    )

    return bool(
        NUMBER_RE.fullmatch(
            value
        )
        or ORDINAL_RE.fullmatch(
            value
        )
        or YEAR_RE.fullmatch(
            value
        )
    )


def semantic_accent(
    cleaned_alpha: str,
    category: str,
) -> str:

    if category in {
        "money",
        "number",
    }:
        return "green"

    if cleaned_alpha in COLD_WORDS:
        return "cold"

    if cleaned_alpha in WARM_WORDS:
        return "warm"

    if cleaned_alpha in CHAOS_WORDS:
        return "magenta"

    if cleaned_alpha in NEGATIVE_WORDS:
        return "danger"

    return "bone"


def semantic_recipe(
    word: dict[str, Any] | str,
    classification: dict[str, Any] | None = None,
) -> str:

    raw = word_text(
        word
    )
    cleaned = clean_word(
        raw
    )
    cleaned_alpha = re.sub(
        r"[^a-zA-Z']",
        "",
        cleaned,
    )

    if classification is None:
        classification = classify_word(
            word
        )

    category = str(
        classification.get(
            "category",
            "speech",
        )
    )

    if category in {
        "money",
        "number",
    }:
        return "money"

    if cleaned_alpha in CHAOS_WORDS:
        return "wtf_chaos"

    if cleaned_alpha in FAIL_WORDS:
        return "fail_awkward"

    if cleaned_alpha in CREEPY_WORDS:
        return "creepy_cold"

    if cleaned_alpha in NEGATIVE_WORDS:
        return "doom_negative"

    if cleaned_alpha in HYPE_WORDS:
        return "hype_win"

    if cleaned_alpha in NOSTALGIA_WORDS:
        return "nostalgia_memory"

    if cleaned_alpha in REACTION_WORDS:
        return "reaction"

    return "speech_emphasis"


def recipe_base_intensity(
    recipe: str,
) -> float:

    return {
        "wtf_chaos": 0.98,
        "money": 0.88,
        "doom_negative": 0.76,
        "hype_win": 0.82,
        "fail_awkward": 0.78,
        "creepy_cold": 0.70,
        "nostalgia_memory": 0.62,
        "reaction": 0.86,
        "speech_emphasis": 0.58,
    }.get(
        recipe,
        0.55,
    )


def word_time(
    word: dict[str, Any],
) -> tuple[float, float] | None:

    try:
        start = float(
            word.get(
                "start",
                0.0,
            )
            or 0.0
        )
        end = float(
            word.get(
                "end",
                start,
            )
            or start
        )
    except (
        TypeError,
        ValueError,
    ):
        return None

    if end <= start:
        end = start + 0.16

    return (
        start,
        end,
    )


def structural_intensity(
    time_seconds: float,
    duration: float,
) -> tuple[str, float]:

    if duration <= 0:
        return (
            "unknown",
            0.65,
        )

    progress = max(
        0.0,
        min(
            1.0,
            time_seconds
            / duration,
        ),
    )

    if progress < 0.13:
        return (
            "hook",
            0.94,
        )

    if progress < 0.38:
        return (
            "setup",
            0.62,
        )

    if progress < 0.68:
        return (
            "build",
            0.78,
        )

    if progress < 0.86:
        return (
            "payoff",
            0.96,
        )

    return (
        "ending",
        0.86,
    )


def intensity_for_moment(
    start: float,
    duration: float,
    classification: dict[str, Any],
    recipe: str,
    energy: Any = DEFAULT_ENERGY,
) -> dict[str, Any]:

    energy = normalize_energy(
        energy
    )
    region, region_intensity = structural_intensity(
        start,
        duration,
    )
    score = float(
        classification.get(
            "score",
            0.0,
        )
        or 0.0
    )
    score_intensity = min(
        1.0,
        score
        / 10.0,
    )
    recipe_intensity = recipe_base_intensity(
        recipe
    )

    blended = (
        region_intensity
        * 0.38
        + recipe_intensity
        * 0.34
        + score_intensity
        * 0.28
    )

    if energy == "LOW":
        blended *= 0.62
    elif energy == "PUNCHY":
        blended *= 0.82
    else:
        blended = min(
            1.0,
            blended
            + 0.08,
        )

    return {
        "region": region,
        "intensity": round(
            max(
                0.0,
                min(
                    1.0,
                    blended,
                ),
            ),
            3,
        ),
        "region_intensity": round(
            region_intensity,
            3,
        ),
        "recipe_intensity": round(
            recipe_intensity,
            3,
        ),
    }


def build_intensity_curve(
    duration: float,
    moments: list[dict[str, Any]],
) -> list[dict[str, Any]]:

    if duration <= 0:
        return []

    raw_segments = [
        (
            "hook",
            0.0,
            min(
                duration,
                duration
                * 0.13,
            ),
            0.94,
        ),
        (
            "setup",
            duration
            * 0.13,
            duration
            * 0.38,
            0.62,
        ),
        (
            "build",
            duration
            * 0.38,
            duration
            * 0.68,
            0.78,
        ),
        (
            "payoff",
            duration
            * 0.68,
            duration
            * 0.86,
            0.96,
        ),
        (
            "ending",
            duration
            * 0.86,
            duration,
            0.86,
        ),
    ]

    curve = []
    for label, start, end, base in raw_segments:
        if end <= start:
            continue

        local_moments = [
            moment
            for moment in moments
            if start
            <= float(
                moment.get(
                    "start",
                    0.0,
                )
            )
            < end
        ]
        bump = 0.0
        if local_moments:
            bump = min(
                0.12,
                0.03
                * len(
                    local_moments
                ),
            )

        curve.append(
            {
                "region": label,
                "start": round(
                    start,
                    3,
                ),
                "end": round(
                    end,
                    3,
                ),
                "intensity": round(
                    min(
                        1.0,
                        base
                        + bump,
                    ),
                    3,
                ),
                "moment_count": len(
                    local_moments
                ),
            }
        )

    return curve


def classify_word(
    word: dict[str, Any] | str,
    energy: Any = DEFAULT_ENERGY,
) -> dict[str, Any]:

    raw = word_text(
        word
    )

    cleaned = clean_word(
        raw
    )

    cleaned_alpha = re.sub(
        r"[^a-zA-Z']",
        "",
        cleaned,
    )

    score = 0.0
    category = "speech"
    reasons: list[str] = []

    if not cleaned:
        return {
            "level": "NORMAL",
            "score": 0.0,
            "category": category,
            "accent": "none",
            "reason": "",
        }

    if numberish(
        cleaned
    ):
        score += 7.5
        category = "number"
        reasons.append(
            "number"
        )

    if cleaned.startswith(
        "$"
    ) or cleaned_alpha in MONEY_WORDS:
        score += 7.0
        category = "money"
        reasons.append(
            "money"
        )

    if cleaned_alpha in NEGATION_WORDS:
        score += 7.0
        category = "negation"
        reasons.append(
            "negation"
        )

    if cleaned_alpha in IMPACT_WORDS:
        score += 5.0
        reasons.append(
            "impact_word"
        )

    if cleaned_alpha in EMPHASIS_WORDS:
        score += 3.0
        reasons.append(
            "emphasis_word"
        )

    if raw.endswith(
        "!"
    ):
        score += 3.0
        reasons.append(
            "exclamation"
        )

    if raw.endswith(
        "?"
    ):
        score += 2.0
        reasons.append(
            "question"
        )

    if (
        len(
            cleaned_alpha
        )
        >= 8
        and cleaned_alpha
        not in EMPHASIS_WORDS
        and cleaned_alpha
        not in IMPACT_WORDS
    ):
        score += 1.0
        reasons.append(
            "long_word"
        )

    profile = energy_profile(
        energy
    )

    if score >= float(
        profile[
            "caption_extreme_threshold"
        ]
    ):
        level = "EXTREME"
    elif score >= float(
        profile[
            "caption_impact_threshold"
        ]
    ):
        level = "IMPACT"
    elif score >= float(
        profile[
            "caption_emphasis_threshold"
        ]
    ):
        level = "EMPHASIS"
    else:
        level = "NORMAL"

    return {
        "level": level,
        "score": round(
            score,
            3,
        ),
        "category": category,
        "accent": semantic_accent(
            cleaned_alpha,
            category,
        )
        if level != "NORMAL"
        else "none",
        "reason": "+".join(
            reasons
        ),
    }


def priority_for_event_type(
    event_type: str,
) -> int:

    return {
        "scene_cut": 100,
        "temporal": 82,
        "camera": 70,
        "graphic": 60,
        "caption_emphasis": 45,
        "filter": 35,
        "emoji": 25,
    }.get(
        event_type,
        10,
    )


def event_start(
    event: dict[str, Any],
) -> float:

    try:
        return float(
            event.get(
                "start",
                0.0,
            )
            or 0.0
        )
    except (
        TypeError,
        ValueError,
    ):
        return 0.0


def mark_collisions(
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:

    stack_counts: dict[str, int] = {}
    for event in events:
        stack_id = str(
            event.get(
                "stack_id",
                "",
            )
            or ""
        )

        if stack_id:
            stack_counts[stack_id] = stack_counts.get(
                stack_id,
                0,
            ) + 1

    for event in events:
        event["priority"] = priority_for_event_type(
            str(
                event.get(
                    "type",
                    "",
                )
            )
        )
        stack_id = str(
            event.get(
                "stack_id",
                "",
            )
            or ""
        )
        if stack_id and stack_counts.get(
            stack_id,
            0,
        ) > 1:
            event["stack_size"] = stack_counts[
                stack_id
            ]
            event["collision_note"] = (
                "coordinated_semantic_stack"
            )

    for index, event in enumerate(
        events
    ):
        start = event_start(
            event
        )
        priority = int(
            event.get(
                "priority",
                0,
            )
        )

        for other_index, other in enumerate(
            events
        ):
            if index == other_index:
                continue

            if (
                event.get(
                    "stack_id",
                    "",
                )
                and event.get(
                    "stack_id",
                    "",
                )
                == other.get(
                    "stack_id",
                    "",
                )
            ):
                continue

            if abs(
                start
                - event_start(
                    other
                )
            ) > 0.35:
                continue

            other_priority = int(
                other.get(
                    "priority",
                    0,
                )
            )

            if other_priority <= priority:
                continue

            if event.get(
                "collision_note",
                "",
            ) == "coordinated_semantic_stack":
                continue

            if event.get(
                "type"
            ) == "caption_emphasis":
                event["collision_note"] = (
                    "coexists_with_higher_priority_event"
                )
            else:
                event["collision_note"] = (
                    "lower_priority_near_"
                    + str(
                        other.get(
                            "type",
                            "event",
                        )
                    )
                )
            break

    return events


def load_temporal_events() -> list[dict[str, Any]]:

    data = read_json(
        TEMPORAL_EDIT_PLAN_PATH
    )

    raw_events = data.get(
        "events",
        [],
    )

    if not isinstance(
        raw_events,
        list,
    ):
        return []

    events = []

    for event in raw_events:
        if not isinstance(
            event,
            dict,
        ):
            continue

        start = event.get(
            "output_start",
            event.get(
                "start",
                0.0,
            ),
        )
        end = event.get(
            "output_end",
            event.get(
                "end",
                start,
            ),
        )

        events.append(
            {
                "type": "temporal",
                "start": start,
                "end": end,
                "treatment": event.get(
                    "type",
                    "temporal",
                ),
                "trigger": event.get(
                    "trigger_word",
                    "",
                ),
                "reason": event.get(
                    "reason",
                    "",
                ),
                "recipe": event.get(
                    "recipe",
                    "",
                ),
                "intensity": event.get(
                    "intensity",
                    0.0,
                ),
                "speed": event.get(
                    "speed",
                    0.0,
                ),
                "duration_before": event.get(
                    "duration_before",
                    0.0,
                ),
                "duration_after": event.get(
                    "duration_after",
                    0.0,
                ),
                "source_start": event.get(
                    "source_start",
                    event.get(
                        "anchor",
                        0.0,
                    ),
                ),
                "source_end": event.get(
                    "source_end",
                    event.get(
                        "anchor",
                        0.0,
                    ),
                ),
                "audio_behavior": event.get(
                    "audio_behavior",
                    "",
                ),
                "dialogue_protection": event.get(
                    "dialogue_protection",
                    "",
                ),
                "temporal_event_id": event.get(
                    "id",
                    "",
                ),
            }
        )

    return events


def load_motion_events() -> list[dict[str, Any]]:

    data = read_json(
        SMART_MOTION_PLAN_PATH
    )

    events = data.get(
        "events",
        [],
    )

    if not isinstance(
        events,
        list,
    ):
        return []

    return [
        {
            "type": "camera",
            "start": event.get(
                "start",
                0.0,
            ),
            "end": event.get(
                "end",
                event.get(
                    "start",
                    0.0,
                ),
            ),
            "treatment": "smart_motion",
            "trigger": event.get(
                "trigger_word",
                "",
            ),
            "zoom": event.get(
                "zoom",
                1.0,
            ),
            "reason": event.get(
                "reason",
                "",
            ),
        }
        for event in events
    ]


def load_visual_fx_events() -> list[dict[str, Any]]:

    data = read_json(
        VISUAL_FX_PLAN_PATH
    )

    raw_events = data.get(
        "events",
        [],
    )

    if not isinstance(
        raw_events,
        list,
    ):
        return []

    events = []

    for event in raw_events:
        if not isinstance(
            event,
            dict,
        ):
            continue

        event_type = str(
            event.get(
                "type",
                "filter",
            )
        )

        if event_type not in {
            "filter",
            "graphic",
        }:
            event_type = "filter"

        events.append(
            {
                "type": event_type,
                "start": event.get(
                    "start",
                    0.0,
                ),
                "end": event.get(
                    "end",
                    event.get(
                        "start",
                        0.0,
                    ),
                ),
                "treatment": event.get(
                    "effect",
                    event.get(
                        "treatment",
                        "",
                    ),
                ),
                "trigger": event.get(
                    "trigger_word",
                    event.get(
                        "trigger",
                        "",
                    ),
                ),
                "reason": event.get(
                    "reason",
                    "",
                ),
                "recipe": event.get(
                    "recipe",
                    "",
                ),
                "region": event.get(
                    "region",
                    "",
                ),
                "intensity": event.get(
                    "intensity",
                    0.0,
                ),
                "stack_id": event.get(
                    "stack_id",
                    "",
                ),
                "hero": event.get(
                    "hero",
                    False,
                ),
                "coordinated_stack": event.get(
                    "coordinated_stack",
                    False,
                ),
                "text": event.get(
                    "text",
                    "",
                ),
            }
        )

    return events


def build_visual_edit_plan(
    settings: dict[str, Any],
    caption_events: list[dict[str, Any]],
    emoji_events: list[dict[str, Any]],
) -> dict[str, Any]:

    energy = normalize_energy(
        settings.get(
            "edit_energy",
            DEFAULT_ENERGY,
        )
    )

    events: list[dict[str, Any]] = []
    events.extend(
        caption_events
    )
    events.extend(
        {
            "type": "emoji",
            "start": event.get(
                "start",
                0.0,
            ),
            "end": event.get(
                "end",
                event.get(
                    "start",
                    0.0,
                ),
            ),
            "treatment": event.get(
                "emoji",
                "",
            ),
            "trigger": event.get(
                "matched_word",
                "",
            ),
            "asset_path": event.get(
                "asset_path",
                "",
            ),
        }
        for event in emoji_events
    )
    events.extend(
        load_motion_events()
    )
    events.extend(
        load_temporal_events()
    )
    events.extend(
        load_visual_fx_events()
    )

    visual_fx_plan = read_json(
        VISUAL_FX_PLAN_PATH
    )
    temporal_plan = read_json(
        TEMPORAL_EDIT_PLAN_PATH
    )
    intensity_curve = visual_fx_plan.get(
        "intensity_curve",
        [],
    )
    hero_moments = visual_fx_plan.get(
        "hero_moments",
        [],
    )
    semantic_recipe_counts = visual_fx_plan.get(
        "semantic_recipe_counts",
        {},
    )

    events.sort(
        key=lambda event: (
            event_start(
                event
            ),
            -priority_for_event_type(
                str(
                    event.get(
                        "type",
                        "",
                    )
                )
            ),
        )
    )

    events = mark_collisions(
        events
    )

    return {
        "version": 1,
        "edit_energy": energy,
        "settings": {
            "edit_energy": energy,
        },
        "intensity_model": visual_fx_plan.get(
            "intensity_model",
            "",
        ),
        "intensity_curve": (
            intensity_curve
            if isinstance(
                intensity_curve,
                list,
            )
            else []
        ),
        "semantic_recipe_counts": (
            semantic_recipe_counts
            if isinstance(
                semantic_recipe_counts,
                dict,
            )
            else {}
        ),
        "hero_moments": (
            hero_moments
            if isinstance(
                hero_moments,
                list,
            )
            else []
        ),
        "temporal_edit": {
            "applied": bool(
                temporal_plan.get(
                    "applied",
                    False,
                )
            ),
            "source_duration_seconds": temporal_plan.get(
                "source_duration_seconds",
                0.0,
            ),
            "estimated_final_duration_seconds": temporal_plan.get(
                "estimated_final_duration_seconds",
                0.0,
            ),
            "duration_delta_seconds": temporal_plan.get(
                "duration_delta_seconds",
                0.0,
            ),
            "event_count": temporal_plan.get(
                "event_count",
                0,
            ),
            "time_mapping": temporal_plan.get(
                "time_mapping",
                [],
            ),
        },
        "event_count": len(
            events
        ),
        "events": events,
    }


def write_visual_edit_plan(
    plan: dict[str, Any],
) -> None:

    VISUAL_EDIT_PLAN_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    write_text_atomic(
        VISUAL_EDIT_PLAN_PATH,
        json.dumps(
            plan,
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
    )
