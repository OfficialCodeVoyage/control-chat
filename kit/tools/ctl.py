"""ctl: one word per job. The list below is the help text."""
import argparse
import os
import sys

HELP = """ctl <word> ...   (project tools of the control chat; the state is in .control/live)

CONTROL, workers
  new <kind> <worker>         a brief to fill in; kind = code, review, research, design
  brief-check <worker>        what is wrong with the brief (launch runs it too)
  launch <worker>             folder + branch + chat, from the brief
  send <worker> "<text>"      a note to the worker      (--file <path> for a long one)
  answer <worker> "<text>"    the answer to what it asked
  sent <worker>               did every message arrive word for word
  screen <worker> [lines]     what its chat shows now
  restart <worker>            a fresh chat in the same folder   (--proof-ok "<why>" when you changed the proof command in its brief)
  close <worker>              end the chat, remove the folder; refuses while anything could be lost   (--drop "<why>")
CONTROL, overview
  status                      the table for the owner, then what waits for control
  next                        only what waits for control
  wake [minutes]              run in the background: ends when something new waits
CONTROL, shipping
  merge <worker>              finished work onto the line   (--outside-ok "<why>"  --protected-ok
                              --fixes-seen "<what you saw>"  --yes "<his words>")
  release plan | go | done "<checked>" | back      one at a time   (--yes "<his words>"
                              go: --no-checks-ok "<why>" when GitHub checks nothing on the release request)
CONTROL, house
  stop "<his words>" | go-on "<his words>"     nothing starts, merges or goes live in between
  takeover                    this chat becomes control (on the owner's word)
  doctor                      health check
  log "<text>"                one line into live/LOG.md
WORKER (started in the worker's own folder)
  now "<doing>" [minutes]     one line for the status table
  check                       the project's check on your last commit
  ask "<question>" --recommend "<pick>" [--stopped]
  ready "<one line>" [--nothing]
BOTH
  heavy <label> <command...>  one heavy job at a time on this Mac
"""
CONTROL = ("launch", "send", "answer", "restart", "close", "merge", "release", "stop", "go-on")


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import common as c
    first = c.git("worktree", "list", "--porcelain", cwd=c.ROOT, ok=False).split("\n")[0][9:]  # the project's main folder
    other = os.path.join(first, ".control", "tools", "ctl.py")
    if first and os.path.realpath(first) != os.path.realpath(c.ROOT) and os.path.exists(other):
        os.execv(sys.executable, [sys.executable, "-B", other] + argv)
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(HELP)
        return 0
    word, rest = argv[0], argv[1:]
    import health
    import ship
    import watch
    import work
    if word == "heavy":  # its command keeps its own flags
        if len(rest) < 2:
            raise c.Stop("ctl heavy <label> <command...>", 2)
        return health.heavy(rest[0], rest[1:], cwd=os.getcwd())
    p = argparse.ArgumentParser(prog="ctl " + word, add_help=False, allow_abbrev=False)
    p.add_argument("a", nargs="*")
    for f in ("--file", "--drop", "--outside-ok", "--fixes-seen", "--yes", "--recommend", "--no-checks-ok", "--proof-ok"):
        p.add_argument(f, default="")
    for f in ("--protected-ok", "--stopped", "--nothing"):
        p.add_argument(f, action="store_true")
    o = p.parse_args(rest)
    a, words = o.a, {
        "new": (2, lambda: work.new(*a)), "brief-check": (1, lambda: c.say("BRIEF OK `%s`" % a[0]) if work.brief_check(a[0]) else 1),
        "launch": (1, lambda: work.launch(a[0])), "restart": (1, lambda: work.restart(a[0], o.proof_ok)),
        "send": (1, lambda: work.send(a[0], text())), "answer": (1, lambda: work.send(a[0], text(), answers=True)),
        "sent": (1, lambda: work.sent(a[0])), "screen": (1, lambda: work.screen(a[0], int(a[1]) if len(a) > 1 else 20)),
        "close": (1, lambda: work.close(a[0], o.drop)), "status": (0, watch.status), "next": (0, watch.next_), "wake": (0, lambda: watch.wake(*a[:1])),
        "merge": (1, lambda: ship.merge(a[0], o.outside_ok, o.protected_ok, o.yes, o.fixes_seen)),
        "release": (0, lambda: ship.release(a[0] if a else "plan", " ".join(a[1:]), o.yes, o.no_checks_ok)),
        "stop": (1, lambda: halt(" ".join(a))), "go-on": (1, lambda: halt(" ".join(a), on=True)),
        "takeover": (0, health.takeover), "doctor": (0, health.doctor), "log": (1, lambda: c.log(" ".join(a))),
        "now": (1, lambda: work.now(*a[:2])), "check": (0, work.check), "ask": (1, lambda: work.ask(a[0], o.recommend, o.stopped)),
        "ready": (1, lambda: work.ready(a[0], o.nothing)),
    }

    def text():
        t = c.read(o.file) if o.file else " ".join(a[1:])
        if not t.strip():
            raise c.Stop("nothing to send", 2)
        return t
    def halt(his, on=False):
        c.log("%s: \"%s\"" % ("the owner says go on" if on else "the owner stopped the work", his))
        path = os.path.join(c.LIVE, "STOP")
        if on and os.path.exists(path):
            os.remove(path)
        elif not on:
            c.write(path, "%s, his words: %s\n" % (c.stamp(), his))
        c.say("Going on." if on else "Stopped. Running workers finish what they do; nothing starts, merges or goes live.")
    if word not in words:
        raise c.Stop("no such word: %s. `ctl help` lists them." % word, 2)
    if len(a) < words[word][0]:
        raise c.Stop("ctl %s: something is missing. `ctl help` shows how it is written." % word, 2)
    if word in CONTROL:
        c.control_only()
        if word in ("launch", "merge") or word == "release" and a[:1] == ["go"]:
            c.not_stopped()
    return words[word][1]() or 0


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except Exception as e:  # a refusal is a sentence, not a stack of code lines
        import common
        if not isinstance(e, common.Stop) or os.environ.get("CONTROL_DEBUG"):
            raise
        print(e, file=sys.stderr)
        code = e.code
    sys.exit(code)
