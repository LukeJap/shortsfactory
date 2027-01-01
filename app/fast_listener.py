"""
Listens to a video on the graphics card: a whole episode in a minute or two.
subtitles.py uses it when it can, and the slower Whisper on the main
processor when it can't (no NVIDIA card, or the parts aren't installed).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

MODEL = "dropbox-dash/faster-whisper-large-v3-turbo"
RATE = 16000
# This model puts the border between two words a little early (measured on two
# episodes), which would clip the end of a word wherever a cut follows it.
LATE_ENDS = 0.16
BREATH = 0.05  # a smaller gap than this means two words were said in one go
LEAD_IN = 0.08
# A first listen can skip a short line, and an unwritten line looks like a pause to
# the cuts. So spots with a voice but no words are heard again. What comes back is
# often made up there, so it must be sure, or only be a laugh or a shout.
EMPTY_SPOT = 0.8
VOICE_IN_IT = 0.4
LONG_SPOT = 8.0
LONG_VOICE = 2.0
RUN_UP = 15.0
SURE = -0.6
FAIRLY_SURE = -1.05
JUST_A_SOUND = re.compile(
    r"(?i)[^a-z]*(?:(?:(?:ha|he|hee|heh|ho|hoo|ah|aah|oh|ooh|uh|ugh|ow|hey|whoa|woo|wee|whee|"
    r"yee|haw|yeah|yay|mm|hmm|hm|rawr|no)+|a+h+|o+h+|n+o+)[^a-z]*)+"
)


def listen(video: Path, language: str) -> list[dict[str, Any]]:
    """The same pieces Whisper gives: start, end, text and words. Raises when it can't."""
    _find_card_files()
    import ctranslate2
    from faster_whisper import BatchedInferencePipeline, WhisperModel
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    if not ctranslate2.get_cuda_device_count():
        raise RuntimeError("no NVIDIA graphics card was found")
    # Half the memory of full size, so it fits beside the AI that writes titles.
    model = WhisperModel(MODEL, device="cuda", compute_type="int8_float16", local_files_only=True)
    sound = _sound_of(video)
    # Not told what it wrote before, or one misheard line can repeat for minutes.
    segments = _heard(model, sound, language, condition_on_previous_text=False)
    speech = [
        (part["start"] / RATE, part["end"] / RATE)
        for part in get_speech_timestamps(sound, VadOptions(
            speech_pad_ms=0, min_silence_duration_ms=300, min_speech_duration_ms=150,
        ))
    ]
    for start, end in empty_spots(segments, speech, len(sound) / RATE, LONG_SPOT, LONG_VOICE):
        # Often a song, which it only follows when it knows the lines before.
        begin = max(0.0, start - RUN_UP)
        part = _heard(
            model, sound[int(begin * RATE):int(end * RATE)], language,
            condition_on_previous_text=True,
        )
        for segment in part:
            for each in (segment, *segment["words"]):
                each["start"] += begin
                each["end"] += begin
            if segment["start"] >= start - BREATH and segment["sure"] >= SURE:
                segments.append(segment)
        segments.sort(key=lambda segment: segment["start"])
    spots = empty_spots(segments, speech, len(sound) / RATE)
    if spots:
        again = _heard(
            BatchedInferencePipeline(model), sound, language, vad_filter=False, batch_size=8,
            clip_timestamps=[{"start": start, "end": end} for start, end in spots],
            max_new_tokens=60, no_repeat_ngram_size=5,  # a scream can go on forever
        )
        segments += [segment for segment in again if worth_keeping(segment)]
    segments.sort(key=lambda segment: segment["start"])
    segments = without_loops(segments)
    fix_times(segments, [begin for begin, _end in speech])
    return segments


def _heard(model, sound, language: str, **how) -> list[dict[str, Any]]:
    pieces, _about = model.transcribe(
        sound, language=language, beam_size=5, word_timestamps=True, **how,
    )
    return [
        {
            "start": piece.start, "end": piece.end, "text": piece.text,
            "sure": piece.avg_logprob,
            "words": [
                {"word": word.word, "start": word.start, "end": word.end,
                 "probability": word.probability}
                for word in piece.words or ()
            ],
        }
        for piece in pieces
    ]


def empty_spots(
    segments, speech, length: float, size: float = EMPTY_SPOT, needed: float = VOICE_IN_IT
) -> list[tuple[float, float]]:
    """Where a voice is heard but nothing was written down."""
    words = [word for segment in segments for word in segment["words"]]
    edges = [0.0, *(edge for word in words for edge in (word["start"], word["end"])), length]
    spots = []
    for start, end in zip(edges[::2], edges[1::2]):
        voice = sum(max(0.0, min(end, stop) - max(start, begin)) for begin, stop in speech)
        if end - start > size and voice >= needed:
            # It can take in half a minute at a time.
            pieces = int((end - start) // 30) + 1
            step = (end - start) / pieces
            spots += [(start + step * n, start + step * (n + 1)) for n in range(pieces)]
    return spots


def without_loops(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """It can get stuck on a line, or on one letter of a scream."""
    kept: list[dict[str, Any]] = []
    for segment in segments:
        said = segment["text"].strip().lower()
        if len(kept) >= 3 and all(each["text"].strip().lower() == said for each in kept[-3:]):
            continue
        kept.append(segment)
    for segment in kept:
        for each in (segment, *segment["words"]):
            key = "text" if "text" in each else "word"
            each[key] = re.sub(r"(.)\1{4,}", r"\1\1\1\1", each[key])
    return kept


def worth_keeping(segment: dict[str, Any]) -> bool:
    if segment["sure"] >= SURE:
        return True
    return segment["sure"] >= FAIRLY_SURE and bool(JUST_A_SOUND.fullmatch(segment["text"]))


def fix_times(segments: list[dict[str, Any]], speech_starts: list[float]) -> None:
    """Later word ends, and no word that starts in the silence before it."""
    words = [word for segment in segments for word in segment["words"]]
    heard = [(word["start"], word["end"]) for word in words]
    for index, word in enumerate(words):
        start, end = heard[index]
        after = heard[index + 1] if index + 1 < len(words) else None
        if after is None:
            word["end"] = end + LATE_ENDS
        elif after[0] - end >= BREATH:
            word["end"] = min(end + LATE_ENDS, after[0])
        elif word["word"].strip()[-1:] not in tuple(".,?!"):
            word["end"] = max(end, min(end + LATE_ENDS, (after[0] + after[1]) / 2))
            words[index + 1]["start"] = word["end"]

    begins = iter(sorted(speech_starts))
    begin = next(begins, None)
    for word in words:
        while begin is not None and begin <= word["start"]:
            begin = next(begins, None)
        if begin is None:
            break
        if begin < word["end"] - BREATH:
            word["start"] = max(word["start"], begin - LEAD_IN)

    for segment in segments:
        if segment["words"]:
            segment["start"] = segment["words"][0]["start"]
            segment["end"] = segment["words"][-1]["end"]


def _sound_of(video: Path):
    import numpy

    made = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(RATE),
         "-f", "f32le", "-"],
        capture_output=True,
    )
    if made.returncode or not made.stdout:
        raise RuntimeError("the sound couldn't be read: " + made.stderr.decode(errors="replace")[-300:])
    return numpy.frombuffer(made.stdout, numpy.float32)


def _find_card_files() -> None:
    """NVIDIA's files are installed beside Python's, where Windows doesn't look."""
    if not sys.platform.startswith("win"):
        return
    import importlib.util

    found = importlib.util.find_spec("nvidia")
    for place in found.submodule_search_locations if found else ():
        for folder in Path(place).glob("*/bin"):
            os.add_dll_directory(str(folder))
            os.environ["PATH"] = f"{folder};{os.environ.get('PATH', '')}"
