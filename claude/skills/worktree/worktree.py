#!/usr/bin/env python3
"""Make, build and test scratch worktrees without copying what the checkout already has.

  worktree.py new NAME [--pr N | --rev REV] [--branch B] [--board sitl] [--build copter]
  worktree.py test NAME [--build copter] Copter.TestName ...
  worktree.py redgreen BASE HEAD [--build copter] Copter.TestName ...

A worktree goes beside the main checkout, as ../NAME, and its logs in
../buildlogs-NAME, where /cleanup finds both. Submodules borrow the main
checkout's objects rather than cloning them again.

redgreen runs each test on BASE and on HEAD, both with HEAD's Tools/autotest, so
a test the change adds runs without the fix too. It reuses ../NAME-rg-base and
../NAME-rg-head, NAME being the main checkout's.

Exit: 0 when it worked (redgreen: every test fails on BASE and passes on HEAD),
1 when a test failed or does not cover the change, 2 when a step failed or a
test gave no result.

AP_FLAKE8_CLEAN
"""
import argparse
import concurrent.futures
import fcntl
import os
import re
import subprocess
import sys

# 530 of the 680 MB of submodule files, and SITL builds without them. waf
# fetches one itself if a board configured later needs it.
NOT_FOR_SITL = ("modules/ChibiOS", "modules/gsoap")


class StepFailed(Exception):
    pass


def git(*args, cwd=None):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if p.returncode:
        raise StepFailed("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout.strip()


def main_checkout():
    """The checkout that owns the worktrees, wherever this is run from."""
    return os.path.dirname(git("rev-parse", "--path-format=absolute", "--git-common-dir"))


def place(name):
    """(worktree, log directory) for a worktree of this name."""
    parent = os.path.dirname(main_checkout())
    return os.path.join(parent, name), os.path.join(parent, "buildlogs-" + name)


def clone_to_borrow(store, name, url):
    """The main checkout's clone of a submodule, or one shared copy when it has none."""
    clone = os.path.join(store, name)
    if os.path.isdir(os.path.join(clone, "objects")):
        return clone
    shared = os.path.join(main_checkout(), ".git", "worktree-submodules")
    os.makedirs(shared, exist_ok=True)
    clone = os.path.join(shared, os.path.basename(url.rstrip("/")))
    with open(clone + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not os.path.isdir(clone):
            git("clone", "-q", "--bare", url, clone + ".part")
            os.rename(clone + ".part", clone)
    return clone


def fill_submodules(tree, store, skip=()):
    """Check out tree's submodules, borrowing objects from the clones under store.

    --reference has to name each submodule's own clone: given the ArduPilot
    checkout it is accepted and saves nothing.
    """
    modules = os.path.join(tree, ".gitmodules")
    if not os.path.exists(modules) or not os.path.getsize(modules):
        return      # libcanard's is empty
    rows = git("config", "-f", ".gitmodules", "--get-regexp", r"\.path$", cwd=tree).splitlines()
    mods = [(key[len("submodule."):-len(".path")], path) for key, path in (r.split(" ", 1) for r in rows)]
    mods = [m for m in mods if m[1] not in skip]
    git("submodule", "init", "-q", "--", *[path for _, path in mods], cwd=tree)

    def one(mod):
        name, path = mod
        clone = clone_to_borrow(store, name, git("config", "submodule.%s.url" % name, cwd=tree))
        git("submodule", "update", "-q", "--reference", clone, "--", path, cwd=tree)
        fill_submodules(os.path.join(tree, path), os.path.join(store, name, "modules"))

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(one, mods))


def run(cmd, tree, logs, timeout=1800):
    """Run a shell command with its output in the worktree's log; (status, output)."""
    os.makedirs(logs, exist_ok=True)
    log = os.path.join(logs, "worktree.log")
    with open(log, "a") as fh:
        fh.write("\n$ %s\n" % cmd)
        start = fh.tell()
        fh.flush()
        try:
            rc = subprocess.run(cmd, shell=True, cwd=tree, stdout=fh, stderr=fh, timeout=timeout,
                                env=dict(os.environ, BUILDLOGS=logs)).returncode
        except subprocess.TimeoutExpired:
            rc = 124
    with open(log, errors="replace") as fh:
        fh.seek(start)
        return rc, fh.read()


def build(tree, logs, board, vehicle, jobs):
    store = os.path.join(main_checkout(), ".git", "modules")
    fill_submodules(tree, store, NOT_FOR_SITL if board == "sitl" else ())
    if vehicle:
        for cmd in ("./waf configure --board %s" % board, "./waf -j%d %s" % (jobs, vehicle)):
            rc, text = run(cmd, tree, logs)
            if rc:
                errors = [row for row in text.splitlines() if "error" in row.lower()][:5]
                raise StepFailed("%s failed in %s, log %s/worktree.log\n%s" % (cmd, tree, logs, "\n".join(errors)))


def run_tests(tree, logs, tests, timeout):
    """{test: "pass", "FAIL: why" or "NO RESULT: why"}"""
    out = {}
    for test in tests:
        # Its own network and process namespace: runs in other worktrees can use
        # the same ports, and nothing the test started outlives it.
        rc, text = run("unshare -rnpf --mount-proc --kill-child sh -c 'ip link set lo up && "
                       "timeout %d python3 Tools/autotest/autotest.py test.%s'" % (timeout, test), tree, logs, timeout + 30)
        leaf = re.escape(test.split(".")[-1])
        # autotest.py exits 0 when it could not take its lock: believe only the test's own line
        if rc == 0 and re.search(r'PASSED: "%s\b' % leaf, text):
            out[test] = "pass"
            continue
        why = re.findall(r'FAILED: "%s\b[^"]*": (.+)' % leaf, text)
        rows = [row for row in text.splitlines() if row.strip()]
        cause = ([row for row in rows if re.search(r"Failed to find|lock|Error:", row)] or rows or [""])[-1]
        out[test] = "FAIL: " + why[0][:160] if why else "NO RESULT (exit %d): %s" % (rc, cause[:160])
    return out


def cmd_new(args):
    tree, logs = place(args.name)
    if os.path.exists(tree):
        raise StepFailed("%s exists already" % tree)
    rev = args.rev
    if args.pr:
        remote = "upstream" if "upstream" in git("remote").split() else "origin"
        rev = "refs/pr/%d" % args.pr
        git("fetch", "-q", remote, "+pull/%d/head:%s" % (args.pr, rev))
    git("worktree", "add", "-q", *(["-b", args.branch] if args.branch else ["--detach"]), tree, rev)
    build(tree, logs, args.board, args.build, args.jobs)
    print("%s at %s%s" % (tree, git("log", "-1", "--format=%h %s", cwd=tree), ", built %s" % args.build if args.build else ""))
    return 0


def cmd_test(args):
    tree, logs = place(args.name)
    if args.build:
        build(tree, logs, "sitl", args.build, args.jobs)
    got = run_tests(tree, logs, args.tests, args.timeout)
    for test, result in got.items():
        print("%s: %s" % (test, result))
    print("log: %s/worktree.log" % logs)
    return max(0 if r == "pass" else 2 if r.startswith("NO") else 1 for r in got.values())


def one_side(side, rev, head, args):
    tree, logs = place("%s-rg-%s" % (os.path.basename(main_checkout()), side))
    os.makedirs(logs, exist_ok=True)
    with open(os.path.join(logs, "redgreen.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise StepFailed("another redgreen is using %s" % tree)
        if not os.path.isdir(tree):
            git("worktree", "add", "-q", "--detach", tree, rev)
        edited = git("status", "--porcelain", "--untracked-files=no", "--ignore-submodules",
                     "--", ".", ":!Tools/autotest", cwd=tree)
        if edited:
            raise StepFailed("%s has changes this script did not make:\n%s" % (tree, edited))
        git("checkout", "-q", "--force", "--detach", rev, cwd=tree)
        git("checkout", "-q", head, "--", "Tools/autotest", cwd=tree)
        build(tree, logs, "sitl", args.build, args.jobs)
        return run_tests(tree, logs, args.tests, args.timeout)


def cmd_redgreen(args):
    base, head = (git("rev-parse", "--verify", r + "^{commit}") for r in (args.base, args.head))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        sides = [pool.submit(one_side, side, rev, head, args) for side, rev in (("base", base), ("head", head))]
        before, after = (s.result() for s in sides)
    status = 0
    for test in args.tests:
        b, h = before[test], after[test]
        if b.startswith("NO") or h.startswith("NO"):
            says, code = "unknown", 2
        elif h != "pass":
            says, code = "fails with the change", 1
        elif b == "pass":
            says, code = "passes both ways, so it does not cover the change", 1
        else:
            says, code = "covers the change", 0
        status = max(status, code)
        print("%s: %s\n  base %s %s\n  head %s %s" % (test, says, base[:10], b, head[:10], h))
    return status


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new")
    new.add_argument("name")
    what = new.add_mutually_exclusive_group()
    what.add_argument("--rev", default="HEAD")
    what.add_argument("--pr", type=int, help="an open or closed PR, fetched from upstream")
    new.add_argument("--branch", help="create this branch; without it the worktree is detached")
    new.add_argument("--board", default="sitl")
    new.add_argument("--build", help="vehicle to build, e.g. copter")
    test = sub.add_parser("test")
    test.add_argument("name")
    test.add_argument("--build", help="build this vehicle first")
    rg = sub.add_parser("redgreen")
    rg.add_argument("base")
    rg.add_argument("head")
    rg.add_argument("--build", default="copter", help="vehicle the tests need")
    for p in (test, rg):
        p.add_argument("tests", nargs="+", metavar="Vehicle.TestName")
        p.add_argument("--timeout", type=int, default=600, help="seconds for each test")
    for p in (new, test, rg):
        p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    args = ap.parse_args()
    try:
        return {"new": cmd_new, "test": cmd_test, "redgreen": cmd_redgreen}[args.cmd](args)
    except StepFailed as e:
        print(e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
