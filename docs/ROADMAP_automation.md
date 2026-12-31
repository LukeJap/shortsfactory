# ShortsFactory — automation roadmap

Goal, as stated: drop in an episode, get a batch of finished Shorts with titles,
descriptions and pinned comments, uploaded to YouTube and scheduled six hours
apart, with no manual step in between.

Most of that is buildable on what already exists. Two things change the design,
and one part of the goal needs restating before anything is built on it.

---

## The part I can't build as described

> "set the strength that is proven to get past copyright and have ShortsFactory
> use that exact strength every time"

There is no such strength setting, and a feature built on the belief that there
is would be actively harmful to the channel.

Content ID matches an audio and video *fingerprint* of the source. It is
specifically engineered to survive the transformations a filter/speed/pitch dial
produces — that is the problem it was built to solve. Speeding a clip up, shifting
pitch, cropping to 9:16 and grading it does not remove the fingerprint. Any
setting that appeared to work would also be a moving target, since matching is
updated continuously; a value that passed last month tells you nothing about next
month.

There is also a difference in kind between *transformation* and *evasion*.
Deliberately tuning output to defeat detection is a Terms of Service problem, and
the downside is not a copyright strike on one video — it is the channel. That is
a bad trade for an asset you are trying to build.

What actually holds up is transformation that changes the work's purpose, which
is exactly what AI Recap already does: original narration carrying the story,
source footage used as evidence for a point the narrator is making, heavy
compression, authored structure. That direction is both the more defensible one
and the better product. It is worth more investment than the filter dial.

I am not a lawyer and this is not legal advice. If the channel is going to be a
real revenue source, an hour with a media lawyer is cheaper than losing it.

### What can be built instead, serving the same underlying want

1. **A locked editing profile.** One saved JSON — filter intensity, FX strength,
   AutoCut aggression, speed, pitch, caption style, music bed, emoji density —
   applied identically to every clip in every batch. Reproducible house style,
   which is a good product feature regardless of why you want it, and the thing
   you actually asked for minus the claim attached to it.
2. **An outcome log.** Every upload records its profile, and later its actual
   result: claimed / not claimed / monetization state. Over 50 uploads that is
   real data about what happens to your content, which beats a number someone
   asserted on a forum. Honest measurement, not a guarantee.

---

## Limits on uploading (checked on Google's own pages, December 30, 2026)

Earlier versions of this file said about 6 uploads a day, and private videos
only until Google audits the project. Neither is true any more:

- **100 uploads a day by default.** Uploads now have an allowance of their own.
- **No audit needed to publish.** Since November 2, 2026, videos uploaded by a
  project Google hasn't audited are no longer locked to private.
- A title can be 100 characters, a description 5,000.
- No way to pin a comment was found in the API, so pinning stays a click by hand.

Pages: developers.google.com/youtube/v3/revision_history,
/determine_quota_cost and /docs/videos.

## Scheduling is YouTube's job, not yours

Upload with `privacyStatus: "private"` plus `status.publishAt` set to an RFC3339
timestamp, and YouTube publishes it at that moment on its own.

This is better than it sounds for your setup: you do not need a scheduler running
every six hours, and your PC does not need to be awake when each video goes live.
One batch run uploads four videos with `publishAt` at +6h, +12h, +18h, +24h, and
the machine can then sleep. No drafts, no manual step in Studio.

OAuth scopes: `youtube.upload`, and `youtube.readonly` to show which channel it
is and whether a video was refused. The sign-in is kept locked to this Windows
account (`app/secret_box.py`).

---

## Recap shape and publishing cadence (decided 2026-09-21)

**Three self-contained beat recaps per episode**, not a three-part serial. Each
covers a different beat of the episode with its own hook and its own payoff, and
works for a viewer who has seen neither of the others. The Shorts feed is
discovery-first, so arriving cold is the normal case, not the edge case — and
average % viewed is a ranking signal, which a deliberately unresolved ending
fights directly.

Connect them by identity, not dependency: same voice, same look, and a line in
the pinned comment pointing at the others. A soft tease at the end of a recap is
fine ("and that's not even the worst thing that happens to him") as long as
nothing is withheld that the viewer needed.

Checked against real data: all three thirds of the test episode yield usable
material (mean scores 71.0 / 66.3 / 64.0 across the task 10 run), so the choice
is about narrative structure and distribution, not about raw material.

### Upload once, publish apart

`videos.insert` and go-live are decoupled. One batch run uploads all three beats
as `privacyStatus: private` with `status.publishAt` timestamps; YouTube publishes
them on schedule with the machine off.

Never publish an episode's beats simultaneously — they compete for the same
audience segment in the initial algorithmic test.

### Cadence: 8 hours

| spacing | videos/day | episodes/day |
|---|---|---|
| 6h | 4.0 | 1.33 |
| **8h** | **3.0** | **1.00** |
| 12h | 2.0 | 0.67 |

8h covers exactly 24 hours with three videos: one episode per day, one batch run. The original 6h target assumed one recap per
episode; three beats changes the arithmetic.

### Queue rules

1. Publish an episode's beats in descending score order. The first slot gets the
   freshest test — spend it on the strongest beat. Self-contained recaps make
   narrative order irrelevant.
2. Once 2-3 episodes are buffered, interleave: never publish two beats from the
   same source within 24h. Cheap to design in now, awkward to retrofit.
3. `recap_mode` lives on the editing profile — `whole_episode | beats | thirds` —
   so the serial format stays testable rather than being argued about. Two weeks
   of each, compared on average % viewed and channel-page visits, settles it with
   data about this audience rather than anyone's intuition.

## Build order

Each phase is useful on its own and testable before the next starts.

### Phase A — batch pipeline, no upload

One episode in, N finished MP4s out, plus a metadata JSON per clip. This is
mostly orchestration over parts that already work: clip discovery already returns
10 scored, titled candidates; the editor pipeline already renders.

New: an `EditingProfile` dataclass persisted to JSON, a batch runner that loops
clips through render with that profile, and an output folder per episode. No GUI
work — a CLI entry point is the right surface, and it makes the whole thing
scriptable.

The one real design question: today every automated decision becomes editable
editor state, and a human approves it. Batch mode has no human. Keep writing that
state to disk — it is what lets you open any clip afterwards and see what was
decided — but stop requiring anyone to look at it.

### Phase B — titles, descriptions and a comment to pin (done, December 2026)

Every finished Short and Recap gets a text file beside it with a title, a
description, a comment to pin and a few other titles. "Ready to post" in the top
bar shows them, ready to read, change and copy.

The AI on this PC often mixes up who did what. So a Short's title is a line
really said in the clip, and the AI's own titles are only offered as others.
Lines with a word that may have been misheard are used last.
Anything it writes that isn't in the clip is thrown away.

An episode's transcript can be pasted in once (**Transcripts** in "Ready to post").
Titles then come from the AI first, because it knows who did what. Gemma 4 writes them.

Code: `app/post_words.py` (the words), `app/post_file.py` (the files),
`app/episode_transcript.py` (the transcript).

### Phase C — uploader (built December 2026, not yet tried on the real YouTube)

The "Upload to YouTube" window: pick videos, a first time and the hours between
them. Left out on purpose: tags, thumbnails, commenting, changing or deleting
what is there, and choosing which episode's videos to mix. The words sent are in
the text file beside each video.

### Phase D — the loop

A scheduled task that runs the whole chain on any new file dropped in a watch
folder. Everything above is already headless by then, so this is the small part.

---

## What this does not change

The Recap blockers from the original handoff are still open and still the larger
body of work: stale narration in the editor, dropped narration words, source
caption remapping, SFX and emoji lane population, live music parity. Automating a
pipeline whose Recap mode still plays stale audio would just produce broken
videos faster.

Clip discovery is nearly done. I would finish task 10, then go back to Recap
correctness, then build Phase A on a pipeline that is actually trustworthy.
