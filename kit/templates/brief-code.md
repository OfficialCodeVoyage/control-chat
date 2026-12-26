# Worker `{worker}`: <what the user will notice when it is done>
kind: code
model: opus medium  <!-- opus xhigh: money, sign-in, data, hard bugs, anything unclear -->
branch: {worker}
files: <folders (with a / at the end) and files it may change, comma between them>
review: self  <!-- fresh = another agent must say MERGE before it merges -->
minutes: 30
proof:  <!-- optional: one command that fails today and passes when this is done; `ctl check` runs it too -->

## Goal
<one or two sentences: what is true afterwards, for whom, and why the owner wants it. His words, if they help>

## Read first
- `<a file it needs>`

## Work
1. <the steps or findings, each with the file it starts in. Say what, not how>

## Limits
- <what must stay exactly as it is; what is not part of this job>

## Done
- `ctl check` passes on the last commit.
- <how the result is proven beyond the check: a command and its output, a picture looked at, a real request>
- The report says what was proven and what was not. Then `ctl ready` with the result in one line, and stop.
