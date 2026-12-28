# control-chat

One chat runs a whole project. You tell it what you want; it opens worker agents (each its own chat, branch and folder), watches them, has their work
reviewed, merges, releases one step at a time with a way back, and reports. You talk to one chat only.

This repo is the source. Each project gets **its own copy** in `<project>/.control/`: rules, tools and settings are saved with the project, the running state stays
on this Mac. Nothing is installed machine-wide, and two projects never see each other.

## Use it in a project
1. Get the kit, once per Mac: `git clone <address of this page> ~/control-chat`
2. In Orca, open a chat in the project.
3. Paste: `Read ~/control-chat/START.md from "Set-up" on and make this chat the control chat of this project.`
4. Answer its one block of questions ("all as recommended" is fine) and say what you want.

A new chat later: `Read .control/RUNBOOK.md and take over as control of this project.`
Newer tools for one project: say "update the kit" there, or `bin/update <project>`. The project's own changes stay.

## What is in here
| | |
|---|---|
| `START.md` | the two prompts, and what the chat does at set-up |
| `kit/` | what a project gets: `HANDBOOK.md` (one page for you), `RUNBOOK.md` (for control), `WORKER-RULES.md`, `templates/`, the tool `ctl` |
| `kit/launchers/orca.py` | the only file that knows Orca; another app is another file here |
| `kit/models.conf` | the only place that names models |
| `bin/init`, `bin/update` | put the kit into a project; bring a newer one in |
| `bin/selftest` | tests every tool against throwaway projects, about half a minute |
| `docs/RESEARCH.md` | what other people do, what was taken from whom, what was left and why |

Needs: macOS with git 2.40 or newer (`git --version`; older: `brew install git`), `/usr/bin/python3`, Orca with its command line tool, Claude Code; `gh` for projects with pull requests.

The project's base (CLAUDE.md, rules, push guard) is not this kit's job: that is the `claude-code-project-foundation` repo of the same GitHub account. This sits on top of it.

Licence: MIT, see `LICENSE`.
