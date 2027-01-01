#!/bin/bash
#
# Uninstall ArduPilot AI Playbooks for Grok Build
#
# Run this script from the root of an ArduPilot repository to remove the
# files installed by install-grok.sh.
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-grok.sh | bash
#

set -e

# The skill directories install-grok.sh creates. grok/sync.py --check fails
# if this list stops matching grok/skills/.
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
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-grok.sh | bash"
    exit 1
fi

echo "Removing Grok Build playbooks from ArduPilot repository..."

PLAYBOOKS=(
    AGENT.md
    libraries/AP_Scripting/AGENT.md
    libraries/AP_Scripting/GROK_CRSF_MENU.md
    libraries/AP_Scripting/GROK_VEHICLE_CONTROL.md
    libraries/AP_NavEKF3/AGENT.md
    libraries/AP_HAL_ChibiOS/hwdef/AGENT.md
    ArduPlane/AGENT.md
    Tools/autotest/AGENT.md
)

# Remove playbooks and their backups
for file in "${PLAYBOOKS[@]}"; do
    for dst in "$file" "${file}.bak"; do
        if [[ -f "$dst" ]]; then
            rm "$dst"
            echo "  Removed: $dst"
        fi
    done
done

# Remove Grok Build skills
for skill in "${SKILLS[@]}"; do
    if [[ -d ".grok/skills/$skill" ]]; then
        rm -rf ".grok/skills/$skill"
        echo "  Removed: .grok/skills/$skill/"
    fi
done

# Clean up directories left empty, never ones holding the user's own files
for dir in .grok/skills .grok; do
    if [[ -d "$dir" ]] && [[ -z "$(ls -A "$dir" 2>/dev/null)" ]]; then
        rmdir "$dir"
    fi
done

echo ""
echo "Uninstallation complete!"
