# recap_intelligence

Works out what an episode is about and writes the Recap's script. Start with
`pipeline.py`, which runs the steps in order.

1. `identity.py` works out which episode it is.
2. `providers.py` and `research.py` look up what is known about it.
3. `source.py` finds the story in the episode itself.
4. `writer.py` writes the script and checks every line against the episode.

The instructions the AI gets are in `prompts/recap_*.md`. The finished script goes
to `recap_media/`, which turns it into a video.
