---
name: aap-update
description: Update the ArduPilot AI Playbooks from GitHub. Use when the user asks to update the playbooks, check for playbook updates, or wants to know which version is installed.
---

# Update ArduPilot AI Playbooks

The installer does the whole job in one call: it downloads the playbooks
once, installs only what changed, keeps a `.bak` of anything it replaces, and
prints the version change. Run it from the root of an ArduPilot checkout.
Calling this skill is the go-ahead, so do not ask for another or compare
versions first. The terminal sandbox
has no network, so run it with `BypassSandbox: true`.

```bash
curl -fsSL https://raw.githubusercontent.com/fossuav/aap/main/install-antigravity.sh | bash
```

Report the versions and the files it lists as new or updated, and stop there.

- **If it says the playbooks here are newer than GitHub's**, it installed nothing. Tell the user both versions: their own changes may not be pushed yet. Only on their word, go back to GitHub's with `| bash -s -- --force`.
- **If the user only asked which version is installed**, read the `**Playbook version:**` line of `./GEMINI.md` instead.
- GitHub can serve the previous version for a few minutes after a push.
- Tell the user to run `/skills reload`, or start a new conversation, so Antigravity picks up changed skills.

This installs playbooks, references and skills only, not permissions or hooks.
