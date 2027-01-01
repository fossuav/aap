#!/bin/bash
#
# Uninstall ArduPilot AI Playbooks for Claude Code
#
# Run this script from the root of an ArduPilot repository to remove
# CLAUDE.md files installed by install-claude.sh
#
# Usage: curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-claude.sh | bash
#

set -e

# Check if we're in an ArduPilot repository
if [[ ! -f "wscript" ]] || [[ ! -d "ArduCopter" ]] || [[ ! -d "libraries" ]]; then
    echo "Error: This script must be run from the root of an ArduPilot repository."
    echo ""
    echo "Usage:"
    echo "  cd /path/to/ardupilot"
    echo "  curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/uninstall-claude.sh | bash"
    exit 1
fi

echo "Removing Claude Code playbooks from ArduPilot repository..."

# Remove root CLAUDE.md
if [[ -f "CLAUDE.md" ]]; then
    rm CLAUDE.md
    echo "  Removed: CLAUDE.md"
fi

# Remove AP_Scripting CLAUDE files
for file in CLAUDE.md CLAUDE_CRSF_MENU.md CLAUDE_VEHICLE_CONTROL.md; do
    dst="libraries/AP_Scripting/$file"
    if [[ -f "$dst" ]]; then
        rm "$dst"
        echo "  Removed: $dst"
    fi
done

# Remove AP_NavEKF3 CLAUDE file
if [[ -f "libraries/AP_NavEKF3/CLAUDE.md" ]]; then
    rm "libraries/AP_NavEKF3/CLAUDE.md"
    echo "  Removed: libraries/AP_NavEKF3/CLAUDE.md"
fi

# Remove AP_HAL_ChibiOS hwdef CLAUDE file
if [[ -f "libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md" ]]; then
    rm "libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md"
    echo "  Removed: libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md"
fi

# Remove ArduPlane CLAUDE file
if [[ -f "ArduPlane/CLAUDE.md" ]]; then
    rm "ArduPlane/CLAUDE.md"
    echo "  Removed: ArduPlane/CLAUDE.md"
fi

# Remove Tools/autotest CLAUDE file
if [[ -f "Tools/autotest/CLAUDE.md" ]]; then
    rm "Tools/autotest/CLAUDE.md"
    echo "  Removed: Tools/autotest/CLAUDE.md"
fi

# Clean up backup files
for bak in CLAUDE.md.bak \
           libraries/AP_Scripting/CLAUDE.md.bak \
           libraries/AP_Scripting/CLAUDE_CRSF_MENU.md.bak \
           libraries/AP_Scripting/CLAUDE_VEHICLE_CONTROL.md.bak \
           libraries/AP_NavEKF3/CLAUDE.md.bak \
           libraries/AP_HAL_ChibiOS/hwdef/CLAUDE.md.bak \
           ArduPlane/CLAUDE.md.bak \
           Tools/autotest/CLAUDE.md.bak; do
    if [[ -f "$bak" ]]; then
        rm "$bak"
        echo "  Removed: $bak"
    fi
done

# Remove Claude Code settings
if [[ -f ".claude/settings.json" ]]; then
    rm ".claude/settings.json"
    echo "  Removed: .claude/settings.json"
fi

# Remove Claude Code hooks
for hook in pre_bash_check.py post_edit_check.py; do
    if [[ -f ".claude/hooks/$hook" ]]; then
        rm ".claude/hooks/$hook"
        echo "  Removed: .claude/hooks/$hook"
    fi
done
# Clean up empty hooks directory
if [[ -d ".claude/hooks" ]] && [[ -z "$(ls -A .claude/hooks 2>/dev/null)" ]]; then
    rmdir .claude/hooks
fi

# Remove the git pre-push hook and stop git pointing at the playbook hooks dir.
# Do this before deleting the file so a half-removed install cannot leave git
# looking at a hooks path that no longer exists.
if git rev-parse --git-dir > /dev/null 2>&1; then
    if [[ "$(git config --get core.hooksPath || true)" == ".claude/githooks" ]]; then
        git config --unset core.hooksPath
        echo "  Unset core.hooksPath (pushes are no longer gated)"
    fi
fi
if [[ -f ".claude/githooks/pre-push" ]]; then
    rm ".claude/githooks/pre-push"
    echo "  Removed: .claude/githooks/pre-push"
fi
if [[ -d ".claude/githooks" ]] && [[ -z "$(ls -A .claude/githooks 2>/dev/null)" ]]; then
    rmdir .claude/githooks
fi
# The authorisation token lives in .git and is machine-local state, not an
# installed file, so drop it too.
if [[ -f "$(git rev-parse --git-common-dir 2>/dev/null)/push-authorization" ]]; then
    rm "$(git rev-parse --git-common-dir)/push-authorization"
    echo "  Removed: stale push authorisation token"
fi

# Remove Claude Code skills
for skill in boards find-code find-param build-options style-check hwdef-info hwdef-check explain build check autotest sitl lua lua-crsf lua-vehicle log-analyze pr-checks pr-review cleanup worktree aap-update prepare-for-push; do
    if [[ -d ".claude/skills/$skill" ]]; then
        rm -rf ".claude/skills/$skill"
        echo "  Removed: .claude/skills/$skill/"
    fi
done
# Clean up empty skills directory
if [[ -d ".claude/skills" ]] && [[ -z "$(ls -A .claude/skills 2>/dev/null)" ]]; then
    rmdir .claude/skills
fi

echo ""
echo "Uninstallation complete!"
