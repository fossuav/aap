#!/bin/bash
#
# Install ArduPilot AI Playbooks for Codex
#
# Run this script from the root of an ArduPilot repository to install
# AGENTS.override.md files that guide Codex when working with the codebase.
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-codex.sh | bash
#

set -e

TARBALL_URL="https://codeload.github.com/fossuav/aap/tar.gz/refs/heads/main"

# Check if we're in an ArduPilot repository
if [[ ! -f "wscript" ]] || [[ ! -d "ArduCopter" ]] || [[ ! -d "libraries" ]]; then
    echo "Error: This script must be run from the root of an ArduPilot repository."
    echo ""
    echo "Usage:"
    echo "  cd /path/to/ardupilot"
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-codex.sh | bash"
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
    AAP_SOURCE="$download" bash "$download/install-codex.sh" "$@" < /dev/null
    exit
fi
SOURCE_DIR="$AAP_SOURCE/codex"

playbook_version() {
    [[ ! -f "$1" ]] || sed -n 's/^\*\*Playbook version:\*\* *//p' "$1" | sed -n 1p
}
OLD_VERSION=$(playbook_version AGENTS.override.md)
NEW_VERSION=$(playbook_version "$SOURCE_DIR/AGENTS.md")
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

echo "Installing Codex playbooks to ArduPilot repository..."

# Install root AGENTS.override.md
install_file "$SOURCE_DIR/AGENTS.md" "./AGENTS.override.md"

# Install AP_Scripting playbooks
mkdir -p libraries/AP_Scripting

install_file "$SOURCE_DIR/libraries/AP_Scripting/AGENTS.md" "libraries/AP_Scripting/AGENTS.override.md"
for file in CODEX_CRSF_MENU.md CODEX_VEHICLE_CONTROL.md; do
    install_file "$SOURCE_DIR/libraries/AP_Scripting/$file" "libraries/AP_Scripting/$file"
done

# Install AP_NavEKF3 playbook
mkdir -p libraries/AP_NavEKF3
install_file "$SOURCE_DIR/libraries/AP_NavEKF3/AGENTS.md" "libraries/AP_NavEKF3/AGENTS.override.md"

# Install AP_HAL_ChibiOS hwdef playbook
mkdir -p libraries/AP_HAL_ChibiOS/hwdef
install_file "$SOURCE_DIR/libraries/AP_HAL_ChibiOS/hwdef/AGENTS.md" "libraries/AP_HAL_ChibiOS/hwdef/AGENTS.override.md"

# Install ArduPlane playbook
mkdir -p ArduPlane
install_file "$SOURCE_DIR/ArduPlane/AGENTS.md" "ArduPlane/AGENTS.override.md"

# Install Tools/autotest playbook
mkdir -p Tools/autotest
install_file "$SOURCE_DIR/Tools/autotest/AGENTS.md" "Tools/autotest/AGENTS.override.md"

# Install Codex skills
SKILLS_DIR="$SOURCE_DIR/skills"

# Skills with only SKILL.md
for skill in boards find-code find-param build-options style-check hwdef-info explain build check sitl lua lua-crsf lua-vehicle aap-update; do
    mkdir -p ".codex/skills/$skill"
    install_file "$SKILLS_DIR/$skill/SKILL.md" ".codex/skills/$skill/SKILL.md"
done

# hwdef-check skill (has additional Python tool)
mkdir -p .codex/skills/hwdef-check
for file in SKILL.md hwdef_check.py; do
    install_file "$SKILLS_DIR/hwdef-check/$file" ".codex/skills/hwdef-check/$file"
done
chmod +x .codex/skills/hwdef-check/hwdef_check.py

# autotest skill (has additional Python tools: results parser + timed runner)
mkdir -p .codex/skills/autotest
for file in SKILL.md autotest_env.py autotest_results.py run_autotest.py; do
    install_file "$SKILLS_DIR/autotest/$file" ".codex/skills/autotest/$file"
done
chmod +x .codex/skills/autotest/autotest_results.py .codex/skills/autotest/run_autotest.py

# log-analyze skill (has additional Python tools)
mkdir -p .codex/skills/log-analyze
for file in SKILL.md log_extract.py flow_cal_check.py; do
    install_file "$SKILLS_DIR/log-analyze/$file" ".codex/skills/log-analyze/$file"
done
chmod +x .codex/skills/log-analyze/log_extract.py .codex/skills/log-analyze/flow_cal_check.py

# pr-checks skill (has additional Python tool)
mkdir -p .codex/skills/pr-checks
for file in SKILL.md ci_failures.py; do
    install_file "$SKILLS_DIR/pr-checks/$file" ".codex/skills/pr-checks/$file"
done
chmod +x .codex/skills/pr-checks/ci_failures.py

# pr-review skill (has the scope/checks/codex-pool helper)
mkdir -p .codex/skills/pr-review
for file in SKILL.md pr_review.py; do
    install_file "$SKILLS_DIR/pr-review/$file" ".codex/skills/pr-review/$file"
done
chmod +x .codex/skills/pr-review/pr_review.py

# worktree skill (makes, builds and tests scratch worktrees)
mkdir -p .codex/skills/worktree
for file in SKILL.md worktree.py; do
    install_file "$SKILLS_DIR/worktree/$file" ".codex/skills/worktree/$file"
done
chmod +x .codex/skills/worktree/worktree.py

# cleanup skill (has the survey/apply helper for scratch worktrees and branches)
mkdir -p .codex/skills/cleanup
for file in SKILL.md cleanup.py; do
    install_file "$SKILLS_DIR/cleanup/$file" ".codex/skills/cleanup/$file"
done
chmod +x .codex/skills/cleanup/cleanup.py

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
echo "The following files are now available for Codex:"
echo ""
echo "  Playbooks (AGENTS.override.md files):"
echo "  - AGENTS.override.md (root - build system, architecture, C++ guidelines)"
echo "  - libraries/AP_Scripting/AGENTS.override.md (Lua scripting patterns)"
echo "  - libraries/AP_Scripting/CODEX_CRSF_MENU.md (CRSF menu implementation)"
echo "  - libraries/AP_Scripting/CODEX_VEHICLE_CONTROL.md (vehicle control APIs)"
echo "  - libraries/AP_NavEKF3/AGENTS.override.md (EKF3 navigation filter reference)"
echo "  - libraries/AP_HAL_ChibiOS/hwdef/AGENTS.override.md (ChibiOS board porting)"
echo "  - ArduPlane/AGENTS.override.md (Plane log analysis, flight modes, QuadPlane)"
echo "  - Tools/autotest/AGENTS.override.md (autotest authoring conventions, Lua applet patterns)"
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
echo "  - /worktree       - Make, build and test scratch worktrees, and test before and after a change"
echo "  - /cleanup        - Remove scratch worktrees and branches, saving anything they hold"
echo "  - /aap-update     - Check for and install playbook updates"
echo ""
echo "To uninstall, run:"
echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-codex.sh | bash"
