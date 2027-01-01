#!/bin/bash
#
# Install ArduPilot AI Playbooks for Grok Build
#
# Run this script from the root of an ArduPilot repository to install the
# AGENT.md playbooks and the .grok/skills/ that guide Grok Build when working
# with the codebase. It adds no permissions and no git hooks.
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-grok.sh | bash
#

set -e

TARBALL_URL="https://codeload.github.com/fossuav/aap/tar.gz/refs/heads/main"

# Each skill directory and the files in it. grok/sync.py --check fails if
# this list stops matching grok/skills/.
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
    "log-analyze:SKILL.md baro_health.py baro_thst_cal.py batch_fft.py filter_phase.py flow_cal_check.py flow_imu_check.py gyro_fft.py log_extract.py log_health.py rate_band.py rate_response.py replay_fleet.py replay_sweep.py thrust_check.py"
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
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-grok.sh | bash"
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
    AAP_SOURCE="$download" bash "$download/install-grok.sh" "$@" < /dev/null
    exit
fi
SOURCE_DIR="$AAP_SOURCE/grok"

playbook_version() {
    [[ ! -f "$1" ]] || sed -n 's/^\*\*Playbook version:\*\* *//p' "$1" | sed -n 1p
}
OLD_VERSION=$(playbook_version AGENT.md)
NEW_VERSION=$(playbook_version "$SOURCE_DIR/AGENT.md")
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

echo "Installing Grok Build playbooks to ArduPilot repository..."

# Install root AGENT.md. The name is one Grok loads, and it does not collide
# with ArduPilot's tracked AGENTS.md or with a Claude CLAUDE.md.
install_file "$SOURCE_DIR/AGENT.md" "./AGENT.md"

# Install AP_Scripting playbooks
mkdir -p libraries/AP_Scripting
for file in AGENT.md GROK_CRSF_MENU.md GROK_VEHICLE_CONTROL.md; do
    install_file "$SOURCE_DIR/libraries/AP_Scripting/$file" "libraries/AP_Scripting/$file"
done

# Install AP_NavEKF3 playbook
mkdir -p libraries/AP_NavEKF3
install_file "$SOURCE_DIR/libraries/AP_NavEKF3/AGENT.md" "libraries/AP_NavEKF3/AGENT.md"

# Install AP_HAL_ChibiOS hwdef playbook
mkdir -p libraries/AP_HAL_ChibiOS/hwdef
install_file "$SOURCE_DIR/libraries/AP_HAL_ChibiOS/hwdef/AGENT.md" "libraries/AP_HAL_ChibiOS/hwdef/AGENT.md"

# Install ArduPlane playbook
mkdir -p ArduPlane
install_file "$SOURCE_DIR/ArduPlane/AGENT.md" "ArduPlane/AGENT.md"

# Install Tools/autotest playbook
mkdir -p Tools/autotest
install_file "$SOURCE_DIR/Tools/autotest/AGENT.md" "Tools/autotest/AGENT.md"

# Install Grok Build skills
for entry in "${SKILL_FILES[@]}"; do
    skill="${entry%%:*}"
    mkdir -p ".grok/skills/$skill"
    for file in ${entry#*:}; do
        install_file "$SOURCE_DIR/skills/$skill/$file" ".grok/skills/$skill/$file"
        if [[ "$file" == *.py ]]; then
            chmod +x ".grok/skills/$skill/$file"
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
echo "The following files are now available for Grok Build:"
echo ""
echo "  Playbooks (AGENT.md, loaded for the directory that holds it):"
echo "  - AGENT.md (root - build system, architecture, C++ guidelines)"
echo "  - libraries/AP_Scripting/AGENT.md (Lua scripting patterns)"
echo "  - libraries/AP_Scripting/GROK_CRSF_MENU.md (CRSF menu implementation)"
echo "  - libraries/AP_Scripting/GROK_VEHICLE_CONTROL.md (vehicle control APIs)"
echo "  - libraries/AP_NavEKF3/AGENT.md (EKF3 navigation filter reference)"
echo "  - libraries/AP_HAL_ChibiOS/hwdef/AGENT.md (ChibiOS board porting)"
echo "  - ArduPlane/AGENT.md (Plane log analysis, flight modes, QuadPlane)"
echo "  - Tools/autotest/AGENT.md (autotest authoring conventions, Lua applet patterns)"
echo ""
echo "  Skills (.grok/skills/, offered as slash commands):"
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
echo "The installer adds no permissions and no hooks. Ask before any push."
echo "Start Grok Build from this directory. Trust the folder when asked, or run: grok --trust"
echo ""
echo "To uninstall, run:"
echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-grok.sh | bash"
