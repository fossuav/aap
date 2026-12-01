---
name: aap-update
description: Check the local ArduPilot AI Playbook version against the upstream GitHub version and update if newer. Use when the user asks to update the playbooks, check for playbook updates, or wants to know which version is installed.
---

# Update ArduPilot AI Playbooks

Compares the `**Playbook version:**` line in the local `GEMINI.md` against the same line in the upstream `antigravity/GEMINI.md` on GitHub, and re-runs `install-antigravity.sh` if the upstream is newer.

## Workflow

### Step 1: Read the local version

The root playbook lives at `./GEMINI.md` in an ArduPilot checkout.

```bash
LOCAL=$(grep -m1 '^\*\*Playbook version:\*\*' ./GEMINI.md | sed 's/^\*\*Playbook version:\*\* *//')
echo "Local: ${LOCAL:-<not found>}"
```

If `LOCAL` is empty, the installed `GEMINI.md` predates versioning or is the Gemini CLI playbook, which has no version line. Treat that as "older than any tagged version" and recommend updating.

### Step 2: Fetch the upstream version

The terminal sandbox has no network, so run this with `BypassSandbox: true`:

```bash
REMOTE=$(curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/antigravity/GEMINI.md \
    | grep -m1 '^\*\*Playbook version:\*\*' \
    | sed 's/^\*\*Playbook version:\*\* *//')
echo "Remote: ${REMOTE:-<not found>}"
```

If the fetch fails, report the error and stop. Do not attempt to update.

### Step 3: Compare and report

- If `LOCAL` equals `REMOTE`: report "Playbooks up to date (version $LOCAL)" and stop.
- If they differ, use `sort -V` to find which is newer:
  ```bash
  NEWER=$(printf '%s\n%s\n' "$LOCAL" "$REMOTE" | sort -V | tail -n1)
  ```
  - If `NEWER` equals `REMOTE` and `LOCAL` != `REMOTE`: upstream is ahead, so go on to step 4.
  - Otherwise (local is ahead, or the versions cannot be ordered): report both versions and ask the user how to proceed. Do not update on your own.

### Step 4: Confirm and run the installer

Show the user the version change (`$LOCAL -> $REMOTE`) and confirm before running, again with `BypassSandbox: true`:

```bash
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-antigravity.sh | bash
```

The installer downloads each file, compares it with the existing copy, and only writes a `.bak` and replaces the file when the contents changed. Files that are unchanged upstream are left alone.

### Step 5: Verify

After the installer finishes, re-read `./GEMINI.md` and confirm the version line now matches the upstream version. Tell the user to run `/skills reload`, or start a new conversation, so Antigravity picks up added or changed skills.

## Notes

- Run this skill from the root of an ArduPilot checkout (the same directory layout `install-antigravity.sh` requires).
- The version line format is exactly `**Playbook version:** X.Y.Z` near the top of `antigravity/GEMINI.md` upstream and `GEMINI.md` locally.
- The installer installs playbooks, references and skills only. Antigravity gets no permissions or hooks from it.
