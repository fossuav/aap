---
name: pr-review
description: Review your own ArduPilot PR the way a maintainer will - before you open it, or after review feedback arrives - and then fix what the review finds. Runs the CI gates that bounce PRs mechanically, fans out parallel reviewers over the diff, cross-checks every finding with a cold second pass, and iterates fixes until the verdict is clean. Use when the user is about to open a PR, asks whether a branch is ready to submit, or wants to make a PR pass review, or, with --shepherd, to take a pushed PR one round closer to the review bot's ACCEPT.
---

# Review your own PR before a maintainer does

This is the ArduPilot review pipeline turned around: instead of reviewing other
people's PRs, it reviews **yours**, at the point where fixing something is still
free. It is adapted from Andrew Tridgell's `/reviewprs` dev-call workflow at
<https://github.com/tridge/junkcode/tree/master/AI/claude/reviewprs>, which sweeps
every PR carrying a label and cross-checks each one with a second AI reviewer. The
pipeline, the head-hash skip and most of the review rules below are his; the target
and the ending differ - one PR instead of a batch, and it ends in **fixes applied
to your tree** rather than comments posted to someone else's PR.

That pipeline now runs unattended as ArduPilot's review bot (AP-Review, from
<https://github.com/ArduPilot/APReview>) on every PR labelled `AIReview`,
`DevCallTopic` or `DevCallEU`. On a labelled PR this skill is therefore a
rehearsal of a review that is definitely coming, run while fixing things is
still free.

**Self-review is the anchored case.** You already believe the diff is correct - you
wrote it. Every mechanism below that costs extra effort exists because of that:
the Codex pass that never sees your findings, the requirement to reproduce numbers,
the rule that the mechanical gate runs before anyone forms an opinion. Skipping
them because "it's my own small change" removes exactly the parts that can
contradict you.

## Arguments

`$ARGUMENTS` is optional:

- *(nothing)* - review the current branch against its merge-base with upstream master. This is the pre-submission case: there may be no PR yet.
- `<number>` or `<url>` - review that PR. Use this when review feedback has arrived and you are making the PR pass.
- `--quick` - the reduced review for a push that answers review findings or fixes a bug on a PR that has already been reviewed. See "Quick review" below.
- `--shepherd` - one round of taking a pushed PR to the review bot's ACCEPT with CI green, ending before any push. You start each round. See "Shepherd a PR to ACCEPT" below.
- `--fix` - go straight into the fix loop after the review, instead of stopping to show findings first.
- `--no-codex` - skip the Codex cross-check (say so in the report; the verdict is single-sourced).
- `--base <ref>` - diff against something other than the auto-detected base.

Run from the root of an ArduPilot checkout.

## Quick review (`--quick`)

A full run fans out reviewers and cross-checks every finding, and costs a long
wait and a great many tokens. Spend that before a PR opens, and before the
first push to a PR that nobody - you or the bot - has reviewed. A push that
answers review findings, or fixes a bug found since, on a PR that has been
reviewed gets this instead:

1. Step 0 and step 1 as written. A must-fix still blocks.
2. Step 2. If the bot has a current review, triage only the rows the new commits claim to answer.
3. One cold read of the new commits only, under step 4's rules for a cold task: the `git show` of each commit and nothing else, no account of the fix and no list of things to check. If the commits answer findings, add step 8's audit task for those findings alone. With `--no-codex`, one reviewer agent with the same brief.
4. Check the new commits yourself against the confirmed architectural rules in their scope (step 3). That is a lookup, not a second review, and it stays out of the cold read's brief.
5. Step 5 for what the passes raise, step 6, and `state save --depth quick`.

Skip the per-commit fan-out, the whole-PR reader and the verification pool.
Escalate to the full run when the new commits redesign rather than patch (new
state, a new mechanism, files the PR did not touch), when the quick pass finds
something material, or when the user asks. On a PR labelled `AIReview`,
`DevCallTopic` or `DevCallEU` the bot reviews the new head anyway, so there
the quick pass is the ceiling unless one of those holds. Say "quick review" in
the report.

## Shepherd a PR to ACCEPT (`--shepherd`)

One round of getting a pushed PR to `Verdict: ACCEPT` from the review bot at
its head, with CI green there. The goal is the one DevTools' `/shepherd`
(<https://github.com/ArduPilot/DevTools/tree/main/Shepherd>) drives to; its
loop is not. Nothing is scheduled and nothing is pushed: the user starts each
round, and it ends by saying what it did and what comes next, usually a push
for them to authorise or a wait for the bot. They run `/pr-review --shepherd`
again once the bot or CI has answered.

Start every round with:

```bash
python3 .codex/skills/pr-review/pr_review.py goals [<number>]
```

It reads the PR's state, labels and mergeability, the bot's current review and
the head it read, CI at the PR head, the checkout against the PR head, and the
last `state save`, and ends with one `next:` line. Do that one thing, then end
the round:

- **stop** - the PR is merged or closed, the tree has uncommitted changes, the checkout is on another branch, or the PR has commits the branch never had. Report the reason. Never stash, reset, check out or pull over it to get going.
- **label** - the PR carries none of `AIReview`, `DevCallTopic` or `DevCallEU`, so the bot will never review it. Adding one is the user's call.
- **wait** - the bot has not reviewed the PR head, or CI has not finished. Report the goals and stop: there is nothing to fix until they answer, and a push now restarts both.
- **rebase** - GitHub reports a conflict with the base. Ask the user before rebasing, since it rewrites the published branch and the push after it is not a fast-forward; rebase onto the freshly fetched base, and on a conflict abort and ask: resolving one is a design decision. The rebase is a new head, so build, then the quick review below.
- **triage** - the bot's review of the PR head is COMMENT and CI has not failed. Make step 2's table first. If only low-priority findings are left, the goal is met as it stands: say so, list them, and treat the PR as **done** once CI is green. Code added only to turn a COMMENT into an ACCEPT is the growth step 7 is there to stop. Anything more serious makes it a **fix** round.
- **fix** - the bot's review of the PR head is REQUEST CHANGES, CI failed there, or the local review of unpushed commits asked for changes. The fix round:
  1. Step 2's table of the bot's findings against your HEAD, and `/pr-checks` for CI. A failure the PR did not cause - a lost runner, a network fetch, an unrelated test timing out - is not fixed in code: give the user `gh run rerun <id> --failed`, once per head.
  2. Step 7 for every fix, all in this round, so one push answers the whole review. Starting `--shepherd` authorises the fixes, as `--fix` does; a finding you would dismiss, or one that needs a design decision, still goes to the user.
  3. A DISPUTED row does not move the bot's verdict by itself: the bot drops a finding the author answers in the thread with the evidence. Draft that reply for the user; never post it.
  4. The quick review of the new commits, then `state save --depth quick`.
- **review** - the branch has commits the PR does not, and no review at this head. The quick review, `state save --depth quick`, then `goals` again.
- **push** - the branch is ahead of the PR, or a local rewrite of it, and reviewed at this head. Hand over the push (below).
- **done** - ACCEPT and green CI at the PR head. Tell the user it is ready for them to mark ready for review or put to a maintainer; the draft state is theirs to change.

**Handing over the push.** Give the user the command, built from what `goals`
printed: push the reviewed commit itself, so a commit added after the review
cannot go out with it, and pin anything but a fast-forward to the PR head
`goals` saw, never a bare `--force-with-lease`:

```bash
git push <remote> <local-head>:refs/heads/<branch>                                         # ahead
git push --force-with-lease=<branch>:<pr-head> <remote> <local-head>:refs/heads/<branch>   # rewritten
```

Pushing is the user's call. Say that the push starts a new bot
review and a new CI run, and that the next round is `/pr-review --shepherd`
once those have answered.

**Rounds.** `goals` lists the bot's verdict for each head it has reviewed, and
how far the diff has grown since the first review recorded for the branch. When
a finding comes back after a round that fixed it, or three rounds have not
moved the verdict, do not start another: say what is not converging, as step 8
does.

A round never posts or edits a comment, changes the PR's title, body, labels or
draft state, requests a reviewer, or merges. Nor does it rebase only to rebase:
a rebase is a new head, so a new bot review and a new CI run, and it goes out
only to clear a conflict or with a push that is going out anyway.

## Step 0 - Scope the review

```bash
python3 .codex/skills/pr-review/pr_review.py scope [$ARGUMENTS]
```

Prints the branch, resolved base ref and merge-base, the open PR if there is one,
every commit with its subsystems, and the changed files. `--json` for the machine
form.

Read the output before going further. Three things in it change what you do:

- **Uncommitted changes are excluded.** The review covers committed work only. If the tree is dirty, say so up front - reviewing a diff the user is still editing produces findings about code that no longer exists.
- **The commit list is the review unit.** ArduPilot wants one subsystem per commit; the fan-out in step 3 follows those boundaries.
- **The base ref.** If it resolved to `origin/master` on a fork that is months stale, the diff includes everything master gained since. Pass `--base upstream/master` and rerun.

A `WARNING:` line at the top means the PR you named is at a different commit from
the checkout. The metadata would come from the PR while every finding came from
the local branch, so stop and `gh pr checkout <number>` first. The scope command
prints it rather than refusing, because reviewing a local branch that has drifted
ahead of its own PR is a legitimate thing to do - but only when you meant to.

**Find the measured evidence before you form an opinion.** Much of what makes a
change in this codebase right or wrong was measured rather than derived: flight
logs, SITL A/Bs, bench captures. None of it is in the diff, and a review that
reads only the source will contradict it confidently. Ask the checkout what it
knows about:

```bash
python3 .codex/skills/pr-review/pr_review.py evidence show
```

- **Sources recorded** - read the parts covering the paths this PR touches, before the diff, and carry what they measured into the review. If such a store keeps its own conventions file, that file governs how you may use and edit it; follow it rather than improvising.
- **Nothing recorded** - ask the user, once: do they keep analysis, logs or measured data behind this work, and where? Record the answer with `evidence set <path>...`.
- **They have none** - record that too, with `evidence none`. It is a real answer, and recording it is what stops every later run asking the same question.

Re-ask only when the recorded answer looks stale: a subsystem the sources do not
cover, or a user who cites data the record does not list.

## Step 1 - Mechanical gate

```bash
python3 .codex/skills/pr-review/pr_review.py checks [$ARGUMENTS]
```

Exit status 1 means at least one **must-fix**. These are the findings that get a PR
bounced without a human forming an opinion about the code at all, so they are
cheapest to clear first and they run in about two seconds:

| Check | What it catches |
|-------|-----------------|
| `whitespace` | `git diff --check` errors, grouped per file; vendored/generated files are downgraded to a note |
| `flake8` | changed `.py` files carrying the `AP_FLAKE8_CLEAN` marker that no longer pass flake8 - a real CI job |
| `astyle` | reformatting on lines you added, **only** within the paths `Tools/scripts/run_astyle.py` actually enforces |
| `non-ascii` | em-dashes, smart quotes, arrows and ellipses in added code - the clearest machine-written tell |
| `printf` | a bare `printf()` in flight code (`gcs().send_text()`, or `hal.console->printf()` for debug); `snprintf()` into a buffer, the pre-arm message idiom, is not flagged |
| `commits` | missing subsystem prefix, a prefix CI's `Tools/scripts/allowed_subsystems.py` rejects or a file it does not put under that prefix (without that file: a prefix that neither matches the files nor has a history upstream), a commit spanning several subsystems, merge commits, AI attribution, non-ASCII in the message, over-long subjects, and other commits' subjects left in the body by a squash (the 2026-10-08 batch shipped twelve PR branches like that; flags 5 of master's last 2000 commits, all the same pattern) |
| `params` | new `AP_GROUPINFO` entries with no `// @Param:` block, incomplete doc blocks, names over 16 characters |
| `new-file-license` | new source files with no licence or copyright header |
| `defensive-init` | zero-initialisers added to class members - redundant given BSS/`new`/`calloc`, and a reliable LLM-tell |
| `size` | total diff size, and any uncommitted tracked files excluded from the review |
| `rules` | added lines that raise a playbook rule's question: a bare number in a condition (ARCH-24), a new parameter (ARCH-23), a blocking call (ARCH-9), a flight-state flag, and so on. Always a note. Give them to step 3's reviewers, who answer them; no hit does not mean the rule is kept |
| `stray-file` | agent playbooks, editor backups and captured output added by the diff - a path-scoped `git add` sweeps them in, and once tracked a later checkout deletes them silently |

Severity is advice, not a verdict: `must-fix` blocks, `should-fix` needs a reason
if you leave it, `note` is context. `--skip <check>,<check>` drops individual
checks when one is genuinely wrong for a PR - and if you skip one, say which and
why in the report.

**CI's own prefix list decides first.** When the checkout carries
`Tools/scripts/allowed_subsystems.py`, the commit check applies the two rules
`check_branch_conventions.py` does - CI lists the prefix, and every file the
commit touches belongs to it - and reports a miss as must-fix. History cannot
override it: `scripts:` on `Tools/scripts/` had upstream history behind it,
passed the check described below, and was rejected by CI's script on the first
branch of PR #35250. Over upstream's last 400 commits the CI rules flag none.
The rest of this section is the fallback for a checkout without that file.

**The commit-prefix check asks the repository before it complains.** When a prefix
is not the one the playbook prescribes, the helper looks at whether the base
branch's own history uses that prefix for those paths, and stays silent if it
does. This exists because the first version reported `hwdef:` as wrong on hwdef
commits - upstream has used it 667 times.

It is deliberately generous, because a prefix the project already uses is the
project's practice whatever the playbook says. A prefix is accepted when it is
the subsystem name or one of its `PREFIX_ALIASES`, the containing directory
(`Tools:`, `modules:`), the name of a file the commit touches
(`sim_vehicle.py:`, `AP_AHRS_DCM:`), or when the whole history of the
subsystem root carries it at least `ESTABLISHED_PREFIX_MIN` times. Case, a file
extension and a leading directory are all folded away first, so `CI:`, `ci:`,
`board_types.txt:` and `Tools/Replay:` are not read as four unknown prefixes.
Reverts are left alone - the reverted subject keeps its own prefix inside the
quotes.

Those rules are measured, not guessed. Over the 1500 commits before master they
clear 99.9% of upstream's own commits, against 95.6% for the first version,
while still catching 98% of deliberately wrong prefixes injected into the same
commits. Re-run that measurement if you change the threshold; the point of the
check is the 98%, and relaxing it further to silence one complaint trades away
the thing it is for. Extend `PREFIX_ALIASES` rather than teaching the user to
ignore the check.

**A `Tools:` commit is one module.** Upstream lands a change spanning several
Tools/ subdirectories under a single `Tools:` subject - 36 of the 38 such
commits in the last 4000 - so `commit-multi-subsystem` counts them as one
module when the subject names a container directory and every file sits inside
it. A commit that says `autotest:` and then edits `Tools/scripts` as well is
still reported, and so is one that leaves Tools/ altogether. The exception
`ALWAYS_SPLIT` holds is a board addition: the playbook puts the ID in an
`AP_Bootloader:` commit and the binaries in a `bootloaders:` one, and the
combined `Tools:` commits upstream sometimes lands are the case that rule is
for.

## Step 2 - Read the thread

If the PR exists, read it before writing a single finding:

```bash
python3 .codex/skills/pr-review/pr_review.py thread [<number>]
```

Every source is paginated (issue comments, reviews, review comments) because on an
active PR your own newest items are exactly the ones that fall off page one. The
output leads with per-source counts, so "nothing there" is visibly a fetched result
rather than a fetch that failed.

On your own PR the thread is not background - it *is* the specification for
"passes review":

- A maintainer objection outranks anything this pipeline finds. Address it first, and if you disagree, argue it on the merits in the thread rather than quietly not doing it.
- A review comment you already answered in code needs checking against the diff, not re-answering.
- A review comment you answered *in prose* and never fixed is the most common reason a PR stalls. Surface those explicitly.
- A claim an earlier comment marked as checked, yours included, is re-derived from the source when the change touches it, not inherited. The "cannot fire in flight" line in PR #32768's thread was the premise every later round built on.

**The bot's review gets triaged, finding by finding.** `thread` picks out the
bot's current review. It prints it in full with the head it read, the verdict
and the report link, and says whether that head is the PR's and yours. The
superseded rounds are folded to one line each, because a PR a few rounds in
carries hundreds of lines of them. The current review is the newest one that
states a verdict, on line 2 as `**Verdict: REQUEST CHANGES**` - a followup
note saying only that the code moved states none and does not replace it.
Only AP-Review's comments count: reviews the same command posted as tridge
before the account existed are folded too, because APReview no longer reads
them and will not re-raise what they said. Before step 3, put every finding in that
review into a table against **your** HEAD: RESOLVED (say how, citing the
change), STILL OPEN, DISPUTED (you disagree - on what evidence) or PARTIAL.
That is the table the bot's next pass opens with. Arriving at it with every
row already RESOLVED or answered is the whole point of running this first.

- The bot's findings are a second opinion, like the second pass's in step 5, not orders. It reproduces most of its numbers, but a finding still gets checked against the source before it drives an edit.
- A DISPUTED row needs an answer in the thread, with the measurement behind it. The bot reads replies and drops a finding the author has answered on the merits - it dropped two on PR #34292 because the author's measurements answered them. An answer given only in a commit message or not at all gets re-raised as STILL OPEN.
- It lists unanswered human questions as open items too (on #34292, a maintainer question the author had said they would answer). Those are the cheapest rows to close.
- Its "previous round" table is itself a set of claims. A row it marked RESOLVED that your later changes touched is re-checked, not inherited.

## Step 2a - Red team the design against simpler ones

Before anyone reads the code in detail: a review that starts from the diff
polishes the design it was given, and a simpler one found afterwards throws
that work away. Required for every full run on a change to behaviour or a new
feature; skip it only for a change with no design in it, and say so.

1. **Ask for alternatives without showing the diff.** Give one agent, and one cold task in the step 4 pool unless `--no-codex`, the problem as the user meets it, the evidence for it and the base commit. Do not give it the diff, the branch name or the chosen mechanism, and run it in a scratch worktree at the merge-base, since your checkout contains the answer. Ask for the two or three simplest answers, each with what it would miss and roughly how many lines it takes. They must consider doing nothing, documenting it, refusing the configuration pre-arm, an existing parameter or option, a Lua script, and deleting the code that causes it.
2. **Then attack the diff.** Ask a second agent, with the diff, for the largest parts that could be deleted with the reported problem still fixed.
3. **Compare them in a table:** the option, its size, what it misses, and the evidence that the missed case happens and matters. The burden is on the larger design: a case nobody has flown, logged or reported is not a reason for more code. What a simpler option misses must fail safe and be no worse than the base.
4. **Measure a close call.** Build the simpler version in a scratch worktree and run the PR's own tests against it. A test it fails is a reason for the larger design only if the test checks something a user needs, not how this design works.

If a simpler option stands up, stop and take it to the user before the
detailed review: changing the design is their decision. If none does, keep the
table's result as one line per rejected option with the number that settled
it, for the PR description.

## Step 3 - Primary review, fanned out

**Read the whole diff yourself. Fan out to do it, do not fan out to avoid it.**
Where a batch is large enough that reading it serially would tempt you into
rationing depth, use the pool in step 4 as the fan-out mechanism: one task per
commit, each fetching its own slice of the diff. Reading the diffs one after
another in a single context is what makes a large PR feel impossible, and it is a
self-inflicted limit.

Add one task that gets the whole PR diff against the base and nothing else,
because that is what the dev-call reviewer sees. A line an earlier commit of the
same PR added appears in every later slice only as context, so a defect in it is
invisible to the per-commit readers. PR #27893 carried a resync gate from a 2024
commit that its counter could never satisfy; the 2026 commit only prefixed the
condition, and the whole-diff dev-call review found it where per-commit slices
would have shown it as context.

Whether the review runs in this process or in the pool, each commit's review reads
the surrounding source in the checkout and returns findings marked **VERIFIED** or
**UNCONFIRMED**.

Give each agent the angles that actually matter for what it is reviewing rather
than a generic "review this":

- **hwdef / board PRs** - pin labels, DMA sharing and conflicts, board ID registration and uniqueness, power rail defaults, bootloader/timer agreement. `/hwdef-check` already automates most of this; run it instead of re-deriving it.
- **Control, EKF, filters** - the maths, the mode dispatch, unit and frame agreement, what happens at the edges the design admits (zero, negative, saturated, NaN). Domain math (`sqrtf`, `logf`, `acosf`, division) gets every reaching value enumerated. A predicate on a configuration enum (`yaw_source_last`, a `_TYPE` parameter, an `AP_NavEKF_Source` getter) says what was asked for, not what is arriving: for each leg of it, ask what the code fuses when that source is configured but absent, and whether a freshness timestamp already exists for it. A guard is protection only in the states where its flag is set the way the guard assumes: read how `onGround`, `inFlight`, `land_complete`, `get_time_flying_ms()` or any similar flag is computed for each vehicle type the code runs on before crediting it; Plane's flying state reads false in flight on a GPS-denied plane and on a roll-out, which is what #34292's first land-detector gate missed. On a copter EKF3's `onGround` is the armed flag inverted, and PR #32768 went three review rounds with `if (!onGround) return` accepted as an in-flight guard for a re-arm after a mid-air disarm.
- **Drivers and HAL** - register sequences against the datasheet, timeouts, bus sharing, failure paths, what happens when the device is absent. A counter that one block increments and another resets has an implied meaning: list every write to it, then evaluate any test on it at the rate table's edges (downsample rate 1, the slowest and fastest INS_GYRO_RATE, each sensor family's accel ratio). The gate in PR #27893 compared a count that only the accel block reset against the gyro downsample rate; at 8 kHz that is never true after the first sample. A call that adjusts a periodic callback gets its thread checked against the HAL's own test, since DeviceBus::adjust_timer silently returns false off the bus thread.
- **Anything embedded** - flash and RAM cost, stack depth, allocation in flight paths, and whether a new feature needs an `AP_*_ENABLED` guard so small boards can drop it. The reverse matters as much: new code that names something defined only inside a guard must compile with that guard off. PR #34292's blocker was an EKF3 member sized by a constant that exists only under `EK3_FEATURE_RANGEFINDER_MEASUREMENTS`, which only CI's `build-options-defaults-test` caught. Step 7 builds it.
- **Tooling and scripts** - the failure modes, not the happy path.

**Point each agent at the subsystem playbook before the diff.** The root playbook
carries the general rules; the subsystem playbooks carry the mechanisms a maintainer
of that code will hold the change against, and an agent that has not read them
reviews the diff in a vacuum. Tell each agent which one applies to its slice:

| Paths in the commit | Playbook to read first |
|---------------------|------------------------|
| `libraries/AP_NavEKF3/`, `libraries/AP_NavEKF/`, `libraries/AP_AHRS/`, `libraries/AP_DAL/` | `libraries/AP_NavEKF3/AGENTS.override.md` - state vector, DAL and Replay rules, bias inhibition, yaw source handling, analysis method |
| `libraries/AP_HAL_ChibiOS/hwdef/`, `Tools/AP_Bootloader/`, `Tools/bootloaders/` | `libraries/AP_HAL_ChibiOS/hwdef/AGENTS.override.md`, applied by `/hwdef-check` |
| `Tools/autotest/` | `Tools/autotest/AGENTS.override.md` - event waits, registration, speedup, harness gotchas |
| `libraries/AP_Scripting/`, any `.lua` | `libraries/AP_Scripting/AGENTS.override.md` and its CRSF menu / vehicle control companions |
| `ArduPlane/`, QuadPlane, TECS | `ArduPlane/AGENTS.override.md` |

**Hold the change against the confirmed architectural rules too.** Give each
agent the rules in its slice's playbook, plus the entries of the fork's
`ARCHITECTURE_RULES.md` (`git ls-files '*ARCHITECTURE_RULES.md'`) whose scope
the diff touches, and have it state for each one whether the change keeps it.
Candidates in a `RULES_PROPOSED.md` are not standards: never review against
them.

**A playbook can mislead as well as inform.** Some sections document mechanisms that
exist only on a feature branch (the EKF3 playbook's `zAxisInhibit` and hover Z-bias
sections are flagged as branch-specific for this reason). Any mechanism the commit
message, the PR body or a new comment cites as existing must be confirmed on the base
branch with `git grep <symbol> <base>`. A description built on a branch-only mechanism
is a must-fix even when the code itself is right: the reviewer reads the prose and the
diff together, and the prose is wrong.

A playbook section written during the fix round of the PR under review is the least
reliable text in the pipeline: it records the fix's own framing, and the re-review
then holds the fix to it. The EKF3 playbook's "no usable yaw reference" section was
written while fixing round one of PR #33498 and told round two to reuse a predicate
that tests the configured source, not whether yaw is fused. Treat playbook text added
in the current session as a claim under review, not a standard.

The standard every agent reviews against is the playbook itself: the C++ Development
Guidelines, Development Constraints, Comments and Documentation, the Surgical
Modification Principle, Commit Conventions, and Writing for Reviewers in the root
`AGENTS.override.md`. That is the same document a maintainer's objections tend to reduce to.

Tell each agent explicitly that an admitted gap is worth more than a confident
wrong claim. These findings turn into edits to the user's code.

**Fanning out buys speed, not responsibility.** Do not pass agent output on
unread. Re-check every finding that will drive an edit, set the verdict or
carry a number against the source yourself before it goes any further. When
two readers disagree, that is where to look. Do not average them.

## Step 3a - Flash review

For a diff that changes code built for a board. Build the vehicle at the
merge-base and at HEAD for a 1 MB board (`MatekF405`), and for the board the
change is aimed at, with `./waf configure --board <board> --consistent-builds`,
each in its own scratch worktree so the two can build side by side. Then
compare the ELF files:

```bash
python3 .codex/skills/pr-review/pr_review.py flash <base-elf> <head-elf>
```

It prints the change in flash and RAM and the symbols that moved most. Work
down that list, asking of each one how it could be smaller:

- **Is it needed?** The cheapest symbol is the one step 2a deletes.
- **Who pays?** A board without the sensor, or with the feature's define off, should pay nothing (ARCH-4). Build it off and compare again. About 1 KB or more goes behind its own define (ARCH-23).
- **Why that size?** Usual causes: `double` maths, a function inlined or a template instantiated at every caller, text that could be shorter or shared, two copies of nearly the same code, a parameter a constant could replace, 64-bit division, tables not `const`.

Take a saving that leaves the code as easy to read or easier, and re-measure
it. Do not trade clarity for a few bytes: report that choice instead. The
measured cost goes in the PR description, and a cost nobody can explain is a
finding. If the boards were not built, say the flash cost is unmeasured.

## Step 4 - Codex cross-check

Unless `--no-codex`, every finding gets a second opinion from a process that has
not seen your reasoning, and the parts of the diff you *cleared* get a cold read.

**Be honest about what this is worth here.** Under Claude Code this step is a
genuinely independent reviewer - a different model family entirely. Run from Codex
it is the same model in a fresh context: unanchored, which is most of the value,
but not independent. It will not catch a blind spot the model has by construction.
Say which of the two ran when you report the verdict, and do not describe a
same-model pass as a cross-check.

Both kinds of task run as one detached pool:

```bash
SCRATCH=$(mktemp -d)/pr-review; mkdir -p "$SCRATCH/tasks"
# one task file per unit of work; name them so the log is identifiable
cat > "$SCRATCH/tasks/verify-<commit>.task" <<'EOF'
...findings for that commit, inline, plus the git command that shows its diff...
EOF
cat > "$SCRATCH/tasks/cold-<commit>.task" <<'EOF'
...commit identity and the git command for its diff only - no findings, no verdict...
EOF

python3 .codex/skills/pr-review/pr_review.py codex run --dir "$SCRATCH" --jobs 4
python3 .codex/skills/pr-review/pr_review.py codex status --dir "$SCRATCH"
```

`run` detaches and returns immediately; `status` exits **3** while the pool is
running, **0** when every task produced output, and **4** when a task came back
empty or non-zero. Poll `status` rather than the process table, and re-run
stragglers with `codex run --dir "$SCRATCH" --retry` - a missing log is a piece of
the diff that received no second opinion, and it is invisible unless you count.

**The pool runs every task read-only.** Its working directory is your
checkout. Without `--sandbox`, `codex exec` runs a trusted checkout
workspace-write, and a probe on 2026-09-19 confirmed it could create files
there. A reviewer that decided to reproduce a finding would then reconfigure
your build or edit your tree. The sandbox also has no network, in either
mode, so a task reads the diff with local git (`git show <sha>`,
`git diff <merge-base>..<sha>`), never `gh`. Settling a finding by building
is step 5's job, in a scratch worktree. If a task really must build, run the
pool from inside that worktree with `--sandbox workspace-write`.

Three kinds of task, kept strictly apart:

- **Verification** - give it one commit's findings inline and ask for **CONFIRM / REFUTE / ADJUST** per finding plus any **NEW** ones. Never point it at your report.
- **Cold** - give it the diff and nothing else: "review this and report anything wrong". This is the one that matters most on a self-review, because it is the only reader in the pipeline that is not anchored by your intent. Aim it at the parts you cleared, especially new hwdefs, state machines, concurrency, lifetime/ownership, and anything that newly depends on existing shared state. The task text must not describe the mechanism, restate the commit message, say which existing code the change "matches", or enumerate the cases to check. Each of those is your framing, and a reader handed the framing answers the question it was asked. The PR #33498 second-round cold task said the guard used "the same predicate as checkGyroCalStatus()" and asked for a check of "every SourceYaw value"; it checked the enum values, found them consistent, and approved a guard that tested the configured source rather than whether yaw was being fused.
- **Audit** - a fix round only (step 8). Give it every finding already raised against this PR - your earlier rounds, the bot's current review, the maintainers' comments - each as it was raised, with its `file:line`, and ask for **CLOSED / PARTIAL / OPEN** against the current code, with the line that shows it. Findings that everyone believed fixed are where this pays off: when APReview ran it over its own PR, 28 items all thought fixed came back as 18 closed, 9 partial and 1 open, and most of the partials shared a root cause nobody had named. Handing it the findings is fine here, because it is checking closure, not looking for new problems. It still gets no description of how you fixed them.

`codex exec` logs interleave the tool transcript with prose and the final answer is
not reliably the tail, so extract findings by grepping for the markers you asked
for rather than slicing the end of the file.

## Step 5 - Reconcile

Codex is a second opinion, not an authority, and on your own PR you are the one
with the conflict of interest. Both directions get checked against the source:

- **Grep the evidence record for the symbol before triaging the finding.** A finding naming `storedGPS`, a parameter or a function the record already rules on is answered by that entry, not re-derived. On round five of PR #32768 two findings had both been settled in earlier rounds - one recorded as deliberately left alone, one recorded as intended - and both were re-triaged from scratch, one of them changing code that an earlier round had decided. Re-deciding a settled question is indistinguishable from progress while you are doing it, and it is how a PR that is nearly ready stops converging. If the record is wrong, say so and correct it there; if it is right, cite it and move on.
- **Watch for a set being discovered one round at a time.** When successive rounds each fix a different member of the same family - another piece of state a reset does not move, another caller that does not set a flag - the finding is not the member, it is the set. Enumerate it once and decide fix-or-document per member. Reviewers cannot see your analysis repo, so a residual that appears nowhere in the PR gets re-found by every later reader - and the place for it is the whole set under the description's detail heading, as a table when each row is a state and its treatment. #32768's eleven rows stop each later reader re-finding the same omission; what costs the review is the same material as prose above the fold.
- **Measured evidence outranks a code argument, including a good one.** Rank what you actually have: a real-vehicle measurement, then that flight's own log replayed through the change, then a SITL run, then inspection. A finding contradicted by a measurement is **refuted**, not "worth discussing", and a fix that would undo behaviour a measurement established is a defect being introduced however sound it reads. This is the direction this pipeline fails in practice: the changes that keep coming back are the ones whose code argument is genuinely strong, which is exactly why reasoning alone never clears them.
- **Reproduce every numeric claim** - a magnitude, a timing, a size, a count - before it drives a fix. A ten-line script settles it. In tridge's runs this method confirmed a 57.3x timeout error and refuted a claimed 101 degree phase error that measured 0.06.
- **Check the diff's own comments before accepting a finding.** A second opinion will happily report a bug in code you changed deliberately with a comment saying why. Acting on one such report has reintroduced the bug it was meant to fix.
- **Codex skews to REQUEST CHANGES.** Re-derive the verdict from the findings that survive; never copy its label across.
- **Know the project's practice before calling something a process violation.** A submodule pointer moving to an unmerged commit is normal in ArduPilot as long as the submodule PR is linked in the description. Verify against the repo, the way the prefix check does, rather than asserting a rule.
- **Do not accept a refutation of your own finding just because it is convenient.** That is the direction self-review fails in.
- **Confirm every cited mechanism exists on the base branch.** A commit message or comment that says the change "mirrors X" is a claim about the tree, not about the diff; `git grep X <base>` settles it in a second. In the PR #33498 self-review the cited mechanism lived only on a feature branch, and the same branch had leaked two undefined declarations into the header.
- **A fix that adopts an existing predicate inherits its blind spots.** When a finding is closed by switching to a test the codebase already uses, the re-review must ask what that test measures, not whether the new code matches it. Conformance is not sufficiency. In PR #33498 round one found the gate narrower than `checkGyroCalStatus()`, the fix adopted that predicate, and round two verified the match and approved; the predicate is health-aware for the compass leg only, and the dev-call reviewer found the GPS-yaw-lost-in-flight gap on a cold read.
- **Measure the fix, do not just reason about it.** The Diagnosing from Logs and Data rules in the root playbook apply to the review as much as to the change: a behaviour change gets an A/B in SITL with a number that would go the wrong way if the change were wrong. The recipe (merge-base build in a scratch worktree, throwaway autotest harness, logs moved aside between runs) is under "Before/after A/B runs" in `Tools/autotest/AGENTS.override.md`, and `/log-analyze` plots the result. A finding that is plausible from the code but contradicted by the A/B is refuted; a fix the A/B cannot tell from a no-op needs a stronger provocation before it is called verified, not a softer description. When SITL cannot exercise the path, as with a driver's bus timing, a model of the mechanism with the real constants is the measurement, and it has to be able to say the change is worse: the modulo fix for the PR #27893 gate was correct, and the model showed the gate it enabled would add roughly fifty empty beats and fifty double reads a second at 1-4 kHz with an IMU clock 0.1% slow, so the gate was dropped instead.

**Write the refutations into the PR.** A finding you refuted with data will be
raised again - by the next AI pass, by a reviewer, by you in three months -
because the argument for it is good and the evidence against it is not in the
repository. The PR is the one place every later reader can see it: one line in
the description for each where a maintainer needs it, and the argument and
the number under its detail heading. A
maintainer suggestion you decline on measured grounds goes the same way; the
playbook's "address obvious-but-wrong alternatives" rule is that line with a
number attached.

Cite the evidence by its result, never by its source. "Flight tests show the
bias converges to +0.09 m/s/s" and "SITL A/B: 0.71 m against 0.45 m" are
publishable. The store it came from, its file names, and any vehicle, operator
or location are not: the measured record belongs to the user and may be private
even when the PR is not.

## Step 6 - Verdict

State one, in the maintainer's vocabulary, so it is comparable with what will
happen next:

- **APPROVE** - would merge as-is (the bot's word for it is ACCEPT). Say what you actually verified, not "looks good": the paths traced, the callers audited, whether a cold pass ran and what it looked for. A clean verdict with no evidence behind it is worth less than nothing on your own PR.
- **COMMENT** - merges, but with noted issues.
- **REQUEST CHANGES** - has defects that must be fixed first.

The verdict follows from the findings that survive step 5, by the rules the
bot's reconcile pass applies:

- **An UNCONFIRMED or disputed blocker still blocks.** It stops blocking when evidence refutes or downgrades it, not when nobody got round to confirming it. On your own PR this is the direction the pull goes.
- **APPROVE cannot carry a blocker, and an actionable finding that does not block makes it COMMENT.** APPROVE with a "should fix" list is a COMMENT.
- **Name what you could not exercise.** A review can be complete with gaps - a path SITL cannot reach, a board you do not have - as long as each gap is listed and its findings stay UNCONFIRMED. What it cannot do is present silence on those parts as a clean check.

Record it so a re-run can skip unchanged work:

```bash
python3 .codex/skills/pr-review/pr_review.py state save --verdict REQUEST_CHANGES --findings 7
```

## Step 7 - The fix loop

**Show the findings and get agreement before editing**, unless the user passed
`--fix` or already said to go ahead. Before the first edit, re-read the refuted
list from step 5 and anything the step 0 sources say about the paths you are
about to touch: a fix that reintroduces a measured-worse change is the most
expensive outcome this pipeline produces, because it arrives carrying a review's
authority. Then work down the list:

1. **Must-fix first**, then should-fix. Leave notes alone unless asked.

   **Every finding gets one of four answers, tried in this order:** fix it by removing or simplifying code; decline it, with the reason; document it as a known limit; or fix it by adding code, with the evidence that the case happens and matters. A finding being correct is not by itself that evidence. Declining or documenting is not open to a defect that can make the vehicle unsafe or worse than the base.

   **A second fix to the same code stops the round.** When a finding is about code an earlier round added, do not patch it again: go back to step 2a for that part and put the simpler design to the user. PR #33585 withdrew four of its own review fixes in six rounds.
2. **Fix the cause, never the check.** Adding a `# noqa`, widening a `--skip`, or reformatting a vendored file to silence the gate is not a fix.
3. **Keep the diff surgical.** The Surgical Modification Principle applies to review fixes as much as to the original change - do not tidy sibling code while you are in there. A fix that grows the diff gives the reviewer more to read, not less.
4. **Put each fix in the commit that introduced the problem**, not in a trailing "address review comments" commit. ArduPilot reviews history, so a whitespace fix belongs squashed into the commit that added the whitespace. **Except a flown commit:** a fix that changes behaviour does not go into a commit that has already flown; it goes on top as a new commit (and a test that needs it in a commit after it) until it has flown, per the root playbook's commit conventions. Only changes that do not affect behaviour - messages, comments, parameter docs, test fixes - are folded into flown commits. That means a rebase or an amend, which rewrite history: **ask the user before either, and never push without being asked.** The push after an autosquash is not a fast-forward, so say so when you ask. `GIT_SEQUENCE_EDITOR=true GIT_EDITOR=true git rebase -i --autosquash <base>` runs the autosquash without an editor. To reword the target commit in the same pass, add an empty commit whose message is `amend! <original subject>`, a blank line, then the full replacement message (`git commit --allow-empty -F msg`); `--fixup` refuses `-F`, and an editor shim that overwrites the whole buffer drops the marker. Where a rebase is not wanted, say so plainly and use fixup commits instead.
5. **Re-run the mechanical gate after every round.** It is two seconds and it catches fixes that introduced new problems.
6. **Build what you touched, then exercise it.** `/build <vehicle>` for the affected target, `/check` when libraries with unit tests changed, and rerun the existing autotests that cover the changed path (grep `Tools/autotest/` for the parameters the change keys on: `EK3_SRC1_YAW` finds `LoiterNoCompassYaw` for a no-yaw-source EKF change), and confirm each one reaches the changed lines before citing it: `RudderDisarmMidair` locks home in its setup and never enters the branch it was cited for. Repeat the A/B from step 5 on the fixed tree. The state diff in step 8 proves the content moved, not that it still works. A review fix that does not compile is worse than the finding. Never pass `--uds` to `autotest.py` or `sim_vehicle.py` for any of this. It raises SITL's UART outqueue limit from 1024 to 65536 bytes (`AP_HAL_SITL/UARTDriver.cpp`), so a timing-sensitive test behaves differently from CI, and `/autotest` already keeps parallel runs apart by port slot.
7. **Prove each test by breaking the fix.** A test the PR adds, or one you cite as covering a fix, has to fail with the fix reverted. When the whole PR is the fix, `python3 .codex/skills/worktree/worktree.py redgreen <merge-base> HEAD Copter.TestName` runs it on both sides in one call; otherwise revert just the fix in the step 5 scratch worktree and see it go red. A test that passes both ways covers nothing, however it reads. APReview adopted this after reading a test had twice claimed coverage that was not there. The bot checks it too: its first #34292 review lists "the autotest fails if the feature is removed" among what it checked.
8. **Build with the feature off** when the diff touches guarded code (step 3). In the scratch worktree, so your own build configuration is untouched, put `define <GUARD> 0` in a file and run `./waf configure --board sitl --extra-hwdef=<file>`, then build the vehicle. That is how the bot reproduced #34292's blocker, and it answers before the push. CI's `build-options-defaults-test` only answers after it.

## Step 8 - Re-review what moved

```bash
python3 .codex/skills/pr-review/pr_review.py state diff
```

Exit **0** means there is nothing to re-review: either the head has not moved,
or it moved by a rebase that left the branch's own patch the same. Exit **2**
shows what changed, and only that needs a fresh pass.

How it compares depends on whether the base moved:

- **Same base** (an amend, a fixup, a squash): a **content** diff between the old head and the new one. An empty diff means the history changed without changing what the branch does, which is exactly the check the playbook asks for before a force push.
- **Base moved** (a rebase onto newer master): a diff between the two heads would now include everything master gained in between. So it compares the branch's own patch at each head instead, file by file, ignoring the line offsets a rebase shifts. It lists each file as changed, added to the branch, dropped from it or unchanged, then prints `git range-diff` for the commit-by-commit view. Binaries are compared by blob, because once the patch text is normalised a regenerated `.hex` looks identical. `range-diff` has the same blind spot and marks such a commit `=`.

The recorded merge-base comes from `state save`. An older state file without one
falls back to the merge-base of the recorded head with the base ref. Only when
the old head object has actually gone does it say so and start the review over.

**Audit the previous round, every round.** Alongside the re-review, run the
audit task from step 4 over every finding already raised. "I fixed that" is the
claim a fix round is most confident about and has checked least.

### Before a squash, make the old history addressable

The content diff above depends on the pre-rebase commit still existing. Do not
rely on that: **branch it first**, in the same tool call that asks for the
grant, so the comparison survives a reflog expiry or a second rebase.

```bash
git branch pre-squash/<branch>-$(date +%Y%m%d-%H%M) <branch>
git log --oneline <base>..<branch>          # keep this list
```

Then verify the squash two ways, because they fail differently:

```bash
git diff pre-squash/<branch>-<stamp> <branch>       # content: must be empty
git range-diff <base> pre-squash/<branch>-<stamp> <branch>   # distribution
```

The flat diff answers "does the tree still do the same thing". It is **empty
whenever a fix lands in the wrong commit**, which is the failure a fold
actually has: a hunk squashed into a neighbour leaves the tree identical and
the history wrong, and a reviewer reading commit by commit sees a commit that
does not build or a fix that arrives before the bug. `git range-diff` is the
one that shows it - it pairs old commits with new ones and prints what moved
between them, so an unpaired commit or a hunk that changed owner is visible.

Keeping the pre-squash `git log --oneline` matters for the same reason: it is
the map from old SHA to new, and review comments, CI runs and the analysis
record all cite the old ones. Delete the backup branch only once the push has
landed and the range-diff was clean.

Iterate steps 7-8 until the mechanical gate is clean and no must-fix findings
survive, or until three rounds have passed without converging - at which point stop
and tell the user what is not converging rather than churning their tree.

Every round runs the whole pipeline on what moved: the primary reviewers of step 3
and the cold pass of step 4, with the fix's own framing kept out of both. A round
that runs only the cold pass on the amended commit, as the PR #33498 second round
did, gives the fix less scrutiny than the original change had.

Once CI has run on a pushed branch, `/pr-checks` triages the failures; those are
findings too, and they belong in the same loop.

**Push once, when the loop has converged.** On a labelled PR every push is a
new bot review. Its six-hourly label sweep re-reviews any PR whose head moved,
a plain rebase included, and posts a fresh comment that notifies everyone
watching the PR. The three-hourly follow-up pass skips a push that left the
patch the same, but the label sweep does not. Pushing each round half-done
buys a review of the half-done state. The next comment should be about the finished fix, with
every row in the step 2 table either closed in code or answered in the
thread.

## Reporting back

- Lead with the verdict and the counts: `REQUEST CHANGES - 3 must-fix, 4 should-fix, 2 notes (primary + cold pass, 1 refuted)`.
- A `--shepherd` round leads instead with the goals `goals` printed and the `next:` it acted on, then what the round did and what the user does next: the push command, the reply to post, or when to run the next round.
- Say what the red team proposed and why each option was taken or not, and the flash cost by board, or that it was not measured.
- Say how many lines the diff has grown since the first recorded review (`state save` prints it) and what the growth bought. Growth that only answers review findings is a reason to look at step 2a again.
- Say which reviewers ran. If `--no-codex` was used, or a Codex task came back empty and was not re-run, say the verdict is single-sourced. Do not present it as cross-checked when it was not.
- Say which evidence sources you read, or that none are recorded for this checkout. A verdict reached without them is source-only; label it that way.
- Say which subsystem playbooks the agents were given, and name any playbook section that turned out to describe branch-only code, so it gets fixed at the source rather than rediscovered.
- Group findings by severity with `file:line`, and name the ones that came from the cold pass - those are the ones your own read missed.
- After a fix round, report what changed, what was left and why, and the new verdict.
- When the bot has reviewed the PR, include the step 2 table as it stands: each of its findings, RESOLVED / STILL OPEN / DISPUTED / PARTIAL, and the evidence at your HEAD. Say which rows still need a reply in the thread.
- Say which tests were shown to fail with the fix reverted (step 7), and which feature-off builds ran. A test cited without that is coverage claimed, not shown.
- Name what you did **not** cover: unbuilt targets, untested behaviour, hardware you cannot exercise. On a self-review the unexamined part is the part most likely to fail review.

## What this skill does not do

- **It does not post anything to GitHub.** No comments, no reviews, no PR body edits. It reads the PR and writes to your working tree. Posting is a separate, explicit request.
- **It does not push.** Pushing, rebasing and amending are the user's call, asked for each time. The skill fixes the working tree and stops.
- **It does not create the PR.** Drafting the PR body is ordinary work under the Pull Requests section of `AGENTS.override.md` (follow `.github/PULL_REQUEST_TEMPLATE.md`, keep its checklist, no AI attribution).
- **It is not a substitute for review.** It is a way to arrive at review having already fixed what a maintainer would have spent their time on.
