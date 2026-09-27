# Task 17 — titles and hooks that quote the clip

`app/analyze.py`. Small, and it decides whether batch output is postable without
manual retitling.

## Found in the first real batch

`batches/test_run/batch.json`, 3 clips, all rendered successfully:

| # | score | title | hook |
|---|---|---|---|
| 1 | **82** | `Hey, honey partner, would you like a` | A free sample turns into a shocking insult. |
| 2 | 77 | Money Sinks to the Ocean Floor | `You want a refund` |
| 3 | 55 | Feud forgotten for a taste sensation | A peanut butter and jam sandwich brings unlikely allies together. |

Verified against the episode transcript:

- **Clip 1's title is a verbatim transcript quote, truncated mid-sentence.** It
  is also the best-scoring clip in the batch — the one most likely to be posted.
- **Clip 2's hook is a verbatim transcript quote** and should have been rejected
  by the task 4 substring guard.

Clip 3 is what the system should produce every time: an original title and an
original hook.

## Defect 1 — the title fallback emits transcript quotes

Task 5 removed the quote-producing fallback for **hooks** and deliberately left
the title fallback alone, because that brief only covered hooks. That decision
was correct at the time and has now come due: when the model's title is rejected,
`grounded_title_from_text(window.text)` returns a 7-word transcript excerpt,
which is how "Hey, honey partner, would you like a" reached a finished MP4.

A truncated line of dialogue is not a title. Options, in order of preference:

1. **Retry the titling call once for that clip alone**, the same way task 4
   retries rejected hooks. One extra short call for one clip is cheap.
2. If the retry also fails, **derive from the accepted hook** — clip 1's hook
   ("A free sample turns into a shocking insult.") would make a serviceable
   title.
3. Only if both fail, fall back to something explicitly generic and obviously
   placeholder, so it is visibly wrong rather than quietly wrong.

Never emit a mid-sentence transcript fragment as a title.

## Defect 2 — the hook guard leaks

Task 4 added: reject a hook whose normalized text appears as a substring of its
clip's transcript. "You want a refund" is in the transcript verbatim, so the
guard did not fire.

Find out why before changing it. The likely cause is normalization: the
transcript reads "You want a refund?" and the hook has no question mark, or
casing/punctuation is compared unevenly. Fix by normalizing both sides the same
way — lowercase, strip all punctuation, collapse whitespace — before the
substring test, and add the exact failing pair from this batch as a regression
test:

```
hook       = "You want a refund"
transcript = "... You want a refund? ..."
must be rejected
```

## Not in scope, but noticed

Render times in this batch were uneven: clip 1 took 296.8s for 47.96s of output
(6.2x realtime) while clips 2 and 3 took 59.2s and 135.4s (1.7x and 1.6x). The
step sequence in the logs is identical and both checked logs show
`STEP 2: Preparing selected transcript from imported source cache`, so the
transcript reuse is working and no extra stage ran.

Most likely a cold-start cost on the first clip — file cache, ffmpeg startup,
the 94MB source not yet in the page cache. **Confirm before investigating:** run
the same batch a second time. If clip 1 is fast on the rerun, it is cold cache
and there is nothing to fix. If it is slow again, that is a real 4-minute
mystery worth chasing.

At 1.6-1.7x realtime, a 10-clip batch of ~35s clips is roughly 10 minutes plus
whatever clip 1 costs — comfortably an unattended job.

## Tests

- A rejected model title triggers one retry for that clip only.
- After a failed retry, the title derives from the hook, never from transcript
  text.
- No returned title appears as a substring of its clip's transcript.
- The `"You want a refund"` / `"You want a refund?"` pair is rejected.
- Normalization strips punctuation and case on both sides of the guard.

## Live test

Re-run the 3-clip batch. Pass: no title or hook in `batch.json` appears in the
episode transcript, and clip 1 has a real title rather than a dialogue fragment.
