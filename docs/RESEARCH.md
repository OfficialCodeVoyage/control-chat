# What other people do, and what we took (21 Dec 2026, second look 26 Dec 2026)

48 projects looked up, 12 of them read in code or docs at a pinned commit, plus the published lessons of Anthropic, Cognition, Cursor, OpenAI and Google, 9 papers, and Claude Code's
and Orca's own manuals. Stars and dates are from GitHub on this day. We ran nobody's code; how things behave comes from reading, except Orca, which we tried for real.
No code was copied (see `THIRD_PARTY.md`): every idea below is written new for this kit.

## In five lines
1. The app already does the plumbing. Orca starts a worker with a model, wakes the lead when it asks, finishes or dies, and carries messages. We use that and add what it lacks: rules, records, gates.
2. Several agents pay off only for truly separate work. On work that hangs together they are worse than one, and cost 3 to 10 times as much.
3. The two failures that hurt most: an agent says "done" and it is not (23% of the bad moments in 20,574 real sessions), and a lead that does everything itself.
4. The largest waste is waking the lead for nothing: 75% of all calls in one measured set-up.
5. Every kit like this grows until nobody can read it (one: 143,392 lines of shell). Ours refuses to: size limits are checked by `ctl doctor`.

## Ideas, ranked
| # | Idea | From | We | Why | Where it is |
|---|---|---|---|---|---|
| 1 | Do not build mail, wake-ups and terminal typing; use the app's own worker commands behind one file, and keep a small record of our own | [Orca's orchestration guide](https://github.com/stablyai/orca/blob/ed4396fb2fc3b0b26759468ecbdff33759de1bd8/src/cli/skills/guides/orchestration.md) (MIT, 201,880 stars, active) | take | tried here: question, answer, done and follow-up all worked. A chat can end without us ([#8261](https://github.com/stablyai/orca/issues/8261): an app update ended them all; since v1.4.281 Orca's own chats survive one), so our record must survive it | `launchers/orca.py`, `worker.json`, `ctl restart` |
| 2 | Wake the lead only for something it can act on; never on a timer to ask "how is it going" | [firstmate #1692](https://github.com/kunchenguid/firstmate/issues/1692) (MIT, 9,758 stars, active): 1,200 of 1,605 calls were wake-ups. [Orca #26767](https://github.com/stablyai/orca/issues/26767): 80 to 90% of a lead's turns | take | the biggest measured waste | `ctl wake`, `ctl now` (progress goes to a file and wakes nobody) |
| 3 | "Done" is a claim: check the commit, re-run the check, ask what is not proven | [20,574 sessions](https://arxiv.org/abs/2605.29442); [Anthropic, long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | take | false "done" is the second most common failure | `ctl ready` refuses unsaved, unchecked or unreported work |
| 4 | A review and a merge belong to one exact commit; a later push needs a new hand-in | [gstack captain](https://github.com/garrytan/gstack/blob/61350f37f283/captain/SKILL.md) (MIT, 145,271 stars, active) | take | otherwise something else is merged than was reviewed | `ctl merge`, `gh pr merge --match-head-commit` |
| 5 | One command that says what the lead owes, made from the files; never "all clear" when something could not be read | [ai-orchestrator, fold-check](https://github.com/RobBrautigam/ai-orchestrator/blob/ebf10892d1ef1d6f7e98a9c4cc9a551319897f9c/scripts/fold-check.py) (MIT, 1 star, last push 20 Nov) | adapt | finished work nobody noticed; a lead that forgot its workers after a restart | `ctl next` |
| 6 | Refuse a bad brief before the chat opens: no goal, no "done", files that do not exist, "ask the operator" | [ai-orchestrator, prompt-check](https://github.com/RobBrautigam/ai-orchestrator/blob/ebf10892d1ef1d6f7e98a9c4cc9a551319897f9c/scripts/prompt-check.py) | adapt | a wrong brief costs an hour | `ctl brief-check`, run by `ctl launch` |
| 7 | Work in parallel only what is separate; one writer per file and per decision | [Google, 180 set-ups](https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/): 39 to 70% worse on work that hangs together. [CooperBench](https://arxiv.org/abs/2601.13295): 69% right with 2 agents, 30% with 4. [Cognition](https://cognition.com/blog/multi-agents-working) | take | the strongest evidence of all | `files:` in the brief; `ctl launch` refuses an overlap |
| 8 | See a clash before it happens: `git merge-tree` between live branches, without touching a folder | [clash](https://github.com/clash-sh/clash/blob/2ac931c50d2bea96ad63e517ba603fab2a433a33/src/check.rs) (MIT, 66 stars, quiet since July), [overstory](https://github.com/jayminwest/overstory/blob/ff38f3f76f084abcc34f519bcaa69580f6e53cf1/src/merge/predict.ts) (MIT, archived) | adapt | the other worker hears it at once, not at its hand-in | `CLASH AHEAD` in `ctl merge`; `ctl ready` |
| 9 | One landing line, the combined result is checked, a conflict goes back to the worker who knows the change | [claude-code-merge-queue](https://github.com/funador/claude-code-merge-queue/blob/f77757479cab8031774495c4207647709199a954/src/lib/queue-lock.ts) (MIT, 132 stars), our own first set-up | adapt | two pieces that are each green can break each other | `ctl merge` |
| 10 | Write a marker before a release and look at what is live before you repeat a cut one | [mergetrain](https://github.com/yongjip/mergetrain/blob/a7dd93c1450e46781c5cb74d178c0a43e0c386fd/docs/design.md) (MIT, 10 stars) | adapt | no double release after a crash | `ctl release go` |
| 11 | Risk by file path decides who must look; the worker can never lower it | [andon](https://github.com/mitaku/andon/tree/9fa4483cc37d5fc88deb860fffc0c3d0c12bb248) (Apache-2.0, 232 stars) | adapt | money and sign-in always get a fresh reader, small things do not wait | `RISKY`, `PROTECTED` in `control.conf` |
| 12 | The reviewer is fresh, judges against the owner's request, and does not read the worker's story first; about one round | [Cognition](https://cognition.com/blog/multi-agents-working): 2 bugs a change, 58% serious. [Anthropic](https://www.anthropic.com/engineering/harness-design-long-running-apps). More rounds only add false alarms ([paper](https://arxiv.org/abs/2603.16244)) | take | agents praise their own work | `templates/brief-review.md` |
| 13 | Prove work has landed before a folder is deleted; "could not read" is never "empty" | [firstmate, teardown](https://github.com/kunchenguid/firstmate/blob/ed7ea46a36af068badcd1c2adbcd268f3e75cd55/bin/fm-teardown.sh), [gastown #4633](https://github.com/gastownhall/gastown/issues/4633) (work destroyed) | take | the one mistake that cannot be repaired | `ctl close` |
| 14 | A hard stop is a setting, not a sentence | [Claude Code, permission modes](https://code.claude.com/docs/en/permission-modes): what is said in chat can be lost when it is compacted | take | an honest worker's merge or push is refused, whatever it believes. It is a speed bump, no wall: a rule [covers the ways a command is usually written](https://code.claude.com/docs/en/permissions), not every way. Tried on 26 Dec: refused from a worktree's own settings file | `worker-deny.txt`, put into each worker's folder |
| 15 | One stop file that everything obeys | [gastown, estop](https://github.com/gastownhall/gastown/blob/c781c1204077a55db0f0a5413293d518ca69ee43/internal/estop/estop.go) (MIT, 19,169 stars) | take | "wait" must hold even if the chat forgets | `ctl stop`, `ctl go-on` |
| 16 | Three workers at once, unmerged work counted in | [OpenAI](https://openai.com/index/open-source-codex-orchestration-symphony/): 3 to 5 before it hurts; [scaling study](https://arxiv.org/abs/2512.08296): 3 to 4 | take | reading and deciding is the bottleneck, not typing | `MAX_WORKERS=3` |
| 17 | The message is a file, the chat gets one line that points to it | [firstmate, inbox](https://github.com/kunchenguid/firstmate/blob/ed7ea46a36af068badcd1c2adbcd268f3e75cd55/bin/fm-task-inbox-lib.sh) | take | nothing is cut, wrapped or reworded on the way | `ctl send`, `ctl sent` |
| 18 | State in small files that are rewritten, a log that rotates, old papers moved away | [Anthropic](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents); warning from [gstack #4295](https://github.com/garrytan/gstack/issues/4295) (rule files of several hundred KB) | take | our own first runbook reached 204 KB | `live/STATE.md`, `ctl doctor` |
| 19 | A model and an effort are always named | [ai-orchestrator's cost rules](https://github.com/RobBrautigam/ai-orchestrator/tree/ebf10892d1ef1d6f7e98a9c4cc9a551319897f9c/docs): 50 helpers without one cost about $430 for one mechanical job | take | silent cost | `model:` in the brief, `models.conf` |

### Second look, 26 Dec 2026 (after a review of the kit with Opus 5.6)
| # | Idea | From | We | Why | Where it is |
|---|---|---|---|---|---|
| 20 | Prove the old chat is gone before a second one opens in its folder | [Orca, worker teardown](https://github.com/stablyai/orca/blob/9ffb064058448ebe2ea86dddb9140a1f61b572de/src/cli/skills/guides/orchestration/references/worker-teardown.md) (MIT) | take | two writers in one folder | `ctl restart` |
| 21 | A worker writes down what it found and what it tried in vain | [paper](https://arxiv.org/abs/2610.10263): trying again without the earlier findings; [superpowers](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/skills/subagent-driven-development/SKILL.md) (MIT) | take | a fresh chat repeats dead ends | `NOTES.md` beside the brief |
| 22 | The command that proves a job is written by the lead, not by the worker | [claw-orchestrator](https://github.com/Enderfga/claw-orchestrator/blob/f2333fab00d9bdf992dab6dfac1e5aaa0d04a3b8/README.md) (MIT) | adapt | "done" is a claim (idea 3) | `proof:` in the brief |
| 23 | Red checks go back to the worker before the lead hears of them | [agent-orchestrator](https://github.com/OrchestratorInc/agent-orchestrator/tree/82a886195ce68d4e7c036d275778250c6b261494) (Apache-2.0) | adapt | two turns of control saved per red run | `ctl ready` |
| 24 | Ask for the lesson when a job is closed; a check first, a sentence second | [compound-engineering](https://github.com/EveryInc/compound-engineering-plugin/blob/335655b926dd025aca4f66d019f9623a866db97c/skills/ce-compound/SKILL.md) (MIT) | adapt | the place was there, nothing made it happen | `ctl close` |

New measurements, all for the one-writer way (preprints, read in part): with the newest models one agent matched or beat every set-up of several, up to 3 times cheaper
([2612.28759](https://arxiv.org/abs/2612.28759)); helpers added 1 to 5 points at up to 3.8 times the cost ([2611.33893](https://arxiv.org/abs/2611.33893)); on tasks that conflict, agents side by side
fell from 62% to 16% ([2611.00314](https://arxiv.org/abs/2611.00314)).
Opus 5.6: Anthropic says to [keep the prompts that worked on 5.5 and to start at medium effort](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6). It checks more and waits for its checks, so workers run small tests while they work
and the full check once.
Left: hooks that hold a worker back from stopping (this kit installs no hook; `ctl wake` sees a resting worker within minutes).

## What we leave, and why
| What | Why |
|---|---|
| firstmate itself, the product closest to this | 143,392 lines of shell, an open bug on the Mac's own bash; repairing it would become the project |
| gastown, beads, ruflo, oh-my-claudecode | built for swarms of 20 and more: many roles, a database. Their users complain about exactly that |
| claude-squad, vibe-kanban, cmux, herdr, ccmanager, dmux | they manage chats and folders; Orca does that already |
| Claude Code's agent teams | team mates share one folder; each of our workers needs its own |
| Claude Code's "Projects" (beta) | one coordinator chat with worker threads, close to this idea. It lives in the Claude app; its threads run in the cloud or on [your own computer](https://code.claude.com/docs/en/claude-projects), not in Orca. Its page says stated limits are "not a hard cap", and it has no line, no release step, no way back. Worth another look in some months |
| Reading the screen to find limits and prompts | one tool needs 65 KB of patterns and still missed a notice for 54 minutes. We take Orca's own signal first; a short pattern only explains a chat that already stopped |
| Answering permission prompts or switching accounts by itself | takes away the last brake. We tell the owner |
| Endless loops ("ralph") | no lead, no review. We kept one number: the same failure twice, then ask |
| Automatic conflict solving, batches, merge trains | loses work silently, or pays only at high volume. One at a time also names the culprit |
| A board, a dashboard | he wants one chat; Orca shows the rows |
| A lead above the lead | useful above about 6 workers; each layer loses detail |
| A regular "how is everyone" round | the largest waste there is (idea 2) |

## Orca's own tools: what we use, and where ours stay
| Need | Orca | Ours |
|---|---|---|
| Start a chat with model and effort, prove its turn began | `worker-start` | only the brief and the gates before it |
| Wake control: ready, question, chat died | yes, within seconds | `ctl wake` for what Orca does not report: a worker that rests without READY, no sign of life, a notice on its screen |
| Carry a message to a busy or finished chat | `send`, `reply` | the text as a file; `ctl sent` proves it word for word. A chat that Orca had closed did not reopen cleanly in our test of 21 Dec: we keep chats open until `ctl close`. Orca's guide now says it does; not tried again |
| Keep two projects apart | one "Run" per project | one state folder per project |
| Tasks, dependencies, gates | yes | not used: a brief and one state per worker are enough at this size |
| Scheduled runs (`automations`) | yes | not used: nothing here needs a clock |

## What we could not check
Reddit and X (paid searches). Rows that were only looked up, not read: 26 of the 48. No study compares one release at a time with batches, or measures one owner with N coding agents. Papers were read in
abstract and in part; several are not peer reviewed.
