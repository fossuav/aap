#!/bin/bash
#
# Install ArduPilot AI Playbooks for Claude Code
#
# Run this script from the root of an ArduPilot repository to install
# CLAUDE.md files that guide Claude Code when working with the codebase.
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-claude.sh | bash
#

set -e

TARBALL_URL="https://codeload.github.com/fossuav/aap/tar.gz/refs/heads/main"

# Check if we're in an ArduPilot repository
if [[ ! -f "wscript" ]] || [[ ! -d "ArduCopter" ]] || [[ ! -d "libraries" ]]; then
    echo "Error: This script must be run from the root of an ArduPilot repository."
    echo ""
    echo "Usage:"
    echo "  cd /path/to/ardupilot"
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-claude.sh | bash"
    exit 1
fi

# Fetch the whole repository once, and run the installer that came with it, so
# the script and the files are the same commit even just after a push. Separate
# downloads took up to ten seconds. AAP_SOURCE installs from a local checkout.
if [[ -z "$AAP_SOURCE" ]]; then
    download=$(mktemp -d)
    trap 'rm -rf "$download"' EXIT
    if command -v curl &> /dev/null; then
        curl -fsSL "$TARBALL_URL" -o "$download/aap.tar.gz"
    elif command -v wget &> /dev/null; then
        wget -q "$TARBALL_URL" -O "$download/aap.tar.gz"
    else
        echo "Error: curl or wget is required but not installed."
        exit 1
    fi
    tar xzf "$download/aap.tar.gz" -C "$download" --strip-components=1
    AAP_SOURCE="$download" bash "$download/install-claude.sh" "$@" < /dev/null
    exit
fi
SOURCE_DIR="$AAP_SOURCE/claude"

playbook_version() {
    [[ ! -f "$1" ]] || sed -n 's/^\*\*Playbook version:\*\* *//p' "$1" | sed -n 1p
}
OLD_VERSION=$(playbook_version CLAUDE.md)
NEW_VERSION=$(playbook_version "$SOURCE_DIR/CLAUDE.md")
if [[ -n "$OLD_VERSION" && "$1" != "--force" ]] &&
    [[ "$(printf '%s\n%s\n' "$OLD_VERSION" "$NEW_VERSION" | sort -V | tail -n1)" != "$NEW_VERSION" ]]; then
    echo "Nothing installed: the playbooks here are $OLD_VERSION, newer than GitHub's $NEW_VERSION."
    echo "To go back to GitHub's, pass --force (curl ... | bash -s -- --force)."
    exit 3
fi

# Install a file unless the one there is the same already, keeping a .bak of
# one it replaces.
UNCHANGED=0
install_file() {
    local src="$1"
    local dest="$2"

    if [[ ! -f "$dest" ]]; then
        cp "$src" "$dest"
        echo "  New:     $dest"
    elif cmp -s "$src" "$dest"; then
        UNCHANGED=$((UNCHANGED + 1))
    else
        cp "$dest" "${dest}.bak"
        cp "$src" "$dest"
        echo "  Updated: $dest (old copy in ${dest}.bak)"
    fi
}

echo "Installing Claude Code playbooks to ArduPilot repository..."

# Install root CLAUDE.md
install_file "$SOURCE_DIR/CLAUDE.md" "./CLAUDE.md"

# Install AP_Scripting CLAUDE files
mkdir -p libraries/AP_Scripting

for file in CLAUDE.md CLAUDE_CRSF_MENU.md CLAUDE_VEHICLE_CONTROL.md; do
    install_file "$SOURCE_DIR/libraries/AP_Scripting/$file" "libraries/AP_Scripting/$file"
done

# Install AP_NavEKF3 CLAUDE file
mkdir -p libraries/AP_NavEKF3
install_file "$SOURCE_DIR/libraries/AP_NavEKF3/CLAUDE.md" "libraries/AP_NavEKF3/CLAUDE.md"

# Install AP_HAL_ChibiOS hwdef CLAUDE file
mkdir -p libraries/AP_HAL_ChibiOS/hwdef
install_file "$SOURCE_DIR/libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md" "libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md"

# Install ArduPlane CLAUDE file
mkdir -p ArduPlane
install_file "$SOURCE_DIR/ArduPlane/CLAUDE.md" "ArduPlane/CLAUDE.md"

# Install Tools/autotest CLAUDE file
mkdir -p Tools/autotest
install_file "$SOURCE_DIR/Tools/autotest/CLAUDE.md" "Tools/autotest/CLAUDE.md"

# Install Claude Code settings (project-level permissions + hooks). Never
# overwrite an existing settings.json - permissions are the user's call. When the
# playbook ships permission/hook changes, the user updates it deliberately:
# /aap-update --update-settings lists the changes and makes the ones they pick.
#
# Two narrow patches are the exception, each only ever making the file stricter
# and leaving a .bak behind:
# - The attribution keys: the playbook forbids Claude attribution in commits and
#   PR descriptions, but an older settings.json simply has no opinion on it, so
#   Claude Code keeps adding the trailers. Only the disabling values are written.
# - The playbook's own Bash guard (the PreToolUse entry running pre_bash_check.py):
#   its "Bash" matcher becomes "Bash|Monitor", since the Monitor tool runs shell
#   commands too, and it gains onFailure "block" so a guard that crashes refuses
#   the command instead of letting it through. A matcher or onFailure the user
#   set to anything else is left alone.
mkdir -p .claude
dst=".claude/settings.json"
if [[ -f "$dst" ]]; then
    if command -v python3 &> /dev/null; then
        python3 - "$dst" <<'PYEOF' || true
import json
import shutil
import sys

path = sys.argv[1]
try:
    with open(path) as f:
        settings = json.load(f)
except Exception as exc:
    print("  Note: could not read %s to check attribution and the Bash guard (%s)" % (path, exc))
    sys.exit(0)

if not isinstance(settings, dict):
    sys.exit(0)

changes = []

attribution = settings.get("attribution")
if not isinstance(attribution, dict):
    attribution = {}

if (attribution.get("commit") == "" and attribution.get("pr") == ""
        and attribution.get("sessionUrl") is False):
    pass
elif (attribution.get("commit") or attribution.get("pr")
        or attribution.get("commitTrailers") is True
        or settings.get("includeCoAuthoredBy") is True):
    print("  Note: %s asks for Claude attribution, leaving it alone" % path)
else:
    attribution.update({"commit": "", "pr": "", "sessionUrl": False})
    settings["attribution"] = attribution
    changes.append("disabled Claude commit and PR attribution")

hooks = settings.get("hooks")
groups = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
for group in groups if isinstance(groups, list) else []:
    if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
        continue
    guard = [h for h in group["hooks"] if isinstance(h, dict)
             and "pre_bash_check.py" in str(h.get("command", ""))]
    if not guard:
        continue
    if group.get("matcher") == "Bash":
        group["matcher"] = "Bash|Monitor"
        changes.append("the Bash guard now checks Monitor commands too")
    for h in guard:
        if "onFailure" not in h:
            h["onFailure"] = "block"
            if "a Bash guard that fails now blocks the command" not in changes:
                changes.append("a Bash guard that fails now blocks the command")

if not changes:
    sys.exit(0)
shutil.copyfile(path, path + ".bak")
with open(path, "w") as f:
    json.dump(settings, f, indent=2)
    f.write("\n")
print("  Backed up existing %s to %s.bak" % (path, path))
for change in changes:
    print("  %s: %s" % (path, change))
PYEOF
    else
        echo "  Note: python3 not found, cannot check the attribution and Bash guard settings in $dst"
    fi
else
    install_file "$SOURCE_DIR/settings.json" "$dst"
fi

# Install Claude Code skills
SKILLS_DIR="$SOURCE_DIR/skills"

# Skills with only SKILL.md
for skill in boards find-code find-param build-options style-check hwdef-info explain build check sitl lua lua-crsf lua-vehicle swd-debug; do
    mkdir -p ".claude/skills/$skill"
    install_file "$SKILLS_DIR/$skill/SKILL.md" ".claude/skills/$skill/SKILL.md"
done

# aap-update skill (has the settings.json reviewer)
mkdir -p .claude/skills/aap-update
for file in SKILL.md update_settings.py; do
    install_file "$SKILLS_DIR/aap-update/$file" ".claude/skills/aap-update/$file"
done
chmod +x .claude/skills/aap-update/update_settings.py
if command -v python3 &> /dev/null; then
    settings_changes=$(python3 .claude/skills/aap-update/update_settings.py --count --from "$SOURCE_DIR/settings.json" || true)
    if [[ -n "$settings_changes" && "$settings_changes" != "0" ]]; then
        echo "  The playbook has $settings_changes settings that .claude/settings.json does not: see /aap-update --update-settings"
    fi
fi

# hwdef-check skill (has additional Python tool)
mkdir -p .claude/skills/hwdef-check
for file in SKILL.md hwdef_check.py; do
    install_file "$SKILLS_DIR/hwdef-check/$file" ".claude/skills/hwdef-check/$file"
done
chmod +x .claude/skills/hwdef-check/hwdef_check.py

# autotest skill (has additional Python tools: results parser + timed runner)
mkdir -p .claude/skills/autotest
for file in SKILL.md autotest_env.py autotest_results.py run_autotest.py; do
    install_file "$SKILLS_DIR/autotest/$file" ".claude/skills/autotest/$file"
done
chmod +x .claude/skills/autotest/autotest_results.py .claude/skills/autotest/run_autotest.py

# log-analyze skill (has additional Python tools)
mkdir -p .claude/skills/log-analyze
for file in SKILL.md log_extract.py flow_cal_check.py flow_imu_check.py log_health.py thrust_check.py \
            gyro_fft.py rate_response.py filter_phase.py baro_thst_cal.py rate_band.py batch_fft.py \
            baro_health.py replay_sweep.py replay_fleet.py; do
    install_file "$SKILLS_DIR/log-analyze/$file" ".claude/skills/log-analyze/$file"
done
chmod +x .claude/skills/log-analyze/log_extract.py .claude/skills/log-analyze/flow_cal_check.py \
    .claude/skills/log-analyze/flow_imu_check.py \
    .claude/skills/log-analyze/log_health.py .claude/skills/log-analyze/thrust_check.py \
    .claude/skills/log-analyze/gyro_fft.py .claude/skills/log-analyze/rate_response.py \
    .claude/skills/log-analyze/filter_phase.py .claude/skills/log-analyze/baro_thst_cal.py \
    .claude/skills/log-analyze/rate_band.py .claude/skills/log-analyze/batch_fft.py \
    .claude/skills/log-analyze/baro_health.py \
    .claude/skills/log-analyze/replay_sweep.py .claude/skills/log-analyze/replay_fleet.py

# pr-checks skill (has additional Python tool)
mkdir -p .claude/skills/pr-checks
for file in SKILL.md ci_failures.py; do
    install_file "$SKILLS_DIR/pr-checks/$file" ".claude/skills/pr-checks/$file"
done
chmod +x .claude/skills/pr-checks/ci_failures.py

# pr-review skill (has the scope/checks/codex-pool helper)
mkdir -p .claude/skills/pr-review
for file in SKILL.md pr_review.py; do
    install_file "$SKILLS_DIR/pr-review/$file" ".claude/skills/pr-review/$file"
done
chmod +x .claude/skills/pr-review/pr_review.py

# worktree skill (makes, builds and tests scratch worktrees)
mkdir -p .claude/skills/worktree
for file in SKILL.md worktree.py; do
    install_file "$SKILLS_DIR/worktree/$file" ".claude/skills/worktree/$file"
done
chmod +x .claude/skills/worktree/worktree.py

# cleanup skill (has the survey/apply helper for scratch worktrees and branches)
mkdir -p .claude/skills/cleanup
for file in SKILL.md cleanup.py; do
    install_file "$SKILLS_DIR/cleanup/$file" ".claude/skills/cleanup/$file"
done
chmod +x .claude/skills/cleanup/cleanup.py

# prepare-for-push skill (has the authorisation minter used by the git pre-push hook)
mkdir -p .claude/skills/prepare-for-push
for file in SKILL.md grant_push.py; do
    install_file "$SKILLS_DIR/prepare-for-push/$file" ".claude/skills/prepare-for-push/$file"
done
chmod +x .claude/skills/prepare-for-push/grant_push.py

# Install Claude Code hooks (rule enforcement)
HOOKS_DIR="$SOURCE_DIR/hooks"
mkdir -p .claude/hooks

for hook in pre_bash_check.py post_edit_check.py; do
    install_file "$HOOKS_DIR/$hook" ".claude/hooks/$hook"
    chmod +x ".claude/hooks/$hook"
done

# Install the git-level pre-push hook. A Claude Code PreToolUse hook only sees the
# command string, so wrapping "git push" in a script defeats it; git runs this one
# itself, so it cannot be sidestepped that way. It refuses every push until the
# user authorises one with /prepare-for-push.
mkdir -p .claude/githooks
install_file "$SOURCE_DIR/githooks/pre-push" ".claude/githooks/pre-push"
chmod +x .claude/githooks/pre-push

# core.hooksPath is local git config, so it is per-clone and not carried by a
# clone or a fresh worktree - point it at the playbook's hooks directory here.
if git rev-parse --git-dir > /dev/null 2>&1; then
    existing=$(git config --get core.hooksPath || true)
    if [[ -z "$existing" ]]; then
        git config core.hooksPath .claude/githooks
        echo "  Set core.hooksPath = .claude/githooks"
    elif [[ "$existing" == ".claude/githooks" ]]; then
        :
    else
        echo "  WARNING: core.hooksPath is already set to '$existing', leaving it alone."
        echo "           The pre-push guard will NOT run until you either move"
        echo "           .claude/githooks/pre-push into '$existing', or run:"
        echo "               git config core.hooksPath .claude/githooks"
    fi
else
    echo "  Note: not a git repository, skipping core.hooksPath setup"
fi

echo "  $UNCHANGED files unchanged"

# What is installed and how to use it is only news the first time.
if [[ "$OLD_VERSION" == "$NEW_VERSION" ]]; then
    echo "Playbooks: up to date at $NEW_VERSION"
    exit 0
elif [[ -n "$OLD_VERSION" ]]; then
    echo "Playbooks: $OLD_VERSION -> $NEW_VERSION"
    exit 0
fi

echo ""
echo "Installation complete!"
echo ""
echo "The following files are now available for Claude Code:"
echo ""
echo "  Playbooks (CLAUDE.md files):"
echo "  - CLAUDE.md (root - build system, architecture, C++ guidelines)"
echo "  - libraries/AP_Scripting/CLAUDE.md (Lua scripting patterns)"
echo "  - libraries/AP_Scripting/CLAUDE_CRSF_MENU.md (CRSF menu implementation)"
echo "  - libraries/AP_Scripting/CLAUDE_VEHICLE_CONTROL.md (vehicle control APIs)"
echo "  - libraries/AP_NavEKF3/CLAUDE.md (EKF3 navigation filter reference)"
echo "  - libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md (ChibiOS board porting)"
echo "  - ArduPlane/CLAUDE.md (Plane log analysis, flight modes, QuadPlane)"
echo "  - Tools/autotest/CLAUDE.md (autotest authoring conventions, Lua applet patterns)"
echo ""
echo "  Skills (slash commands):"
echo "  - /boards         - List and search available board targets"
echo "  - /find-param     - Find parameter definitions in source code"
echo "  - /build-options  - Search compile-time feature flags"
echo "  - /style-check    - Check code style of modified files"
echo "  - /hwdef-info     - Show board hardware definitions"
echo "  - /hwdef-check    - Review an hwdef PR (DMA, board ID, files, commits, playbook)"
echo "  - /explain        - Explain ArduPilot code and architecture"
echo "  - /build          - Configure and build firmware"
echo "  - /check          - Build and run unit tests"
echo "  - /autotest       - Run SITL integration tests"
echo "  - /sitl           - Launch SITL simulator"
echo "  - /lua             - Write or modify Lua applets"
echo "  - /lua-crsf        - Write CRSF transmitter menu scripts"
echo "  - /lua-vehicle     - Lua vehicle control and movement commands"
echo "  - /log-analyze    - Analyze DataFlash .bin log files"
echo "  - /pr-checks      - Download a PR's failing CI checks and identify failing tests"
echo "  - /pr-review      - Review your own PR before a maintainer does, and fix it"
echo "  - /worktree       - Make, build and test scratch worktrees, and test before and after a change"
echo "  - /cleanup        - Remove scratch worktrees and branches, saving anything they hold"
echo "  - /aap-update     - Check for and install playbook updates"
echo "  - /prepare-for-push - Authorise Claude to push named branches (you invoke this)"
echo ""
echo "  Hooks (rule enforcement):"
echo "  - pre_bash_check  - Blocks git clean, bad commit messages, unauthorised"
echo "                      push/rebase/reset/amend (also behind git -C or -c, and"
echo "                      inside helper scripts), and gh commands that move a"
echo "                      branch on GitHub without a push"
echo "  - post_edit_check - Warns about printf() in C++ code"
echo "  - githooks/pre-push - Git-level guard: refuses any push without a grant from"
echo "                      /prepare-for-push, and always refuses force-push to master"
echo ""
echo "Pushes are now blocked by default. When Claude needs to push, it will ask you"
echo "to run:  /prepare-for-push <branch> [--force]"
echo ""
echo "NOTE: Each skill will ask for approval on first use. Select"
echo "  'Yes, and don't ask again' to permanently approve it."
echo ""
echo "To uninstall, run:"
echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-claude.sh | bash"
