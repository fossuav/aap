---
name: aap-update
description: Update the ArduPilot AI Playbooks from GitHub. Use when the user asks to update the playbooks, check for playbook updates, or wants to know which version is installed.
argument-hint: "[--update-settings]"
disable-model-invocation: true
allowed-tools: Bash(curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-claude.sh), Bash(bash), Bash(python3 .claude/skills/aap-update/update_settings.py), Read
---

# Update ArduPilot AI Playbooks

The installer does the whole job in one call: it downloads the playbooks
once, installs only what changed, keeps a `.bak` of anything it replaces, and
prints the version change. Run it from the root of an ArduPilot checkout.
Calling this skill is the go-ahead, so do not ask for another or compare
versions first.

```bash
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-claude.sh | bash
```

Report the versions and the files it lists as new or updated, and stop there.

- **If it says the playbooks here are newer than GitHub's**, it installed nothing. Tell the user both versions: their own changes may not be pushed yet. Only on their word, go back to GitHub's with `| bash -s -- --force`.
- **If the user only asked which version is installed**, read the `**Playbook version:**` line of `./CLAUDE.md` instead.
- GitHub can serve the previous version for a few minutes after a push.

## Settings (`--update-settings`)

The installer never adds permissions or hooks to an existing
`.claude/settings.json`; it only says how many the playbook has that the file
does not. With `--update-settings`, update first and then list them:

```bash
python3 .claude/skills/aap-update/update_settings.py
```

Show the user each one with a plain sentence on what it allows or enforces.
A permission lets you run that command without asking, so **the user picks;
never choose for them**, and do not read "update" as "all". Then make the
ones they picked, by the ids in the list:

```bash
python3 .claude/skills/aap-update/update_settings.py --apply 1a2b3c,4d5e6f
```

It keeps a `.bak`. Settings only the user has are left alone, and so is
`.claude/settings.local.json`.
