"""What is going on: the table for the owner, the list of what control owes, and the job that wakes control."""
import json
import os
import re
import time

import common as c

NOTICE = re.compile(r"limit reached|hit your .{0,20}limit|usage limit|log ?in (again|to)|login (changed|expired)|trust (this|the files)|"
                    r"Do you want to|Select an account|❯ 1\. ", re.I)
QUIET = 3  # minutes a chat may rest without READY before that is news


def picture():
    """Every open worker with what the app says about its chat right now: working, idle, prompt, gone."""
    open_ones = c.workers(c.OPEN + ("failed",))
    seen = c.launcher().agents() if open_ones else {}
    for d in open_ones:
        d["chat"] = seen.get(os.path.realpath(d.get("path") or "/none"), {"state": "gone", "minutes": 0, "last": ""})
    return open_ones


def owed(open_ones):
    """[(key, minutes old, text)]: everything that waits for control, most urgent first. It comes from the state on file, so nothing
    is lost when a message was missed or this chat was cut: an item stays until what it asks for has been done."""
    out, L = [], c.launcher()
    for d in open_ones:
        worker, s, chat = d["worker"], d["state"], d["chat"]
        for i, q in enumerate(d.get("asks", [])):
            if not q.get("answered"):
                out.append((0 if q["stopped"] else 3, "%s ask %d" % (worker, i), c.minutes_since(q["at"]),
                            "%s ASKS: %s\n    -> ctl answer %s \"<answer>\"" % (worker, q["text"], worker)))
        if s == "ready":
            r = d["ready"]
            todo = ("read its report, then ctl close %s" % worker) if d["kind"] != "code" or r.get("nothing") else \
                "review it, then ctl merge %s" % worker
            out.append((2, "%s ready %s" % (worker, r["at"]), c.minutes_since(r["at"]),
                        "%s READY %s: %s\n    -> %s" % (worker, r["sha"][:9], r["line"], todo)))
        elif s == "merged":
            out.append((4, "%s merged" % worker, c.minutes_since(d["since"]), "%s is merged\n    -> ctl close %s" % (worker, worker)))
        elif s == "failed" or s == "starting" and c.minutes_since(d["since"]) >= 1 and not c.running("launch of " + worker):
            out.append((1, "%s start" % worker, 9, "%s did not start\n    -> ctl %s %s, or close it" % (worker, "restart" if d.get("path") else "launch", worker)))
        elif s == "working":
            quiet = min(chat["minutes"], c.minutes_since(d.get("noted") or d["since"]))
            if chat["state"] == "gone" and c.minutes_since(d["since"]) >= 1:
                out.append((1, worker + " gone", 9, "%s: its chat is gone, its folder is there\n    -> ctl restart %s" % (worker, worker)))
            elif chat["state"] == "prompt" or chat["state"] == "idle" and quiet >= QUIET:
                try:
                    shown = " / ".join(x.strip() for x in L.screen(d, 12))
                except c.Stop:
                    shown = ""
                m = NOTICE.search(shown)
                if chat["state"] == "prompt" or m:
                    out.append((0, worker + " prompt", 9, "%s: a question or notice is on its screen (%s). Press nothing, send nothing: tell the "
                                "owner\n    -> ctl screen %s" % (worker, m.group(0) if m else "permission", worker)))
                else:
                    out.append((1, worker + " idle", 9, "%s stopped %d min ago without READY\n    -> ctl screen %s, then ctl send %s \"<what to do>\""
                                % (worker, quiet, worker, worker)))
            elif chat["state"] == "working" and chat["minutes"] >= int(c.conf("STUCK_MINUTES")):
                out.append((1, worker + " stuck", 9, "%s shows no sign of life for %d min\n    -> ctl screen %s" % (worker, chat["minutes"], worker)))
    stop = c.read(os.path.join(c.LIVE, "STOP")).strip()
    if stop:
        out.append((9, "stop", 9, "the owner stopped the work (%s): nothing starts, merges or goes live until he says go on" % stop))
    rel = json.loads(c.read(os.path.join(c.LIVE, "release.json")) or "{}")
    if rel.get("state") == "open":
        out.append((1, "release %s" % rel["n"], c.minutes_since(rel.get("at")), "release %s went live at %s and is not closed: nothing else merges\n    -> look at the live "
                    "product, then ctl release done \"<what you checked>\"" % (rel["n"], rel.get("at"))))
    elif rel.get("state") in ("going", "backing") and not c.running("merge"):
        import ship
        out.append((0, "cut %s %s" % (rel["n"], rel.get("at")), 9, "%s\n    -> %s" % (
            "release %s is being taken back by hand" % rel["n"] if rel.get("by_hand") else
            "%s %s was cut in the middle, or its command failed: nobody knows yet what his users see" % ("the take-back of release" if rel["state"] == "backing" else "release", rel["n"]), ship.again(rel))))
    return [x[1:] for x in sorted(out, key=lambda x: x[0])]


def show(items):
    """Say it, and remember it as seen, but only when control itself looks: anyone else's look must not silence its wake-up."""
    if control() == c.launcher().me():
        c.write(os.path.join(c.LIVE, ".shown"), "\n".join(k for k, _, _ in items) + "\n")
    c.say("\n".join("- " + t for _, _, t in items) if items else "Nothing waits for control.")


def next_():
    show(owed(picture()))


def patience(key, text):
    """Minutes an item may wait before it wakes control. READY and a stopped question: the app's own bell rings first. Merged, or a release
    just out: control did that itself a moment ago and is surely going on with it. His stop: nothing to do."""
    bell = 2 if c.launcher().BELL else 0
    return {"merged": 5, "release": 10, "stop": 10**6}.get(key.split()[-1] if key.endswith("merged") else key.split()[0],
                                                          bell if " ready " in key or "I STOPPED" in text else 0)


def control():
    return json.loads(c.read(os.path.join(c.LIVE, "CONTROL.json")) or "{}").get("chat")


def wake(minutes="60"):
    """One background job. It ends, and so wakes control, when something new waits that `ctl next` has not shown yet, or when time is up."""
    end, tick, mine = time.time() + 60 * int(minutes), float(os.environ.get("CONTROL_TICK", 20)), control()
    with c.lock("wake", wait=10):  # an old control chat's watch needs a moment to see that it is over
        while True:
            try:
                items = owed(picture())
                shown = c.read(os.path.join(c.LIVE, ".shown")).splitlines()
                still = [k for k in shown if k in [i[0] for i in items]]
                if still != shown:  # what is over is forgotten, so the same worker stopping a second time is news again
                    c.write(os.path.join(c.LIVE, ".shown"), "\n".join(still) + "\n")
                    shown = still
                fresh = [i for i in items if i[0] not in shown and i[1] >= patience(i[0], i[2])]
                if fresh or time.time() > end:
                    c.say("time is up; the whole list:" if not fresh else "new:")
                    show(items)
                    c.say("Act on it, then start `ctl wake` in the background again.")
                    return 0
            except c.Stop as e:
                if time.time() > end:
                    raise
                c.say("could not look (%s); trying again" % e)
            look = time.time() + tick
            while time.time() < look:
                time.sleep(min(2, tick))
                if control() != mine:
                    c.say("another chat is control now: this watch is over")
                    return 0


def eta(d):
    """An estimate, and it says so: the worker's own last word on it, else the brief's minutes."""
    if d["state"] != "working":
        return "none"
    n = d.get("now") or {}
    left = n["left"] - c.minutes_since(n["at"]) if n.get("left") is not None else d["minutes"] - c.minutes_since(d["started"])
    return "~%d min" % left if left > 0 else "late: was due %d min ago" % -left


WORDS = {"asking": "waits for an answer", "ready": "finished, waits for control", "merged": "merged, to be closed", "starting": "starting", "failed": "did not start"}


def status():
    rows = [("control", "this chat", "working", "none")]
    open_ones = picture()
    for d in open_ones:
        chat = {"idle": "stopped", "gone": "chat is gone", "prompt": "question on its screen"}.get(d["chat"]["state"], "working")
        doing = (d.get("now") or {}).get("text") or {"ready": (d.get("ready") or {}).get("line")}.get(d["state"]) or d["kind"] + " work"
        rows.append((d["worker"], doing[:80], WORDS.get(d["state"], chat), eta(d)))
    c.say(c.table(rows, ("Agent", "Doing now", "State", "ETA (estimate)")))
    c.say()
    line, live = c.sha(c.line_ref()), c.sha(("origin/" if c.pr_style() else "") + c.conf("LIVE")) if c.conf("LIVE") else ""
    if line and live:
        n = c.git("rev-list", "--count", "--first-parent", "%s..%s" % (live, line), ok=False)
        if not [f for _, f in c.changed(live, line) if not c.matches(f, c.globs("PROTECTED"))]:
            n = "0"  # only control's own papers, or work that was taken back
        c.say("On %s and not live yet: %s change%s." % (c.conf("LINE"), n, "" if n == "1" else "s"))
    show(owed(open_ones))
