# recap_media

Turns a Recap script into a video. Start with `sequence.py`, which decides what is
on screen when, and `render.py`, which makes the video.

- `voiceover.py` and `orpheus_provider.py` record the narrator.
- `caption_alignment.py` and `combined_captions.py` time the captions.
- `audio_mix.py` turns the episode down while the narrator talks.
- `effects.py` adds the effects, sounds and emoji.
- `portrait_framing.py` fits the picture to a vertical screen.
- `freshness.py` tells you which step to run again after a change.

Watch out for two kinds of time: before and after the Recap's speed is applied.
`timeline.py` converts between them.
