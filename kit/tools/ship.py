"""Merging finished work onto the line, and releasing the line: one at a time, each with a way back."""
import calendar
import json
import os
import re
import time

import common as c
import work
from work import check_folder, shell

MERGE = os.path.join(c.LIVE, "merge")  # the merge line's own folder (a worktree); nobody works in it
SETUP = os.path.join(c.LIVE, ".merge-setup")  # the lock files its packages were installed for
RELEASE = os.path.join(c.LIVE, "release.json")
STEPS = ("release", "merge", "back")
LOCKFILES = r"(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|uv\.lock|poetry\.lock|requirements[^/]*\.txt|Cargo\.lock|Gemfile\.lock)$"


def gh(*args, must=True):
    rc, out, err = c.run(["gh"] + list(args), timeout=120)
    if rc and must:
        raise c.Stop("gh %s: %s" % (" ".join(args[:3]), (err or out).strip()[:600]))
    return out


def live_ref():
    """What is live now. No LIVE branch: the line itself goes live, so every merge is a release."""
    return ("origin/" if c.pr_style() else "") + c.conf("LIVE") if c.conf("LIVE") else c.line_ref()


def need_yes(step, what, yes):
    """The owner's yes is his own words, kept in the log. Without them the command only says what it would do."""
    asked = [w for w in re.split(r"[,\s]+", c.conf("NEEDS_YES").lower()) if w]
    odd = [w for w in asked if w not in STEPS]
    if odd:
        raise c.Stop("NEEDS_YES in control.conf says `%s`: it knows only %s" % (" ".join(odd), ", ".join(STEPS)), 2)
    if step in asked and not yes.strip():
        raise c.Stop("NEEDS THE OWNER'S YES. Say to him in one line: %s\nThen run it again with --yes \"<his words>\"." % what, 4)


def rel():
    return json.loads(c.read(RELEASE) or "{}")


def put(r):
    c.write(RELEASE, json.dumps(r, indent=1) + "\n")


def went(r):
    """Did the live branch take this release already? GitHub's own word counts too: a merge queue may squash."""
    return bool(r.get("landed") or r.get("new") and c.git_ok("merge-base", "--is-ancestor", r["new"], live_ref()))


def again(r):
    """The word that leads on from a release or a take-back that is not finished."""
    if r.get("by_hand"):
        return "take it back by hand (%s), then ctl release done \"taken back: <what you saw>\"" % (c.conf("WAY_BACK") or "WAY_BACK in control.conf is empty")
    if r.get("state") == "backing":
        return "ctl release back"
    if r.get("worker") and not r.get("new"):
        return "ctl merge " + r["worker"] + (" (or give it up: gh pr close %s, then go on)" % r["pr"] if r.get("pr") else "")
    return "ctl release go"


def settle():
    """The record, brought in line with what git and GitHub really hold. A run that was cut, a move that git refused, a button somebody pressed on
    GitHub: the truth is looked up, never guessed, so one ctl word always leads on. Only for whoever holds the merge lock."""
    r = rel()
    if r.get("worker") and r.get("new"):
        on_the_line(r)
    if r.get("state") not in ("planned", "going", "backing") or r.get("by_hand"):
        return r
    if c.pr_style():
        c.git("fetch", "-q", "origin", *{c.conf("LIVE") or c.conf("LINE"), c.conf("LINE")})
    if r["state"] == "backing":
        if not c.git_ok("merge-base", "--is-ancestor", r["back"], c.conf("LIVE") or c.conf("LINE")):  # nothing moved: it is as live as it was
            r["state"] = r.pop("was", "open")
            r.pop("back")
            put(r)
    elif r.get("worker") and not r.get("new"):  # a merge that goes live by itself
        new = merged_as(r)
        if new:
            r["new"] = new
            put(r)
            on_the_line(r)
        elif new == "":
            r = r.get("last") or {}
            put(r)
    elif c.conf("LIVE"):
        p = pull(r["pr"]) if r.get("pr") and not r.get("landed") else {}
        if p.get("state") == "MERGED" and p["headRefOid"] != r["new"] or r["state"] == "planned" and (went(r) or p.get("state") == "MERGED"):
            # somebody merged it himself: the record takes over what really went, and `release go` asks for his yes to that before RELEASE_CMD runs
            new = p["headRefOid"] if p.get("state") == "MERGED" else c.git("merge-base", live_ref(), c.line_ref())
            if new != r["new"]:
                r.update(strange=new, head=r["new"])
            r.update(state="going", new=new, landed=True, words="")
            write_paper(r, os.path.join(c.LIVE, "releases", r["n"] + ".md"))
        elif p.get("state") == "MERGED":
            r["landed"] = True
        elif r["state"] == "going" and not went(r) and p.get("state") != "OPEN":  # open: perhaps in GitHub's merge queue
            r["state"] = "planned"
        put(r)
    return r


def on_the_line(r):
    """The worker of a merge that went live by itself is merged, also when the run was cut before it could say so."""
    d = c.load(r["worker"], must=False)
    if d and d["state"] == "ready" and d["ready"]["sha"] == r.get("sha"):
        c.change(r["worker"], state="merged", merged={"sha": r["sha"], "as": r["new"], "at": c.stamp()})


def merged_as(r):
    """The commit in which the line took this worker's work, "" when it did not, None while GitHub may still do it."""
    line = c.sha(c.line_ref())
    if c.pr_style():
        p = pull(r["pr"])
        if p["state"] == "MERGED" and p["headRefOid"] != r.get("head"):
            r["strange"] = p["headRefOid"]  # finish() lets it go no further without a new yes
        return (p.get("mergeCommit") or {}).get("oid") or line if p["state"] == "MERGED" else None if p["state"] == "OPEN" else ""
    return came_in(r["sha"], r["old"], line) if c.git_ok("merge-base", "--is-ancestor", r["sha"], line) else ""


def came_in(sha, since, tip):
    """The first commit on a branch that holds `sha`; its tip when none is found."""
    way = c.git("rev-list", "--first-parent", "--reverse", "%s..%s" % (since, tip)).split()
    return next((x for x in way if c.git_ok("merge-base", "--is-ancestor", sha, x)), tip)


def own_hand(x, line):
    """What a commit brought. A merge that took in the line: only where it is not what git makes of the two sides. Any other merge: all of it."""
    sides = c.git("rev-list", "--parents", "-n", "1", x).split()[1:]
    start = sides[0] if len(sides) != 2 or sides[1] not in line else c.run(["git", "merge-tree", "--write-tree", "--no-messages"] + sides)[1].split("\n")[0]
    return c.changed(start, x)


def shows(x, sha, line, base):
    """Does the READY commit show all that `x`, merged by hand, brought onto the line? Not when the branch undid or rewrote it since: the line has it still."""
    if c.git_ok("merge-base", "--is-ancestor", line, sha):
        return True  # it holds the whole line, so its own list of files names everything
    if not c.sha(x):
        return False
    if only_line_on_top(x, sha, line):
        return True

    def at(commit, f):
        return c.git("rev-parse", "-q", "--verify", "%s:%s" % (commit, f), ok=False)
    since = base if c.git_ok("merge-base", "--is-ancestor", x, line) else line
    return all(at(sha, f) in (at(x, f), at(line, f)) for _, f in c.changed("%s...%s" % (since, x)))


def unasked(tip):
    """[(worker, its commits)]: the open workers of whom something is in `tip` that never passed the gate: somebody merged it by hand, all or a part, finished or not. What
    is a worker's own and what it only took in from the line, git's own diary of its branch tells."""
    pulls = json.loads(gh("pr", "list", "--base", c.conf("LINE"), "--state", "merged", "--limit", "100", "--json", "number,headRefName,headRefOid,mergedAt")) if c.pr_style() else []
    found = []
    for w in c.workers(("working", "asking", "ready")):
        got, passed = w.get("ready") or {}, w.get("passed") or []
        mine = c.sha("refs/heads/" + (w.get("branch") or "-")) or got.get("sha")
        if w["kind"] != "code" or got.get("nothing") or not mine:
            continue
        way = w["base"] + ".." + tip
        inside, moves = set(c.git("rev-list", way).split()), set(c.git("rev-list", "--first-parent", way).split())
        diary = [x.split(" ", 1) for x in c.git("log", "-g", "--format=%H %gs", "refs/heads/" + w["branch"], ok=False).splitlines()]
        made = {x for x, how in diary if not re.match(r"(branch|reset|fetch)\b|(merge|pull)\b.*: Fast-forward$", how)} | {got.get("sha")}
        if not diary:  # no diary: then all of its branch counts as its own
            made |= set(c.git("rev-list", "--first-parent", w["base"] + ".." + mine).split())
        there = [x for x in inside if x in made] + [x for x in c.git("rev-list", "--first-parent", w["base"] + ".." + mine).split() if x in inside - moves - made]
        there = [x for x in there if not [y for y in passed if c.git_ok("merge-base", "--is-ancestor", x, y)]]
        for p in pulls:
            if p["headRefName"] == w["branch"] and calendar.timegm(time.strptime(p["mergedAt"], "%Y-%m-%dT%H:%M:%SZ")) >= time.mktime(time.strptime(w["started"], "%Y-%m-%d %H:%M:%S")):
                head = p["headRefOid"]
                fetch_head(p, w["branch"])
                if not c.sha(head) or not [y for y in passed if c.git_ok("merge-base", "--is-ancestor", head, y) or only_line_on_top(head, y, tip)]:
                    there.append(head)
        if there:
            found.append((w, there))
    return found


def first_ask(tip, but=""):
    for w in [w for w, _ in unasked(tip) if w["worker"] != but]:
        raise c.Stop("%s is on %s, and ctl did not put it there: nobody asked what a merge must pass. First: %sctl merge %s (or: ctl close %s --drop \"<why>\")" % (
            w["worker"], c.conf("LINE"), "" if w["state"] == "ready" else "it hands in (ctl ready), then ", w["worker"], w["worker"]), 2)


def along(d, r, tip, own="", typed=""):
    """Every merge goes live, and with it all that came onto the line by hand since the last release (`own`: this worker's work did, in that commit). Gives
    the commit his users have now; stops until each worker in it was asked about, and until he said yes to all of it, not only to this one."""
    at = r.get({"done": "new", "taken back": "back" if r.get("back") else "new"}.get(r.get("state"), "")) or ""
    first_ask(tip, "" if own else d["worker"])  # its own work was asked about by the gate just now
    more = []
    if at and not c.git_ok("merge-base", "--is-ancestor", at, tip):
        more, at = ["- the last release (%s) is not in %s any more: somebody rewrote it, so nobody can list what is new" % (at[:9], c.conf("LINE"))], ""
    if not at:
        at = c.sha(own + "^1") if own else tip
    for row in c.git("log", "--first-parent", "--format=%H %s", "%s..%s" % (at, tip)).splitlines():
        commit, text = row.split(" ", 1)
        if commit != own and [f for _, f in c.changed(commit + "^1", commit) if not c.matches(f, [".control/"])]:  # the kit's own folder is no part of the product
            more.append("- %s (%s)" % (text, commit[:9]))
    if more and typed.strip() and d.get("shown") == tip:
        c.change(d["worker"], agreed=tip)
    elif more and d.get("agreed") != tip:  # a yes from an earlier run was to something else
        c.change(d["worker"], shown=tip)
        need_yes("release", "with %s this goes live too, because it is on %s already:\n%s" % (d["worker"], c.conf("LINE"), "\n".join(more)), "")
    return at if own or more else tip


def last_good(r, old):
    """What his users had before, when `old` is what the live branch holds. After a take-back by hand that branch still holds the bad release."""
    if c.pr_style() and r.get("state") == "taken back" and c.git_ok("merge-base", "--is-ancestor", r["new"], old):
        c.say("LOOK: release %s was taken back by hand, and its change is still on %s: it goes live again with this one, unless something here takes it out." % (r["n"], live_ref()))
        return r["old"]
    return old


# ---------------------------------------------------------------- merge
def gate(d, r, outside, protected, fixes):
    """The checks both styles share. Prints the file list: control reads it, every time."""
    worker = d["worker"]
    if d["state"] == "merged":
        raise c.Stop("%s is merged already (%s)" % (worker, d["merged"]["as"][:9]), 2)
    if d["kind"] != "code" or d["state"] != "ready":
        mine = r.get("state") == "going" and r.get("worker") == worker and r.get("pr")
        raise c.Stop("%s is %s (%s): only finished code merges%s" % (worker, d["state"], d["kind"], ". Its request still waits at GitHub and holds the others up: gh pr close %s frees them" % r["pr"] if mine else ""), 2)
    if r.get("state") == "open":
        raise c.Stop("release %s is open: look at the live product and close it first (ctl release done \"...\")" % r["n"], 2)
    if r.get("state") in ("going", "backing") and (r.get("worker") != worker or r.get("new")):
        raise c.Stop("release %s is not finished: %s" % (r["n"], again(r)), 2)
    sha = d["ready"]["sha"]
    tip = c.sha("refs/heads/" + d["branch"])
    if tip != sha:
        raise c.Stop("%s moved after its READY (%s, then %s): it must run `ctl ready` again" % (worker, sha[:9], tip[:9]), 2)
    line = c.fresh_line(papers=True)
    base, there = line, c.git_ok("merge-base", "--is-ancestor", sha, line)
    came = [x for w, own in unasked(line) if w["worker"] == worker for x in own]
    if [x for x in came if not shows(x, sha, line, d["base"])]:
        raise c.Stop("a part of %s was merged by hand, and %s holds more of it than its READY shows, so nobody would look at that. Send it back:\n"
                     "  ctl send %s \"%s has work of yours that your branch does not show: fetch, merge %s into your branch, check, ready again\"" % (worker, c.conf("LINE"), worker, c.conf("LINE"), c.line_ref()), 2)
    if there and sha not in (d.get("passed") or []) or came:  # all of it since its launch; that may list too much (what it took in from the line), never too little
        base = d["base"]
    seen = {f: how for start in (base, line) for how, f in c.changed("%s...%s" % (start, sha))}  # from the line too: what it puts back to how it was
    if came:  # and commit by commit: what was put back AND merged by hand shows in no comparison of two states
        moves = c.git("rev-list", "--first-parent", "%s..%s" % (d["base"], line)).split()
        for x in {x for x in c.git("rev-list", "--first-parent", "%s..%s" % (d["base"], sha)).split() if x not in moves} | set(came):
            seen.update({f: how for how, f in own_hand(x, moves + [d["base"]]) if f not in seen})
    rows = [(how, f) for f, how in sorted(seen.items())]
    files = [f for _, f in rows]
    c.say("%s changes %d files:\n%s" % (worker, len(files), "\n".join("  %s  %s" % row for row in rows[:80])))
    if len(rows) > 80:
        c.say("  ... and %d more: git diff --stat %s...%s" % (len(rows) - 80, base[:9], sha[:9]))
    if there and sha in (d.get("passed") or []):
        c.say("It is on %s already: an earlier run was cut after that." % c.conf("LINE"))
        return sha, line, files
    if there:
        c.say("LOOK: it is on %s already, and ctl did not put it there. So the same questions are asked now." % c.conf("LINE"))
    if (d.get("checked") or {}).get("proof"):
        c.say("Its proof passed on this commit: " + d["checked"]["proof"])
    for key in ("RISKY", "PROTECTED"):
        lost = c.no_comma(c.globs(key), c.git("ls-files").splitlines() + files)
        if lost:
            raise c.Stop("%s in control.conf: a comma is missing between the names in `%s`; as it stands it protects nothing" % (key, "; ".join(lost)), 2)
    shut = [f for f in files if c.matches(f, c.globs("PROTECTED"))]
    if shut and not protected:
        raise c.Stop("it changes files only control may change: %s. Read that change yourself; is it right? then add --protected-ok" % ", ".join(shut[:8]), 2)
    strange = [f for f in files if not c.matches(f, d["files"]) and f not in shut]
    if strange and not outside:
        raise c.Stop("outside the files its brief names: %s. Fine? then add --outside-ok \"<why>\". Not fine? ctl send %s" % (", ".join(strange[:8]), worker), 2)
    risky = [f for f in files if c.matches(f, c.globs("RISKY"))]
    wanted = [(x or "self").lower() for x in (d.get("review"), c.brief(worker).get("review"))]  # as launched, and as control wrote since
    if risky or wanted != ["self", "self"]:
        reviewed(worker, sha, base, files, risky, fixes)
    return sha, line, files


def reviewed(worker, sha, line, files, risky, fixes):
    """A fresh reviewer said MERGE on this very commit, or on an earlier one and control read what came after. The newest word counts."""
    fresh = "ctl new review %s-review, launch it, and merge when it says MERGE on %s" % (worker, sha[:9])
    reading = [r["worker"] for r in c.workers(("starting", "working", "asking")) if r.get("reviews") == worker]
    if reading:
        raise c.Stop("%s is still reading it: wait for its verdict, or close it (ctl close %s --drop \"<why>\")" % (", ".join(reading), reading[0]), 75)
    said = verdicts(worker)
    here = [v for _, s, v in said if s == sha]
    if here and here[-1] == "MERGE":
        return
    if here:
        raise c.Stop("the reviewer said FIX on exactly this commit: ctl send %s \"<the findings>\"" % worker, 2)
    # an earlier review counts only for this piece of work: one that is on the line already belonged to older work under the same name
    before = [(s, v) for _, s, v in said if c.git_ok("merge-base", "--is-ancestor", s, sha) and not c.git_ok("merge-base", "--is-ancestor", s, line)]
    if not before:
        raise c.Stop("it needs a fresh reviewer first (%s): %s" % (", ".join(risky[:4]) or "its brief says so", fresh), 2)
    last = min(before, key=lambda g: int(c.git("rev-list", "--count", "%s..%s" % (g[0], sha))))[0]
    word = [v for s, v in before if s == last][-1]
    own = set(files) | {f for _, f in c.changed("%s...%s" % (line, last))}  # also what it took out again
    since = [f for _, f in c.changed(last, sha) if f in own]
    risks = [f for f in since if c.matches(f, c.globs("RISKY"))] if word == "MERGE" else risky
    if risks:
        raise c.Stop("%s (%s): a fresh reviewer reads that change (git diff %s %s): %s" % (
            "risky files changed after the review" if word == "MERGE" else "the reviewer said FIX and risky files are in it", ", ".join(risks[:4]), last[:9], sha[:9], fresh), 2)
    if word == "FIX" and not since:
        raise c.Stop("the reviewer said FIX on %s and nothing of its own changed since: ctl send %s \"<the findings>\"" % (last[:9], worker), 2)
    if since and not fixes:
        raise c.Stop("the reviewer said %s on %s; changed since then: %s. Read it: git diff %s %s\nOnly the fixes you asked for, and all of them? then add --fixes-seen "
                     "\"<what you saw>\". More than that? %s" % (word, last[:9], ", ".join(since[:8]), last[:9], sha[:9], fresh), 2)
    c.log("%s after its review (%s) at %s: %s" % (worker, word, last[:9], fixes or "nothing of its own changed"))


def verdicts(worker):
    """[(when, commit, MERGE or FIX)] of every review of this worker, open or closed, oldest first. A reviewer that was asked again is still thinking."""
    base = os.path.join(c.LIVE, "archive", "workers")
    old = [json.loads(c.read(os.path.join(base, n, "worker.json")) or "{}") for n in (os.listdir(base) if os.path.isdir(base) else [])]
    said = [(r["ready"]["at"], r["ready"]["sha"], "MERGE" if r["ready"]["line"].startswith("MERGE") else "FIX") for r in c.workers(None) + old
            if r.get("reviews") == worker and r.get("ready") and r.get("state") in ("ready", "closed")]
    return sorted(said, key=lambda x: (x[0], x[2] == "FIX"))


def merge(worker, outside="", protected=False, yes="", fixes=""):
    with c.lock("merge", wait=False):
        r = settle()
        d, by_itself = c.load(worker), not c.conf("LIVE")  # no live branch: this merge is a release
        if r.get("state") == "going" and r.get("new") and r.get("worker") == worker and (d.get("ready") or {}).get("sha") == r["sha"]:
            return finish(r)  # an earlier run was cut after the line had moved
        sha, line, files = gate(d, r, outside, protected, fixes)
        said = r.get("words", "") if r.get("state") == "going" and r.get("sha") == sha else ""  # his yes to exactly this, from a run that was cut
        typed, yes = yes, yes or said
        if by_itself:
            need_yes("release", "%s goes live: %s" % (worker, d["ready"]["line"]), yes)
        need_yes("merge", "%s goes onto %s: %s" % (worker, c.conf("LINE"), d["ready"]["line"]), yes)

        def unmoved():
            """It is certain that the line did not take it: the release before is the last one again."""
            if by_itself and rel().get("state") == "going":
                put(rel().get("last") or {})

        def mark(tip=line, own="", **more):
            """Right before the line moves: this commit passed the gate, and what is live now, so that a cut run still knows its way back."""
            c.not_stopped()
            passed, r = [x for x in d.get("passed") or [] if x != sha] + [sha], rel()
            if own:  # it is on the line already: written first, so that two that came by hand do not wait for each other
                c.change(worker, passed=passed)
            last = r.get("last") or {} if r.get("state") == "going" else {k: v for k, v in r.items() if k != "last"}  # going: a retry of this very merge
            old = last_good(last, along(d, last, tip, own, typed)) if by_itself else ""
            c.change(worker, passed=passed)
            if by_itself:
                going(dict(more, n=number(), old=old, new="", worker=worker, sha=sha, last=last), yes)
        try:
            new = (merge_pr if c.pr_style() else merge_local)(d, sha, line, files, unmoved, mark)
        except c.Stop:
            if not c.pr_style():
                unmoved()
            raise
        r = rel()
        opens = by_itself and not (r.get("new") and c.git_ok("merge-base", "--is-ancestor", new, r["new"]))  # else a release took it along already
        if opens:
            if r.get("state") != "going":  # it came onto the line without ctl: everything there since the last release goes live with it
                tip = c.sha(c.line_ref())
                mark(tip=tip, own=new if c.pr_style() else came_in(sha, d["base"], tip))
                new = tip
            r = dict(rel(), new=new)
            put(r)
        c.change(worker, state="merged", merged={"sha": sha, "as": new, "at": c.stamp()})
        c.log("merged %s (%s) onto %s as %s%s%s" % (worker, sha[:9], c.conf("LINE"), new[:9], ", outside its files: " + outside if outside else "",
                                                 ', his yes: "%s"' % yes if yes else ""))
        c.say("%s is on %s (%s)." % (worker, c.conf("LINE"), new[:9]))
        try:
            warn(new)
        finally:
            if opens:
                finish(r)


def warn(new):
    """The workers this merge will clash with hear it now, not at their hand-in."""
    for o in c.workers(("working", "asking", "ready")):
        if o["kind"] == "code" and c.sha("refs/heads/" + (o.get("branch") or "-")):
            both = c.clash(new, "refs/heads/" + o["branch"])
            if both:
                c.say("CLASH AHEAD: %s changed %s too. Tell it now: ctl send %s \"%s has new work in %s: merge it into your branch before you go on, "
                      "keep what both sides meant\"" % (o["worker"], ", ".join(both[:4]), o["worker"], c.conf("LINE"), ", ".join(both[:4])))


def merge_folder(at):
    """The merge folder, clean and standing on one commit. Made once."""
    if not os.path.isdir(MERGE):
        c.git("worktree", "prune")
        c.git("worktree", "add", "-q", "--detach", MERGE, at)
        c.write(SETUP, "")
    c.git("merge", "--abort", cwd=MERGE, ok=False)
    c.git("reset", "-q", "--hard", cwd=MERGE)
    c.git("clean", "-fdq", cwd=MERGE)
    c.git("checkout", "-q", "--detach", at, cwd=MERGE)


def packages():
    """WORKER_SETUP in the merge folder: the first time, and whenever the lock files are not the ones it last ran for."""
    if not c.conf("WORKER_SETUP"):
        return
    now = "\n".join(x for x in c.git("ls-tree", "-r", "HEAD", cwd=MERGE).splitlines() if re.search(LOCKFILES, x.split("\t")[-1])) or "no lock file"
    if c.read(SETUP) != now:
        path = os.path.join(c.LIVE, "merge-setup.log")
        if shell(c.conf("WORKER_SETUP"), MERGE, path):
            raise c.Stop("WORKER_SETUP failed in the merge folder, so nothing can be checked there. Nothing moved. This is no fault of the worker: see %s" % path)
        c.write(SETUP, now)


def try_merge(sha, message):
    """Merge into the merge folder. rerere is off: a remembered answer to an old conflict must never be used unseen."""
    rc, out, err = c.run(["git", "-c", "rerere.enabled=false", "merge", "-q", "--no-ff", "-m", message, sha], MERGE)
    if rc:
        both = [f for _, f in c.changed("--diff-filter=U", cwd=MERGE)]
        c.git("merge", "--abort", cwd=MERGE, ok=False)
        return both or [(err or out).strip()[:300]]
    return []


def merge_local(d, sha, line, files, unmoved, mark):
    """Combine, check the combination, and only then move the line. The line never holds a state nobody checked."""
    worker = d["worker"]
    if c.git_ok("merge-base", "--is-ancestor", sha, line):
        if c.read(os.path.join(c.LIVE, ".checked")).strip() != line:  # by hand, or more came since: nobody checked this very state
            merge_folder(line)
            packages()
            if check_folder(MERGE, "merge " + worker, os.path.join(c.worker_dir(worker), "merge-check.log"), work.proof_of(d))["rc"]:
                raise c.Stop("RED: %s holds it already and does not pass its check. Mend it first: ctl send %s \"%s is red with your work in it: merge it in, mend it, ready again\"" % (
                    c.conf("LINE"), worker, c.conf("LINE")))
            c.write(os.path.join(c.LIVE, ".checked"), line + "\n")
        return line  # an earlier run was cut after the line had moved
    merge_folder(line)
    both = try_merge(sha, "Merge %s: %s" % (worker, d["ready"]["line"][:200]))
    if both:
        c.log("conflict: %s against %s in %s" % (worker, c.conf("LINE"), ", ".join(both)))
        raise c.Stop("CONFLICT in %s. Nothing changed. The worker who knows this work settles it:\n  ctl send %s \"Your work and the newest %s both "
                     "changed %s. Merge %s into your branch, keep what both sides meant, run the check, then ready again.\""
                     % (", ".join(both), worker, c.conf("LINE"), ", ".join(both), c.conf("LINE")), 3)
    packages()
    if c.git("status", "--porcelain", cwd=MERGE):
        c.git("checkout", "-q", "--", ".", cwd=MERGE)
    r = check_folder(MERGE, "merge " + worker, os.path.join(c.worker_dir(worker), "merge-check.log"), work.proof_of(d))
    if r["rc"]:
        c.log("red: %s together with %s" % (worker, c.conf("LINE")))
        raise c.Stop("RED together with the newest %s. The line did not move. Send it back:\n  ctl send %s \"Your work passes alone and fails "
                     "together with the newest %s: merge that in, fix, ready again. Output: %s\""
                     % (c.conf("LINE"), worker, c.conf("LINE"), os.path.join(c.worker_dir(worker), "merge-check.log")))
    mark()
    move(c.conf("LINE"), r["sha"], line)
    c.write(os.path.join(c.LIVE, ".checked"), r["sha"] + "\n")
    return r["sha"]


def move(branch, new, old):
    """Move a local branch forward, only from the commit we looked at. Checked out in the main folder: that folder moves with it."""
    if c.git("branch", "--show-current", ok=False) == branch:
        dirty = c.git("status", "--porcelain", "--untracked-files=no")
        if dirty:
            raise c.Stop("the main folder has unsaved changes, so %s cannot move:\n%s" % (branch, dirty[:400]))
        if c.sha("HEAD") != old:
            raise c.Stop("%s moved meanwhile: run it again" % branch, 75)
        c.git("merge", "-q", "--ff-only", new)
    else:
        c.git("update-ref", "refs/heads/" + branch, new, old)


def required(p):
    """(passed, still running, red, none at all?) of the checks a merge waits for: CI_CHECK, or all of them when it is empty. The one named check must have
    passed: "skipped" is what GitHub says when the tests before it failed. CI_CHECK=none: this project has no check on GitHub."""
    want, ok, wait, red, others = c.conf("CI_CHECK"), [], [], [], 0
    if want == "none":
        return ok, wait, red, False
    for s in p.get("statusCheckRollup") or []:
        name = s.get("name") or s.get("context") or "?"
        state = (s.get("conclusion") or s.get("state") or "").upper()
        if want and name != want:
            others += state not in ("SUCCESS", "NEUTRAL", "SKIPPED")
            continue
        if state == "SUCCESS" or state in ("NEUTRAL", "SKIPPED") and not want:
            ok.append(name)
        elif state in ("", "PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED"):
            wait.append(name)
        else:
            red.append(name if state in ("FAILURE", "ERROR") else "%s (%s)" % (name, state.lower()))
    none = not ok + wait + red
    if none:
        wait.append("%s (not started)" % want if want else "no check has started yet; does GitHub check nothing here? then CI_CHECK=none")
    return ok, wait, red, none and not others  # the named one is missing and another one is red or runs: that is no "GitHub checks nothing here"


def pull(number):
    return json.loads(gh("pr", "view", str(number), "--json", "number,state,headRefOid,baseRefName,statusCheckRollup,url,isDraft,mergeCommit"))


def green(p, worker="", unchecked=""):
    """unchecked: control's reason why a release request that GitHub checks nothing on may go: each change in it was checked on its way to the line."""
    ok, wait, red, none = required(p)
    if none and not worker:
        if unchecked:
            c.log("release request %s goes without a check of its own: %s" % (p["number"], unchecked))
            return
        raise c.Stop("no check has started on the release request %s. Wait a minute, then again. GitHub never checks requests to %s? Then: ctl release go "
                     "--no-checks-ok \"<how you know that %s is green>\"" % (p["number"], c.conf("LIVE"), c.conf("LINE")), 75)
    if red:
        raise c.Stop("RED on GitHub: %s (%s).%s" % (", ".join(red), p["url"], " Send it back: ctl send %s \"...\"" % worker if worker else ""))
    if wait:
        raise c.Stop("GitHub still runs: %s. Wait in the background with `gh pr checks %s --watch`, then run this again." % (", ".join(wait), p["number"]), 75)


def fetch_head(p, branch):
    """The newest commit of a request, here too: from its branch, or from where GitHub keeps it when that branch is gone."""
    for ref in (branch, "refs/pull/%s/head" % p["number"]):
        if not c.sha(p["headRefOid"]):
            c.git("fetch", "-q", "origin", ref, ok=False)


def only_line_on_top(head, sha, line):
    """Is `head` the READY commit with nothing on top but merges of the line? That is what `gh pr update-branch` makes, once or several times.
    Each merge must hold exactly what git itself makes of its two sides: anything slipped into it was never checked or reviewed."""
    while head != sha:
        parents = c.git("rev-list", "--parents", "-n", "1", head, ok=False).split()[1:]
        if len(parents) != 2 or not c.git_ok("merge-base", "--is-ancestor", parents[1], line):
            return False
        rc, out, _ = c.run(["git", "merge-tree", "--write-tree", "--no-messages"] + parents)
        if rc or out.split()[:1] != [c.git("rev-parse", head + "^{tree}")]:
            return False
        head = parents[0]
    return True


def github_merges(number, how, head, then, refused):
    """GitHub merges exactly this commit. Its merge commit; a refusal (then `refused` puts the record right); or "wait": with a merge queue GitHub
    answers "fine" long before it merges."""
    rc, out, err = c.run(["gh", "pr", "merge", str(number), "--" + how, "--match-head-commit", head])
    p = pull(number)
    if p["state"] != "MERGED" and rc:
        refused()
        raise c.Stop("GitHub refused to merge pull request %s: %s" % (number, (err or out).strip()[:400]))
    if p["state"] != "MERGED":
        raise c.Stop("GitHub took pull request %s into its merge queue; it is not merged yet. Wait in the background (`gh pr view %s --json state`), then again: %s" % (number, number, then), 75)
    return (p.get("mergeCommit") or {}).get("oid") or ""


def merge_pr(d, sha, line, files, unmoved, mark):
    """GitHub merges, but only this commit, green, and with the newest line in it: two green requests can still break each other."""
    p = pull(d["ready"]["pr"])
    fetch_head(p, d["branch"])
    same = only_line_on_top(p["headRefOid"], sha, line)
    if p["state"] == "MERGED" and same:
        if sha not in (d.get("passed") or []):  # by hand: were GitHub's checks green?
            green(p, d["worker"])
        return (p.get("mergeCommit") or {}).get("oid") or c.sha(c.line_ref())  # an earlier run was cut after GitHub had merged
    if p["state"] == "MERGED":
        raise c.Stop("GitHub merged pull request %s with commits that its READY does not cover: it must run `ctl ready` again, then the same merge" % p["number"], 2)
    if p["state"] != "OPEN" or p["isDraft"]:
        unmoved()
        raise c.Stop("pull request %s is %s%s" % (p["number"], p["state"], ", a draft" if p["isDraft"] else ""), 2)
    if not same:
        unmoved()
        raise c.Stop("the pull request shows %s, READY was for %s: it must run `ctl ready` again" % (p["headRefOid"][:9], sha[:9]), 2)
    if not c.git_ok("merge-base", "--is-ancestor", line, p["headRefOid"]):
        unmoved()
        rc, out, err = c.run(["gh", "pr", "update-branch", str(p["number"])])
        if rc:
            raise c.Stop("CONFLICT with the newest %s (%s). Send it back:\n  ctl send %s \"Merge origin/%s into your branch, settle the conflict so that "
                         "both sides keep what they meant, check, push, ready again.\"" % (c.conf("LINE"), (err or out).strip()[:200], d["worker"], c.conf("LINE")), 3)
        raise c.Stop("the newest %s went into the pull request first; GitHub checks it again. Wait with `gh pr checks %s --watch` in the "
                     "background, then run the same merge again." % (c.conf("LINE"), p["number"]), 75)
    try:
        green(p, d["worker"])
    except c.Stop as e:
        if e.code != 75:  # still running: perhaps in GitHub's merge queue, so the record stays
            unmoved()
        raise
    mark(pr=p["number"], head=p["headRefOid"])
    new = github_merges(p["number"], c.conf("MERGE_METHOD"), p["headRefOid"], "ctl merge " + d["worker"], unmoved)
    c.git("fetch", "-q", "origin", c.conf("LINE"))
    if c.git("branch", "--show-current", ok=False) == c.conf("LINE"):
        c.git("merge", "-q", "--ff-only", c.line_ref(), ok=False)
    c.say("Before a release: %s's own run on GitHub must be green on that commit." % c.conf("LINE"))
    return new or c.sha(c.line_ref())


# ---------------------------------------------------------------- release
def number():
    folder = os.path.join(c.LIVE, "releases")
    return "%02d" % (len([f for f in os.listdir(folder) if f.endswith(".md")]) + 1 if os.path.isdir(folder) else 1)


def going(r, yes):
    """Written before the live branch moves, so that a run cut in the middle is seen, finished, and never repeated blindly."""
    r.update(state="going", words=yes, at=c.stamp())
    put(r)


def finish(r, yes=""):
    """The live branch has it. Now what makes it live for his users, then the paper. The command failed: it is not live, and the state says so."""
    if r.get("strange") and (not yes.strip() or r.get("shown") != r["strange"]):  # a yes said before these commits were named is no yes to them
        r["shown"] = r["strange"]
        put(r)
        for w, _ in unasked(r["strange"]):
            c.say("LOOK: the work of %s is in it, and nobody asked what a merge must pass." % w["worker"])
        raise c.Stop("%s got more than what was handed in or planned: commits that nobody checked, or that he did not hear of. Read them: git diff %s %s. Then ask the owner. "
                     "He says yes to them: ctl release go --yes \"<his words>\". Otherwise: ctl release back" % (live_ref(), r["head"][:9], r["strange"][:9]), 4)
    if r.pop("strange", ""):
        c.log("release %s holds commits that nobody had checked, his yes: \"%s\"" % (r["n"], yes))
        r["words"] = yes
        put(r)
    paper = os.path.join(c.LIVE, "releases", r["n"] + ".md")
    if not os.path.exists(paper):
        write_paper(r, paper)
    path = after(r, r["old"], r["new"])
    if path:
        raise c.Stop("RELEASE_CMD failed, so release %s is NOT live, though %s has it: %s\nMend the reason, then again: ctl release go. Or give it up: ctl release back" % (r["n"], live_ref(), path))
    r.update(state="open", at=c.stamp())
    r.pop("last", None)
    put(r)
    c.log("release %s is live: %s to %s%s" % (r["n"], r["old"][:9], r["new"][:9], ', his yes: "%s"' % r["words"] if r.get("words") else ""))
    c.say("Release %s is live. Now go through %s, then: ctl release done \"<what you checked>\". Until then nothing merges.\nWay back: ctl release back" % (r["n"], paper))


def write_paper(r, paper):
    text = c.read(os.path.join(c.KIT, "templates", "release.md"))
    changes = c.git("log", "--first-parent", "--format=- %s (%h)", "%s..%s" % (r["old"], r["new"]))
    for k, v in (("{n}", r["n"]), ("{old}", r["old"]), ("{new}", r["new"]), ("{changes}", changes or "- nothing"), ("{date}", c.stamp()),
                 ("{back}", c.conf("WAY_BACK") or "ctl release back"), ("{check}", c.conf("LIVE_CHECK") or "(no LIVE_CHECK set: look by hand)")):
        text = text.replace(k, v)
    c.write(paper, text)
    return changes


def release(word="plan", text="", yes="", unchecked=""):
    if word not in ("plan", "go", "done", "back"):
        raise c.Stop("ctl release plan | go | done \"<what you checked>\" | back", 2)
    with c.lock("merge", wait=False):
        if c.pr_style():
            c.git("fetch", "-q", "origin", c.conf("LIVE") or c.conf("LINE"))
        r = settle()
        {"plan": lambda: plan(r), "go": lambda: go(r, yes, unchecked), "done": lambda: done(r, text), "back": lambda: back(r, yes)}[word]()


def plan(r):
    """What would go live, on paper: the changes, the way back, the check. Changes nothing."""
    if r.get("state") == "open":
        raise c.Stop("release %s is still open: one at a time" % r["n"], 2)
    if r.get("state") == "backing" or r.get("state") == "going" and (went(r) or not c.conf("LIVE")):
        raise c.Stop("release %s is not finished: %s" % (r["n"], again(r)), 2)
    if not c.conf("LIVE"):
        raise c.Stop("this project has no LIVE branch: each merge goes live by itself, `ctl merge` opens the release", 2)
    new, old = c.fresh_line(papers=True), c.sha(live_ref())
    first_ask(new)
    if c.git_ok("merge-base", "--is-ancestor", new, old):
        raise c.Stop("nothing to release: everything on %s is on %s" % (c.conf("LINE"), c.conf("LIVE")), 2)
    if not c.git_ok("merge-base", "--is-ancestor", old, new) and not c.pr_style():
        raise c.Stop("%s has commits that %s lacks: merge %s into %s first" % (c.conf("LIVE"), c.conf("LINE"), c.conf("LIVE"), c.conf("LINE")))
    os.makedirs(os.path.join(c.LIVE, "releases"), exist_ok=True)
    fresh = r.get("state") not in ("planned", "going")
    n = number() if fresh else r["n"]
    last = {k: v for k, v in r.items() if k != "last"} if fresh else r.get("last") or {}
    r = {"n": n, "state": "planned", "live": old, "old": last_good(last, old), "new": new, "at": c.stamp(), "last": last, "pr": None if fresh else r.get("pr")}
    paper = os.path.join(c.LIVE, "releases", n + ".md")
    changes = write_paper(r, paper)
    put(r)
    c.say("Release %s, planned (nothing has changed yet). Goes live:\n%s\nWay back: %s stays at hand as the last good state.\nPaper: %s" % (n, changes, r["old"][:9], paper))


def go(r, yes, unchecked=""):
    """The planned release goes live, once, on his yes; or a run that was cut, refused or done by hand is finished."""
    if r.get("by_hand"):
        need_yes("release", "Release %s was being taken back; it goes live after all." % r["n"], yes)
        r.update(state="going", words=yes)
        for k in ("by_hand", "was", "back_words"):
            r.pop(k, None)
        put(r)
        if not c.conf("RELEASE_CMD"):
            c.say("There is no RELEASE_CMD: whoever put the old version back at the host by hand puts the new one forward again by hand.")
        return finish(r, yes)
    if r.get("state") == "going":  # an earlier run was cut, or its command failed: look at what is live before doing anything twice
        if went(r):
            r["words"] = yes or r.get("words", "")
            need_yes("release", "Release %s is on %s already, merged without ctl. Now it goes live for his users. Yes?" % (r["n"], live_ref()), r["words"])
            return finish(r, yes)
        if not c.conf("LIVE"):
            raise c.Stop("release %s was cut before its merge was through: %s" % (r["n"], again(r)), 2)
        r["state"] = "planned"
    if r.get("state") != "planned":
        raise c.Stop("plan it first: ctl release plan" if r.get("state") != "backing" else "release %s is being taken back: ctl release back" % r["n"], 2)
    if c.fresh_line(papers=True) != r["new"] or c.sha(live_ref()) != r.get("live", r["old"]):
        raise c.Stop("something moved since the plan: run `ctl release plan` again and read it", 2)
    n, yes = c.git("rev-list", "--count", "--first-parent", "%s..%s" % (r["old"], r["new"])), yes or r.get("words", "")
    need_yes("release", "Release %s: %s change%s go%s live. Yes?" % (r["n"], n, "" if n == "1" else "s", "es" if n == "1" else ""), yes)
    r["words"] = yes  # his yes to exactly this commit: a retry does not ask him twice
    put(r)
    if c.pr_style():
        def found():
            return json.loads(gh("pr", "list", "--base", c.conf("LIVE"), "--head", c.conf("LINE"), "--state", "open", "--json", "number"))
        asked = found()
        if not asked:
            gh("pr", "create", "--base", c.conf("LIVE"), "--head", c.conf("LINE"), "--title", "Release " + r["n"], "--body-file",
               os.path.join(c.LIVE, "releases", r["n"] + ".md"))
            put(dict(r, pr=(found() or [{}])[0].get("number")))
            raise c.Stop("the release request is open, GitHub checks it. Wait in the background, then run `ctl release go` again.", 75)
        p = pull(asked[0]["number"])
        r["pr"] = p["number"]
        if p["headRefOid"] != r["new"]:
            raise c.Stop("the request shows %s, planned was %s: plan again" % (p["headRefOid"][:9], r["new"][:9]), 2)

        def unmoved():
            put(dict(r, state="planned"))
        try:
            green(p, unchecked=unchecked)
        except c.Stop as e:
            if e.code != 75:
                unmoved()  # red: it does not go, and the line is free for what mends it
            raise
        c.not_stopped()
        going(r, yes)
        github_merges(p["number"], "merge", r["new"], "ctl release go", unmoved)
        r["landed"] = True
        put(r)
    else:
        if c.read(os.path.join(c.LIVE, ".checked")).strip() != r["new"]:
            merge_folder(r["new"])
            packages()
            if check_folder(MERGE, "release " + r["n"], os.path.join(c.LIVE, "releases", r["n"] + "-check.log"))["rc"]:
                raise c.Stop("RED: %s does not pass its check, so it does not go live" % r["new"][:9])
        c.not_stopped()
        c.git("tag", "-f", "before-release-" + r["n"], r["old"])
        going(r, yes)
        move(c.conf("LIVE"), r["new"], r["old"])
    finish(r)


def command(key, r, old, new):
    """(exit code, log file) of RELEASE_CMD or LIVE_CHECK. OLD, NEW and MAIN are set for them: NEW is what shall be live now, OLD what was."""
    path = os.path.join(c.LIVE, "releases", "%s-%s.log" % (r["n"], key.lower()))
    return shell("export OLD=%s NEW=%s; %s" % (old, new, c.conf(key)), c.ROOT, path) if c.conf(key) else 0, path


def after(r, old, new):
    """RELEASE_CMD (push, build, install), then a first LIVE_CHECK. Gives the log of a RELEASE_CMD that failed: then nothing new is live."""
    rc, path = command("RELEASE_CMD", r, old, new)
    if rc:
        return path
    if c.conf("RELEASE_CMD"):
        c.say("RELEASE_CMD: fine (%s)" % path)
    rc, path = command("LIVE_CHECK", r, old, new)
    if c.conf("LIVE_CHECK"):
        c.say("LIVE_CHECK: %s (%s)" % ("fine" if rc == 0 else "FAILED, exit %d: still building? look again. Broken? the way back, now" % rc, path))
    return ""


def done(r, text):
    hand = r.get("by_hand")
    if r.get("state") != "open" and not hand:
        raise c.Stop("release %s is not live yet: %s" % (r["n"], again(r)) if r.get("state") in ("going", "backing") else "no release is open", 2)
    if len(text) < 10:
        raise c.Stop("say what you looked at on the live product: ctl release done \"<what you checked and saw>\"", 2)
    rc, path = command("LIVE_CHECK", r, *((r["new"], r["old"]) if hand else (r["old"], r["new"])))
    if rc:
        raise c.Stop("not closed: LIVE_CHECK fails on the live product (%s). %s. The check itself is wrong? mend LIVE_CHECK in control.conf"
                     % (path, "Is the old version really back?" if hand else "Broken? ctl release back"))
    for k in ("back_words", "by_hand", "was"):
        r.pop(k, None)
    r.update(state="taken back" if hand else "done", checked=text)
    put(r)
    paper = os.path.join(c.LIVE, "releases", r["n"] + ".md")
    c.write(paper, c.read(paper) + "\nClosed %s. Checked: %s\n" % (c.stamp(), text))
    c.log("release %s %s: %s" % (r["n"], "taken back by hand" if hand else "closed", text))


def back(r, yes):
    """Put the last good state back as a NEW commit on top: nothing is rewritten, and the line learns it too. His users come first: the live branch,
    then RELEASE_CMD, and only then the line. Each step is on file, so the same word finishes a run that was cut."""
    if r.get("state") == "planned" and (r.get("last") or {}).get("state") == "done":
        r = r["last"]  # the next one is only on paper; plan it again afterwards
    if r.get("state") == "going" and not went(r) and r.get("pr"):
        raise c.Stop("release %s still waits at GitHub and may go live any minute. First: gh pr close %s, then again: ctl release back" % (r["n"], r["pr"]), 2)
    if r.get("state") not in ("open", "done", "backing") and not (r.get("state") == "going" and went(r)):
        raise c.Stop("there is no release to take back", 2)
    yes = yes or r.get("back_words", "")
    if c.pr_style():
        need_yes("back", "Release %s is taken back: the product returns to the state before it." % r["n"], yes)
        failed = r["state"] == "going"
        tip = c.sha(live_ref())
        more = c.git("rev-list", "--first-parent", "%s..%s" % (came_in(r["new"], r["old"], tip), tip)).split()
        if more and not r.get("by_hand"):
            c.say("LOOK: %s got more after release %s (%d, the newest is %s). Is the newest one the bad one? Then the state to go back to is %s." % (
                live_ref(), r["n"], len(more), tip[:9], c.sha(tip + "^1")[:9]))
        r.update(state="backing", by_hand=True, back_words=yes)
        put(r)
        c.say("The way back for release %s (before it, live was %s):\n1. %s%s\n2. ctl release done \"taken back: <what you saw>\"; from then on work merges again.\n"
              "3. Take the bad change out of the line: `gh pr revert <its number>`, merge that like any work, release." % (
                  r["n"], r["old"][:9], "RELEASE_CMD did not get through, so his users may still have the version before: look first. If not: " if failed else "",
                  c.conf("WAY_BACK") or "WAY_BACK is not set in control.conf"))
        return
    branch = c.conf("LIVE") or c.conf("LINE")
    tip = c.sha(branch)
    need_yes("back", "Release %s is taken back: the product returns to the state before it." % r["n"], yes)
    if r["state"] != "backing":
        since = [f for _, f in c.changed(r["new"], tip)]
        if not c.git_ok("merge-base", "--is-ancestor", r["new"], tip) or [f for f in since if not c.matches(f, c.globs("PROTECTED"))]:
            raise c.Stop("%s moved on after release %s (%s): take the one change out with a worker instead" % (branch, r["n"], tip[:9]))
        tree = c.git("merge-tree", "--write-tree", "--merge-base=" + r["new"], tip, r["old"]).splitlines()[0]  # control's own papers since then stay
        new = c.git("commit-tree", tree, "-p", tip, "-m", "Take back release %s: the state of %s again" % (r["n"], r["old"][:9]))
        r.update(state="backing", was=r["state"], back=new, back_words=yes, at=c.stamp())
        put(r)
        move(branch, new, tip)
    new = r["back"]
    path = after(r, r["new"], new)
    if path:
        raise c.Stop("RELEASE_CMD failed: %s holds the old state again, but it is NOT live: %s\nMend the reason, then again: ctl release back" % (branch, path))
    line = c.sha(c.conf("LINE"))
    if not c.git_ok("merge-base", "--is-ancestor", new, line):
        merge_folder(line)
        both = try_merge(new, "Take in the way back of release " + r["n"])
        if both:
            c.say("WARNING: %s has newer work on the same files (%s): a worker must merge %s into it before the next release" % (c.conf("LINE"), ", ".join(both), branch))
        else:
            move(c.conf("LINE"), c.sha("HEAD", cwd=MERGE), line)
    r.update(state="taken back", checked=yes)
    put(r)
    c.log("release %s taken back: %s is at %s again (new commit %s)" % (r["n"], branch, r["old"][:9], new[:9]))
    c.say("Release %s is taken back. To bring a part of it again: a new worker, from the branch or commit that held it." % r["n"])
