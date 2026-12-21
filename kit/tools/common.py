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
                           timeout=timeout, universal_newlines=True, errors="replace")
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "%s is not installed" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "%s did not answer in %d s" % (cmd[0], timeout)


def git(*args, cwd=None, ok=True, timeout=300):
    """git's output, stripped. ok=True: a failure stops the command with git's own words."""
    rc, out, err = run(["git"] + list(args), cwd, timeout)
    if rc and ok:
        raise Stop("git %s: %s" % (" ".join(args[:3]), (err or out).strip()[:600]))
    return out.strip() if rc == 0 else ""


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


def globs(key):
    return [g for g in re.split(r"[,\s]+", conf(key)) if g]


def matches(path, patterns):
    """`dir/` means everything under it; `*` also crosses folders; `**/x/` also matches x at the top."""
    for p in patterns:
        p = p + "*" if p.endswith("/") else p
        if fnmatch.fnmatch(path, p) or (p.startswith("**/") and fnmatch.fnmatch(path, p[3:])):
            return True
    return False


def pr_style():
    return conf("SHIP") == "pr"


def clash(a, b):
    """The files two commits would fight over if merged now. Touches no folder. A commit that is not there is an error, never "no clash"."""
    if not sha(a) or not sha(b):
        raise Stop("cannot compare %s with %s: one of them does not exist" % (a, b))
    rc, out, _ = run(["git", "merge-tree", "--write-tree", "--name-only", "--no-messages", a, b])
    return out.splitlines()[1:] if rc == 1 else []


def line_ref():
    """The line: the branch workers start from and land on. With pull requests it is GitHub's copy that counts."""
    return "origin/" + conf("LINE") if pr_style() else conf("LINE")


def fresh_line():
    """The line's newest commit, fetched first when it lives on GitHub; a local line is made from the live branch once."""
    if pr_style():
        git("fetch", "-q", "origin", conf("LINE"))
    elif not sha("refs/heads/" + conf("LINE")):
        start = sha(conf("LIVE")) if conf("LIVE") else ""
        if not start:
            raise Stop("the line `%s` does not exist and LIVE names no branch to make it from" % conf("LINE"), 2)
        git("branch", conf("LINE"), start)
        log("made the line %s at %s" % (conf("LINE"), start[:9]))
    else:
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
    files = git("diff", "--name-only", "%s...%s" % (line, live)).splitlines()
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
    """One holder at a time inside this project. Freed by the system when the process ends, however it ends."""
    os.makedirs(LIVE, exist_ok=True)
    with open(os.path.join(LIVE, ".%s.lock" % name), "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise Stop("another %s is running in this project; try again when it has ended" % name, 75)
        yield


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


def change(worker, **fields):
    """Write fields into the worker's record; a new state is dated and kept in its short history."""
    with lock("workers"):
        d = load(worker, must=False) or {"worker": worker, "asks": [], "history": []}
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


def inbox(worker, word, text):
    path = os.path.join(LIVE, "inbox", worker + ".md")
    write(path, read(path) + "%s  %s  %s\n" % (stamp(), word, " ".join(text.split())))


def my_worker():
    """The worker whose folder this command was started in."""
    here = os.path.realpath(git("rev-parse", "--show-toplevel", cwd=os.getcwd(), ok=False) or os.getcwd())
    for d in workers():
        if d.get("path") and os.path.realpath(d["path"]) == here:
            return d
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
    head["files"] = [p for p in re.split(r"[,\s]+", head.get("files", "")) if p and p != "none"]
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
