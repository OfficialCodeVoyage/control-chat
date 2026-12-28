"""One heavy job at a time, the health check, and taking over as the control chat."""
import fcntl
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import time

import common as c


# ---------------------------------------------------------------- one heavy job at a time
def heavy(label, cmd, cwd=None, logfile=None, timeout=None):
    """Run a heavy command when no other one runs. HEAVY_SCOPE=laptop: one lock file in /tmp for every project with this kit on this
    Mac: the only thing projects share; it holds the name of the running job, no work. HEAVY_SCOPE=project: this project only."""
    if os.environ.get("CONTROL_HEAVY"):  # already inside a heavy job
        with open(logfile or os.devnull, "w") as out:
            try:
                return subprocess.call(cmd, cwd=cwd, timeout=timeout, **({"stdout": out, "stderr": subprocess.STDOUT} if logfile else {}))
            except subprocess.TimeoutExpired:
                return 124
    path = "/tmp/control-heavy-%d.lock" % os.getuid() if c.conf("HEAVY_SCOPE") == "laptop" else os.path.join(c.LIVE, ".heavy.lock")
    end, told = time.time() + 60 * int(c.conf("HEAVY_WAIT_MINUTES")), 0
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)  # /tmp is open to all: never follow a link, never use a stranger's file
    if os.fstat(fd).st_uid != os.getuid() or not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise c.Stop("%s is not this user's file: remove it, or set HEAVY_SCOPE=project" % path)
    with os.fdopen(fd, "r+") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > end:
                    raise c.Stop("the heavy-job lock stayed busy for %s min: %s" % (c.conf("HEAVY_WAIT_MINUTES"), c.read(path).strip()), 75)
                if time.time() - told > 300:
                    c.say("waiting for another heavy job: " + (c.read(path).strip() or "unknown"))
                    told = time.time()
                time.sleep(2)
        f.seek(0)
        f.truncate(0)
        f.write("%s / %s, pid %d, since %s\n" % (c.conf("PROJECT"), label, os.getpid(), c.stamp()))
        f.flush()
        out = open(logfile, "w") if logfile else None
        p = subprocess.Popen(["/usr/bin/nice", "-n", "15"] + cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT if out else None,
                             start_new_session=True, close_fds=True, env=dict(os.environ, CONTROL_HEAVY="1"))

        if os.path.exists("/usr/bin/caffeinate"):  # the Mac does not fall asleep in the middle of it
            subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

        def stop(*_):
            os.killpg(p.pid, signal.SIGTERM)
            raise c.Stop("stopped: " + label, 130)
        old = [signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)]
        try:
            return p.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            return 124
        finally:
            for s, h in zip((signal.SIGTERM, signal.SIGINT, signal.SIGHUP), old):
                signal.signal(s, h)
            f.truncate(0)
            if out:
                out.close()


# ---------------------------------------------------------------- the health check
def doctor(quiet=False):
    """One line per thing. FIX = something is broken and what to do; NOTE = worth knowing. Exit 1 when a FIX is there."""
    fix, note, fine = [], [], []

    def ok(good, yes, no, soft=False):
        (fine if good else note if soft else fix).append(yes if good else no)
    ok(os.path.isdir(os.path.join(c.ROOT, ".git")), "main folder: " + c.ROOT, "%s is not the project's main folder" % c.ROOT)
    good, text = c.launcher().ready()
    ok(good, text, text)
    ok(not c.git_too_old(), "git is new enough", c.git_too_old())
    branch = c.git("branch", "--show-current", ok=False)
    tracked = c.git("ls-files", ".control", ok=False)
    ok(tracked, "the kit is committed (branch %s)" % branch, ".control is not committed yet: a fresh copy of the project would not have it", soft=True)
    ok(c.git_ok("check-ignore", "-q", ".control/live/LOG.md"), "live state stays out of git", ".control/live is not ignored by git: "
       "write one line with * into .control/live/.gitignore")
    if c.pr_style():
        ok(c.run(["gh", "auth", "status"])[0] == 0, "GitHub answers", "`gh` is not signed in: the owner types `! gh auth login`")
        ok(c.conf("CI_CHECK") not in ("", "none"), "merges wait for the GitHub check `%s`" % c.conf("CI_CHECK"), "CI_CHECK is %s" % (
            "none: nothing on GitHub holds a merge back" if c.conf("CI_CHECK") else "empty: merges wait for every check GitHub shows"), soft=True)
    ok(c.conf("CHECK"), "check: " + c.conf("CHECK"), "CHECK is empty in control.conf: nothing can be proven")
    odd = [w for w in re.split(r"[,\s]+", c.conf("NEEDS_YES").lower()) if w and w not in ("release", "merge", "back")]
    ok(not odd, "needs his yes: " + c.conf("NEEDS_YES"), "NEEDS_YES in control.conf says `%s`: it knows only release, merge, back" % " ".join(odd))
    lost = [x for key in ("RISKY", "PROTECTED") for x in c.no_comma(c.globs(key), c.git("ls-files", ok=False).splitlines())]
    ok(not lost, "RISKY and PROTECTED can be read", "control.conf: a comma is missing between the names in `%s`: as it stands it protects nothing" % "; ".join(lost))
    ok(sha_line(), "the line %s is at %s" % (c.line_ref(), sha_line()[:9]), "the line %s does not exist yet (made at the first launch)" % c.line_ref(), soft=True)
    free = shutil.disk_usage(c.ROOT).free // 10**9
    ok(free >= 10, "%d GB free" % free, "only %d GB free on this disk" % free)
    load = os.getloadavg()[0]
    ok(load < 2 * (os.cpu_count() or 8), "load %.0f" % load, "the laptop is busy (load %.0f on %d cores): open fewer workers" % (load, os.cpu_count() or 8), soft=True)
    for name, top in (("live/STATE.md", c.STATE_MAX), ("PROJECT.md", 120), ("WORKER-RULES.md", 120), ("RUNBOOK.md", 250)):
        n = len(c.read(os.path.join(c.KIT, name)).splitlines())
        ok(n <= top, "%s: %d lines" % (name, n), "%s has %d lines, at most %d: cut what is done or old" % (name, n, top))
    mine, theirs = c.conf("MODEL_OPUS") + c.conf("MODEL_SONNET"), c.read(os.path.expanduser("~/.claude/CLAUDE.md"))
    newer = [m for m in re.findall(r"claude-(?:opus|sonnet)-\d+(?:-\d+)?", theirs) if m not in mine]
    ok(not newer, "models: " + models(), "the owner's own rules name %s, models.conf has %s: update models.conf" % (", ".join(sorted(set(newer))), models()), soft=True)
    for t in fix:
        c.say("FIX   " + t)
    for t in note:
        c.say("NOTE  " + t)
    if not quiet:
        for t in fine:
            c.say("ok    " + t)
    c.say("%d to fix, %d to know, %d fine" % (len(fix), len(note), len(fine)))
    return 1 if fix else 0


def sha_line():
    return c.sha(c.line_ref())


def models():
    return "%s, %s; effort %s" % (c.conf("MODEL_OPUS"), c.conf("MODEL_SONNET"), c.conf("EFFORTS"))


# ---------------------------------------------------------------- one control chat at a time
def takeover():
    """This chat becomes control: its name goes on file, the workers' messages come here, the old chat's commands are refused."""
    L = c.launcher()
    d = c.my_worker(must=False) or next((d for d in c.workers() if d.get("terminal") and d["terminal"] == L.me()), None)
    if d:
        raise c.Stop("this is the chat or the folder of the worker %s: a worker never becomes control. Control's chat stands in %s" % (d["worker"], c.ROOT), 2)
    for d in ("workers", "archive", "releases"):
        os.makedirs(os.path.join(c.LIVE, d), exist_ok=True)
    c.write(os.path.join(c.LIVE, ".gitignore"), "*\n")
    good, text = L.ready(register=True)
    if not good:
        raise c.Stop(text)
    path = os.path.join(c.LIVE, "CONTROL.json")
    old = json.loads(c.read(path) or "{}")
    L.take_over()
    if old.get("chat") != L.me():
        c.write(path, json.dumps({"chat": L.me(), "since": c.stamp(), "before": old.get("chat")}) + "\n")
        c.log("control is now %s (before: %s)" % (L.me(), old.get("chat")))
    c.say("This chat is control of %s now.%s" % (c.conf("PROJECT"), " The old one (%s) is refused from here on." % old["chat"]
                                                if old and old["chat"] != L.me() else ""))
