# Brief — Round 6: close the term-guard hole, make deletion permanent

Round 5 established the emoji blocklist is enforced correctly (log evidence
from actual ffmpeg asset paths beat a frame-level visual ID, which was wrong).
Three items remain, one of which is more serious than anything in round 5.

---

## 1. The term guard covers captions but not titles  *(do this first)*

`caption_term_guard.py` checks caption cues before burn-in. Good. But round
5's own investigation found two things that together leave a hole:

- `analyze.py`'s ranking and titling prompts read the **cached full-episode
  transcript**, which still contains the mistranscription.
- `transcript_corrections.json` only ever patches `output/subtitles.json`.
  It never touches that cache. So the cache exposure does not close by
  correcting captions.

A generated title is burned on screen as the persistent title *and* becomes
the uploaded video's title and metadata. That is a worse surface than a
caption: it is the thing YouTube indexes and a viewer sees before pressing
play.

Extend the guard to every user-visible text field the pipeline produces,
checked at the point it is finalized, not at the point it is displayed:

- generated titles and hooks (`analyze.py`, before a title is accepted)
- the persistent title written into `editor_asset_plan.json`
- the output filename, which is derived from the title
- descriptions and pinned comments, when Phase B builds them

Same behaviour as the caption guard: stop, name the clip and field, never
echo the matched term, detail to the incident file. Reuse the existing module
rather than writing a second checker — one list, one code path.

Also make the title path reject and regenerate rather than only halting where
that is cheap: a blocked title on candidate N should cost that candidate, not
the run. This is the "degrade, never abort" rule, and it applies to titling in
a way it does not to a burned caption.

---

## 2. Make deletion permanent

Luke's request was that retired emoji be "deleted from the folder and
everything." Round 5 skipped the download enforcement point on the grounds
that the list was not being violated — but that answers a different question.
Today, deleting `assets/emoji/1f62e.png` does nothing: `download_emoji()`
re-fetches it from the Twemoji CDN on the next render.

Add it:

- `download_emoji()` returns `None` for a blocked codepoint without making a
  network call.
- `resolve_event_asset()` treats that as no-asset and moves on.
- Comment it explicitly: *this is what makes deleting a cached PNG permanent;
  without it, deletion is cosmetic.* This has been explained three times now.

Then delete the 20 retired PNGs and confirm a fresh render does not recreate
them. That confirmation is the deliverable — not the code change.

---

## 3. The blocklist is under-inclusive, and picking codepoints in Explorer is
the wrong workflow

`1f632` (astonished) is not on the list; `1f62e` (open mouth) is. They look
nearly identical at 175px. Luke pointed at `1f632` and said he wants it gone,
which means the list is incomplete rather than broken — and it will stay
incomplete as long as retiring an emoji means matching thumbnails to hex
filenames in a file browser.

Build the review surface instead:

- A small script that reads a batch's clip logs, collects every emoji asset
  the pipeline actually used, and writes a contact sheet: the rendered image,
  its codepoint or asset stem, and how many times it appeared across the
  batch.
- Luke marks the ones to retire; the marked identities append to the
  blocklist file.

This turns "which of these do I not want" into a question he can answer by
looking, and it naturally catches look-alike pairs because they appear side by
side. It also documents what the pipeline is actually reaching for, which no
current artifact shows.

Keep it a tool, not a GUI feature.

---

## 4. Still open, unchanged

- **§3 from round 5 — effects during silence.** Not started, correctly
  deferred for lack of frame-level evidence. Next round, with a frame from
  the clip that has the 12-second gap.
- **§5.2 — corrections not bound to an episode**, plus the missing
  source/selection validation in `apply_transcript_corrections.py`. Its own
  pass, as round 5 recommended.
- **The 3-character content-word floor** in the title grounding matcher
  ("sea"). A stopword list is the better test than a length floor.
- **§6 — the "Make 10 Clips" button.** Still gated behind the above.

---

## Test

- Inject a term into a title (not a caption) and confirm the run stops or the
  candidate is rejected, with the clip and field named and the term absent
  from stdout.
- Delete all 20 retired PNGs, run a 3-clip batch, confirm none reappear in
  `assets/emoji/`.
- Contact sheet generated from that batch, with counts.
- The single end-to-end run round 5 flagged as never done: one 3-clip batch
  where title, emoji and guard are all verified together rather than
  individually.
