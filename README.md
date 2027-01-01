# ArduPilot AI Playbooks

## **Overview**

This project provides guidance documents for using Large Language Models (LLMs) to generate and modify code for the ArduPilot autopilot platform.

Six usage modes are supported:

1. **Claude Code** - Anthropic's CLI tool for interactive development with Claude
2. **Codex** - OpenAI's coding agent for interactive repository work
3. **Gemini CLI** - Google's CLI tool for interactive development with Gemini
4. **Google Antigravity** - Google's agentic development platform, as the app or the `agy` CLI
5. **Grok Build** - xAI's CLI for interactive development with Grok
6. **Chat-based LLMs** - Traditional prompt-based code generation with any LLM

The playbooks contain rules and constraints that ensure generated code is safe, testable, and consistent with ArduPilot development standards. The architectural, style, logging and replay rules they hold code to are listed under [Architectural Rules](#architectural-rules).

---

## **Claude Code Integration**

[Claude Code](https://claude.ai/code) is Anthropic's official CLI tool that provides an interactive development experience. It can read your codebase, make edits, run commands, and understand project context.

### Quick Start

1. Install the playbooks into your ArduPilot repository:
   ```bash
   cd /path/to/ardupilot
   curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-claude.sh | bash
   ```

2. Start Claude Code:
   ```bash
   claude
   ```

Claude Code will automatically read the `CLAUDE.md` files and use them to guide its responses.

### Installed Files

The install script places the following files:

| File | Purpose |
|------|---------|
| `CLAUDE.md` | Build system, architecture overview, C++ development guidelines |
| `libraries/AP_Scripting/CLAUDE.md` | Lua scripting patterns, applet structure, parameter system |
| `libraries/AP_Scripting/CLAUDE_CRSF_MENU.md` | CRSF (Crossfire) menu implementation |
| `libraries/AP_Scripting/CLAUDE_VEHICLE_CONTROL.md` | Vehicle control APIs, movement commands, RC input |
| `libraries/AP_NavEKF3/CLAUDE.md` | EKF3 navigation filter reference and analysis methodology |
| `libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md` | ChibiOS board porting and hwdef.dat creation |
| `ArduPlane/CLAUDE.md` | Plane flight modes, log analysis, QuadPlane operations |
| `Tools/autotest/CLAUDE.md` | Autotest authoring conventions, event-wait patterns, Lua applet test patterns |
| `.claude/settings.json` | Project permissions and hooks — auto-allows the skill scripts and a few read-only tools (not blanket `python3`/`git`/`rm`), enforces rules. Also switches off Claude commit/PR attribution via `attribution`. Machine-specific allows go in `settings.local.json` |
| `.claude/skills/*/SKILL.md` | Slash command skills (see table below) |
| `.claude/skills/log-analyze/log_extract.py` | Log extraction tool used by `/log-analyze` |
| `.claude/skills/log-analyze/flow_cal_check.py` | Verifies optical-flow scale/orientation against GPS truth (per-axis scaler check) used by `/log-analyze` |
| `.claude/skills/log-analyze/flow_imu_check.py` | Does the optical flow measure motion? Flow against the integrated IMU over short windows, no GPS needed, by flow quality and height, used by `/log-analyze` |
| `.claude/skills/log-analyze/log_health.py` | Memory, stacks, internal errors, log-buffer and end-of-log sweep -- did the autopilot die or the vehicle? used by `/log-analyze` |
| `.claude/skills/log-analyze/thrust_check.py` | Measured throttle-to-thrust map against the vehicle's own calibration, mixer-clip filtered, used by `/log-analyze` |
| `.claude/skills/log-analyze/gyro_fft.py` | Pre- against post-filter gyro spectra, per-band attenuation and notch coverage -- is the filtering working? used by `/log-analyze` |
| `.claude/skills/log-analyze/rate_response.py` | Closed-loop rate response per axis: under-damped, under-gained or saturated, used by `/log-analyze` |
| `.claude/skills/log-analyze/filter_phase.py` | Phase cost of the configured filter chain, and what a proposed change buys, used by `/log-analyze` |
| `.claude/skills/log-analyze/baro_thst_cal.py` | Fits BARO1_THST_SCALE (and checks BARO_THST_FILT) from a fixed-vehicle throttle ramp, used by `/log-analyze` |
| `.claude/skills/log-analyze/rate_band.py` | Which axis owns an oscillation band above 10 Hz, whether D is driving it, and an A/B between two logs, used by `/log-analyze` |
| `.claude/skills/log-analyze/batch_fft.py` | ISBH/ISBD batch-sampler spectrum per IMU, pre- and post-filter, in physical units, used by `/log-analyze` |
| `.claude/skills/log-analyze/baro_health.py` | Baro against EKF through spool-up, lift-off and hover, vibration/clipping and vertical-loop state -- is the altitude chain usable? used by `/log-analyze` |
| `.claude/skills/log-analyze/replay_sweep.py` | Replays real flight logs through the current build and reports resets and peak excursion per re-run core, with a before/after compare, used by `/log-analyze` |
| `.claude/skills/log-analyze/replay_fleet.py` | Finds every replayable log under a set of roots, replays them all through two builds in parallel and reports which moved, by how much, the time the flow disagreed with the state, the velocity error to GPS and the recovery time after a named statustext, used by `/log-analyze` |
| `.claude/skills/autotest/autotest_env.py` | Per-clone autotest environment shared by the two scripts below — own log tree, own port slot, so two clones can run autotests at once |
| `.claude/skills/autotest/autotest_results.py` | Autotest result parser used by `/autotest` to summarise pass/fail and extract failure context |
| `.claude/skills/autotest/run_autotest.py` | Timed autotest runner used by `/autotest` — wraps `autotest.py` with a wall-clock timeout, lock pre-check and per-clone isolation |
| `.claude/skills/hwdef-check/hwdef_check.py` | Helper used by `/hwdef-check` to run DMA, board-ID, file-presence, BIDIR/bdshot, and commit-structure checks on a new-board PR |
| `.claude/skills/pr-checks/ci_failures.py` | Helper used by `/pr-checks` to download a PR's failed CI job logs and extract the failing tests/build errors |
| `.claude/skills/worktree/worktree.py` | Helper used by `/worktree`: makes, builds and tests scratch worktrees that borrow the main checkout's submodule objects |
| `.claude/skills/cleanup/cleanup.py` | Helper used by `/cleanup`: surveys scratch worktrees and branches, works out what removing each would lose, and removes an approved plan after saving that. Only its read-only `survey` and `branches` are pre-approved; `apply` asks every time |
| `.claude/skills/prepare-for-push/grant_push.py` | Mints the short-lived push authorisation the git pre-push hook requires — run for you when *you* type `/prepare-for-push`, never on Claude's initiative |
| `.claude/hooks/pre_bash_check.py` | PreToolUse hook — enforces git commit and safety rules, gates push/rebase/reset/amend on an authorisation token, and scans scripts passed to an interpreter so a guarded command cannot be hidden in a wrapper |
| `.claude/hooks/post_edit_check.py` | PostToolUse hook — checks C++ edits for common violations |
| `.claude/githooks/pre-push` | Git-level hook (via `core.hooksPath`) — refuses any push without a grant, and always refuses force-pushing or deleting `master`/`main`. Git runs it itself, so wrapping `git push` in a script does not evade it |

The installer never writes `CLAUDE_local.md`. A repository or fork that needs rules of its own commits one at its root (Codex reads `AGENTS_local.md` or `CLAUDE_local.md`), and the playbook has the agent read it before any task. It survives `/aap-update`, which replaces `CLAUDE.md`.

### Skills (Slash Commands)

Skills are invoked as `/command` in Claude Code. They pre-authorize necessary tools so common operations run without repeated permission prompts.

**Read-only skills** (safe, no side effects):

| Command | Description |
|---------|-------------|
| `/boards [search]` | List and search available board targets |
| `/find-code <feature>` | Find where features, modes, commands, or messages are implemented |
| `/find-param <NAME>` | Find parameter definitions, ranges, units in source code |
| `/build-options [search]` | Search compile-time feature flags (`AP_*_ENABLED` defines) |
| `/style-check [files]` | Check code style with astyle dry-run and whitespace checks |
| `/hwdef-info <board>` | Show board hardware definition (MCU, UARTs, pins, sensors) |
| `/hwdef-check <PR>` | Review an hwdef PR — worktree checkout, DMA/board-ID/file/commit/BIDIR checks, playbook pass, draft review comment |
| `/explain <topic>` | Explain ArduPilot code, architecture, or subsystems |
| `/lua <task>` | Write or modify Lua applets (loads playbook + API docs) |
| `/lua-crsf <menu>` | Write CRSF transmitter menu scripts with crsf_helper |
| `/lua-vehicle <task>` | Lua vehicle control, movement, RC input |
| `/log-analyze <logfile>` | Analyze DataFlash .bin logs (messages, params, events, plots) |
| `/pr-checks [PR]` | Download a PR's failing CI checks and identify the failing tests/build errors |
| `/aap-update [--update-settings]` | Install updates from GitHub; `--update-settings` also lists the permissions and hooks the playbook has that `.claude/settings.json` does not, and adds the ones you pick |

**Write skills** (local only — compile, run tests, launch simulator, edit code):

| Command | Description |
|---------|-------------|
| `/build <vehicle> [--board board]` | Configure and build firmware |
| `/check [test_name]` | Build and run unit tests (Google Test) |
| `/autotest <vehicle> [test]` | Run SITL integration/behavior tests |
| `/sitl <vehicle> [options]` | Launch interactive SITL simulator |
| `/swd-debug` | Flash and debug a board over SWD with OpenOCD and GDB when USB/serial is dead |
| `/pr-review [PR] [--quick] [--shepherd]` | Review your own PR the way a maintainer will, then fix what it finds - CI gates, parallel review, Codex cross-check, bounded fix loop; `--quick` for a push that answers review findings; `--shepherd` for one round, started by you, of taking a pushed PR to the review bot's ACCEPT with CI green, ending with the push handed to you |
| `/worktree new\|test\|redgreen` | Make a scratch worktree for a PR, branch or commit, build it and run autotests in it without cloning the submodules again; `redgreen` runs tests before and after a change |
| `/cleanup [--sweep]` | Remove the scratch worktrees (with their build trees, submodule clones and autotest logs) and branches a session left, after saving any changes, untracked files or commits only they hold; keeps anything in use, and deletes nothing until you agree to the list |

**Authorisation skill** (you invoke this — Claude cannot):

| Command | Description |
|---------|-------------|
| `/prepare-for-push <branch> [--force] [--allow ops]` | Grant Claude a short-lived, branch-scoped permission to push. Without it every push is refused. `--status` shows the current grant, `--revoke` cancels it |

### Hooks (Rule Enforcement)

Hooks automatically enforce key CLAUDE.md rules that Claude might otherwise ignore. They run as PreToolUse/PostToolUse checks configured in `.claude/settings.json`, plus one hook that git itself runs.

| Hook | Event | Enforces |
|------|-------|----------|
| `pre_bash_check.py` | PreToolUse (Bash, Monitor) | No `git clean`, no Claude co-author in commits, commit messages must have subsystem prefix. Gates `push`/`rebase`/`reset`/`amend` on a `/prepare-for-push` grant, blocks `--no-verify` and `core.hooksPath` tampering (`git -c core.hooksPath=...` and the `GIT_CONFIG_*` variables included), and scans scripts passed to an interpreter so a guarded command cannot hide in a wrapper. Every check also runs with git's own options removed, so `git -C DIR rebase` counts as `git rebase`. Refuses outright the `gh` commands that move a branch on GitHub without a push (`gh pr merge`, `gh pr update-branch`, `gh repo sync`, and `gh api` writes to refs, contents or merges), since no grant can cover them. Set to `onFailure: "block"`, so a guard that crashes refuses the command. Upstream scripts that only print such commands as advice (`Tools/scripts/check_branch_conventions.py`) are skipped while unmodified. `tests/test_pre_bash_check.py` runs it against the cases in `tests/pre_bash_check_cases.txt` |
| `post_edit_check.py` | PostToolUse (Edit/Write) | No `printf()` in C++ flight code (use `gcs().send_text()`) |
| `githooks/pre-push` | git `pre-push` | Refuses any push not covered by an unexpired, branch- and remote-scoped grant. Always refuses force-pushing or deleting `master`/`main` |

Hooks that **block** (exit code 2) provide feedback to Claude explaining the rule violation, so it can fix the issue and retry.

#### Why there is a git-level hook as well

A Claude Code `PreToolUse` hook only ever sees the command string, so a guarded command hidden inside a helper script (`bash helper.sh`) slips straight past it — this happened in practice. `githooks/pre-push` is run by git itself and cannot be wrapped around, which makes it the real enforcement point for pushes; `pre_bash_check.py` now also reads the contents of scripts handed to an interpreter, closing the wrapper route for the other guarded operations.

The hook only gates pushes that come from a Claude Code session, which it detects by looking for a `claude` process among its own ancestors (with the `CLAUDE*` environment variables as a fallback where `/proc` is not readable). Pushing by hand from your own terminal is unaffected and needs no token. The single exception is a force-push or delete of `master`/`main`, which the hook questions even for a human — pass `--no-verify` if you really mean it. For Claude that case is refused outright. A push started in-session with the `!` prefix counts as a Claude push, since it really is a child of the `claude` process.

This is a guardrail against unrequested and accidental pushes, not a security boundary: an agent with a broad `python3` permission could still run `grant_push.py` itself. Keep `settings.json` narrow (the shipped one has no blanket `python3` grant), and if you want a grant to be unambiguously yours, run it in-session with the `!` prefix rather than letting Claude run it:

```
! python3 .claude/skills/prepare-for-push/grant_push.py my-branch --force
```

### Uninstalling

To remove the playbook files from ArduPilot:
```bash
cd /path/to/ardupilot
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-claude.sh | bash
```

---

## **Codex Integration**

Codex uses `AGENTS.override.md` files for repository guidance and can load skills from `.codex/skills`. The override filename is deliberate: it takes precedence over any existing ArduPilot `AGENTS.md`.

### Quick Start

1. Install the playbooks into your ArduPilot repository:
   ```bash
   cd /path/to/ardupilot
   curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-codex.sh | bash
   ```

2. Start Codex from the repository root.

Codex will read the `AGENTS.override.md` files and use the installed skills as workflow guides for common ArduPilot tasks.

### Installed Files

The install script places the following files:

| File | Purpose |
|------|---------|
| `AGENTS.override.md` | Build system, architecture overview, C++ development guidelines |
| `libraries/AP_Scripting/AGENTS.override.md` | Lua scripting patterns, applet structure, parameter system |
| `libraries/AP_Scripting/CODEX_CRSF_MENU.md` | CRSF (Crossfire) menu implementation |
| `libraries/AP_Scripting/CODEX_VEHICLE_CONTROL.md` | Vehicle control APIs, movement commands, RC input |
| `libraries/AP_NavEKF3/AGENTS.override.md` | EKF3 navigation filter reference and analysis methodology |
| `libraries/AP_HAL_ChibiOS/hwdef/AGENTS.override.md` | ChibiOS board porting and hwdef.dat creation |
| `ArduPlane/AGENTS.override.md` | Plane flight modes, log analysis, QuadPlane operations |
| `Tools/autotest/AGENTS.override.md` | Autotest authoring conventions, event-wait patterns, Lua applet test patterns |
| `.codex/skills/*/SKILL.md` | Codex skills for the same workflows as the Claude slash commands |
| `.codex/skills/log-analyze/log_extract.py` | Log extraction tool used by the log analysis skill |
| `.codex/skills/log-analyze/flow_cal_check.py` | Verifies optical-flow scale/orientation against GPS truth (per-axis scaler check) used by the log analysis skill |
| `.codex/skills/autotest/autotest_env.py` | Per-clone autotest environment shared by the two scripts below — own log tree, own port slot, so two clones can run autotests at once |
| `.codex/skills/autotest/autotest_results.py` | Autotest result parser used by the autotest skill |
| `.codex/skills/autotest/run_autotest.py` | Timed autotest runner used by the autotest skill — wall-clock timeout, lock pre-check and per-clone isolation |
| `.codex/skills/hwdef-check/hwdef_check.py` | Helper used by the hwdef review skill |
| `.codex/skills/pr-checks/ci_failures.py` | Helper used by the PR checks skill |
| `.codex/skills/worktree/worktree.py` | Helper used by the worktree skill to make, build and test scratch worktrees |
| `.codex/skills/cleanup/cleanup.py` | Helper used by the cleanup skill to survey scratch worktrees and branches and remove an approved plan after saving what only they hold |

Codex installs no Claude-style permissions or hooks; command approval remains controlled by the Codex environment.

### Uninstalling

To remove the Codex playbook files from ArduPilot:
```bash
cd /path/to/ardupilot
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-codex.sh | bash
```

---

## **Gemini CLI Integration**

The [Gemini CLI](https://github.com/google-gemini/gemini-cli) provides a similar interactive development experience using Google's Gemini models.

### Quick Start

1. Install the playbooks into your ArduPilot repository:
   ```bash
   cd /path/to/ardupilot
   curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-gemini.sh | bash
   ```

2. Start Gemini:
   ```bash
   gemini
   ```

Gemini will automatically read the `GEMINI.md` files and use them to guide its responses.

### Installed Files

The install script places the following files:

| File | Purpose |
|------|---------|
| `GEMINI.md` | Build system, architecture overview, C++ development guidelines |
| `libraries/AP_Scripting/GEMINI.md` | Lua scripting patterns, applet structure, parameter system |
| `libraries/AP_Scripting/GEMINI_CRSF_MENU.md` | CRSF (Crossfire) menu implementation |
| `libraries/AP_Scripting/GEMINI_VEHICLE_CONTROL.md` | Vehicle control APIs, movement commands, RC input |

### Uninstalling

To remove the playbook files from ArduPilot:
```bash
cd /path/to/ardupilot
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-gemini.sh | bash
```

---

## **Google Antigravity Integration**

[Google Antigravity](https://antigravity.google) loads one `GEMINI.md` on every turn: the one at the root of the workspace, truncated past 24,000 bytes. It never loads a `GEMINI.md` from a subfolder, so the root playbook is a condensed copy written to fit, and it tells the agent which subsystem playbook or reference to read before working in an area. Skills come from `.agents/skills/`, and the `agy` CLI offers each one as a slash command.

Antigravity and the Gemini CLI both read `GEMINI.md`, so the two sets of playbooks install to the same paths. Install the one for the tool you use; the installer backs up any file it replaces.

### Quick Start

1. Install the playbooks into your ArduPilot repository:
   ```bash
   cd /path/to/ardupilot
   curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-antigravity.sh | bash
   ```

2. Open the repository root as the workspace, or start `agy` there.

### Installed Files

The install script places the following files:

| File | Purpose |
|------|---------|
| `GEMINI.md` | Condensed playbook loaded every turn: Antigravity environment, build system, architecture, C++ rules, commits, PRs |
| `libraries/AP_Scripting/GEMINI.md` | Lua scripting patterns, applet structure, parameter system |
| `libraries/AP_Scripting/GEMINI_CRSF_MENU.md` | CRSF (Crossfire) menu implementation |
| `libraries/AP_Scripting/GEMINI_VEHICLE_CONTROL.md` | Vehicle control APIs, movement commands, RC input |
| `libraries/AP_NavEKF3/GEMINI.md` | EKF3 summary pointing at the full reference |
| `libraries/AP_HAL_ChibiOS/hwdef/GEMINI.md` | Board porting summary pointing at the full reference |
| `ArduPlane/GEMINI.md` | Plane flight modes, log analysis, QuadPlane operations |
| `Tools/autotest/GEMINI.md` | Autotest authoring conventions, event-wait patterns, Lua applet test patterns |
| `.agents/references/CORE_PLAYBOOK.md` | The full playbook the root `GEMINI.md` condenses |
| `.agents/references/AP_NavEKF3.md` | EKF3 navigation filter reference and analysis methodology |
| `.agents/references/hwdef.md` | ChibiOS board porting and hwdef review rules |
| `.agents/skills/*/` | The Codex skills and helper scripts with their paths rewritten, plus `/swd-debug` and an Antigravity `/aap-update` |

`/pr-review` fans out with Antigravity subagents and keeps the Codex cross-check, which is a different model family from Antigravity's, so it needs the `codex` CLI installed; without it, run `/pr-review --no-codex`. The installer adds no permissions or hooks. Nothing blocks a push but the playbook's rule to ask first.

Everything under `antigravity/` except `GEMINI.md`, the AP_NavEKF3 and hwdef summaries and the `aap-update` skill is generated from the Claude and Codex files by `antigravity/sync.py`. Re-run it after changing those, and bump the version in `antigravity/GEMINI.md` when the installed files change; `python3 antigravity/sync.py --check` exits 1 when anything has fallen behind.

### Uninstalling

To remove the Antigravity playbook files from ArduPilot:
```bash
cd /path/to/ardupilot
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-antigravity.sh | bash
```

---

## **Grok Build Integration**

[Grok Build](https://x.ai/cli) is xAI's CLI. It loads every matching instruction file in a directory: `AGENT.md` here, and also `AGENTS.md` and `CLAUDE.md` when those exist. The installed playbook is `AGENT.md`, which leaves ArduPilot's tracked `AGENTS.md` in place. `AGENTS.md` is read after `AGENT.md`, and the playbook says to follow `AGENT.md` where the two disagree. A subsystem `AGENT.md` loads when that directory is in scope. Skills live in `.grok/skills/` and are offered as slash commands. Startup loading needs the folder trusted.

### Quick Start

1. Install the Grok CLI if it is not already installed:
   ```bash
   curl -fsSL https://x.ai/cli/install.sh | bash
   ```

2. Install the playbooks into your ArduPilot repository:
   ```bash
   cd /path/to/ardupilot
   curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-grok.sh | bash
   ```

3. Start Grok Build from the repository root. Trust the folder when asked, or run `grok --trust`.

### Installed Files

The install script places the following files:

| File | Purpose |
|------|---------|
| `AGENT.md` | Root playbook: Grok Build environment, build system, architecture, C++ rules, commits, PRs |
| `libraries/AP_Scripting/AGENT.md` | Lua scripting patterns, applet structure, parameter system |
| `libraries/AP_Scripting/GROK_CRSF_MENU.md` | CRSF (Crossfire) menu implementation |
| `libraries/AP_Scripting/GROK_VEHICLE_CONTROL.md` | Vehicle control APIs, movement commands, RC input |
| `libraries/AP_NavEKF3/AGENT.md` | EKF3 navigation filter reference and analysis methodology |
| `libraries/AP_HAL_ChibiOS/hwdef/AGENT.md` | ChibiOS board porting and hwdef review rules |
| `ArduPlane/AGENT.md` | Plane flight modes, log analysis, QuadPlane operations |
| `Tools/autotest/AGENT.md` | Autotest authoring conventions, event-wait patterns, Lua applet test patterns |
| `.grok/skills/*/` | Slash commands and their helper scripts |

Slash commands are the Claude set in the tables above, with `/prepare-for-push` left out. `/log-analyze` ships the full helper set, and `/swd-debug` is included. `/pr-review` fans out with `spawn_subagent` and keeps the Codex cross-check, which is a different model family, so it needs the `codex` CLI installed; without it, run `/pr-review --no-codex`. The installer adds no permissions and no hooks, and it never writes `GROK_local.md`. A repository or fork that needs rules of its own commits one at its root; the playbook reads `GROK_local.md`, then `CLAUDE_local.md` or `AGENTS_local.md`. Nothing blocks a push but the playbook's rule to ask first.

Everything under `grok/` is generated from the Claude files by `grok/sync.py`. Re-run it after changing those; `python3 grok/sync.py --check` exits 1 when a generated file or the installer's skill list has fallen behind.

### Uninstalling

To remove the Grok Build playbook files from ArduPilot:
```bash
cd /path/to/ardupilot
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-grok.sh | bash
```

---

## **Chat-Based LLM Usage**

For traditional chat-based LLMs (ChatGPT, Claude web, Gemini web, etc.), you can manually provide playbook context.

### Key Components

To generate code, the LLM requires the following context:

* **API Documentation (docs.lua)** This file is the definitive source for all ArduPilot-specific Lua function signatures and is the final authority on correct API usage.
* **AI Playbook** This file(s) is the rule definitions for code generation telling the LLM what it may and may not do. Without this the LLM will go easily off track
* **Code Digest (digest.txt)** This file contains a snapshot of existing code and tests within the ArduPilot repository. It provides the LLM with the necessary examples to create new code. Unfortunately this digest tends to be quite large and can easily overflow the LLM's context window so it is often necessary to abandon it in favour of merely the first two items.

### Generating a Digest

1. Install [gitingest](https://github.com/cyclotruc/gitingest)
2. Run ```gitingest libraries/AP_Scripting -e '*.cpp' -e '*.c' -e '*.h' -e '*.txt'```
3. A LUA digest will be generated in digest.txt
4. Run ```gitingest Tools/autotest -i arducopter.py -i vehicle_test_suite.py```
5. An autotest digest will be generated in digest.txt

### How to Use This System

The process for generating code is as follows:

1. **Write a Prompt:** Clearly describe the required functionality. Focus on what the code should do, not the implementation details.  
   * *Example Prompt:* "Create a script to control the brightness of my drone's NeoPixel LEDs using an RC switch. It should support three levels: off, medium, and high."
2. **Provide Context:** Give the LLM your prompt, AI playbook, API documentation and, optionally, the digest-lua.txt file.
3. **Generate Artifacts:** The LLM will generate a complete ArduPilot Applet (in the case of lua), which includes:
   * A .lua script file.  
   * A .md documentation file explaining how to set up and use the script.  
4. **Generate Autotest:** For every applet, the LLM should offer to generate a corresponding SITL autotest file. This allows you to verify the script's functionality in a safe, simulated environment.

---

## **Repository Structure**

```
aap/
├── claude/                          # Claude Code playbooks (CLAUDE.md files)
│   ├── CLAUDE.md                    # Root playbook (build, architecture, C++)
│   ├── ArduPlane/
│   │   └── CLAUDE.md                # Plane log analysis, flight modes, QuadPlane
│   ├── libraries/
│   │   ├── AP_Scripting/            # Lua scripting playbooks
│   │   │   ├── CLAUDE.md
│   │   │   ├── CLAUDE_CRSF_MENU.md
│   │   │   └── CLAUDE_VEHICLE_CONTROL.md
│   │   ├── AP_NavEKF3/              # EKF3 navigation filter
│   │   │   └── CLAUDE.md
│   │   └── AP_HAL_ChibiOS/hwdef/    # ChibiOS board porting
│   │       └── CLAUDE.md
│   ├── Tools/
│   │   └── autotest/                # Autotest authoring playbook
│   │       └── CLAUDE.md
│   ├── hooks/                       # Claude Code hooks (rule enforcement)
│   │   ├── pre_bash_check.py       # PreToolUse: git commit, safety checks
│   │   └── post_edit_check.py      # PostToolUse: C++ code quality checks
│   └── skills/                      # Claude Code skills (slash commands)
│       ├── boards/SKILL.md          # /boards - list/search board targets
│       ├── find-code/SKILL.md       # /find-code - find feature implementations
│       ├── find-param/SKILL.md      # /find-param - find parameter definitions
│       ├── build-options/SKILL.md   # /build-options - search feature flags
│       ├── style-check/SKILL.md     # /style-check - check code formatting
│       ├── hwdef-info/SKILL.md      # /hwdef-info - board hardware definitions
│       ├── explain/SKILL.md         # /explain - explain code/architecture
│       ├── lua/SKILL.md            # /lua - write/modify Lua applets
│       ├── lua-crsf/SKILL.md       # /lua-crsf - CRSF menu scripts
│       ├── lua-vehicle/SKILL.md    # /lua-vehicle - vehicle control from Lua
│       ├── build/SKILL.md           # /build - configure and compile
│       ├── check/SKILL.md           # /check - run unit tests
│       ├── autotest/SKILL.md        # /autotest - run SITL integration tests
│       ├── sitl/SKILL.md            # /sitl - launch SITL simulator
│       ├── hwdef-check/             # /hwdef-check - review an hwdef PR
│       │   ├── SKILL.md
│       │   └── hwdef_check.py
│       ├── pr-review/               # /pr-review - review and fix your own PR
│       │   ├── SKILL.md
│       │   └── pr_review.py
│       └── log-analyze/             # /log-analyze - analyze flight logs
│           ├── SKILL.md
│           └── log_extract.py
├── codex/                           # Codex playbook templates installed as AGENTS.override.md
│   ├── AGENTS.md                    # Root playbook template (build, architecture, C++)
│   ├── ArduPlane/
│   │   └── AGENTS.md                # Plane log analysis, flight modes, QuadPlane
│   ├── libraries/
│   │   ├── AP_Scripting/
│   │   │   ├── AGENTS.md
│   │   │   ├── CODEX_CRSF_MENU.md
│   │   │   └── CODEX_VEHICLE_CONTROL.md
│   │   ├── AP_NavEKF3/
│   │   │   └── AGENTS.md
│   │   └── AP_HAL_ChibiOS/hwdef/
│   │       └── AGENTS.md
│   ├── Tools/
│   │   └── autotest/
│   │       └── AGENTS.md
│   └── skills/                      # Codex skills and helper scripts
├── antigravity/                     # Google Antigravity playbooks (GEMINI.md files)
│   ├── GEMINI.md                    # Condensed root playbook, written to fit 24,000 bytes
│   ├── ArduPlane/, Tools/autotest/, libraries/   # Subsystem playbooks (generated, except the
│   │                                # AP_NavEKF3 and hwdef summaries)
│   ├── references/                  # Installed as .agents/references/ (generated)
│   │   ├── CORE_PLAYBOOK.md         # Full playbook, from claude/CLAUDE.md
│   │   ├── AP_NavEKF3.md
│   │   └── hwdef.md
│   ├── skills/                      # Installed as .agents/skills/ (generated, except aap-update)
│   └── sync.py                      # Regenerates the generated files; --check finds stale ones
├── grok/                            # Grok Build playbooks (AGENT.md files)
│   ├── AGENT.md                     # Root playbook, generated from claude/CLAUDE.md
│   ├── ArduPlane/, Tools/autotest/, libraries/   # Subsystem playbooks (generated)
│   ├── skills/                      # Installed as .grok/skills/ (generated)
│   └── sync.py                      # Regenerates the generated files; --check finds stale ones
├── gemini/                          # Gemini CLI playbooks (GEMINI.md files)
│   ├── GEMINI.md                    # Root playbook (build, architecture, C++)
│   └── libraries/AP_Scripting/      # Lua scripting playbooks
│       ├── GEMINI.md
│       ├── GEMINI_CRSF_MENU.md
│       └── GEMINI_VEHICLE_CONTROL.md
├── cpp/                             # C++ playbooks for chat-based LLMs
│   └── AI_PAIR_PROGRAMMING_PLAYBOOK_CPP.md
├── lua/                             # Lua playbooks for chat-based LLMs
│   ├── AI_PAIR_PROGRAMMING_PLAYBOOK.md
│   ├── AI_CRSF_MENU_PLAYBOOK.md
│   ├── AI_VEHICLE_CONTROL_PLAYBOOK.md
│   ├── AI_GIT_FORMAT_PATCH_PLAYBOOK.md
│   └── docs.lua                     # Lua API documentation
├── install-claude.sh                # Install Claude playbooks to ArduPilot
├── uninstall-claude.sh              # Remove Claude playbooks from ArduPilot
├── install-codex.sh                 # Install Codex playbooks to ArduPilot
├── uninstall-codex.sh               # Remove Codex playbooks from ArduPilot
├── install-gemini.sh                # Install Gemini playbooks to ArduPilot
├── uninstall-gemini.sh              # Remove Gemini playbooks from ArduPilot
├── install-antigravity.sh           # Install Antigravity playbooks to ArduPilot
├── uninstall-antigravity.sh         # Remove Antigravity playbooks from ArduPilot
├── install-grok.sh                  # Install Grok Build playbooks to ArduPilot
├── uninstall-grok.sh                # Remove Grok Build playbooks from ArduPilot
├── RULES_PROPOSED.md                # Architectural rules awaiting confirmation (not installed)
├── rules/                           # One page per confirmed rule (not installed)
│   ├── <PREFIX>-<n>.md              # ARCH, STYLE, LOG, REPLAY; generated from the playbooks
│   └── generate.py                  # Writes the pages and the README index; --check finds stale ones
└── README.md
```

## **Architectural Rules**

These are assumptions ArduPilot's maintainers hold about how the code fits together - what shared state promises, which layer decides, what a library may know about the vehicle - that no single diff shows. Each is a general principle, confirmed on its own before it went into the playbooks, which hold generated code and reviews to it; the earlier ones carry the review or bug that exposed them as an example. Every rule has its own page, so a review or a PR can link to the one it means.

The STYLE rules after them are about how code is written, the LOG rules about logs and messages to the ground station, and the REPLAY rules about the data EKF Replay depends on. The STYLE and LOG rules come from the same mining of maintainers' review comments.

Proposed rules that are still waiting for confirmation, and rejected ones with the reason, are in [RULES_PROPOSED.md](RULES_PROPOSED.md).

<!-- rules index: generated by rules/generate.py -->
| Rule | Principle | Confirmed |
|------|-----------|-----------|
| [ARCH-1](rules/ARCH-1.md) | Shared state is a contract between subsystems | 2026-10-13 |
| [ARCH-2](rules/ARCH-2.md) | Test for what you need, not for what usually comes with it | 2026-10-13 |
| [ARCH-3](rules/ARCH-3.md) | Lower layers detect, higher layers decide | 2026-10-14 |
| [ARCH-4](rules/ARCH-4.md) | A feature not every vehicle needs costs nothing to the users who do not use it | 2026-10-14 |
| [ARCH-5](rules/ARCH-5.md) | Safety logic is judged by what it does when it is wrong | 2026-10-14 |
| [ARCH-6](rules/ARCH-6.md) | Do not break what users already have | 2026-10-14 |
| [ARCH-7](rules/ARCH-7.md) | Prefer the simplest design that does the job | 2026-10-14 |
| [ARCH-8](rules/ARCH-8.md) | Reuse before you write | 2026-10-14 |
| [ARCH-9](rules/ARCH-9.md) | The main loop never waits | 2026-10-14 |
| [ARCH-10](rules/ARCH-10.md) | Nothing from outside is trusted | 2026-10-14 |
| [ARCH-11](rules/ARCH-11.md) | A pre-arm check catches what would silently go wrong, says what, and changes nothing | 2026-11-14 |
| [ARCH-12](rules/ARCH-12.md) | Memory is paid for only where it is used | 2026-10-16 |
| [ARCH-13](rules/ARCH-13.md) | A driver change holds for every variant and failure it can meet | 2026-10-16 |
| [ARCH-14](rules/ARCH-14.md) | Do not add code before it is used, and remove what your change leaves unused | 2026-10-16 |
| [ARCH-15](rules/ARCH-15.md) | internal_error is for the impossible, not the unexpected | 2026-10-16 |
| [ARCH-16](rules/ARCH-16.md) | Use the weakest spatial reference the job needs, and name the one you use | 2026-10-16 |
| [ARCH-17](rules/ARCH-17.md) | Libraries carry no vehicle-specific code; the vehicle moderates them | 2026-10-16 |
| [ARCH-18](rules/ARCH-18.md) | Data crosses from a driver's thread to the main loop only at the frontend's copy | 2026-10-16 |
| [ARCH-19](rules/ARCH-19.md) | New behaviour is opt-in, and lands as the last and smallest commits of a PR | 2026-10-16 |
| [ARCH-20](rules/ARCH-20.md) | A flag a mode holds true must still be true when the mode ends | 2026-11-14 |
| [ARCH-21](rules/ARCH-21.md) | A state kept out of a filter update keeps its covariance consistent | 2026-11-14 |
| [ARCH-22](rules/ARCH-22.md) | A parameter index any released build used is never given to another parameter | 2026-10-31 |
| [ARCH-23](rules/ARCH-23.md) | A new parameter has to earn its flash, and a feature costing 1 KB or more sits behind its own define | 2026-11-02 |
| [ARCH-24](rules/ARCH-24.md) | A threshold in flight code has a reason a reviewer can check | 2026-11-05 |
| [ARCH-25](rules/ARCH-25.md) | A feed-forward term models the vehicle, not a setting that shapes the command | 2026-11-14 |
| [ARCH-26](rules/ARCH-26.md) | An estimate fused into another filter is not an independent measurement | 2026-11-14 |
| [ARCH-28](rules/ARCH-28.md) | An IMU stillness test cannot see constant velocity | 2027-01-01 |
| [ARCH-31](rules/ARCH-31.md) | Code that takes over a shared resource gives it back on every exit path | 2027-01-01 |
| [ARCH-32](rules/ARCH-32.md) | A switch between sources does not carry the failing one's error into the state | 2027-01-01 |
| [ARCH-37](rules/ARCH-37.md) | A simple solution that covers most of the need beats a complete one that is hard to follow | 2027-01-01 |
| [STYLE-1](rules/STYLE-1.md) | A name says what the thing is or does | 2026-11-14 |
| [STYLE-2](rules/STYLE-2.md) | A comment stays true, and says what the code cannot | 2026-11-14 |
| [STYLE-3](rules/STYLE-3.md) | A type fits the values it holds | 2026-11-14 |
| [STYLE-4](rules/STYLE-4.md) | A feature macro is always defined and tested with #if | 2026-11-14 |
| [STYLE-5](rules/STYLE-5.md) | A switch over an enum lists every value and has no default | 2026-11-14 |
| [STYLE-6](rules/STYLE-6.md) | Code does not spend flash on constructs that buy nothing | 2026-11-14 |
| [STYLE-7](rules/STYLE-7.md) | A member's default goes at its declaration, and a zero default not at all | 2026-11-14 |
| [STYLE-8](rules/STYLE-8.md) | An interface is as narrow as its callers need | 2026-11-14 |
| [STYLE-9](rules/STYLE-9.md) | Time is compared as time elapsed since a stored start | 2026-11-14 |
| [STYLE-10](rules/STYLE-10.md) | Guard conditions return early, one reason each | 2026-11-14 |
| [STYLE-11](rules/STYLE-11.md) | A repeated or tricky condition becomes a named predicate | 2026-11-14 |
| [STYLE-12](rules/STYLE-12.md) | No default argument for a single caller, or for a choice every caller should make | 2026-11-14 |
| [STYLE-13](rules/STYLE-13.md) | An array holds one kind of value; different quantities get their own names | 2026-12-09 |
| [LOG-1](rules/LOG-1.md) | A log message's layout is a contract with every tool that reads it | 2026-11-14 |
| [LOG-2](rules/LOG-2.md) | GCS text is rare, rate-limited, and tells the user what to do | 2026-11-14 |
| [LOG-3](rules/LOG-3.md) | A library logs its own data, under its own log bit | 2026-11-14 |
| [LOG-4](rules/LOG-4.md) | Logging costs bandwidth, and a change says how much it adds | 2026-11-14 |
| [LOG-5](rules/LOG-5.md) | Log time never goes backwards, and data sampled earlier says when | 2026-11-14 |
| [LOG-6](rules/LOG-6.md) | A failure the user must act on reaches them where they will see it | 2026-11-14 |
| [LOG-8](rules/LOG-8.md) | Text the pilot reads uses the pilot's words, not the code's | 2027-01-01 |
| [REPLAY-1](rules/REPLAY-1.md) | New replay data extends the message it travels with | 2026-11-14 |
| [REPLAY-2](rules/REPLAY-2.md) | A retired replay field keeps its place, and its meaning is never reused | 2026-11-14 |
| [REPLAY-3](rules/REPLAY-3.md) | Everything the EKF reads at run time comes through the DAL | 2026-11-14 |
| [REPLAY-4](rules/REPLAY-4.md) | Data that changes rarely gets a replay message of its own | 2026-11-14 |
| [REPLAY-5](rules/REPLAY-5.md) | An event that changes filter state is logged where replay will apply it in flight order | 2027-01-01 |
<!-- end of rules index -->

---

## **Credits**

The `/pr-review` skill is adapted from Andrew Tridgell's [`/reviewprs`](https://github.com/tridge/junkcode/tree/master/AI/claude/reviewprs) dev-call review command. The dual-reviewer pipeline, the head-hash skip, the parallel-agent handling and most of the review rules it applies come from there; the implementation in this repository is our own.

`/pr-review --shepherd` takes its goal - the review bot's ACCEPT and green CI at one head - and its pinned-lease push from the `/shepherd` skill in [ArduPilot/DevTools](https://github.com/ArduPilot/DevTools), but leaves out its unattended loop. The hook's handling of git's own options, of `core.hooksPath` set for one command, and of `gh` commands that move a branch follows DevTools' push gate. DevTools also has tools this repository does not duplicate: per-session quota views for Claude Code and Codex, `/handover`, `/codex` with a persistent thread, and a PR status page.

## **License**

This project is licensed under the GNU General Public License v3.0. See `COPYING.txt` for details.
