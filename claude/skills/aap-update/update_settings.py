#!/usr/bin/env python3
"""Show what the playbook's settings.json has that this checkout's does not, and add what the user picks.

  update_settings.py                     list the differences, changing nothing
  update_settings.py --apply ID[,ID...]  make the listed changes, keeping a .bak
  update_settings.py --apply all

Settings only this checkout has are the user's own: never listed for removal.
--from FILE reads the playbook's copy from disk instead of GitHub.

AP_FLAKE8_CLEAN
"""
import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request

UPSTREAM = "https://raw.githubusercontent.com/fossuav/aap/main/claude/settings.json"
LOCAL = ".claude/settings.json"


def scripts(group):
    """The script each hook in a matcher group runs, or its command when that is not a script."""
    commands = [str(h.get("command", "")) for h in group.get("hooks", [])]
    return [(re.findall(r"[\w-]+\.(?:py|sh)", c) or [c])[-1] for c in commands]


def insert_after_neighbour(mine, theirs, entry):
    """Add entry to mine, next to the one it follows in theirs when mine has that."""
    before = [e for e in theirs[:theirs.index(entry)] if e in mine]
    mine.insert(mine.index(before[-1]) + 1 if before else len(mine), entry)


def differences(mine, theirs):
    """[(description, function making the change to a settings dict)]"""
    out = []
    for key, value in theirs.items():
        if key == "permissions":
            for kind, entries in value.items():
                if not isinstance(entries, list):
                    if mine.get(key, {}).get(kind) != entries:
                        out.append(("set permissions.%s to %s" % (kind, json.dumps(entries)),
                                    lambda s, k=kind, v=entries: s.setdefault("permissions", {}).update({k: v})))
                    continue
                for entry in entries:
                    if entry not in mine.get(key, {}).get(kind, []):
                        out.append(("%s %s" % (kind, entry),
                                    lambda s, k=kind, t=entries, e=entry: insert_after_neighbour(
                                        s.setdefault("permissions", {}).setdefault(k, []), t, e)))
        elif key == "hooks":
            for event, groups in value.items():
                for group in groups:
                    out += hook_difference(mine.get("hooks", {}).get(event, []), event, group)
        elif mine.get(key) != value:
            was = "now %s" % json.dumps(mine[key]) if key in mine else "not set now"
            out.append(("set %s to %s (%s)" % (key, json.dumps(value), was),
                        lambda s, k=key, v=value: s.update({k: v})))
    return out


def hook_difference(groups, event, group):
    if group in groups:
        return []
    names = ", ".join(scripts(group))
    same = [i for i, g in enumerate(groups) if scripts(g) == scripts(group)]
    if same:
        i = same[0]
        return [("replace the %s hook %s\n      now: %s\n      new: %s"
                 % (event, names, json.dumps(groups[i]), json.dumps(group)),
                 lambda s: s["hooks"][event].__setitem__(i, group))]
    if set(scripts(group)) & {name for g in groups for name in scripts(g)}:
        return [("MERGE BY HAND: the %s hook %s shares its entry with others here\n      playbook: %s"
                 % (event, names, json.dumps(group)), None)]
    return [("add the %s hook %s: %s" % (event, names, json.dumps(group)),
             lambda s: s.setdefault("hooks", {}).setdefault(event, []).append(group))]


def change_id(text):
    """An id that stays with its change, so a review and a later --apply mean the same thing."""
    return hashlib.sha1(text.encode()).hexdigest()[:6]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", metavar="ID[,ID...]|all")
    ap.add_argument("--from", dest="source", metavar="FILE")
    ap.add_argument("--count", action="store_true", help="print only how many changes there are")
    args = ap.parse_args()
    if not os.path.exists(LOCAL):
        sys.exit("no %s here: run this from the root of a checkout that has the playbooks installed" % LOCAL)
    with open(LOCAL) as fh:
        mine = json.load(fh)
    if args.source:
        with open(args.source) as fh:
            theirs = json.load(fh)
    else:
        with urllib.request.urlopen(UPSTREAM, timeout=20) as reply:
            theirs = json.load(reply)
    changes = {change_id(text): (text, change) for text, change in differences(mine, theirs)}
    if args.count:
        print(len(changes))
        return
    if not changes:
        print("%s has everything the playbook's has" % LOCAL)
        return
    if not args.apply:
        for key, (text, _) in changes.items():
            print("%s  %s" % (key, text))
        return
    able = [key for key, (_, change) in changes.items() if change]
    picked = able if args.apply == "all" else args.apply.split(",")
    unknown = [key for key in picked if key not in able]
    if unknown:
        sys.exit("nothing changed: no change to make with id %s - list them again" % ", ".join(unknown))
    new = copy.deepcopy(mine)
    for key in picked:
        changes[key][1](new)
    shutil.copyfile(LOCAL, LOCAL + ".bak")
    with open(LOCAL, "w") as fh:
        json.dump(new, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    for key in picked:
        print("done: %s" % changes[key][0])
    print("the old copy is %s.bak" % LOCAL)


if __name__ == "__main__":
    main()
