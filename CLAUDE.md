# control-chat: the source of the one-chat-controls-everything kit

- `kit/` is copied as it is into each project as `.control/` (`bin/init`); `bin/update` brings changes there. So: everything in `kit/` must make sense inside any project,
  name none, and need nothing outside the project folder. No writes to `~/.claude`, no hook, no global install.
- Stock macOS only: bash 3.2, `/usr/bin/python3` (3.9), git 2.40 or newer, `orca`, `gh`. No packages.
- What only Orca knows stays in `kit/launchers/orca.py`; `test/fake.py` stands in for it. Model names only in `kit/models.conf`.
- Small on purpose: `RUNBOOK.md` at most 250 lines, `WORKER-RULES.md` and a project's `PROJECT.md` at most 120. A new rule replaces an old one, or becomes a check in `ctl`.
  Prefer a refusal in the tool over a sentence in a document.
- A tool's message says in plain words what is wrong and the exact next command.
- After any change: `bin/selftest` (all pass). A change of `launchers/orca.py`, `START.md` or `RUNBOOK.md` is proven only by a real run with a toy project.
- Before each push `bin/private-scan`: no names of products or customers, no email, no key, no absolute home path. The repo is public (since 26 Dec 2026): what is pushed cannot be taken back.
