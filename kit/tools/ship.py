"""Merging finished work onto the line, and releasing the line: one at a time, each with a way back."""
import json
import os
import re

import common as c
from work import check_folder, shell

MERGE = os.path.join(c.LIVE, "merge")  # the merge line's own folder (a worktree); nobody works in it
RELEASE = os.path.join(c.LIVE, "release.json")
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
    if step in c.conf("NEEDS_YES").split(",") and not yes.strip():
        raise c.Stop("NEEDS THE OWNER'S YES. Say to him in one line: %s\nThen run it again with --yes \"<his words>\"." % what, 4)


def rel():
    return json.loads(c.read(RELEASE) or "{}")


# ---------------------------------------------------------------- merge
def gate(d, outside, protected, fixes):
    """The checks both styles share. Prints the whole file list: control reads it, every time."""
    worker = d["worker"]
    if d["kind"] != "code" or d["state"] != "ready":
        raise c.Stop("%s is %s (%s): only finished code merges" % (worker, d["state"], d["kind"]), 2)
    if rel().get("state") == "open":
        raise c.Stop("release %s is open: look at the live product and close it first (ctl release done \"...\")" % rel()["n"], 2)
    sha = d["ready"]["sha"]
    tip = c.sha("refs/heads/" + d["branch"])
    if tip != sha:
        raise c.Stop("%s moved after its READY (%s, then %s): it must run `ctl ready` again" % (worker, sha[:9], tip[:9]), 2)
    line = c.fresh_line()
    rows = c.git("diff", "--name-status", "--no-renames", "%s...%s" % (line, sha)).splitlines()
    files = [r.split("\t")[-1] for r in rows]
    c.say("%s changes %d files:\n%s" % (worker, len(files), "\n".join("  " + r.replace("\t", "  ") for r in rows[:80])))
    shut = [f for f in files if c.matches(f, c.globs("PROTECTED"))]
    if shut and not protected:
        raise c.Stop("it changes files only control may change: %s. Read that change yourself; is it right? then add --protected-ok" % ", ".join(shut[:8]), 2)
    strange = [f for f in files if not c.matches(f, d["files"]) and f not in shut]
    if strange and not outside:
        raise c.Stop("outside the files its brief names: %s. Fine? then add --outside-ok \"<why>\". Not fine? ctl send %s" % (", ".join(strange[:8]), worker), 2)
    risky = [f for f in files if c.matches(f, c.globs("RISKY"))]
    if risky or c.brief(worker).get("review") == "fresh":
        seen = [r for r in c.workers(None) if r.get("reviews") == worker and (r.get("ready") or {}).get("line", "").startswith("MERGE")]
        good = {r["ready"]["sha"] for r in seen} | {json.loads(c.read(p)).get("ready", {}).get("sha") for p in archived(worker)}
        if sha not in good:
            # an earlier review counts only for this piece of work: one that is on the line already belonged to older work under the same name
            fixes_only(worker, sha, line, files, [g for g in good if g and c.git_ok("merge-base", "--is-ancestor", g, sha)
                                                  and not c.git_ok("merge-base", "--is-ancestor", g, line)], risky, fixes)
    return sha, line, files


def fixes_only(worker, sha, line, files, before, risky, fixes):
    """A reviewer said MERGE on an earlier commit: control looks at what came after itself, one round is enough. Risky files changed again: no."""
    fresh = "ctl new review %s-review, launch it, and merge when it says MERGE on %s" % (worker, sha[:9])
    if not before:
        raise c.Stop("it needs a fresh reviewer first (%s): %s" % (", ".join(risky[:4]) or "its brief says so", fresh), 2)
    last = min(before, key=lambda g: int(c.git("rev-list", "--count", "%s..%s" % (g, sha))))
    own = set(files) | set(c.git("diff", "--name-only", "--no-renames", "%s...%s" % (line, last)).splitlines())  # also what it took out again
    since = [f for f in c.git("diff", "--name-only", "--no-renames", last, sha).splitlines() if f in own]
    again = [f for f in since if c.matches(f, c.globs("RISKY"))]
    if again:
        raise c.Stop("risky files changed after the review (%s): a fresh reviewer reads that change (git diff %s %s): %s" % (", ".join(again[:4]), last[:9], sha[:9], fresh), 2)
    if since and not fixes:
        raise c.Stop("the reviewer said MERGE on %s; changed since then: %s. Read it: git diff %s %s\nOnly the fixes you asked for? then add --fixes-seen \"<what you saw>\". "
                     "More than that? %s" % (last[:9], ", ".join(since[:8]), last[:9], sha[:9], fresh), 2)
    c.log("%s after its review at %s: %s" % (worker, last[:9], fixes or "nothing of its own changed"))


def archived(worker):
    """Closed reviews of this worker that said MERGE."""
    base = os.path.join(c.LIVE, "archive", "workers")
    for name in os.listdir(base) if os.path.isdir(base) else []:
        p = os.path.join(base, name, "worker.json")
        d = json.loads(c.read(p) or "{}")
        if d.get("reviews") == worker and (d.get("ready") or {}).get("line", "").startswith("MERGE"):
            yield p


def merge(worker, outside="", protected=False, yes="", fixes=""):
    with c.lock("merge", wait=False):
        d = c.load(worker)
        sha, line, files = gate(d, outside, protected, fixes)
        if not c.conf("LIVE"):
            need_yes("release", "%s goes live: %s" % (worker, d["ready"]["line"]), yes)
        need_yes("merge", "%s goes onto %s: %s" % (worker, c.conf("LINE"), d["ready"]["line"]), yes)
        new = (merge_pr if c.pr_style() else merge_local)(d, sha, line, files)
        c.change(worker, state="merged", merged={"sha": sha, "as": new, "at": c.stamp()})
        c.log("merged %s (%s) onto %s as %s%s%s" % (worker, sha[:9], c.conf("LINE"), new[:9], ", outside its files: " + outside if outside else "",
                                                 ', his yes: "%s"' % yes if yes else ""))
        c.say("%s is on %s (%s)." % (worker, c.conf("LINE"), new[:9]))
        for o in c.workers(("working", "asking", "ready")):
            if o["kind"] == "code" and o.get("branch"):
                both = c.clash(new, "refs/heads/" + o["branch"])
                if both:
                    c.say("CLASH AHEAD: %s changed %s too. Tell it now: ctl send %s \"%s has new work in %s: merge it into your branch before you go on, "
                          "keep what both sides meant\"" % (o["worker"], ", ".join(both[:4]), o["worker"], c.conf("LINE"), ", ".join(both[:4])))
        if not c.conf("LIVE"):
            open_release(line, new, yes)


def merge_folder(at):
    """The merge folder, clean and standing on one commit. Made once; packages are installed once and after a lock file change."""
    if not os.path.isdir(MERGE):
        c.git("worktree", "prune")
        c.git("worktree", "add", "-q", "--detach", MERGE, at)
        if c.conf("WORKER_SETUP"):
            shell(c.conf("WORKER_SETUP"), MERGE, os.path.join(c.LIVE, "merge-setup.log"))
    c.git("merge", "--abort", cwd=MERGE, ok=False)
    c.git("reset", "-q", "--hard", cwd=MERGE)
    c.git("clean", "-fdq", cwd=MERGE)
    c.git("checkout", "-q", "--detach", at, cwd=MERGE)


def try_merge(sha, message):
    """Merge into the merge folder. rerere is off: a remembered answer to an old conflict must never be used unseen."""
    rc, out, err = c.run(["git", "-c", "rerere.enabled=false", "merge", "-q", "--no-ff", "-m", message, sha], MERGE)
    if rc:
        both = c.git("diff", "--name-only", "--diff-filter=U", cwd=MERGE).splitlines()
        c.git("merge", "--abort", cwd=MERGE, ok=False)
        return both or [(err or out).strip()[:300]]
    return []


def merge_local(d, sha, line, files):
    """Combine, check the combination, and only then move the line. The line never holds a state nobody checked."""
    worker = d["worker"]
    if c.git_ok("merge-base", "--is-ancestor", sha, line):
        return line  # an earlier run was cut after the line had moved
    merge_folder(line)
    both = try_merge(sha, "Merge %s: %s" % (worker, d["ready"]["line"][:200]))
    if both:
        c.log("conflict: %s against %s in %s" % (worker, c.conf("LINE"), ", ".join(both)))
        raise c.Stop("CONFLICT in %s. Nothing changed. The worker who knows this work settles it:\n  ctl send %s \"Your work and the newest %s both "
                     "changed %s. Merge %s into your branch, keep what both sides meant, run the check, then ready again.\""
                     % (", ".join(both), worker, c.conf("LINE"), ", ".join(both), c.conf("LINE")), 3)
    if any(re.search(LOCKFILES, f) for f in files) and c.conf("WORKER_SETUP"):
        shell(c.conf("WORKER_SETUP"), MERGE, os.path.join(c.LIVE, "merge-setup.log"))
    if c.git("status", "--porcelain", cwd=MERGE):
        c.git("checkout", "-q", "--", ".", cwd=MERGE)
    r = check_folder(MERGE, "merge " + worker, os.path.join(c.worker_dir(worker), "merge-check.log"))
    if r["rc"]:
        c.log("red: %s together with %s" % (worker, c.conf("LINE")))
        raise c.Stop("RED together with the newest %s. The line did not move. Send it back:\n  ctl send %s \"Your work passes alone and fails "
                     "together with the newest %s: merge that in, fix, ready again. Output: %s\""
                     % (c.conf("LINE"), worker, c.conf("LINE"), os.path.join(c.worker_dir(worker), "merge-check.log")))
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
    """(passed, still running, red) of the checks a merge waits for: CI_CHECK, or all of them when it is empty."""
    ok, wait, red = [], [], []
    for s in p.get("statusCheckRollup") or []:
        name = s.get("name") or s.get("context") or "?"
        if c.conf("CI_CHECK") and name != c.conf("CI_CHECK"):
            continue
        state = (s.get("conclusion") or s.get("state") or "").upper()
        (ok if state in ("SUCCESS", "NEUTRAL", "SKIPPED") else red if state in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED") else wait).append(name)
    if c.conf("CI_CHECK") and not ok + wait + red:
        wait.append(c.conf("CI_CHECK") + " (not started)")
    return ok, wait, red


def pull(number):
    return json.loads(gh("pr", "view", str(number), "--json", "number,state,headRefOid,baseRefName,statusCheckRollup,url,isDraft,mergeCommit"))


def green(p, worker=""):
    ok, wait, red = required(p)
    if red:
        raise c.Stop("RED on GitHub: %s (%s).%s" % (", ".join(red), p["url"], " Send it back: ctl send %s \"...\"" % worker if worker else ""))
    if wait:
        raise c.Stop("GitHub still runs: %s. Wait in the background with `gh pr checks %s --watch`, then run this again." % (", ".join(wait), p["number"]), 75)


def merge_pr(d, sha, line, files):
    """GitHub merges, but only this commit, green, and with the newest line in it: two green requests can still break each other."""
    p = pull(d["ready"]["pr"])
    if p["state"] == "MERGED" and p["headRefOid"] == sha:
        return (p.get("mergeCommit") or {}).get("oid") or line  # an earlier run was cut after GitHub had merged
    if p["state"] != "OPEN" or p["isDraft"]:
        raise c.Stop("pull request %s is %s%s" % (p["number"], p["state"], ", a draft" if p["isDraft"] else ""), 2)
    if p["headRefOid"] != sha:
        c.git("fetch", "-q", "origin", d["branch"])
        parents = c.git("rev-list", "--parents", "-n", "1", p["headRefOid"], ok=False).split()[1:]
        if sha not in parents or len(parents) != 2 or not c.git_ok("merge-base", "--is-ancestor", [x for x in parents if x != sha][0], line):
            raise c.Stop("the pull request shows %s, READY was for %s: it must run `ctl ready` again" % (p["headRefOid"][:9], sha[:9]), 2)
    if not c.git_ok("merge-base", "--is-ancestor", line, p["headRefOid"]):
        rc, out, err = c.run(["gh", "pr", "update-branch", str(p["number"])])
        if rc:
            raise c.Stop("CONFLICT with the newest %s (%s). Send it back:\n  ctl send %s \"Merge origin/%s into your branch, settle the conflict so that "
                         "both sides keep what they meant, check, push, ready again.\"" % (c.conf("LINE"), (err or out).strip()[:200], d["worker"], c.conf("LINE")), 3)
        raise c.Stop("the newest %s went into the pull request first; GitHub checks it again. Wait with `gh pr checks %s --watch` in the "
                     "background, then run the same merge again." % (c.conf("LINE"), p["number"]), 75)
    green(p, d["worker"])
    gh("pr", "merge", str(p["number"]), "--" + c.conf("MERGE_METHOD"), "--match-head-commit", p["headRefOid"])
    new = (pull(p["number"]).get("mergeCommit") or {}).get("oid") or ""
    c.git("fetch", "-q", "origin", c.conf("LINE"))
    if c.git("branch", "--show-current", ok=False) == c.conf("LINE"):
        c.git("merge", "-q", "--ff-only", c.line_ref(), ok=False)
    c.say("Before a release: %s's own run on GitHub must be green on that commit." % c.conf("LINE"))
    return new or c.sha(c.line_ref())


# ---------------------------------------------------------------- release
def open_release(old, new, yes):
    n = "%02d" % (len(os.listdir(os.path.join(c.LIVE, "releases"))) + 1 if os.path.isdir(os.path.join(c.LIVE, "releases")) else 1)
    r = rel() if rel().get("state") in ("planned", "going") else {"n": n, "old": old, "new": new}
    r.update(state="open", at=c.stamp(), words=yes)
    c.write(RELEASE, json.dumps(r, indent=1) + "\n")
    paper = os.path.join(c.LIVE, "releases", r["n"] + ".md")
    if not os.path.exists(paper):
        write_paper(r, paper)
    c.log("release %s is live: %s to %s%s" % (r["n"], r["old"][:9], r["new"][:9], ', his yes: "%s"' % yes if yes else ""))
    c.say("Release %s is live. Now go through %s, then: ctl release done \"<what you checked>\". Until then nothing merges.\nWay back: ctl release back" % (r["n"], paper))


def write_paper(r, paper):
    text = c.read(os.path.join(c.KIT, "templates", "release.md"))
    changes = c.git("log", "--first-parent", "--format=- %s (%h)", "%s..%s" % (r["old"], r["new"]))
    for k, v in (("{n}", r["n"]), ("{old}", r["old"]), ("{new}", r["new"]), ("{changes}", changes or "- nothing"), ("{date}", c.stamp()),
                 ("{back}", c.conf("WAY_BACK") or "ctl release back"), ("{check}", c.conf("LIVE_CHECK") or "(no LIVE_CHECK set: look by hand)")):
        text = text.replace(k, v)
    c.write(paper, text)
    return changes


def release(word="plan", text="", yes=""):
    if word not in ("plan", "go", "done", "back"):
        raise c.Stop("ctl release plan | go | done \"<what you checked>\" | back", 2)
    with c.lock("merge", wait=False):
        {"plan": plan, "go": go, "done": lambda *_: done(text), "back": back}[word](yes)


def plan(_=""):
    """What would go live, on paper: the changes, the way back, the check. Changes nothing."""
    r = rel()
    if r.get("state") == "open":
        raise c.Stop("release %s is still open: one at a time" % r["n"], 2)
    if not c.conf("LIVE"):
        raise c.Stop("this project has no LIVE branch: each merge goes live by itself, `ctl merge` opens the release", 2)
    if c.pr_style():
        c.git("fetch", "-q", "origin", c.conf("LIVE"))
    new, old = c.fresh_line(), c.sha(live_ref())
    if c.git_ok("merge-base", "--is-ancestor", new, old):
        raise c.Stop("nothing to release: everything on %s is on %s" % (c.conf("LINE"), c.conf("LIVE")), 2)
    if not c.git_ok("merge-base", "--is-ancestor", old, new) and not c.pr_style():
        raise c.Stop("%s has commits that %s lacks: merge %s into %s first" % (c.conf("LIVE"), c.conf("LINE"), c.conf("LIVE"), c.conf("LINE")))
    os.makedirs(os.path.join(c.LIVE, "releases"), exist_ok=True)
    n = r["n"] if r.get("state") == "planned" else "%02d" % (len([f for f in os.listdir(os.path.join(c.LIVE, "releases")) if f.endswith(".md")]) + 1)
    r = {"n": n, "state": "planned", "old": old, "new": new, "at": c.stamp()}
    paper = os.path.join(c.LIVE, "releases", n + ".md")
    changes = write_paper(r, paper)
    c.write(RELEASE, json.dumps(r, indent=1) + "\n")
    c.say("Release %s, planned (nothing has changed yet). Goes live:\n%s\nWay back: %s stays at hand as the last good state.\nPaper: %s" % (n, changes, old[:9], paper))


def go(yes):
    r = rel()
    if c.pr_style():
        c.git("fetch", "-q", "origin", c.conf("LIVE"))
    if r.get("state") == "going":  # an earlier run was cut in the middle: look at what is live before doing anything twice
        if c.git_ok("merge-base", "--is-ancestor", r["new"], live_ref()):
            return open_release(r["old"], r["new"], yes or r.get("words", ""))
        r["state"] = "planned"
    if r.get("state") != "planned":
        raise c.Stop("plan it first: ctl release plan", 2)
    if c.fresh_line() != r["new"] or c.sha(live_ref()) != r["old"]:
        raise c.Stop("something moved since the plan: run `ctl release plan` again and read it", 2)
    n = c.git("rev-list", "--count", "--first-parent", "%s..%s" % (r["old"], r["new"]))
    need_yes("release", "Release %s: %s change%s go%s live. Yes?" % (r["n"], n, "" if n == "1" else "s", "es" if n == "1" else ""), yes)
    if c.pr_style():
        found = json.loads(gh("pr", "list", "--base", c.conf("LIVE"), "--head", c.conf("LINE"), "--state", "open", "--json", "number"))
        if not found:
            gh("pr", "create", "--base", c.conf("LIVE"), "--head", c.conf("LINE"), "--title", "Release " + r["n"], "--body-file",
               os.path.join(c.LIVE, "releases", r["n"] + ".md"))
            raise c.Stop("the release request is open, GitHub checks it. Wait in the background, then run `ctl release go` again.", 75)
        p = pull(found[0]["number"])
        if p["headRefOid"] != r["new"]:
            raise c.Stop("the request shows %s, planned was %s: plan again" % (p["headRefOid"][:9], r["new"][:9]), 2)
        green(p)
        r["pr"] = p["number"]
        going(r, yes)
        gh("pr", "merge", str(p["number"]), "--merge", "--match-head-commit", r["new"])
    else:
        if c.read(os.path.join(c.LIVE, ".checked")).strip() != r["new"]:
            merge_folder(r["new"])
            if check_folder(MERGE, "release " + r["n"], os.path.join(c.LIVE, "releases", r["n"] + "-check.log"))["rc"]:
                raise c.Stop("RED: %s does not pass its check, so it does not go live" % r["new"][:9])
        c.git("tag", "-f", "before-release-" + r["n"], r["old"])
        going(r, yes)
        move(c.conf("LIVE"), r["new"], r["old"])
    after(r)
    open_release(r["old"], r["new"], yes)


def going(r, yes):
    """Written before the live branch moves, so that a run cut in the middle is seen and never repeated blindly."""
    r.update(state="going", words=yes)
    c.write(RELEASE, json.dumps(r, indent=1) + "\n")


def after(r):
    """RELEASE_CMD (push, build, install) and LIVE_CHECK, each with its output on file. OLD, NEW and MAIN are set for them."""
    for key in ("RELEASE_CMD", "LIVE_CHECK"):
        if c.conf(key):
            path = os.path.join(c.LIVE, "releases", "%s-%s.log" % (r["n"], key.lower()))
            rc = shell("export OLD=%s NEW=%s; %s" % (r["old"], r["new"], c.conf(key)), c.ROOT, path)
            c.say("%s: %s (%s)" % (key, "fine" if rc == 0 else "FAILED, exit %d: think of the way back now" % rc, path))


def done(text):
    r = rel()
    if r.get("state") != "open":
        raise c.Stop("no release is open", 2)
    if len(text) < 10:
        raise c.Stop("say what you looked at on the live product: ctl release done \"<what you checked and saw>\"", 2)
    r.update(state="done", checked=text)
    c.write(RELEASE, json.dumps(r, indent=1) + "\n")
    paper = os.path.join(c.LIVE, "releases", r["n"] + ".md")
    c.write(paper, c.read(paper) + "\nClosed %s. Checked: %s\n" % (c.stamp(), text))
    c.log("release %s closed: %s" % (r["n"], text))


def back(yes):
    """Put the last good state back as a NEW commit on top: nothing is rewritten, and the line learns it too."""
    r = rel()
    if r.get("state") not in ("open", "done"):
        raise c.Stop("there is no release to take back", 2)
    if c.pr_style():
        c.say("The way back for release %s (before it, live was %s):\n1. %s\n2. Then take the one bad change out of the line: `gh pr revert <its number>`, "
              "merge that like any work, release.\n3. ctl release done \"taken back: <why>\"" % (r["n"], r["old"][:9], c.conf("WAY_BACK") or "WAY_BACK is not set in control.conf"))
        return
    need_yes("back", "Release %s is taken back: the product returns to the state before it." % r["n"], yes)
    branch = c.conf("LIVE") or c.conf("LINE")
    tip = c.sha(branch)
    since = c.git("diff", "--name-only", r["new"], tip).splitlines()
    if not c.git_ok("merge-base", "--is-ancestor", r["new"], tip) or [f for f in since if not c.matches(f, c.globs("PROTECTED"))]:
        raise c.Stop("%s moved on after release %s (%s): take the one change out with a worker instead" % (branch, r["n"], tip[:9]))
    tree = c.git("merge-tree", "--write-tree", "--merge-base=" + r["new"], tip, r["old"]).splitlines()[0]  # control's own papers since then stay
    new = c.git("commit-tree", tree, "-p", tip, "-m", "Take back release %s: the state of %s again" % (r["n"], r["old"][:9]))
    move(branch, new, tip)
    if c.conf("LIVE"):
        line = c.sha(c.conf("LINE"))
        merge_folder(line)
        both = try_merge(new, "Take in the way back of release " + r["n"])
        if both:
            c.say("WARNING: %s has newer work on the same files (%s): a worker must merge %s into it before the next release" % (c.conf("LINE"), ", ".join(both), branch))
        else:
            move(c.conf("LINE"), c.sha("HEAD", cwd=MERGE), line)
    after(r)
    r.update(state="taken back", checked=yes)
    c.write(RELEASE, json.dumps(r, indent=1) + "\n")
    c.log("release %s taken back: %s is at %s again (new commit %s)" % (r["n"], branch, r["old"][:9], new[:9]))
    c.say("Release %s is taken back. To bring a part of it again: a new worker, from the branch or commit that held it." % r["n"])
