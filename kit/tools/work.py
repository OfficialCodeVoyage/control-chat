"""Workers: brief, check of the brief, open, talk to, look at, close; and the four words a worker says itself (now, check, ask, ready)."""
import glob
import json
import os
import re
import shlex
import shutil
import zlib

import common as c
from health import heavy

KINDS = ("code", "review", "research", "design")
REPORT_MAX = 90
PROMPT = """You are the worker `{worker}` of the project {project}. Read these three files in full, in this order, then carry out the brief to its end:
1. {kit}/WORKER-RULES.md
2. {kit}/PROJECT.md
3. {dir}/BRIEF.md
Your folder is {path}, your branch is {branch}, your port for a local server is {port}. Nobody answers in this chat: decide, do, write it down.
Your tool is {kit}/ctl. When the work is done, run its `ready`: that also sends the one "worker_done" for you, so send none yourself."""
AGAIN = """
An earlier chat did part of this and is gone. Before you do anything: `git status`, `git log --oneline -15`, its own notes in {dir}/NOTES.md (what
it found, what it tried in vain), the messages in {dir}/sent/. Lose nothing, repeat nothing, go on where it stopped."""


# ---------------------------------------------------------------- briefs
def new(kind, worker):
    if kind not in KINDS:
        raise c.Stop("kinds of brief: " + ", ".join(KINDS), 2)
    path = os.path.join(c.worker_dir(worker), "BRIEF.md")
    if os.path.exists(path):
        raise c.Stop("%s exists already: edit it, or pick another name" % path, 2)
    text = c.read(os.path.join(c.KIT, "templates", "brief-%s.md" % kind))
    c.write(path, text.replace("{worker}", worker).replace("{line}", c.conf("LINE")))
    c.say("%s\nFill it in, then: ctl launch %s" % (path, worker))


def files_of(patterns, tracked):
    return {f for f in tracked if c.matches(f, patterns)}


def overlap(mine, theirs, tracked):
    """What two file lists share: files that exist and match both, or a name written in both (also new files)."""
    both = files_of(mine, tracked) & files_of(theirs, tracked)
    both |= {p for p in mine if "*" not in p and c.matches(p, theirs)} | {p for p in theirs if "*" not in p and c.matches(p, mine)}
    return sorted(both)


def brief_check(worker):
    """Everything wrong with a brief, before a chat is opened on it. A brief that fails here would fail an hour later."""
    b, bad = c.brief(worker), []
    text = re.sub(r"```.*?```", "", b["text"], flags=re.S)
    if not re.match(r"# .*`%s`" % re.escape(worker), text):
        bad.append("the first line must name the worker: # Worker `%s`" % worker)
    if b.get("kind") not in KINDS:
        bad.append("kind: must be one of " + ", ".join(KINDS))
    word, _, effort = b.get("model", "").partition(" ")
    if not c.conf("MODEL_" + word.upper()) or effort not in c.conf("EFFORTS").split():
        bad.append("model: write a name from models.conf and an effort (%s), e.g. `sonnet xhigh`" % c.conf("EFFORTS"))
    for title in ("Goal", "Work", "Done"):
        m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % title, text, flags=re.S | re.M)
        if not m or len(m.group(1).strip()) < 20:
            bad.append("the part `## %s` is missing or empty" % title)
    left = [x for x in re.findall(r"<[a-z][^<>\n=]* [^<>\n=]*>", text)]
    if left:
        bad.append("still to fill in: " + "; ".join(left[:4]))
    if not re.match(r"^\d+$", b.get("minutes", "")):
        bad.append("minutes: your estimate as a number (it feeds the ETA in `status`)")
    m = re.search(r"\b(ask|wait for|check with) (the |his |her |an? )?(owner|user|answer|approval|yes)\b(?! with `ctl)", text, re.I)
    if m and not re.search(r"\b(never|not|don't)\b[^.]{0,30}$", text[:m.start()]):
        bad.append("\"%s\": nobody sits in a worker's chat; a question goes through `ctl ask`" % m.group(0))
    for line in text.splitlines():
        if re.match(r"\W*read\b", line, re.I):
            for p in re.findall(r"`([^`\s]+/[^`\s]+|[^`\s]+\.md)`", line):
                full = os.path.expanduser(p) if p[0] in "~/" else os.path.join(c.ROOT, p)
                if not re.search(r"[*<>{}$]", p) and not os.path.exists(full):
                    bad.append("it must read `%s`, which does not exist" % p)
    if b.get("kind") == "code":
        if not b["files"]:
            bad.append("files: name the files or folders this worker may change")
        if b.get("review", "self") not in ("self", "fresh", ""):
            bad.append("review: write self or fresh, nothing else")
        tracked = c.git("ls-files").splitlines()
        if c.no_comma(b["files"], tracked):
            bad.append("files: a comma between the names: " + "; ".join(c.no_comma(b["files"], tracked)))
        for d in c.workers(("starting", "working", "asking", "ready")):
            if d["worker"] != worker and d.get("kind") == "code":
                both = overlap(b["files"], d.get("files", []), tracked)
                if both and not b.get("overlap"):
                    bad.append("`%s` works on the same files (%s): give the job to it, split the files, or wait until it is merged. "
                               "The owner wants both at once? add the line `overlap: \"<his words>\"`"
                               % (d["worker"], ", ".join(both[:5])))
        shut = [f for f in b["files"] if c.matches(f, c.globs("PROTECTED"))]
        if shut and b.get("protected") != "yes":
            bad.append("%s: files only control changes (PROTECTED). On purpose? add the line `protected: yes`" % ", ".join(shut))
    if b.get("kind") == "review" and not (c.load(b.get("reviews", "none-"), must=False) or {}).get("ready"):
        bad.append("reviews: name the worker whose READY is to be reviewed")
    if len(b["text"].splitlines()) > 120:
        bad.append("over 120 lines: a worker needs the goal, the files, the proof; cut the rest")
    if bad:
        raise c.Stop("BRIEF REFUSED `%s`\n- %s" % (worker, "\n- ".join(bad)), 2)
    return b


# ---------------------------------------------------------------- open a worker
def shell(command, cwd, logfile, timeout=1800):
    """A settings command (WORKER_SETUP). MAIN = the project's main folder. Its output goes to a file."""
    env = "export MAIN=%s; " % shlex.quote(c.ROOT)
    rc, out, err = c.run(["/bin/bash", "-c", env + command], cwd, timeout)
    c.write(logfile, "$ %s\n%s%s\nexit %d\n" % (command, out, err, rc))
    return rc


def launch(worker):
    with c.lock("launch of " + worker, wait=False):
        b = brief_check(worker)
        old = c.load(worker, must=False)
        if old and old.get("state") != "closed" and (old.get("path") or old.get("state") not in ("starting", "failed")):
            raise c.Stop("`%s` is open already (%s): `ctl send %s` or `ctl restart %s`" % (worker, old["state"], worker, worker), 2)
        busy = [x for x in c.workers(("starting", "working", "asking", "ready")) if x["worker"] != worker and (x["state"] != "ready" or x["kind"] == "code")]  # unmerged work counts
        busy = [x for x in busy if x["state"] != "ready" or x["worker"] != b.get("reviews")]  # but it is at rest while its own reviewer reads it
        if len(busy) >= int(c.conf("MAX_WORKERS")):
            raise c.Stop("%d workers are open (MAX_WORKERS=%s): %s. Close or finish one first."
                         % (len(busy), c.conf("MAX_WORKERS"), ", ".join(x["worker"] for x in busy)), 75)
        try:
            with c.lock("merge", wait=False):
                line = c.fresh_line(papers=True)
        except c.Stop as e:
            if e.code != 75:
                raise
            line = c.fresh_line()
        base = c.load(b["reviews"])["ready"]["sha"] if b["kind"] == "review" else line
        word, effort = b["model"].split()
        L = c.launcher()
        c.change(worker, kind=b["kind"], files=b["files"], reviews=b.get("reviews"), base=base, minutes=int(b["minutes"]), state="starting", path=None,
                 started=c.stamp(), model="%s %s" % (word, effort), asks=[], now=None, ready=None, checked=None, set_up=None, passed=[], shown=None, agreed=None,
                 review=b.get("review"), proof=bare(b.get("proof", "")))
        try:
            branch = b.get("branch") or worker
            path = folder_of(branch)  # an earlier launch was cut right after it had made the folder: only that one is taken up again
            if path and ((old or {}).get("state") != "starting" or os.path.realpath(path) == os.path.realpath(c.ROOT)
                         or c.sha("HEAD", cwd=path) != old.get("base") or c.git("status", "--porcelain", cwd=path)):
                raise c.Stop("the branch `%s` is in use in %s, and that is not this worker's folder: pick another `branch:` in the brief" % (branch, path), 2)
            if path:
                base = old.get("base") or base
            else:
                path, branch = L.create(worker, branch, base)
            c.change(worker, path=path, branch=branch, base=base)
            open_chat(worker, L, PROMPT)
        except c.Stop:
            c.change(worker, state="failed")
            raise
        c.log("opened %s (%s, %s) on %s from %s%s" % (worker, b["kind"], b["model"], branch, base[:9],
                                                     ", may share files on his words: " + b["overlap"] if b.get("overlap") else ""))


def folder_of(branch):
    """The worktree that stands on this branch, "" when there is none."""
    for block in c.git("worktree", "list", "--porcelain").split("\n\n"):
        if "branch refs/heads/" + branch in block.splitlines():
            return block.splitlines()[0][9:]
    return ""


def set_up(worker, d):
    """What every worker's folder has before a chat opens in it: the block list, and WORKER_SETUP once. A launch that was cut is finished here."""
    guard(d["path"])
    if c.conf("WORKER_SETUP") and not d.get("set_up"):
        path = os.path.join(c.worker_dir(worker), "setup.log")
        if shell(c.conf("WORKER_SETUP"), d["path"], path):
            c.say("WARNING: WORKER_SETUP failed in the new folder, see " + path)
        else:
            c.change(worker, set_up=c.stamp())


def guard(path):
    """What a worker must never do is a setting in its own folder, not a sentence: Claude Code refuses these commands there, whatever
    the permission mode. The file stays out of git and goes with the folder. A speed bump for honest mistakes, no security wall."""
    target = os.path.join(path, ".claude", "settings.local.json")
    s = json.loads(c.read(target) or "{}")
    deny = s.setdefault("permissions", {}).setdefault("deny", [])
    for rule in c.read(os.path.join(c.KIT, "worker-deny.txt")).splitlines():
        only, _, rule = rule.strip().partition(" ")
        if only in ("all", c.conf("SHIP")) and ("{live}" not in rule or c.conf("LIVE")):
            rule = rule.replace("{line}", c.conf("LINE")).replace("{live}", c.conf("LIVE"))
            deny += [x for x in ("Bash(%s)" % form for form in forms(rule)) if x not in deny]
    c.write(target, json.dumps(s, indent=1) + "\n")
    if not c.git_ok("check-ignore", "-q", ".claude/settings.local.json", cwd=path):
        ex = c.git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude", cwd=path)
        c.write(ex, c.read(ex) + "/.claude/settings.local.json\n")


def forms(rule):
    """One command in the ways an honest agent writes it: `git -C <folder> push`, `gh -R <repo> pr merge`, through a wrapper, with ctl's path in quotes."""
    tool, _, rest = rule.partition(" ")
    if tool in ("git", "gh"):
        return [rule, "%s -* %s" % (tool, rest), "rtk " + rule]
    if tool == "vercel":
        return [rule] + [w + " " + rule for w in ("npx", "bunx", "pnpm dlx", "pnpm exec")]
    return ["*ctl %s" % rest, "*ctl\" %s" % rest, "*ctl' %s" % rest] if tool == "ctl" else [rule]


def open_chat(worker, L, text):
    set_up(worker, c.load(worker))
    d = c.load(worker)
    here = c.worker_dir(worker)
    word, effort = d["model"].split()
    prompt = os.path.join(here, "sent", "%02d-start.md" % len(glob.glob(os.path.join(here, "sent", "*.md"))))
    port = 4000 + zlib.crc32(os.path.realpath(d["path"]).encode()) % 5000  # the same after a restart, another one for every worker and project
    c.write(prompt, text.format(worker=worker, project=c.conf("PROJECT"), kit=c.KIT, dir=here, path=d["path"], branch=d["branch"], port=port))
    want = "%s %s" % (c.conf("MODEL_" + word.upper()), effort)
    got = L.start(d, worker, prompt, *want.split())
    if got.get("got") != want:
        c.say("WARNING: asked for %s, the app started %s: tell the owner" % (want, got.get("got")))
    c.change(worker, state="working", **got)
    L.note(d, "in-progress", "working")
    c.say("%s is working: %s, branch %s, folder %s" % (worker, want, d["branch"], d["path"]))


def restart(worker, proof_ok=""):
    """A fresh chat in the same folder: after a dead chat, a full one, a launch that was cut, or a Mac restart. Commits and files stay."""
    with c.lock("launch of " + worker, wait=False):
        d = c.load(worker)
        if not d.get("path"):
            raise c.Stop("%s never got a folder: ctl launch %s" % (worker, worker), 2)
        if not os.path.isdir(d["path"]):
            raise c.Stop("the folder of %s is gone; its branch is %s. Close it (ctl close %s --drop \"folder gone\"), then a new brief from that branch" % (worker, d.get("branch"), worker))
        proof = bare(c.brief(worker).get("proof", ""))
        if proof != (d.get("proof") or ""):  # control mended it in the brief, or the worker did: only control's word makes it count
            both = "it was: %s\n   now: %s" % (d.get("proof") or "none", proof or "none")
            if not proof_ok or d.get("proof_shown") != proof:  # his word counts for the command he was shown, no other
                c.change(worker, proof_shown=proof)
                raise c.Stop("the proof command in the brief is not the one from the launch:\n%s\nYou changed it? add --proof-ok \"<why>\". You did not? put the old line back into %s"
                             % (both, os.path.join(c.worker_dir(worker), "BRIEF.md")), 2)
            c.change(worker, proof=proof)
            c.log("%s has another proof command (%s):\n%s" % (worker, proof_ok, both))
        L = c.launcher()
        L.stop(d)  # two chats in one folder overwrite each other: the old one is proven gone first
        open_chat(worker, L, PROMPT + AGAIN)
        c.log("restarted %s in its folder" % worker)


# ---------------------------------------------------------------- talk to a worker
def send(worker, text, answers=False):
    """The text goes into a file; the chat gets a one-line pointer to it. So nothing can be cut, wrapped or reworded on the way."""
    d = c.load(worker)
    if d["state"] not in ("working", "asking", "ready", "taken", "starting"):
        raise c.Stop("%s is %s: nobody reads messages there" % (worker, d["state"]), 2)
    here = os.path.join(c.worker_dir(worker), "sent")
    n = len(glob.glob(os.path.join(here, "*.md")))
    path = os.path.join(here, "%02d-note.md" % n)
    told = [q["text"] for q in d["asks"] if answers and not q.get("answered")]
    c.write(path, "\n\n".join([text.strip()] + ["(your question was: %s)" % q for q in told]) + "\n")
    body = "Note %02d from control: read %s in full and do what it says, then run `%s/ctl ready` again when your work is done." % (n, path, c.KIT)
    c.write(path[:-3] + ".pointer", body + "\n")
    got = c.launcher().send(d, "%s: note %02d" % (worker, n), body)

    def after(now):
        """On the record as it is now: the worker may have asked something, or handed in, while the message was on its way."""
        for q in now["asks"]:
            if q["text"] in told and not q.get("answered"):
                q["answered"] = c.stamp()
        if now.get("question") != d.get("question"):
            got.pop("question", None)
        waits = [q for q in now["asks"] if q["stopped"] and not q.get("answered") and q["text"] not in [x["text"] for x in d["asks"]]]
        void = now.get("kind") == "review" and (now.get("ready") or {}).get("line", "").startswith("MERGE")  # asked again: its MERGE is void, a FIX stands
        return dict(got, state="asking" if waits else "working", **({"ready": None} if void else {}))
    was = (d.get("ready") or {}).get("at")
    new = c.change(worker, edit=after, now=None, noted=c.stamp())
    c.log("%s to %s: %s" % ("answer" if answers else "note", worker, text[:140]))
    c.say("sent as %s. In a minute: ctl sent %s" % (path, worker))
    if new["state"] == "asking":
        c.say("It still waits for an answer: ctl next")
    if new.get("ready") and new["ready"]["at"] != was:
        c.say("It handed in while your note was on its way (%s): it reads the note now and hands in again" % new["ready"]["line"])


def sent(worker):
    """Did every message arrive word for word, and did the worker open the file it points to? Reads the chat's own record."""
    d = c.load(worker)
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    folder = os.path.join(home, "projects", re.sub(r"[^A-Za-z0-9]", "-", d["path"]))
    heard, opened, bad = "", "", 0
    for f in glob.glob(os.path.join(folder, "*.jsonl")):
        for line in open(f, errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            content = (o.get("message") or {}).get("content") if isinstance(o.get("message"), dict) else o.get("attachment") or o.get("content")
            parts = content if isinstance(content, list) else [content]
            for p in parts:
                if o.get("type") == "assistant":
                    opened += json.dumps(p.get("input"), ensure_ascii=False) if isinstance(p, dict) and p.get("type") == "tool_use" else ""
                elif p:
                    t = p if isinstance(p, str) else p.get("text") or p.get("prompt") or p.get("content") or ""
                    heard += "\n" + " ".join((t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)).replace("\\n", " ").split())
    for f in sorted(glob.glob(os.path.join(c.worker_dir(worker), "sent", "*.md"))):
        pointer = f[:-3] + ".pointer"
        text = " ".join(c.read(pointer if os.path.exists(pointer) else f).split())
        arrived = text in heard
        read_it = (os.path.basename(f) if os.path.exists(pointer) else "BRIEF.md") in opened
        close = not arrived and text[:40] in heard  # only the start: every note ends in the same words
        bad += close
        c.say("%-14s %s" % (os.path.basename(f), "CHANGED ON THE WAY: stop, tell the owner" if close else
              "OK: word for word, and the worker opened it" if arrived and read_it else
              "arrived word for word, not opened yet" if arrived else "no trace yet (the worker is in the middle of something)"))
    return 1 if bad else 0


def screen(worker, lines=20):
    c.say("\n".join("    " + x[:170] for x in c.launcher().screen(c.load(worker), lines)) or "(empty)")


# ---------------------------------------------------------------- what a worker says itself
def now(text, left=""):
    d = c.my_worker()
    if left and not left.isdigit():
        raise c.Stop('use: ctl now "<what you do now>" <minutes left, a number>', 2)
    c.change(d["worker"], now={"text": text[:120], "left": int(left) if left else None, "at": c.stamp()})
    c.launcher().note(d, "in-progress", text)


def ask(text, recommend="", stopped=False):
    """A question for control or the owner. Without --stopped the worker goes on with its own recommendation."""
    d = c.my_worker()
    if not recommend:
        raise c.Stop('say what you recommend: ctl ask "<question>" --recommend "<your pick and why>" [--stopped]', 2)
    full = "%s | I recommend: %s | %s" % (text, recommend, "I STOPPED until you answer" if stopped else "I go on with that until you say otherwise")
    q = {"text": full, "at": c.stamp(), "stopped": stopped}
    c.change(d["worker"], edit=lambda now: now["asks"].append(q), **({"state": "asking"} if stopped else {}))
    if stopped:
        c.change(d["worker"], **c.launcher().ring(d, "ask", d["worker"], full))
        c.say("Asked. End your turn now: the answer wakes you.")
    else:
        c.say("Asked. Go on with what you recommend.")


def check_folder(path, label, logfile, proof=""):
    """CHECK from control.conf in a clean folder, one heavy job at a time, then the brief's own proof command. Returns the record that `ready`
    and `merge` trust."""
    if not c.conf("CHECK"):
        raise c.Stop("control.conf has no CHECK: without one nothing is proven. Control sets it.", 2)
    dirty = c.git("status", "--porcelain", cwd=path)
    if dirty:
        raise c.Stop("commit first, a check counts for a commit:\n" + dirty[:800], 2)
    tip, t0 = c.sha("HEAD", cwd=path), c.now()
    rc = heavy(label, ["/bin/bash", "-c", c.conf("CHECK")], cwd=path, logfile=logfile, timeout=int(c.conf("CHECK_TIMEOUT_MINUTES")) * 60)
    secs = int((c.now() - t0).total_seconds())
    tail = "\n".join(c.read(logfile).splitlines()[-25:])
    c.say("%s\nCHECK %s on %s in %d s (whole output: %s)" % (tail, "PASSED" if rc == 0 else "FAILED, exit %d" % rc, tip[:9], secs, logfile))
    if proof and not rc:
        log2 = logfile[:-4] + "-proof.log"
        rc = heavy(label + " proof", ["/bin/bash", "-c", proof], cwd=path, logfile=log2, timeout=int(c.conf("CHECK_TIMEOUT_MINUTES")) * 60)
        c.say("%s\nPROOF %s: %s (whole output: %s)%s" % ("\n".join(c.read(log2).splitlines()[-10:]), "PASSED" if rc == 0 else "FAILED, exit %d" % rc, proof, log2,
                                                          "\nThe command itself is wrong? Say so with ctl ask: control mends it in the brief, then ctl restart --proof-ok" if rc else ""))
    return {"sha": tip, "rc": rc, "at": c.stamp(), "seconds": secs, "proof": proof}


def proof_of(d):
    """The proof command as it stood when control launched the job; one that control added later counts too. The worker cannot soften it."""
    return d.get("proof") or bare(c.brief(d["worker"]).get("proof", ""))


def bare(command):
    """A command without the pair of backticks somebody put around it; backticks inside it belong to it."""
    return command[1:-1] if len(command) > 2 and command[0] == command[-1] == "`" and command.count("`") == 2 else command


def check():
    d = c.my_worker()
    r = check_folder(d["path"], d["worker"], os.path.join(c.worker_dir(d["worker"]), "check.log"), proof_of(d))
    c.change(d["worker"], checked=r)
    return 1 if r["rc"] else 0


def ready(line, nothing=False):
    """The hand-in. It does not take the worker's word: saved, checked on this very commit, reported, and (pull requests) pushed."""
    d = c.my_worker()
    worker, tip = d["worker"], c.sha("HEAD", cwd=d["path"])
    dirty = c.git("status", "--porcelain", cwd=d["path"])
    report = os.path.join(c.worker_dir(worker), "REPORT.md")
    lines = len(c.read(report).splitlines())
    ahead = c.git("rev-list", "--count", "%s..HEAD" % d["base"], cwd=d["path"])
    bad, extra = [], {}
    stands = c.git("branch", "--show-current", cwd=d["path"], ok=False) or "no branch"
    if stands != d["branch"]:
        bad.append("this folder stands on %s, your branch is %s: bring your commits there (git switch %s, then git merge or cherry-pick)" % (stands, d["branch"], d["branch"]))
    if dirty:
        bad.append("not committed yet:\n" + dirty[:600])
    if not 3 <= lines <= REPORT_MAX:
        bad.append("%s has %d lines: it needs 3 to %d (template: %s/templates/report.md)" % (report, lines, REPORT_MAX, c.KIT))
    if d["kind"] == "code" and not nothing:
        if ahead == "0":
            bad.append("no commit of yours on the branch. Nothing had to change? say so: ctl ready \"<why>\" --nothing")
        elif (d.get("checked") or {}).get("sha") != tip or d["checked"]["rc"]:
            bad.append("the check has not passed on your last commit %s: run `ctl check` first" % tip[:9])
        elif proof_of(d) != d["checked"].get("proof", ""):
            bad.append("the proof command in your brief has not run yet: `ctl check` runs it")
        else:
            both = c.clash(c.fresh_line(), tip)
            if both:
                bad.append("it clashes with the newest %s in %s: merge that into your branch, keep what both sides meant, check again" % (c.conf("LINE"), ", ".join(both)))
        if c.pr_style() and not bad:
            extra["pr"] = pull_request(d, tip, bad)
    elif ahead != "0":
        bad.append("a %s worker commits nothing, but the branch has %s new commits" % (d["kind"], ahead))
    if d["kind"] == "review":
        m = re.match(r"(MERGE|FIX): high (\d+), medium (\d+)\b", line)
        if not m:
            bad.append("a review starts with its verdict and the counts, like this: MERGE: high 0, medium 0, low 2. Or: FIX: high 1, medium 0, low 0")
        elif m.group(1) == "MERGE" and int(m.group(2)) + int(m.group(3)):
            bad.append("high or medium findings mean FIX, not MERGE")
    if bad:
        raise c.Stop("NOT READY\n- " + "\n- ".join(bad), 2)
    c.change(worker, state="ready", now=None, ready={"sha": tip, "line": line, "at": c.stamp(), "nothing": nothing, **extra})
    L = c.launcher()
    try:
        L.ring(d, "ready", "%s: READY" % worker, line, report)
    except c.Stop as e:
        c.say("(recorded; the app's own message failed, control's watch picks it up: %s)" % e)
    L.note(d, "in-review", "READY: " + line)
    c.say("Recorded. Stop here: control reviews and merges. If it needs something from you, a note comes into this chat.")


def pull_request(d, tip, bad):
    rc, out, err = c.run(["gh", "pr", "view", d["branch"], "--json", "number,headRefOid,baseRefName,state,url,statusCheckRollup"], d["path"])
    p = json.loads(out) if rc == 0 else {}
    if not p or p["state"] != "OPEN":
        bad.append("no open pull request for %s: push the branch and open one against %s" % (d["branch"], c.conf("LINE")))
    elif p["headRefOid"] != tip:
        bad.append("the pull request shows %s, your last commit is %s: push it" % (p["headRefOid"][:9], tip[:9]))
    elif p["baseRefName"] != c.conf("LINE"):
        bad.append("the pull request goes to %s, it must go to %s" % (p["baseRefName"], c.conf("LINE")))
    else:
        import ship
        _, wait, red, _ = ship.required(p)
        if red:
            bad.append("red on GitHub: %s (%s). Mend it, `ctl check`, push, then ready again" % (", ".join(red), p["url"]))
        elif wait:
            bad.append("GitHub still checks: %s. Wait in the background (gh pr checks %s --watch), then ready again" % (", ".join(wait), p["number"]))
    return p.get("number")


# ---------------------------------------------------------------- close
def landed(d):
    """Proof that a worker's commits are on the line: an ancestor of it, or its pull request merged at this very commit."""
    tip = c.sha("refs/heads/" + d["branch"]) or c.sha("HEAD", cwd=d["path"])
    if tip == d["base"] or c.git_ok("merge-base", "--is-ancestor", tip, c.line_ref()):
        return True, tip
    return (d.get("merged") or {}).get("sha") == tip, tip


def close(worker, drop=""):
    """End the chat and remove the folder and its row. Only when nothing can be lost; the branch stays unless git proves it merged."""
    d = c.load(worker)
    path = d.get("path") or ""
    if os.path.isdir(path):
        dirty = c.git("status", "--porcelain", cwd=path)
        if dirty:
            raise c.Stop("not closed: the folder holds unsaved work. Have it committed or name why it can go.\n" + dirty[:600])
        head = c.sha("HEAD", cwd=path)
        if head and not c.git("for-each-ref", "--contains", head, "--count=1", "refs/heads", "refs/remotes"):
            raise c.Stop("not closed: no branch holds the commit this folder stands on (%s), so it would be lost. Keep it: git -C %s branch %s-rest" % (head[:9], shlex.quote(path), worker))
    import ship
    r = ship.rel()
    if r.get("state") == "going" and r.get("worker") == worker and not r.get("new"):
        raise c.Stop("not closed: its merge was cut in the middle. First: %s" % ship.again(r))
    if d["state"] in ("working", "asking") and not drop:
        raise c.Stop("not closed: %s is still %s. Wait for its READY, or `ctl close %s --drop \"<why>\"`." % (worker, d["state"], worker))
    if d["kind"] == "code" and not (d.get("ready") or {}).get("nothing") and d.get("branch"):
        done, tip = landed(d)
        if not done and not drop:
            raise c.Stop("not closed: %s (%s) is not on %s. Merge it, or `ctl close %s --drop \"<why>\"` (the branch stays)."
                         % (d["branch"], tip[:9], c.conf("LINE"), worker))
    tip = c.sha("refs/heads/" + d["branch"]) if d.get("branch") else ""
    if path:
        c.launcher().close(d)
    gone = bool(tip) and (tip == d["base"] or c.git_ok("merge-base", "--is-ancestor", tip, c.line_ref())) and \
        c.git_ok("branch", "-D", d["branch"])
    c.change(worker, state="closed")
    c.log("closed %s%s. Branch %s was at %s%s" % (worker, ": dropped, " + drop if drop else "", d.get("branch"), tip,
                                                " (deleted, it is on the line)" if gone else " (kept)"))
    lesson = re.search(r"^FOR CONTROL:(.*)", c.read(os.path.join(c.worker_dir(worker), "REPORT.md")), flags=re.S | re.M)
    dest = os.path.join(c.LIVE, "archive", "workers", "%s-%s" % (worker, c.now().strftime("%Y%m%d-%H%M%S")))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.move(c.worker_dir(worker), dest)
    c.say("%s is closed. Its papers: %s" % (worker, dest))
    if lesson and len(lesson.group(1).strip(" <>-.\n")) > 5:
        c.say("It left this for you:\n  %s\nWill the next worker need it? A check or a test first; else one line in PROJECT.md." % lesson.group(1).strip()[:900].replace("\n", "\n  "))
