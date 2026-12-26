# Start

Open a chat **in the project** in Orca (add the project to Orca first if it is not there), and paste one of these two.

**A project gets its control chat (once per project):**
```
Read ~/control-chat/START.md from "Set-up" on and make this chat the control chat of this project.
```

**A new chat takes over from an old one:**
```
Read .control/RUNBOOK.md and take over as control of this project.
```

(The kit lies somewhere else? Change `~/control-chat` to that folder.)

---

## Set-up
You are the chat that got the first prompt. The owner wants one chat that runs this project: you. `KIT` below is the folder this file is in.
Do steps 1 to 5 without asking; then ask once.

1. **Where are you?** `git rev-parse --show-toplevel`. No repository: it is a new project, so `git init -b main`, a small README, a first
   commit. You are in the kit's own folder: say in one line that he should open the chat in the project instead, and stop.
   `.control/` is there already: this project has a control chat; go to "take over" in `.control/RUNBOOK.md`.
2. **Look.** `KIT/bin/init . --dry-run` shows what it finds and proposes. Then read the project's own README, CLAUDE.md and checks as far as you need
   to settle its "not sure" list yourself. Only what really is his to decide stays open.
3. **Put the kit in.** `KIT/bin/init .` (public or shared repo: add `--keep-out-of-git`). Read `.control/RUNBOOK.md` in full: from here on it is how you work.
   Leave the code in `.control/tools/` unread: `ctl help` and what `ctl` answers are enough, and this chat has to last.
4. **Make it true.** Correct `.control/control.conf` and `.control/PROJECT.md`: what the project is, what must never break, the lines `init` got wrong. Run
   the check once (`.control/ctl heavy check <the CHECK command>`): it must pass on the code as it is. It fails? Say so; no worker can prove
   anything until it is green, so that is the first job. No check at all: a small one is the first job.
   A project without CLAUDE.md: the project foundation (the public repo `claude-code-project-foundation`) sets the base up; propose it, do not do it here.
5. **Become control.** `.control/ctl takeover`, then `.control/ctl doctor`, and settle what it says.
6. **Ask once.** One block, at most five questions, your recommendation first, so that "all as recommended" is a full answer. Usually: how work goes live and
   what needs his yes; anything `init` was unsure of that you could not settle; what must never be touched; his first wishes. Skip what you know.
7. **After his answer.** Write it into `.control/`, tick "Still to settle" off. Commit `.control/` alone: a local project directly on the live branch; a project with pull requests
   on a branch `chore/control-chat` with a pull request (he has asked for this set-up; stay on that branch until it is merged, then back to
   the line and pull: the tools live in this folder). Write `live/STATE.md`. Start `ctl wake` in the background.
   Then tell him in at most ten lines: how this project ships now, what you can take from him, and three things he can say. If he gave wishes, start with them.
