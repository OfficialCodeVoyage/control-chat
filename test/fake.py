"""A launcher without an app, for bin/selftest: folders are real git worktrees, chats are lines in live/fake.json."""
import json
import os
import subprocess

import common as c

BELL = False
FILE = os.path.join(c.LIVE, "fake.json")


def state():
    return json.loads(c.read(FILE) or "{}")


def put(path, **kw):
    s = state()
    s.setdefault(os.path.realpath(path), {"state": "working", "minutes": 0, "last": "", "screen": ["> working"], "heard": []}).update(kw)
    c.write(FILE, json.dumps(s))


def me():
    return os.environ.get("FAKE_CHAT", "nobody")


def ready(register=False):
    return True, "fake app"


def take_over():
    pass


def create(worker, branch, base):
    path = os.path.join(os.environ["FAKE_HOME"], c.conf("PROJECT"), worker)
    c.git("worktree", "add", "-q", "-b", branch, path, base)
    if os.environ.get("FAKE_CUT"):
        os.kill(os.getpid(), 9)
    return path, branch


def start(d, title, prompt_file, model, effort):
    if os.environ.get("FAKE_NO_START"):
        raise c.Stop("the app did not answer")
    put(d["path"], state="working", minutes=0, prompt=c.read(prompt_file))
    return {"dispatch": "d1", "task": "t1", "terminal": "x", "question": None, "got": "%s %s" % (model, effort)}


def stop(d):
    if os.environ.get("FAKE_STUCK"):
        raise c.Stop("the old chat of %s is still there" % d["worker"])
    c.write(os.path.join(c.LIVE, "fake-stopped"), "stopped %s\n" % d["worker"])


def send(d, subject, body):
    if os.environ.get("FAKE_DURING_SEND"):  # what a worker does while the message is on its way
        subprocess.run(["/bin/bash", "-c", os.environ.pop("FAKE_DURING_SEND")])
    put(d["path"], state="working", minutes=0, heard=state()[os.path.realpath(d["path"])]["heard"] + [body])
    return {"question": None}


def ring(d, kind, subject, body, report=""):
    return {"question": "q1"} if kind == "ask" else {}


def agents():
    return state()


def screen(d, lines=20):
    return state()[os.path.realpath(d["path"])]["screen"][-lines:]


def note(d, status, comment):
    pass


def close(d):
    c.git("worktree", "remove", d["path"])
