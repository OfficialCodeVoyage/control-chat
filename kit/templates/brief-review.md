# Worker `{worker}`: a fresh look at finished work
kind: review
model: opus xhigh
reviews: <the worker whose READY you read>
minutes: 25

## Goal
Say MERGE or FIX on exactly this commit. You did not write it, and you change nothing: no commit, no edit.

## Read first
- the brief of the worker you review (`.control/live/workers/<that worker>/BRIEF.md`): what the owner asked for is what you judge against.
  Do not open its report before your own verdict stands: you judge the change, not the story about it.

## Work
1. Read the whole change: `git log` and `git diff` from the line `{line}` to HEAD, then the callers of what changed.
2. Look for what a user or the owner's money would meet: wrong results, lost data, a door left open, an old case that breaks, a promise in the brief that is not kept.
3. <the two or three places where this change could really hurt: look there first>
4. Prove each finding: the input, what happens, what should happen. No style remarks. What you cannot prove is marked "suspected", three at most.

## Done
- The report: findings as high, medium, low, each with file and line, the proof, the fix in one line. Then what you checked and found good, and what you could not check.
- `ctl ready "MERGE: high 0, medium 0, low 2"` or `ctl ready "FIX: high 1, medium 2, low 0"`, then stop. High or medium = FIX.
