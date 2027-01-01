---
name: worktree
description: Make a scratch git worktree for a PR, branch or commit, build it and run autotests in it, in one call and without cloning the submodules again; or run tests before and after a change to show they fail without it. Use instead of a hand-written git worktree, submodule update, waf and autotest sequence, and whenever a test has to be proved by breaking the fix.
argument-hint: "new|test|redgreen ..."
allowed-tools: Bash(python3 *worktree.py*), Bash(git worktree list*), Read
---

# Scratch worktrees

One call each, run from any worktree of the repository. Each prints a few
lines; the full output is in `../buildlogs-NAME/worktree.log`.

```bash
# a PR, a commit or a new branch, as ../NAME, built for SITL
python3 .claude/skills/worktree/worktree.py new pr-35146 --pr 35146 --build copter
python3 .claude/skills/worktree/worktree.py new fix-x --rev upstream/master --branch pr-fix-x
python3 .claude/skills/worktree/worktree.py new pr-35146-hw --pr 35146 --board MatekF405 --build copter

# tests in a worktree, rebuilding first if the code changed
python3 .claude/skills/worktree/worktree.py test pr-35146 --build copter Copter.BrakeMode

# does the test fail without the change? BASE is usually the merge-base
python3 .claude/skills/worktree/worktree.py redgreen <base> <head> --build copter Copter.TestName
```

- Run a long one in the background and wait to be told it has finished. Do not poll it.
- **Use `test`, not `/autotest`, for a worktree.** `/autotest` runs the checkout it is installed in, whatever directory you are in.
- `redgreen` runs HEAD's `Tools/autotest` on both sides, so a test the PR adds runs on the base too. Read why the base failed: a test that fails for another reason, such as a parameter the base does not have, proves nothing about the behaviour.
- It keeps two worktrees, `<checkout>-rg-base` and `-rg-head`, and moves them to the commits asked for. Do not edit in them: it refuses to run over changes outside `Tools/autotest`, and resets that directory.
- "NO RESULT" is not a pass: the test does not exist, or the run died. The message says which.

**The submodules borrow objects** from the main checkout's `.git/modules`, or
from `.git/worktree-submodules` for a submodule that checkout lacks, so a
worktree costs 4 MB of submodule history rather than 392 MB. Do not delete
either while a worktree exists. By hand, `git submodule update --reference`
has to name each submodule's own clone: given the ArduPilot checkout it is
accepted and saves nothing. A SITL worktree leaves out ChibiOS and gsoap; make
one for a hardware board with `--board`.

Never copy a worktree or its `modules/` or `build/` to get another. ccache
already shares the objects: the same commit builds in seconds in a second
worktree. If it does not, look at `ccache -s`; a cache at its size limit
throws away what the next build needs.

Remove worktrees with `/cleanup` when the work is done.
