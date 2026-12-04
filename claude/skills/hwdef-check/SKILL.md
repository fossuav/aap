---
name: hwdef-check
description: Review an ArduPilot new-board hwdef PR. Stashes any local changes, checks the PR out as a branch in the current repo, runs DMA / board-ID / file-presence / commit-structure checks, layers the hwdef playbook on top, and (after confirmation) posts a review comment on the PR — then restores the original branch and pops the stash. Use when the user asks to review or pre-review an hwdef PR.
argument-hint: "<PR url or number>"
disable-model-invocation: true
allowed-tools: Bash(gh pr view *), Bash(gh api repos/*/pulls/*/comments), Bash(gh pr diff *), Bash(gh pr checkout *), Bash(gh pr comment *), Bash(git fetch *), Bash(git rev-parse *), Bash(./waf *), Bash(python3 *hwdef_check.py*), Bash(rm -f /tmp/*), Bash(mktemp *), Read, Grep, Write
---

# Review an ArduPilot hwdef PR

This skill saves time on reviewing PRs that add a new ChibiOS board definition. It runs **in-place in the current ArduPilot checkout**: it stashes the user's tracked changes, checks the PR out as a temporary local branch (`hwdef-check-pr<N>`), runs the helper, lets you (the model) layer the playbook checks on top, drafts a review comment, posts it after the user confirms, and then restores the original branch and pops the stash. Using the current checkout (rather than a sibling worktree) keeps the user's `.claude/` hooks and permissions in effect and reuses initialised submodules.

## Inputs

`$ARGUMENTS` is the PR URL (`https://github.com/ArduPilot/ardupilot/pull/12345`) or just the number (`12345`). Repository defaults to whatever `gh` picks for the current repo when the number is bare; honour any explicit owner/repo from a URL.

If `$ARGUMENTS` is empty, ask the user for the PR.

## Working directory assumption

Must be run from the root of an ArduPilot checkout (the current `.` should have `wscript` and `ArduCopter/`). The skill does **not** create a sibling worktree — everything happens here, so the user's `.claude/` config, hooks, build cache, and submodules apply naturally.

## Workflow

### Step 1 — Fetch PR metadata

```bash
gh pr view <PR> --repo <owner>/<repo> --json number,title,headRefName,baseRefName,url,author
```

Extract:
- `number` — the PR number (used in branch name and final comment)
- `baseRefName` — usually `master` for ArduPilot (the diff base)
- `url` — for the comment header

If the user gave just a number with no URL, omit `--repo` and let `gh` use the current repository's default. If they gave a full URL, parse `<owner>/<repo>` from it and pass `--repo`.

Then read what has already been said on the PR, so the comment adds to it rather than repeating it:

```bash
gh pr view <PR> --repo <owner>/<repo> --json comments,reviews
gh api repos/<owner>/<repo>/pulls/<PR>/comments
```

The second call returns the inline review comments, which `gh pr view` leaves out. Note what each review raised and any question put to the user by name. On #34831 a maintainer review and the AP-Review bot had already covered the README, the relay sense and the LED, and asked the user to approve a DMA change; the useful comment was the answer to that, checked with the generator, plus three notes.

### Step 2 — Prepare the working tree in-place

Capture the original ardupilot checkout root before the helper changes branches:

```bash
ORIG="$PWD"
python3 .claude/skills/hwdef-check/hwdef_check.py prepare --pr <PR> [--repo <owner>/<repo>]
```

`prepare` will:

- refuse if a rebase/merge/cherry-pick/revert/bisect is in progress (the user should resolve that first);
- refuse if a previous `hwdef-check` session was not torn down (state file at `.git/hwdef-check-state.json` — instruct the user to run `restore` first);
- record the current branch (or HEAD SHA if detached) and whether the tree was dirty;
- stash *tracked* changes only (not `--include-untracked`, so the user's `.claude/` directory is left alone);
- record the stash by its hash, and only when `git stash push` actually made an entry: a submodule pointer change cannot be stashed, so it stays in place and no stash is recorded;
- run `gh pr checkout <PR> --branch hwdef-check-pr<PR>` to fetch the PR ref and switch to a local branch with a predictable name;
- write a sidecar `.git/hwdef-check-state.json` describing how to undo all of the above.

If `prepare` exits non-zero, stop the workflow and surface its message verbatim — it has already rolled the stash back.

### Step 3 — Run the deterministic helper

```bash
python3 .claude/skills/hwdef-check/hwdef_check.py all \
    --base "origin/<baseRefName>"
```

Fetch the base ref first (`git fetch upstream master`) so the diff is against current upstream, not a stale local copy.

If the user's `origin` doesn't point at the PR's target repo (typical when `origin` is their fork and `upstream` is `ArduPilot/ardupilot`), pass `--base "upstream/<baseRefName>"` instead. Use `git remote -v` output already in the conversation to pick the right one, or check with `git rev-parse --verify upstream/<baseRefName>`.

`all` runs the full sequence:
- detects the new board(s) added in the PR
- checks required files (hwdef.dat, hwdef-bl.dat, README.md, bootloader bin+hex)
- checks `APJ_BOARD_ID` registration + uniqueness in `Tools/AP_Bootloader/board_types.txt`
- runs static hwdef.dat checks (32-bit system timer, default-vs-PWM conflict, bootloader timer disagreement, redundant defines, defines nothing reads, `DEFAULT_SERIALn_PROTOCOL` for a port SERIAL_ORDER does not have, `defaults.parm` `SERVOn_FUNCTION` on a missing output or an LED timer with no DMA, H7 384 KB reserve with end-of-flash storage, SERIAL_ORDER natural order, CS/DRDY pin labels, hi-res IMU sampling, BIDIR placement, H7 bi-directional DShot expectation)
- resolves `include` directives, so variant targets (`-bdshot`) and families keeping their content in a shared `hwdef.inc` are actually checked, and inherited bootloaders/board IDs are not reported as missing
- runs `./waf configure --board <Board>` (slow — ~30-60s; submodules are already in place from the parent checkout)
- parses `build/<Board>/hwdef.h` for peripherals the DMA resolver left without a stream (its `can't be resolved for DMA` note) and for shared streams
- checks commit structure (expects separate `AP_Bootloader:`, `bootloaders:`, `hwdef:` commits; no `AP_Bootloader:` when the board ID is already on the base branch, no `bootloaders:` for a PR of variants)

Capture the helper's output verbatim — it goes into the comment under "Must-fix / Should-fix" as needed.

If `./waf configure` fails, **do not** abort the workflow — note the failure in the comment but continue. Cleanup (Step 7) still has to run.

### Step 4 — Playbook review (you, not the helper)

Read the playbook and the modified files, then add findings the helper can't cover. Files to load:

- `libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md` — sections 6, 7, 12, 13 are the review checklist
- `libraries/AP_HAL_ChibiOS/hwdef/<NewBoard>/hwdef.dat`
- `libraries/AP_HAL_ChibiOS/hwdef/<NewBoard>/hwdef-bl.dat`
- `libraries/AP_HAL_ChibiOS/hwdef/<NewBoard>/README.md`
- `libraries/AP_HAL_ChibiOS/hwdef/<NewBoard>/defaults.parm` (if present)

Apply, at minimum:

- **README completeness** (§6.3): are all features in hwdef.dat documented in README.md? Especially second battery, analog RSSI/airspeed, CAN, VTX power, camera switch, LED strip, flow control, pinout images.
- **Cross-references** (§6.4): IMU names match, UART count matches `SERIAL_ORDER`, OSD chip matches, battery scales match, default protocols match the README's "this port is for X" claims.
- **Style** (§10): section dividers, peripheral context comments, DMA-disable rationale.
- **defaults.parm scope** (§7.6): only hardware-output assignments, no user preferences (no `MOT_PWM_TYPE`, `FRAME_CLASS`, `RC_OPTIONS`, etc.). **Before calling an entry a violation, confirm a hwdef `define` actually exists for it** — `grep` the owning library for `<PARAM>_DEFAULT` / `HAL_<PARAM>_DEFAULT`. `OSD_TYPE2` and `RELAY1_INVERTED` have none, so `defaults.parm` is the only place they can live and flagging them is wrong.

**I2C pull-ups — only checkable with a schematic.** The parser gives I2C pins `OPENDRAIN` with **no internal pull** (`FLOATING`) unless the pin line says `PULLUP`, so a bus with no external pull-ups does not work. The `.dat` alone cannot tell you which case you are in — bare pins are correct for a board with external resistors and broken for a board without. So:

- If a schematic is available (the user supplied one, or the PR links one), find the pull-ups. Expect ~2.2k-4.7k to 3.3V on **each** SDA/SCL pair, including internal buses. Confirm every bus in `I2C_ORDER` is covered — a board can populate them on some buses and miss others.
- If external pull-ups exist, the pins must stay bare. Adding `PULLUP` there is wrong: it parallels the STM32's ~40k internal, shifting the effective value ~10% and implying a dependency the board does not have.
- If a bus has none, `PULLUP` on both its SDA and SCL lines is the fix, but say plainly that internal pull-ups are ~40k — far too weak for reliable 400kHz — so it is a fallback, not a substitute for fitting resistors.
- With no schematic, do not guess or infer from the absence of `PULLUP`. Ask the author to confirm which buses have external pull-ups, and note that ~30 boards in-tree set `PULLUP` precisely because they lack them.

The helper covers the system-timer rules (§7.2) including the F4/F7-default-TIM2 vs H7-default-TIM5 distinction, the hi-res IMU note (§7.4), and BIDIR placement plus the H7 bi-directional DShot expectation (§3.5, §3.6), so don't second-guess it on those axes. It only reports a bootloader timer *disagreement* — an `hwdef-bl.dat` that omits `STM32_ST_USE_TIMER` is normal and correct, so never ask for one to be added. Its hi-res finding is advisory by design — the mask indexes *runtime* IMU instances (assigned by probe order), not hwdef line numbers, so a board listing many candidate chips for different populations cannot be bit-checked statically.

An unread-define finding means neither a source file nor another line of the same hwdef names the define, so it has no effect. Usually it is a missing `_DEFAULT` suffix (`HAL_FRAME_TYPE`, `RELAY2_PIN`), a wrong driver name (`AP_BARO_DPS310_ENABLED` for `AP_BARO_DPS280_ENABLED`) or an invented define (`HAL_BUZZER_ACTIVE_LOW`). Say which, and what the author probably meant.

Don't enumerate every section of the playbook in the comment; only raise the issues you actually find.

### Step 5 — Compose the review comment

Build a markdown comment with this shape:

```markdown
Automated hwdef review (`/hwdef-check`)

PR <N> · base `origin/<baseRefName>` · new board(s) `<list>`

## Build
- `./waf configure --board <Board>`: <pass | FAIL with tail>

## Must-fix
<items the PR cannot land with>

## Should-fix
<items the reviewer expects fixed before approval but won't block merge by themselves>

## Notes
<observations, alternatives considered, polite suggestions>

<sub>Generated by Claude via `/hwdef-check`. Not a substitute for a human review pass.</sub>
```

Apply the writing rules from the root `CLAUDE.md`:

- **Pithy** — one line per finding where possible; quote the offending file:line.
- **On the problem** — no preamble, no recap of what the PR does.
- **Address obvious-but-wrong alternatives** — if the helper flags something that has a known good reason, say so.
- **Not what others already said** — drop findings an existing review or comment already raised, and answer any question a reviewer put to the user.
- **Claude attribution is allowed in PR comments**, so the trailing `Generated by Claude` line is fine. (Commits and PR descriptions are different — see root playbook.)

Skip empty sections. If there is **nothing** to flag, write a short "Nothing blocking — LGTM pending human review" comment.

### Step 6 — Show the user, ask before posting

Print the comment in full, then ask:

> Post this as a comment on PR #\<N\> ? (yes / edit / cancel)

- **yes** → write the comment to a tempfile and post:

  ```bash
  TMP=$(mktemp --suffix=.md)
  # ... write comment body to $TMP ...
  gh pr comment <PR> --repo <owner>/<repo> --body-file "$TMP"
  rm -f "$TMP"
  ```

- **edit** → ask the user what to change, redraft, ask again.
- **cancel** → skip the post and proceed to cleanup.

### Step 7 — Always restore the working tree

This step runs whether the workflow succeeded, the user cancelled, the build failed, or you hit an error in any earlier step. Do not skip it:

```bash
python3 .claude/skills/hwdef-check/hwdef_check.py restore
```

`restore` reads `.git/hwdef-check-state.json` and undoes `prepare`:

- `git checkout <original ref>` — back to the user's branch (or detached SHA)
- `git branch -D hwdef-check-pr<PR>` — drop the temporary local branch
- `git stash pop` of the entry `prepare` made, found by its hash, never whatever is on top; if that entry has gone, `restore` pops nothing and says so

If `restore` exits non-zero (e.g. the original ref can't be checked out because the build dropped new tracked files, or the stash pop hits a conflict), surface the message verbatim. The sidecar file is intentionally **kept** in that case so the user can re-run `restore` once they've resolved the issue.

Tell the user one of: "restored to `<branch>`", or "restored to `<branch>`, but stash pop conflicted — run `git stash list` / resolve by hand", or "could not switch back — sidecar at `.git/hwdef-check-state.json` will let you retry once you fix the working tree".

## Defaults and edge cases

- **PR target is not `master`:** the helper uses `--base origin/<baseRefName>` from PR metadata; do not hard-code `origin/master`. Switch to `upstream/<baseRefName>` if `origin` is the user's fork.
- **PR modifies an existing board** (no new hwdef.dat added): the helper's `detect` step returns empty and `all` prints a "nothing to check" message. In that case, ask the user whether they still want a review pass — and if so, run `hwdef`, `boardid`, `dma` against the specific board manually, then do the Step 4 playbook pass.
- **PR adds more than one board:** the helper handles this — it iterates each new board through the per-board checks. Compose one comment covering all of them.
- **User had stashed changes blocking the checkout:** `prepare` rolls the stash back before exiting so the user is left exactly where they started. Just report the gh error and stop.
- **Author requests Claude attribution off:** if the user says so, drop the trailing sub line; the rest of the rules in the root playbook still apply.
