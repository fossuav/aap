#!/bin/bash
#
# Uninstall ArduPilot AI Playbooks for Google Antigravity
#
# Run this script from the root of an ArduPilot repository to remove the
# files installed by install-antigravity.sh. The GEMINI.md files share their
# names with the Gemini CLI playbooks, so this removes those too.
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-antigravity.sh | bash
#

set -e

# The skill directories install-antigravity.sh creates. antigravity/sync.py
# --check fails if this list stops matching antigravity/skills/.
SKILLS=(
    aap-update autotest boards build-options build check cleanup worktree explain
    find-code find-param hwdef-check hwdef-info log-analyze lua-crsf
    lua-vehicle lua pr-checks pr-review sitl style-check swd-debug
)

# Check if we're in an ArduPilot repository
if [[ ! -f "wscript" ]] || [[ ! -d "ArduCopter" ]] || [[ ! -d "libraries" ]]; then
    echo "Error: This script must be run from the root of an ArduPilot repository."
    echo ""
    echo "Usage:"
    echo "  cd /path/to/ardupilot"
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-antigravity.sh | bash"
    exit 1
fi

echo "Removing Antigravity playbooks from ArduPilot repository..."

PLAYBOOKS=(
    GEMINI.md
    libraries/AP_Scripting/GEMINI.md
    libraries/AP_Scripting/GEMINI_CRSF_MENU.md
    libraries/AP_Scripting/GEMINI_VEHICLE_CONTROL.md
    libraries/AP_NavEKF3/GEMINI.md
    libraries/AP_HAL_ChibiOS/hwdef/GEMINI.md
    ArduPlane/GEMINI.md
    Tools/autotest/GEMINI.md
    .agents/references/CORE_PLAYBOOK.md
    .agents/references/AP_NavEKF3.md
    .agents/references/hwdef.md
)

# Remove playbooks, references and their backups
for file in "${PLAYBOOKS[@]}"; do
    for dst in "$file" "${file}.bak"; do
        if [[ -f "$dst" ]]; then
            rm "$dst"
            echo "  Removed: $dst"
        fi
    done
done

# Remove Antigravity skills
for skill in "${SKILLS[@]}"; do
    if [[ -d ".agents/skills/$skill" ]]; then
        rm -rf ".agents/skills/$skill"
        echo "  Removed: .agents/skills/$skill/"
    fi
done

# Clean up directories left empty, never ones holding the user's own files
for dir in .agents/skills .agents/references .agents; do
    if [[ -d "$dir" ]] && [[ -z "$(ls -A "$dir" 2>/dev/null)" ]]; then
        rmdir "$dir"
    fi
done

echo ""
echo "Uninstallation complete!"
