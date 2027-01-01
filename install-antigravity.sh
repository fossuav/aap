#!/bin/bash
#
# Install ArduPilot AI Playbooks for Google Antigravity
#
# Run this script from the root of an ArduPilot repository to install the
# GEMINI.md playbooks, the .agents/references/ they point to, and the
# .agents/skills/ that guide Antigravity when working with the codebase.
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-antigravity.sh | bash
#

set -e

TARBALL_URL="https://codeload.github.com/fossuav/aap/tar.gz/refs/heads/main"

# Each skill directory and the files in it. antigravity/sync.py --check fails
# if this list stops matching antigravity/skills/.
SKILL_FILES=(
    "aap-update:SKILL.md"
    "autotest:SKILL.md autotest_env.py autotest_results.py run_autotest.py"
    "boards:SKILL.md"
    "build-options:SKILL.md"
    "build:SKILL.md"
    "check:SKILL.md"
    "cleanup:SKILL.md cleanup.py"
    "worktree:SKILL.md worktree.py"
    "explain:SKILL.md"
    "find-code:SKILL.md"
    "find-param:SKILL.md"
    "hwdef-check:SKILL.md hwdef_check.py"
    "hwdef-info:SKILL.md"
    "log-analyze:SKILL.md flow_cal_check.py log_extract.py"
    "lua-crsf:SKILL.md"
    "lua-vehicle:SKILL.md"
    "lua:SKILL.md"
    "pr-checks:SKILL.md ci_failures.py"
    "pr-review:SKILL.md pr_review.py"
    "sitl:SKILL.md"
    "style-check:SKILL.md"
    "swd-debug:SKILL.md"
)

# Check if we're in an ArduPilot repository
if [[ ! -f "wscript" ]] || [[ ! -d "ArduCopter" ]] || [[ ! -d "libraries" ]]; then
    echo "Error: This script must be run from the root of an ArduPilot repository."
    echo ""
    echo "Usage:"
    echo "  cd /path/to/ardupilot"
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-antigravity.sh | bash"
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
    AAP_SOURCE="$download" bash "$download/install-antigravity.sh" "$@" < /dev/null
    exit
fi
SOURCE_DIR="$AAP_SOURCE/antigravity"

playbook_version() {
    [[ ! -f "$1" ]] || sed -n 's/^\*\*Playbook version:\*\* *//p' "$1" | sed -n 1p
}
OLD_VERSION=$(playbook_version GEMINI.md)
NEW_VERSION=$(playbook_version "$SOURCE_DIR/GEMINI.md")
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

echo "Installing Antigravity playbooks to ArduPilot repository..."

# Install root GEMINI.md, the only one Antigravity loads on its own
install_file "$SOURCE_DIR/GEMINI.md" "./GEMINI.md"

# Install AP_Scripting playbooks
mkdir -p libraries/AP_Scripting
for file in GEMINI.md GEMINI_CRSF_MENU.md GEMINI_VEHICLE_CONTROL.md; do
    install_file "$SOURCE_DIR/libraries/AP_Scripting/$file" "libraries/AP_Scripting/$file"
done

# Install AP_NavEKF3 summary
mkdir -p libraries/AP_NavEKF3
install_file "$SOURCE_DIR/libraries/AP_NavEKF3/GEMINI.md" "libraries/AP_NavEKF3/GEMINI.md"

# Install AP_HAL_ChibiOS hwdef summary
mkdir -p libraries/AP_HAL_ChibiOS/hwdef
install_file "$SOURCE_DIR/libraries/AP_HAL_ChibiOS/hwdef/GEMINI.md" "libraries/AP_HAL_ChibiOS/hwdef/GEMINI.md"

# Install ArduPlane playbook
mkdir -p ArduPlane
install_file "$SOURCE_DIR/ArduPlane/GEMINI.md" "ArduPlane/GEMINI.md"

# Install Tools/autotest playbook
mkdir -p Tools/autotest
install_file "$SOURCE_DIR/Tools/autotest/GEMINI.md" "Tools/autotest/GEMINI.md"

# Install the unabridged playbooks the summaries point to
mkdir -p .agents/references
for file in CORE_PLAYBOOK.md AP_NavEKF3.md hwdef.md; do
    install_file "$SOURCE_DIR/references/$file" ".agents/references/$file"
done

# Install Antigravity skills
for entry in "${SKILL_FILES[@]}"; do
    skill="${entry%%:*}"
    mkdir -p ".agents/skills/$skill"
    for file in ${entry#*:}; do
        install_file "$SOURCE_DIR/skills/$skill/$file" ".agents/skills/$skill/$file"
        if [[ "$file" == *.py ]]; then
            chmod +x ".agents/skills/$skill/$file"
        fi
    done
done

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
echo "The following files are now available for Antigravity:"
echo ""
echo "  Playbooks (only the root GEMINI.md loads on its own; it tells the agent when to read the rest):"
echo "  - GEMINI.md (root - build system, architecture, C++ guidelines)"
echo "  - libraries/AP_Scripting/GEMINI.md (Lua scripting patterns)"
echo "  - libraries/AP_Scripting/GEMINI_CRSF_MENU.md (CRSF menu implementation)"
echo "  - libraries/AP_Scripting/GEMINI_VEHICLE_CONTROL.md (vehicle control APIs)"
echo "  - libraries/AP_NavEKF3/GEMINI.md (EKF3 summary)"
echo "  - libraries/AP_HAL_ChibiOS/hwdef/GEMINI.md (ChibiOS board porting summary)"
echo "  - ArduPlane/GEMINI.md (Plane log analysis, flight modes, QuadPlane)"
echo "  - Tools/autotest/GEMINI.md (autotest authoring conventions, Lua applet patterns)"
echo ""
echo "  References (.agents/references/):"
echo "  - CORE_PLAYBOOK.md (the full playbook the root GEMINI.md condenses)"
echo "  - AP_NavEKF3.md (EKF3 navigation filter reference and analysis method)"
echo "  - hwdef.md (ChibiOS board porting and hwdef review rules)"
echo ""
echo "  Skills (.agents/skills/, offered as slash commands):"
echo "  - /boards         - List and search available board targets"
echo "  - /find-code      - Find where features, modes, or commands live"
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
echo "  - /swd-debug      - Flash and debug a board over SWD"
echo "  - /lua            - Write or modify Lua applets"
echo "  - /lua-crsf       - Write CRSF transmitter menu scripts"
echo "  - /lua-vehicle    - Lua vehicle control and movement commands"
echo "  - /log-analyze    - Analyze DataFlash .bin log files"
echo "  - /pr-checks      - Download a PR's failing CI checks and identify failing tests"
echo "  - /pr-review      - Review your own PR before a maintainer does"
echo "  - /worktree       - Make, build and test scratch worktrees, and test before and after a change"
echo "  - /cleanup        - Remove scratch worktrees and branches, saving anything they hold"
echo "  - /aap-update     - Check for and install playbook updates"
echo ""
echo "If Antigravity is already open, run /skills reload or start a new conversation."
echo ""
echo "To uninstall, run:"
echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-antigravity.sh | bash"
