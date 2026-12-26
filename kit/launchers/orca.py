"""The only file that knows Orca. Another app = another file here with the same functions, named in control.conf (LAUNCHER=).

  me() ready(register) create(worker, branch, base) start(d, title, prompt_file, model, effort) stop(d) send(d, subject, body)
  ring(d, kind, subject, body, report) agents() screen(d, lines) note(d, status, comment) close(d) take_over()
  BELL: True when the app itself wakes control on "ready" and on a blocking question.

What Orca already does and we therefore do not: starting a chat with a model and effort and proving the turn began, waking
control when a worker reports, asks or dies, carrying a message to a busy, resting or closed chat. One Orca "Run" per project
keeps the mail of two projects apart.
"""
import json
import os
import time

import common as c

BELL = True
FILE = os.path.join(c.LIVE, "orca.json")


def orca(*args, must=True, timeout=150):
    rc, out, err = c.run(["orca"] + list(args) + ["--json"], timeout=timeout)
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    if must and (rc or not d.get("ok")):
        e = d.get("error") or {}
        why = e.get("message") or (d.get("result") or {}).get("lastError") or (err or out).strip()[:500] or "no answer"
        raise c.Stop("Orca, %s: %s" % (" ".join(args[:2]), why))
    return d.get("result") or {}


def saved():
    return json.loads(c.read(FILE) or "{}")


def me():
    return os.environ.get("ORCA_TERMINAL_HANDLE", "") or "not-in-orca"


def repo():
    for r in orca("repo", "list").get("repos", []):
        if os.path.realpath(r.get("path", "")) == os.path.realpath(c.ROOT):
            return r["id"]
    return ""


def ready(register=False):
    """(fine, what to do about it)."""
    if c.run(["orca", "--version"])[0]:
        return False, "the `orca` command is missing: Orca > Settings > install the command line tool"
    try:
        found = repo()
        if not found and register:
            orca("repo", "add", "--path", c.ROOT)
            found = repo()
    except c.Stop as e:
        return False, "%s (is Orca open?)" % e
    if not found:
        return False, "this folder is no Orca project yet: `ctl takeover` adds it"
    if me() == "not-in-orca":
        return False, "this chat does not run inside Orca, so Orca cannot wake it: open the control chat in Orca"
    return True, "Orca knows this project"


def run_id():
    """This project's own Run; made by the first control chat, handed on by take_over()."""
    s = saved()
    if not s.get("run"):
        r = orca("orchestration", "run-create", "--objective", "control: " + c.conf("PROJECT"))
        s["run"] = r.get("runId") or (r.get("run") or {}).get("id")
        if not s["run"]:
            raise c.Stop("Orca made no Run: %s" % json.dumps(r)[:300])
        c.write(FILE, json.dumps(s) + "\n")
    return s["run"]


def take_over():
    run = saved().get("run")
    if run:
        orca("orchestration", "run-use", "--id", run)
    return run


def create(worker, branch, base):
    r = orca("worktree", "create", "--repo", "id:" + repo(), "--name", worker, "--branch", branch, "--base-branch", base,
             "--no-parent", "--setup", "skip")
    w = r["worktree"]
    path = w.get("path") or w["git"]["path"]
    return path, c.git("branch", "--show-current", cwd=path)


def start(d, title, prompt_file, model, effort):
    r = orca("orchestration", "worker-start", "--environment", "local", "--run", run_id(), "--spec-file", prompt_file,
             "--task-title", title, "--worktree", "path:" + d["path"], "--agent", "claude", "--model", model,
             "--effort", effort, "--keep-open")
    for t in orca("terminal", "list", "--worktree", "path:" + d["path"], must=False).get("terminals", []):
        if t["handle"] != r.get("terminal"):  # the empty shell Orca opens in a new folder
            orca("terminal", "close", "--terminal", t["handle"], must=False)
    return {"dispatch": r["dispatchId"], "task": r["taskId"], "terminal": r.get("terminal"), "question": None,
            "got": "%s %s" % (r.get("model"), r.get("effort"))}


def end(d):
    """Close a worker's chat. Orca has two words for it: stop ends one that still works (and leaves a finished one open), release closes a finished one."""
    if d.get("dispatch"):
        for word in ("worker-stop", "worker-release"):
            orca("orchestration", word, "--dispatch", d["dispatch"], must=False)


def stop(d):
    """End the worker's old chat before a second one opens in its folder. Not proven gone: a refusal, never a guess."""
    end(d)
    for _ in range(10):
        chat = agents().get(os.path.realpath(d["path"]), {"state": "gone"})
        if chat["state"] == "gone":
            return
        time.sleep(1)
    raise c.Stop("the old chat of %s is still there (%s), and two chats in one folder overwrite each other. Look: ctl screen %s. Alive? ctl send %s. "
                 "Dead for sure? The owner closes its row in Orca, then restart again" % (d["worker"], chat["state"], d["worker"], d["worker"]))


def send(d, subject, body):
    """To a waiting question: its answer. To a working chat: mail. To a finished chat: new work, under a new id."""
    if d.get("question"):
        orca("orchestration", "reply", "--id", d["question"], "--body", body)
        return {"question": None}
    r = orca("orchestration", "send", "--to", "dispatch:" + d["dispatch"], "--subject", subject, "--body", body, "--full",
             must=False)
    if r.get("state") == "failed" or not r:
        if r.get("dispatchId"):
            orca("orchestration", "worker-release", "--dispatch", r["dispatchId"], must=False)
        raise c.Stop("the chat of %s did not take the message (%s): open a fresh one in its folder with `ctl restart %s`"
                     % (d["worker"], r.get("lastError") or "no answer", d["worker"]))
    if r.get("dispatchId") and r["dispatchId"] != d["dispatch"] and r.get("taskId"):
        orca("orchestration", "worker-keep-open", "--dispatch", r["dispatchId"], must=False)
        show = orca("orchestration", "worker-show", "--dispatch", r["dispatchId"], must=False)
        return {"dispatch": r["dispatchId"], "task": r["taskId"], "terminal": show.get("terminal") or d["terminal"]}
    return {}


def ring(d, kind, subject, body, report=""):
    """Called in the worker's chat. ready = its one "worker_done"; ask = a question it waits for."""
    if kind == "ask":
        r = orca("orchestration", "ask", "--question", body)
        return {"question": r.get("messageId") or (r.get("message") or {}).get("id")}
    args = ["orchestration", "send", "--type", "worker_done", "--subject", subject, "--body", body, "--task-id", d["task"],
            "--dispatch-id", d["dispatch"], "--outcome", "succeeded"]
    orca(*(args + (["--report-path", report] if report else [])))
    return {}


def agents():
    """{folder: state, minutes since its last sign, last words, terminal} for this project's folders only.
    state: working, idle, prompt (a question only a person can answer is on its screen), gone."""
    mine, out = repo(), {}
    for w in orca("worktree", "ps", "--agent-wait", "--limit", "500").get("worktrees", []):
        if w.get("repoId") != mine:
            continue
        best = {"state": "gone", "minutes": 0, "last": "", "terminal": ""}
        for a in w.get("agents", []):
            if not a.get("hasLivePty") and not a.get("address"):
                continue
            state = "working" if a.get("state") == "working" else "idle"
            if a.get("agentWait") or a.get("state") in ("waiting", "blocked", "needs-input", "permission"):
                state = "prompt"
            one = {"state": state, "minutes": int((time.time() - (a.get("updatedAt") or 0) / 1000) // 60),
                   "last": a.get("lastAssistantMessage") or "", "terminal": a.get("address") or ""}
            if best["state"] == "gone" or one["minutes"] < best["minutes"]:
                best = one
        out[os.path.realpath(w["path"])] = best
    return out


def screen(d, lines=20):
    """What its terminal shows; a worker that Orca runs as a chat without a terminal: the last things it said and did."""
    show = orca("orchestration", "worker-show", "--dispatch", d["dispatch"], must=False)
    at = show.get("terminal") or d.get("terminal")
    r = orca("terminal", "read", "--terminal", at, "--screen", must=False) if at else {}
    rows = [x.rstrip() for x in (r.get("terminal") or {}).get("tail", [])]
    if not rows:
        r = orca("orchestration", "worker-read", "--dispatch", d["dispatch"], "--limit", "20")
        for m in (r.get("transcript") or {}).get("messages", []):
            for b in m.get("blocks", []):
                text = b.get("text") or b.get("output") or "%s: %s" % (b.get("name"), (b.get("input") or {}).get("description", ""))
                rows += ["%s  %s" % (m.get("role"), x) for x in str(text).splitlines()[-6:]]
    return [x for x in rows if x.strip() and not set(x.strip()) <= set("─ ")][-lines:]


def note(d, status, comment):
    """The small line and the board column under the worker's name in Orca. Nice to have: never fails."""
    orca("worktree", "set", "--worktree", "path:" + d["path"], "--workspace-status", status, "--comment", comment[:120],
         must=False)


def close(d):
    """End the chat, then remove the folder. Never forced: Orca refuses when something in it is not saved."""
    end(d)
    if os.path.isdir(d["path"]):
        orca("worktree", "rm", "--worktree", "path:" + d["path"])
