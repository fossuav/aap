#!/usr/bin/env python3
"""
Feed command lines to claude/hooks/pre_bash_check.py and check its verdicts.

The cases are in pre_bash_check_cases.txt beside this file. Each command is
handed to the hook as a PreToolUse payload and never to a shell. The hook runs
with an empty scratch directory as its project, so no grant is ever in force.

Prints FAILURES: 0 and exits 0 when every case gets the verdict it expects.

AP_FLAKE8_CLEAN
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
HOOK = HERE.parent / "claude" / "hooks" / "pre_bash_check.py"
CASES = HERE / "pre_bash_check_cases.txt"
VERDICTS = ("allow", "deny")


def verdict(command, project):
    """Return (allow|deny|error, stderr) for one command."""
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    env = dict(os.environ, CLAUDE_PROJECT_DIR=project)
    r = subprocess.run([sys.executable, str(HOOK)], input=payload, text=True,
                       capture_output=True, cwd=project, env=env)
    if r.returncode not in (0, 2):
        return "error", r.stderr
    return ("deny" if r.returncode == 2 else "allow"), r.stderr


def main():
    total = failures = 0
    with tempfile.TemporaryDirectory() as project:
        for n, line in enumerate(CASES.read_text().splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            expect, _, command = line.partition(" ")
            command = command.replace("\\n", "\n")
            if expect.startswith("script-"):
                script = os.path.join(project, "case%d.sh" % n)
                with open(script, "w") as f:
                    f.write(command + "\n")
                command = "bash " + script
                expect = expect[len("script-"):]
            if expect not in VERDICTS:
                sys.exit("%s:%d: unknown expectation %r" % (CASES.name, n, expect))
            got, why = verdict(command, project)
            total += 1
            if got != expect:
                failures += 1
                print("FAIL %s:%d: expected %s, got %s: %s"
                      % (CASES.name, n, expect, got, command))
                if why.strip():
                    print("    " + why.strip().replace("\n", "\n    "))
    print("%d cases, FAILURES: %d" % (total, failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
