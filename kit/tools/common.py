"""Shared by every ctl command: where things are, the settings, one JSON file per worker, the log, git.

The project's main folder holds the one live state (.control/live). Workers sit in other folders (git worktrees) that may
carry their own, older copy of .control: ctl.py always hands over to the main folder's copy, so there is one state and one
version of the tools per project, and nothing outside the project.
"""
import contextlib
import datetime
import fcntl
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
import unicodedata

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .control
ROOT = os.path.dirname(KIT)  # the project's main folder
LIVE = os.path.join(KIT, "live")
WORKERS = os.path.join(LIVE, "workers")
LOG_MAX, STATE_MAX = 300, 60  # lines


class Stop(Exception):
    """A refusal or a failure, said in plain words. code: 1 failed, 2 wrong use, 3 conflict, 4 needs the owner's yes, 75 wait."""

    def __init__(self, text, code=1):
        super().__init__(text)
        self.code = code


def run(cmd, cwd=None, timeout=120, stdin=None):
    """(exit code, stdout, stderr). A missing program or a timeout is an exit code, never an exception."""
    try:
        p = subprocess.run(cmd, cwd=cwd or ROOT, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, encoding="utf-8", errors="replace")
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "%s is not installed" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "%s did not answer in %d s" % (cmd[0], timeout)


def git(*args, cwd=None, ok=True, timeout=300):
    """git's output, stripped. ok=True: a failure stops the command with git's own words."""
    rc, out, err = run(["git", "-c", "core.quotePath=false"] + list(args), cwd, timeout)  # file names as they are, in any alphabet
    if rc and ok:
        raise Stop("git %s: %s" % (" ".join(args[:3]), (err or out).strip()[:600]))
    return out.strip() if rc == 0 else ""


def changed(*args, cwd=None):
    """[(letter, file)] of a `git diff`, each name exactly as it is on disk; a moved file counts as one deleted and one added."""
    rc, out, err = run(["git", "diff", "--name-status", "--no-renames", "-z"] + list(args), cwd, 300)
    if rc:
        raise Stop("git diff %s: %s" % (" ".join(args), err.strip()[:600]))
    parts = out.split("\0")
    return list(zip(parts[0::2], parts[1::2]))


def git_too_old():
    """The way back and the clash warning need `git merge-tree --merge-base`, which came with git 2.40. "" = new enough."""
    text = run(["git", "--version"])[1].strip()
    m = re.search(r"(\d+)\.(\d+)", text)
    return "" if m and (int(m.group(1)), int(m.group(2))) >= (2, 40) else "%s is too old, 2.40 or newer is needed: `brew install git`" % (text or "git")


def git_ok(*args, cwd=None):
    return run(["git"] + list(args), cwd)[0] == 0


def sha(ref, cwd=None):
    return git("rev-parse", "--verify", "-q", ref + "^{commit}", cwd=cwd, ok=False)


# ---------------------------------------------------------------- settings
def read_conf(path):
    out = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            m = re.match(r"\s*([A-Z][A-Z0-9_]*)\s*=(.*)$", line)
            if m:
                out[m.group(1)] = re.sub(r"\s+#\s.*$", "", m.group(2)).strip()  # " # " starts a comment
    return out


DEFAULTS = {"SHIP": "local", "LINE": "main", "MAX_WORKERS": "3", "STUCK_MINUTES": "20", "NEEDS_YES": "release",
            "MERGE_METHOD": "squash", "HEAVY_SCOPE": "laptop", "HEAVY_WAIT_MINUTES": "90", "LAUNCHER": "orca",
            "CHECK_TIMEOUT_MINUTES": "60"}


def conf(key=None):
    c = dict(DEFAULTS)
    c.update(read_conf(os.path.join(KIT, "models.conf")))
    c.update({k: v for k, v in read_conf(os.path.join(KIT, "control.conf")).items() if v})
    c.setdefault("PROJECT", os.path.basename(ROOT))
    return c if key is None else c.get(key, "")


def listed(text):
    """A list with commas, from the settings or a brief. A name may hold spaces."""
    return [re.sub(r"^\./(?=.)", "", x.strip().strip("`")) for x in text.split(",") if x.strip().strip("`")]


def globs(key):
    return listed(conf(key))


def plain(name):
    """A Mac takes Pay/ and pay/ for one folder, and has two ways to write é: neither may slip past a list."""
    return unicodedata.normalize("NFC", name).casefold()


def matches(path, patterns):
    """`dir/` and `dir` mean everything under it; `*` also crosses folders; `**/x/` also matches x at the top. `[` is a letter like any
    other (Next.js: app/[id]/)."""
    path = plain(path)
    for p in patterns:
        p = plain(p).replace("[", "[[]")
        for q in (p, p[3:]) if p.startswith("**/") else (p,):
            if any(fnmatch.fnmatchcase(path, x) for x in (q, q.rstrip("/"), q.rstrip("/") + "/*")):
                return True
    return False


def no_comma(patterns, tracked):
    """Entries that look like several names with the comma forgotten: such a list would silently match nothing."""
    return [p for p in patterns if " " in p and not any(matches(f, [p]) for f in tracked) and any(matches(f, p.split()) for f in tracked)]


def pr_style():
    return conf("SHIP") == "pr"


def clash(a, b):
    """The files two commits would fight over if merged now. Touches no folder. A commit that is not there is an error, never "no clash"."""
    if not sha(a) or not sha(b):
        raise Stop("cannot compare %s with %s: one of them does not exist" % (a, b))
    rc, out, err = run(["git", "-c", "core.quotePath=false", "merge-tree", "--write-tree", "--name-only", "--no-messages", a, b])
    if rc not in (0, 1):
        raise Stop("git cannot compare %s with %s: %s" % (a[:9], b[-40:], git_too_old() or err.strip()[:300]))
    return out.splitlines()[1:] if rc else []


def line_ref():
    """The line: the branch workers start from and land on. With pull requests it is GitHub's copy that counts."""
    return "origin/" + conf("LINE") if pr_style() else conf("LINE")


def fresh_line(papers=False):
    """The line's newest commit, fetched first when it lives on GitHub; a local line is made from the live branch once. papers=True: take in
    control's own papers too; only for whoever holds the merge lock, or the line would move under a merge that is being checked."""
    if pr_style():
        git("fetch", "-q", "origin", conf("LINE"))
    elif not sha("refs/heads/" + conf("LINE")):
        start = sha(conf("LIVE")) if conf("LIVE") else ""
        if not start:
            raise Stop("the line `%s` does not exist and LIVE names no branch to make it from" % conf("LINE"), 2)
        git("branch", conf("LINE"), start)
        log("made the line %s at %s" % (conf("LINE"), start[:9]))
    elif papers:
        own_papers()
    tip = sha(line_ref())
    if not tip:
        raise Stop("no commit at %s" % line_ref())
    return tip


def own_papers():
    """Local style: control commits its own files (.control, rules) on the live branch, where the main folder stands. They flow into the line
    by themselves. Anything else on the live branch that the line lacks is left for control to look at."""
    live, line = sha(conf("LIVE")) if conf("LIVE") else "", sha("refs/heads/" + conf("LINE"))
    if not live or git_ok("merge-base", "--is-ancestor", live, line) or git("branch", "--show-current", ok=False) == conf("LINE"):
        return
    files = [f for _, f in changed("%s...%s" % (line, live))]
    if not files or [f for f in files if not matches(f, globs("PROTECTED"))] or clash(line, live):
        return
    tree = git("merge-tree", "--write-tree", line, live).splitlines()[0]
    new = git("commit-tree", tree, "-p", line, "-p", live, "-m", "Take in control's own files from " + conf("LIVE"))
    git("update-ref", "refs/heads/" + conf("LINE"), new, line)
    log("%s took in control's own files from %s: %s" % (conf("LINE"), conf("LIVE"), ", ".join(files[:6])))


# ---------------------------------------------------------------- time, log, files
def now():
    return datetime.datetime.now().replace(microsecond=0)


def stamp():
    return now().isoformat(sep=" ")


def minutes_since(text):
    return max(0, int((now() - datetime.datetime.fromisoformat(text)).total_seconds() // 60)) if text else 0


@contextlib.contextmanager
def lock(name, wait=True):
    """One holder at a time inside this project. Freed by the system when the process ends, however it ends. wait: True, or how many seconds."""
    os.makedirs(LIVE, exist_ok=True)
    end = time.time() + int(wait)
    with open(os.path.join(LIVE, ".%s.lock" % name), "a") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | (0 if wait is True else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.time() >= end:
                    raise Stop("another %s is running in this project; try again when it has ended" % name, 75)
                time.sleep(0.5)
        yield


def running(name):
    """Does somebody hold this lock right now?"""
    try:
        with lock(name, wait=False):
            return False
    except Stop:
        return True


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def log(text):
    """One line in live/LOG.md. Past LOG_MAX lines the older two thirds move to live/archive/."""
    path = os.path.join(LIVE, "LOG.md")
    with lock("log"):
        lines = read(path).splitlines()
        if len(lines) >= LOG_MAX:
            old = os.path.join(LIVE, "archive", "LOG-%s.md" % now().strftime("%Y%m%d-%H%M%S"))
            cut = LOG_MAX * 2 // 3
            write(old, "\n".join(lines[:cut]) + "\n")
            lines = lines[cut:]
        lines.append("%s  %s" % (now().strftime("%Y-%m-%d %H:%M"), " ".join(text.split())))
        write(path, "\n".join(lines) + "\n")


# ---------------------------------------------------------------- workers ("workers")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}$")
OPEN = ("starting", "working", "asking", "ready", "merged", "taken")


def worker_dir(worker):
    if not NAME.match(worker or ""):
        raise Stop("`%s` is no worker name: small letters, digits and dashes" % worker, 2)
    return os.path.join(WORKERS, worker)


def load(worker, must=True):
    text = read(os.path.join(worker_dir(worker), "worker.json"))
    if not text and must:
        raise Stop("no worker `%s` here. Open ones: %s" % (worker, ", ".join(d["worker"] for d in workers()) or "none"), 2)
    return json.loads(text) if text else {}


def change(worker, edit=None, **fields):
    """Write fields into the worker's record; a new state is dated and kept in its short history. edit(record) returns more fields, worked out
    on the record as it is now: control and the worker write at the same time, so what depends on the old value is never taken from a copy."""
    with lock("workers"):
        d = load(worker, must=False) or {"worker": worker, "asks": [], "history": []}
        fields.update(edit(d) or {} if edit else {})
        if "state" in fields and fields["state"] != d.get("state"):
            d["history"].append("%s %s" % (stamp(), fields["state"]))
            d["since"] = stamp()
        d.update(fields)
        write(os.path.join(worker_dir(worker), "worker.json"), json.dumps(d, indent=1, sort_keys=True) + "\n")
        return d


def workers(states=OPEN):
    out = []
    for name in sorted(os.listdir(WORKERS)) if os.path.isdir(WORKERS) else []:
        if NAME.match(name):
            d = load(name, must=False)
            if d and (states is None or d.get("state") in states):
                out.append(d)
    return out


def my_worker(must=True):
    """The worker whose folder this command was started in."""
    here = os.path.realpath(git("rev-parse", "--show-toplevel", cwd=os.getcwd(), ok=False) or os.getcwd())
    for d in workers():
        if d.get("path") and os.path.realpath(d["path"]) == here:
            return d
    if must:
        raise Stop("this folder belongs to no open worker of %s: %s" % (conf("PROJECT"), here), 2)


# ---------------------------------------------------------------- the brief's first lines
def brief(worker):
    """The brief's header (`key: value` lines under the first heading) as a dict, plus its text."""
    text = read(os.path.join(worker_dir(worker), "BRIEF.md"))
    if not text:
        raise Stop("no brief at %s: make one with `ctl new code %s`" % (os.path.join(worker_dir(worker), "BRIEF.md"), worker), 2)
    head = {"text": text}
    for line in text.splitlines()[1:]:
        m = re.match(r"^([a-z]+):\s*(.*?)\s*(?:<!--.*)?$", line)
        if m:
            head[m.group(1)] = m.group(2)
        elif line.startswith("## "):
            break
    head["files"] = [p for p in listed(head.get("files", "")) if p != "none"]
    return head


# ---------------------------------------------------------------- who is control, and the launcher
def launcher():
    """The one file that knows the app the chats run in. LAUNCHER = a name in launchers/ or a path to a .py file."""
    import importlib.util
    name = conf("LAUNCHER")
    path = name if name.endswith(".py") else os.path.join(KIT, "launchers", name + ".py")
    spec = importlib.util.spec_from_file_location("launcher", os.path.expandvars(path))
    if not spec or not os.path.exists(os.path.expandvars(path)):
        raise Stop("LAUNCHER=%s: no such file %s" % (name, path), 2)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def control_only():
    """Two chats must never both act as control. The chat that ran `ctl takeover` last is control."""
    c = json.loads(read(os.path.join(LIVE, "CONTROL.json")) or "{}")
    me = launcher().me()
    if not c:
        raise Stop("no chat is control here yet: run `ctl takeover` first (only on the owner's word)", 2)
    if c.get("chat") != me:
        raise Stop("another chat is control since %s (%s; this one is %s). Change nothing here. If the owner told you to "
                   "take over, run `ctl takeover`." % (c.get("since"), c.get("chat"), me), 2)


def not_stopped():
    """The owner said stop: nothing new starts, merges or goes live until he says go on."""
    words = read(os.path.join(LIVE, "STOP")).strip()
    if words:
        raise Stop("the owner stopped the work (%s). When he says go on: ctl go-on \"<his words>\"" % words, 4)


def table(rows, head):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(out + ["| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in r) + " |" for r in rows])


def say(text=""):
    print(text)
    sys.stdout.flush()
