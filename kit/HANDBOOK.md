# How to work with your control chat (one page, for you)

```
        YOU  -- plain words -->  CONTROL CHAT  -- one brief each -->  WORKER   WORKER   WORKER
                                      |                               own chat, own branch, own folder
         <-- results, questions --    |  <------- "ready", questions ------------'
                                      |
                       review -> merge onto the line -> check the whole -> YOUR YES -> live
                                                                              ^            |
                                                                              '- take back-'
```

You talk to one chat. It never builds anything itself: it opens a worker for each job, checks what comes back, puts it together and
brings it to you. Workers are the rows in Orca; you never need to open them.

## Your part
1. Say what you want, in your own words. One wish or ten.
2. Answer questions in one message. The recommendation is always first; "all as recommended" is a full answer.
3. Look at what is finished, and say yes or say what is wrong.
4. Let it be the only door: no other chat changes, merges or releases in this project.

## Words that work (any wording does)
| You say | What happens | Needs your yes |
|---|---|---|
| what you want | a worker starts; you hear its name, model and a rough time | no |
| status | one table: who does what, how long still (an estimate) | no |
| show me | what you can look at right now | no |
| ship it | you hear in one line what goes live; it goes after your yes | **yes** |
| take it back | the version from before the last release comes back | see `NEEDS_YES` |
| stop / go on | nothing new starts, nothing merges; running workers finish | no |
| from now on ... | becomes a rule every worker reads | no |
| clean up | finished rows disappear from Orca; no work is lost | no |
| switch | the chat writes everything down and gives you the line for a new one | no |
| update the kit | newer tools for this project; your own changes stay | no |

A question ("what if we ...?") is only a question: nothing changes.

## What never happens without your words
Something goes live. Money is spent. Data or an account is touched. A rule of yours is changed.

## When something looks wrong
- **Nothing seems to move:** say "status".
- **The Mac restarted or Orca was closed:** open the control chat, say "status". Workers go on in their folders; nothing saved is lost.
- **A worker shows a question or a limit notice:** the control chat tells you which one. You click; it never does.
- **The control chat is slow or forgets things:** say "switch", open a new chat in this project, paste
  `Read .control/RUNBOOK.md and take over as control of this project.`
- **The live product is broken:** say "take it back". Questions come after.

## Where things are
All of it is in this project, in the folder `.control/`: rules and tools are saved with the project, the running state (`.control/live/`) stays on this
Mac. What is going on now: `.control/live/STATE.md`. What happened: `.control/live/LOG.md`. Your decisions: `.control/PROJECT.md`.
Another project has its own folder and its own control chat; they never see each other. They only take turns with heavy jobs on this Mac.
