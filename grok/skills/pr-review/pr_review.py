#!/usr/bin/env python3
"""
Pre-submission PR review helper for the /pr-review skill.

The review workflow this supports is adapted from Andrew Tridgell's /reviewprs
dev-call command:

    https://github.com/tridge/junkcode/tree/master/AI/claude/reviewprs

The dual-reviewer pipeline, the head-hash skip, the detached-pool-with-sentinel
handling of parallel codex agents, and most of the review rules stated in
SKILL.md come from there. The command now lives in ArduPilot/APReview
(https://github.com/ArduPilot/APReview), which is also where the rebase-aware
`state diff` (the branch's own patch compared at each head, binaries by blob)
comes from. The code in this file is an independent implementation of that
design rather than a port of it.

Folds the deterministic half of an ArduPilot PR review into one process:
working out what the PR actually changes, running the mechanical checks a
reviewer bounces PRs for, and driving a parallel `codex exec` pool as an
independent second reviewer.

Subcommands:
  scope    - resolve base/head, commits, files, diffstat
  checks   - run the mechanical gate over the diff
  thread   - the PR's comments and reviews, with the AI review bot's current
             review picked out
  goals    - where a pushed PR stands against the bot's ACCEPT and green CI,
             and the next step of a --shepherd round
  codex    - run (detached) or poll a pool of `codex exec` reviewers
  evidence - record where the measured record for this work lives
  state    - record/compare the head a review was completed at

Everything here is read-only with respect to the working tree. The one thing
it writes outside its own scratch directory is the state file under .git/.
"""

import argparse
import difflib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

# ---------------------------------------------------------------- git plumbing


class GitError(RuntimeError):
    pass


def git(*args, check=True):
    """Run a git command in the repo root and return its stdout."""
    proc = subprocess.run(
        ("git",) + args, capture_output=True, text=True, cwd=REPO_ROOT
    )
    if check and proc.returncode != 0:
        raise GitError("git %s failed: %s" % (" ".join(args), proc.stderr.strip()))
    return proc.stdout


def git_ok(*args):
    """True when the git command succeeds."""
    return subprocess.run(
        ("git",) + args, capture_output=True, text=True, cwd=REPO_ROOT
    ).returncode == 0


def refresh_remote_ref(ref):
    """Fetch a remote-tracking ref so the merge-base is against today's base.

    A day-stale upstream/master turned a 16-file PR into a 69-file gate run
    with findings on commits that were not the author's. Best effort: offline
    or slow remotes leave the local ref as it is.
    """
    remote, sep, branch = ref.partition("/")
    if not sep or remote not in git("remote").split():
        return
    try:
        subprocess.run(
            ("git", "fetch", "--quiet", remote, branch),
            capture_output=True, text=True, cwd=REPO_ROOT, timeout=60,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass


def find_repo_root():
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True
    )
    if proc.returncode != 0:
        sys.exit("error: not inside a git repository")
    return proc.stdout.strip()


REPO_ROOT = find_repo_root()


def gh(*args, check=True):
    """Run a gh command and return stdout.

    With check=True a failure raises rather than returning empty. An API call
    that fails silently is indistinguishable from a genuine "nothing there",
    and that turns a broken fetch into a confident wrong answer - "no review
    comments" when the truth is "could not ask".
    """
    if not shutil.which("gh"):
        if check:
            raise GitError("gh CLI not found on PATH")
        return ""
    proc = subprocess.run(
        ("gh",) + args, capture_output=True, text=True, cwd=REPO_ROOT
    )
    if proc.returncode != 0:
        if check:
            raise GitError("gh %s failed (rc=%d): %s"
                           % (" ".join(args[:3]), proc.returncode,
                              proc.stderr.strip()[:200]))
        return ""
    return proc.stdout


# ------------------------------------------------------------ subsystem naming

# Directory -> commit-message prefix, from the Commit Conventions section of
# the playbook. Longest prefix wins, so the Tools/ special cases are checked
# before the generic Tools/<sub> rule.
_EXPLICIT_PREFIX = {
    "ArduCopter": "Copter",
    "ArduPlane": "Plane",
    "Rover": "Rover",
    "ArduSub": "Sub",
    "AntennaTracker": "AntennaTracker",
    "Blimp": "Blimp",
    "Tools/scripts": "scripts",
    "Tools/ardupilotwaf": "ardupilotwaf",
    "Tools/AP_Bootloader": "AP_Bootloader",
    "Tools/bootloaders": "bootloaders",
    "Tools/autotest": "autotest",
    "Tools/AP_Periph": "AP_Periph",
    "Tools/Frame_params": "Frame_params",
    "Tools/CodeStyle": "CodeStyle",
    ".github": ".github",
    "Docs": "Docs",
}


def subsystem_of(path):
    """Return the commit prefix a file belongs under, or None if unclassified."""
    parts = path.split("/")
    if parts[0] == "libraries" and len(parts) > 1:
        # hwdef board directories all belong to AP_HAL_ChibiOS
        return parts[1]
    for prefix, name in _EXPLICIT_PREFIX.items():
        pre = prefix.split("/")
        if parts[: len(pre)] == pre:
            return name
    if parts[0] == "Tools" and len(parts) > 1:
        # a file sitting directly in Tools/ (Tools/PrintVersion.py) belongs to
        # Tools itself; it is not a subsystem named after the file
        return parts[1] if len(parts) > 2 else "Tools"
    if parts[0] == "modules":
        # A submodule pointer bump is prefixed with the submodule's own name
        # ("ChibiOS: kernel v9"), not with "modules".
        return parts[1] if len(parts) > 1 else "modules"
    if len(parts) == 1:
        # Top-level files (wscript, README, design notes) have no established
        # prefix. Claiming one would invent a rule the project does not have.
        return None
    return parts[0]


# A commit subject's prefix token. Upstream prefixes are not all bare
# identifiers: ".github:" (228 commits), "board_types.txt:" (44),
# "pre-commit:", "Tools/Replay:" and "sim_vehicle.py:" are all in regular use,
# so dots, dashes and slashes belong in the token.
SUBJECT_PREFIX = re.compile(r"^([A-Za-z0-9_.][A-Za-z0-9_.+/-]*)\s*:")

# A revert keeps the reverted subject, prefix and all, inside the quotes.
# Upstream lands them unchanged, so there is nothing here to check.
REVERT_SUBJECT = re.compile(r'^Revert\s+"')

# Directories whose own name upstream uses as a prefix for anything beneath
# them, alongside the more specific per-subdirectory prefixes: "Tools:" has
# 4334 commits, "modules:" 79.
CONTAINER_PREFIXES = ("Tools", "modules")

# Prefixes upstream uses interchangeably for a subsystem. Measured against
# ArduPilot master, not assumed: hwdef changes carry "AP_HAL_ChibiOS:" (1159),
# "HAL_ChibiOS:" (1005) and "hwdef:" (667) in roughly comparable numbers, so
# treating any of them as wrong is a false positive. ".github" is the same
# story from the other side - the playbook's "github-actions:" has never been
# used, while ".github:" has 228 commits and "CI:" 56.
PREFIX_ALIASES = {
    "AP_HAL_ChibiOS": {"AP_HAL_ChibiOS", "HAL_ChibiOS", "AP_HAL_Chibios", "hwdef"},
    ".github": {".github", "ci", "github", "actions"},
}

# How many commits make a prefix the project's practice for a path. Measured
# over the 1500 commits before master: at 10 the check clears 99.9% of
# upstream's own commits and still catches 98% of injected wrong prefixes.
ESTABLISHED_PREFIX_MIN = 10


def normalise_prefix(prefix):
    """Fold a prefix to its comparison form.

    Upstream writes the same prefix several ways - "board_types.txt:" (44
    commits) and "board_types:" (6), "CI:" (56) and "ci:" (27), "Tools/Replay:"
    alongside "Replay:" - so the directory part, a file extension and case are
    all dropped before comparing.
    """
    prefix = prefix.rsplit("/", 1)[-1]
    base, ext = os.path.splitext(prefix)
    if ext and len(ext) <= 5:
        prefix = base
    return prefix.lower()


def acceptable_prefixes(path):
    """Prefixes that are legitimate for a file, in comparison form."""
    subsystem = subsystem_of(path)
    names = set(PREFIX_ALIASES.get(subsystem, {subsystem})) if subsystem else set()
    parts = path.split("/")
    if parts[0] in CONTAINER_PREFIXES and len(parts) > 1:
        names.add(parts[0])
    # A change confined to one file is routinely prefixed with the file:
    # "sim_vehicle.py:", "hwdef.py:", "AP_AHRS_DCM:".
    names.add(os.path.basename(path))
    return {normalise_prefix(n) for n in names if n}


# Subsystems the playbook splits even when one container prefix covers both: a
# board addition puts the ID in Tools/AP_Bootloader and the binaries in
# Tools/bootloaders, as two commits. Upstream's combined "Tools:" ones are the
# case that rule exists for.
ALWAYS_SPLIT = ({"AP_Bootloader", "bootloaders"},)


def spans_one_module(prefix, files, subsystems):
    """True when several subsystems are one module by the project's practice.

    Upstream lands a change spanning several Tools/ subdirectories as a single
    "Tools:" commit - 36 of the 38 such commits in the last 4000 - so a subject
    that names the container makes them one module rather than several.
    """
    if not prefix or any(pair <= set(subsystems) for pair in ALWAYS_SPLIT):
        return False
    container = normalise_prefix(prefix)
    return any(normalise_prefix(name) == container
               and all(f.startswith(name + "/") for f in files)
               for name in CONTAINER_PREFIXES)


_PREFIX_HISTORY = {}


def prefix_roots(path):
    """Directories to ask about a file's prefix, subsystem root first."""
    parts = path.split("/")
    roots = []
    if parts[0] == "libraries" and len(parts) > 1:
        roots.append("libraries/" + parts[1])
    elif parts[0] in CONTAINER_PREFIXES and len(parts) > 1:
        roots.append(parts[0] + "/" + parts[1])
    elif len(parts) > 1:
        roots.append(parts[0])
    directory = os.path.dirname(path)
    if directory and directory not in roots:
        roots.append(directory)
    return roots or ["."]


def _root_prefix_counts(root, base_ref):
    """Prefix -> number of commits using it for a directory, on the base branch."""
    key = (root, base_ref)
    if key not in _PREFIX_HISTORY:
        try:
            subjects = git("log", base_ref, "--format=%s", "--", root,
                           check=False).split("\n")
        except GitError:
            subjects = []
        counts = {}
        for subject in subjects:
            m = SUBJECT_PREFIX.match(subject)
            if m:
                name = normalise_prefix(m.group(1))
                counts[name] = counts.get(name, 0) + 1
        _PREFIX_HISTORY[key] = counts
    return _PREFIX_HISTORY[key]


def upstream_uses_prefix(prefix, path, base_ref, threshold=ESTABLISHED_PREFIX_MIN):
    """True when the base branch's own history establishes this prefix here.

    The alias table above cannot know every local convention, so before
    reporting a prefix as wrong, ask the repository. A prefix the project has
    used this many times for these files is the project's practice, whatever
    the playbook says, and reporting it wastes the author's time.

    The question is put to the whole history of the subsystem root, not to a
    recent window over the leaf directory. A board directory added last month
    has no history of its own to answer with, and a window over the last 400
    commits cannot see a convention that hundreds of older ones established.
    """
    prefix = normalise_prefix(prefix)
    return any(_root_prefix_counts(root, base_ref).get(prefix, 0) >= threshold
               for root in prefix_roots(path))


# ------------------------------------------------------------------ diff model


_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")

CXX_SUFFIXES = (".cpp", ".h", ".hpp", ".cc", ".c", ".inc")


def added_lines(rev_range, paths=None):
    """Yield (path, lineno, text) for every added line in the range."""
    args = ["diff", "-U0", "--no-color", "--no-ext-diff", rev_range]
    if paths:
        args += ["--"] + list(paths)
    path = None
    lineno = 0
    for line in git(*args).split("\n"):
        if line.startswith("+++ "):
            p = line[4:].strip()
            path = None if p == "/dev/null" else re.sub(r"^b/", "", p)
        elif line.startswith("@@"):
            m = _HUNK.match(line)
            if m:
                lineno = int(m.group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            if path:
                yield path, lineno, line[1:]
            lineno += 1
        # -U0 emits no context lines, and '-'/'\' lines do not advance lineno


def changed_files(rev_range):
    """Return [{path, status, added, deleted}] for the range."""
    status = {}
    for line in git("diff", "--name-status", "--no-renames", rev_range).split("\n"):
        if not line.strip():
            continue
        bits = line.split("\t")
        status[bits[-1]] = bits[0]
    out = []
    for line in git("diff", "--numstat", "--no-renames", rev_range).split("\n"):
        if not line.strip():
            continue
        add, dele, path = line.split("\t", 2)
        out.append({
            "path": path,
            "status": status.get(path, "M"),
            "added": None if add == "-" else int(add),
            "deleted": None if dele == "-" else int(dele),
        })
    return out


# -------------------------------------------------------------------- scoping


def resolve_base(explicit=None, pr=None, refresh=True, head="HEAD"):
    """Pick the ref the PR is against. Returns (base_ref, merge_base_sha)."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    if pr and pr.get("baseRefName"):
        base = pr["baseRefName"]
        candidates += ["upstream/" + base, "origin/" + base, base]
    candidates += ["upstream/master", "origin/master", "master"]
    for ref in candidates:
        if git_ok("rev-parse", "--verify", "--quiet", ref + "^{commit}"):
            if refresh:
                refresh_remote_ref(ref)
            mb = git("merge-base", ref, head).strip()
            if mb:
                return ref, mb
    raise GitError(
        "cannot resolve a base ref (tried %s) - pass --base" % ", ".join(candidates)
    )


def lookup_pr(target):
    """Return PR metadata dict for a number/URL/branch, or None."""
    fields = "number,title,url,state,baseRefName,headRefName,headRefOid,isDraft,body,author"
    args = ["pr", "view"]
    repo = None
    if target:
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)", target)
        if m:
            repo, target = m.group(1), m.group(2)
        args.append(target)
    args += ["--json", fields]
    if repo:
        args += ["--repo", repo]
    out = gh(*args, check=False)
    if not out.strip():
        return None
    try:
        pr = json.loads(out)
    except json.JSONDecodeError:
        return None
    if repo:
        pr["repo"] = repo
    return pr


def commit_records(rev_range):
    """Return [{sha, short, subject, body, parents, files, subsystems}]."""
    sep = "\x1e"
    fmt = sep.join(["%H", "%h", "%s", "%P", "%an", "%ae", "%B"]) + "\x1d"
    raw = git("log", "--reverse", "--format=" + fmt, rev_range)
    records = []
    for chunk in raw.split("\x1d"):
        chunk = chunk.strip("\n")
        if not chunk.strip():
            continue
        sha, short, subject, parents, an, ae, body = chunk.split(sep, 6)
        files = [
            f for f in git("show", "--pretty=", "--name-only", "--no-renames", sha)
            .split("\n") if f.strip()
        ]
        subs = sorted({subsystem_of(f) for f in files if subsystem_of(f)})
        records.append({
            "sha": sha, "short": short, "subject": subject, "body": body,
            "parents": parents.split(), "author": an, "email": ae,
            "files": files, "subsystems": subs,
        })
    return records


def build_scope(args):
    pr = lookup_pr(args.target) if (args.target or args.pr) else lookup_pr(None)
    base_ref, merge_base = resolve_base(args.base, pr)
    head = git("rev-parse", "HEAD").strip()
    rev_range = "%s..HEAD" % merge_base
    files = changed_files(rev_range)
    commits = commit_records(rev_range)
    porcelain = git("status", "--porcelain").split("\n")
    dirty = [
        s[3:] for s in porcelain if s.strip() and not s.startswith("??")
    ]
    untracked = len([s for s in porcelain if s.startswith("??")])
    # A PR target names metadata; the diff always comes from the local HEAD.
    # If they are not the same commit, every finding below is scoped to code
    # that is not what the PR contains, so say so rather than quietly mixing
    # one PR's title with another branch's diff.
    warnings = []
    if pr and pr.get("headRefOid") and pr["headRefOid"] != head:
        warnings.append(
            "PR #%s is at %s but the checkout is at %s - the review below covers "
            "the LOCAL branch, not the PR. Check the PR out first "
            "(gh pr checkout %s) if you meant to review it."
            % (pr.get("number"), pr["headRefOid"][:10], head[:10], pr.get("number")))
    return {
        "repo_root": REPO_ROOT,
        "branch": git("rev-parse", "--abbrev-ref", "HEAD").strip(),
        "warnings": warnings,
        "head": head,
        "head_short": head[:10],
        "base_ref": base_ref,
        "merge_base": merge_base,
        "rev_range": rev_range,
        "pr": pr,
        "dirty": dirty,
        "untracked": untracked,
        "commits": [
            {k: c[k] for k in ("short", "subject", "files", "subsystems", "author")}
            for c in commits
        ],
        "files": files,
        "totals": {
            "files": len(files),
            "added": sum(f["added"] or 0 for f in files),
            "deleted": sum(f["deleted"] or 0 for f in files),
            "commits": len(commits),
        },
        "subsystems": sorted({s for c in commits for s in c["subsystems"]}),
    }


# --------------------------------------------------------------- mechanical gate

# Decorative Unicode that marks code and commit messages as machine-written.
# Kept in step with hooks/post_edit_check.py.
BANNED_CHARS = {
    "—": "-- or -", "–": "-", "‘": "'", "’": "'",
    "“": '"', "”": '"', "…": "...", "→": "->",
    "←": "<-", "↔": "<->", "⇒": "=>", "•": "* or -",
    " ": "a normal space",
}

# printf() is a flight-code rule; tests, tools and the simulator are exempt.
PRINTF_EXEMPT = (
    "Tools/", "libraries/SITL/", "libraries/AP_HAL_SITL/",
    "libraries/AP_HAL_Empty/", "libraries/AP_Scripting/examples/",
)


# Paths whose formatting is not the author's to fix: vendored submodules, ST
# CubeMX output, and committed binaries.
VENDORED = ("modules/", "libraries/AP_HAL_ChibiOS/hwdef/STM32CubeConf/",
            "Tools/bootloaders/")
VENDORED_SUFFIXES = (".ioc", ".hex", ".bin", ".ld", ".mk")


def is_vendored(path):
    return path.startswith(VENDORED) or path.endswith(VENDORED_SUFFIXES)


def finding(check, severity, message, **kw):
    f = {"check": check, "severity": severity, "message": message}
    f.update(kw)
    return f


def check_whitespace(scope):
    """git's own trailing-whitespace / space-before-tab detector."""
    proc = subprocess.run(
        ["git", "diff", "--check", scope["rev_range"]],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )
    per_file = {}
    for line in proc.stdout.split("\n"):
        # `git diff --check` prints "path:line: reason" and then echoes the
        # offending source line. Only the first form is a finding; the echoed
        # line is context and must not be reported as one.
        m = re.match(r"^([^:]+):(\d+): ([a-z].*)$", line)
        if m:
            per_file.setdefault(m.group(1), []).append((int(m.group(2)), m.group(3)))
    out = []
    # One finding per file, not per line: a CubeMX export contributes hundreds
    # of identical lines and drowns everything else in the report.
    for path, hits in sorted(per_file.items()):
        lines = sorted(n for n, _ in hits)
        kinds = sorted({k.rstrip(".") for _, k in hits})
        out.append(finding(
            "whitespace", "note" if is_vendored(path) else "must-fix",
            "%d line(s) with %s%s" % (
                len(hits), "/".join(kinds),
                " (vendored/generated file - not yours to reformat)"
                if is_vendored(path) else ""),
            file=path, line=lines[0],
            detail="lines " + ", ".join(str(n) for n in lines[:12])
                   + (" ..." if len(lines) > 12 else ""),
        ))
    return out


def check_non_ascii(scope):
    out = []
    for path, lineno, text in added_lines(scope["rev_range"]):
        if not path.endswith(CXX_SUFFIXES + (".py", ".lua")):
            continue
        hits = sorted({c for c in text if c in BANNED_CHARS})
        if hits:
            repls = ", ".join("'%s' -> %s" % (c, BANNED_CHARS[c]) for c in hits)
            out.append(finding(
                "non-ascii", "must-fix",
                "non-ASCII punctuation in added code: " + repls,
                file=path, line=lineno, detail=text.strip()[:120],
            ))
    return out


BARE_PRINTF = re.compile(r"(?<![\w>.])printf\s*\(")


def check_printf(scope):
    out = []
    for path, lineno, text in added_lines(scope["rev_range"]):
        if not path.endswith((".cpp", ".h", ".hpp", ".cc")):
            continue
        if any(path.startswith(p) for p in PRINTF_EXEMPT) or "/tests/" in path:
            continue
        stripped = text.strip()
        if stripped.startswith(("//", "*", "/*")):
            continue
        # a bare printf(); snprintf() and friends only format into a buffer
        if not BARE_PRINTF.search(stripped):
            continue
        if "console->printf" in stripped or "DEV_PRINTF" in stripped:
            continue
        out.append(finding(
            "printf", "must-fix",
            "printf() in flight code - use gcs().send_text(), or "
            "hal.console->printf() for debug builds",
            file=path, line=lineno, detail=stripped[:120],
        ))
    return out


def check_defensive_init(scope):
    """Added POD member initialisers in headers - a reliable LLM-tell."""
    decl = re.compile(
        r"^\s*(?:static\s+)?(?:const\s+)?"
        r"(?:u?int(?:8|16|32|64)_t|float|double|bool|char|size_t)\s+"
        r"\w+(?:\[\w*\])?\s*(?:=\s*(?:0|0\.0f?|false|nullptr)|\{\s*0?\s*\})\s*;"
    )
    out = []
    for path, lineno, text in added_lines(scope["rev_range"], ["*.h", "*.hpp"]):
        if decl.match(text) and "//" not in text.split(";")[0]:
            out.append(finding(
                "defensive-init", "note",
                "explicit zero-initialiser on a class member; ArduPilot zeroes "
                "BSS, new and calloc, so this is redundant unless it is a stack "
                "local or a non-zero default",
                file=path, line=lineno, detail=text.strip()[:120],
            ))
    return out


def leftover_subjects(c):
    """Lines of a commit body that read as another commit's subject.

    A squash, unlike a fixup, keeps every folded commit's message, so its
    subject turns up in the body as a short line standing alone. On
    2026-10-08 twelve PR branches were pushed with bodies like that, still
    describing abandoned designs, and nothing here looked past the subject.
    """
    allowed = set()
    for f in c["files"]:
        allowed |= acceptable_prefixes(f)
    own = SUBJECT_PREFIX.match(c["subject"])
    if own:
        allowed.add(normalise_prefix(own.group(1)))
    lines = c["body"].split("\n")
    hits = []
    for i in range(1, len(lines)):
        line = lines[i].rstrip()
        if not line or len(line) > 72 or lines[i - 1].strip():
            continue
        if i + 1 < len(lines) and lines[i + 1].strip():
            continue
        if re.match(r"^(fixup|squash|amend)! ", line):
            hits.append(line)
            continue
        m = SUBJECT_PREFIX.match(line)
        if m and not line.endswith((".", ":")) and normalise_prefix(m.group(1)) in allowed:
            hits.append(line)
    return hits


_CI_SUBSYSTEMS = None


def ci_subsystems():
    """CI's own subsystem rules - Tools/scripts/allowed_subsystems.py in the
    checkout under review - or None when the checkout has none.

    check_branch_conventions.py rejects a prefix that file does not allow,
    whatever upstream history says: "scripts:" on Tools/scripts/ passed the
    history test below and still failed CI.
    """
    global _CI_SUBSYSTEMS
    if _CI_SUBSYSTEMS is None:
        _CI_SUBSYSTEMS = False
        path = os.path.join(REPO_ROOT, "Tools", "scripts", "allowed_subsystems.py")
        if os.path.exists(path):
            try:
                spec = importlib.util.spec_from_file_location("ci_allowed_subsystems", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                _CI_SUBSYSTEMS = mod.AllowedSubsystems()
            except Exception:
                _CI_SUBSYSTEMS = False
    return _CI_SUBSYSTEMS or None


def ci_prefix_findings(prefix, files, ref, subject):
    """check_branch_conventions.py's prefix rules: CI allows the prefix, and
    every file the commit touches belongs to it."""
    ci = ci_subsystems()
    owners = {f: ci.subsystems_for_path(f) for f in files}
    # a commit that creates a library may use its name before the list has it
    if prefix not in ci.allowed_subsystems() and not any(prefix in o for o in owners.values()):
        return [finding(
            "commit-prefix", "must-fix",
            "prefix '%s:' is not in CI's allowed list (Tools/scripts/allowed_subsystems.py); "
            "the files touched belong to: %s"
            % (prefix, ", ".join(sorted({s for o in owners.values() for s in o}))),
            commit=ref, detail=subject[:100],
        )]
    out = []
    for f, o in owners.items():
        if not o:
            out.append(finding(
                "commit-prefix", "must-fix",
                "%s maps to no subsystem in CI's allowed_subsystems.py" % f,
                commit=ref, detail=subject[:100],
            ))
        elif prefix not in o:
            out.append(finding(
                "commit-prefix", "must-fix",
                "%s is not part of '%s:' for CI; it belongs to: %s" % (f, prefix, ", ".join(o)),
                commit=ref, detail=subject[:100],
            ))
    return out


def check_commits(scope):
    out = []
    commits = commit_records(scope["rev_range"])
    for c in commits:
        ref = c["short"]
        if len(c["parents"]) > 1:
            out.append(finding(
                "commit-merge", "must-fix",
                "merge commit in the branch - rebase onto %s instead"
                % scope["base_ref"], commit=ref, detail=c["subject"],
            ))
            continue
        if re.match(r"^(fixup|squash|amend)! ", c["subject"]):
            out.append(finding(
                "commit-autosquash", "note",
                "autosquash marker - fold it with an autosquash rebase before pushing",
                commit=ref, detail=c["subject"][:100],
            ))
            continue
        if REVERT_SUBJECT.match(c["subject"]):
            subject_prefix = None
        else:
            subject_prefix = SUBJECT_PREFIX.match(c["subject"])
            if not subject_prefix:
                out.append(finding(
                    "commit-prefix", "must-fix",
                    "commit subject has no subsystem prefix",
                    commit=ref, detail=c["subject"][:100],
                ))
        prefix = subject_prefix.group(1) if subject_prefix else None
        if prefix and ci_subsystems() is not None:
            out.extend(ci_prefix_findings(prefix, c["files"], ref, c["subject"]))
        elif prefix:
            allowed = set()
            for f in c["files"]:
                allowed |= acceptable_prefixes(f)
            if (c["subsystems"] and normalise_prefix(prefix) not in allowed
                    and not any(upstream_uses_prefix(prefix, f, scope["base_ref"])
                                for f in c["files"])):
                out.append(finding(
                    "commit-prefix-mismatch", "should-fix",
                    "prefix '%s:' does not match the files touched (%s), and the "
                    "base branch has no established history of using it there"
                    % (prefix, ", ".join(c["subsystems"])),
                    commit=ref, detail=c["subject"][:100],
                ))
        if len(c["subsystems"]) > 1 and not spans_one_module(
                prefix, c["files"], c["subsystems"]):
            out.append(finding(
                "commit-multi-subsystem", "should-fix",
                "commit touches %d subsystems (%s) - split one commit per module"
                % (len(c["subsystems"]), ", ".join(c["subsystems"])),
                commit=ref, detail=c["subject"][:100],
            ))
        if re.search(
            r"Co-Authored-By\s*:.*(Claude|Anthropic|Grok|xAI|Codex|OpenAI|ChatGPT|"
            r"noreply@anthropic|noreply@openai)", c["body"], re.IGNORECASE
        ) or re.search(
            r"Generated with \[?(Claude|Codex|Grok)", c["body"], re.IGNORECASE
        ) or re.search(
            # Session trailer some assistants append; three VALT commits carried it to a PR
            r"^Claude-Session\s*:|claude\.ai/code/session", c["body"], re.IGNORECASE | re.MULTILINE
        ) or "\U0001f916" in c["body"]:
            out.append(finding(
                "commit-attribution", "must-fix",
                "commit message carries AI attribution - commits must read as "
                "authored by the human contributor",
                commit=ref, detail=c["subject"][:100],
            ))
        hits = sorted({ch for ch in c["body"] if ch in BANNED_CHARS})
        if hits:
            out.append(finding(
                "commit-non-ascii", "should-fix",
                "commit message uses non-ASCII punctuation (%s) - a reviewer "
                "tell for machine-written text" % " ".join(hits),
                commit=ref, detail=c["subject"][:100],
            ))
        leftover = leftover_subjects(c)
        if leftover:
            out.append(finding(
                "commit-squashed-subjects", "should-fix",
                "commit body carries %d line(s) that read as squashed commits' "
                "subjects - rewrite the message to describe the final change"
                % len(leftover), commit=ref, detail=leftover[0][:100],
            ))
        if len(c["subject"]) > 72:
            out.append(finding(
                "commit-subject-length", "note",
                "subject is %d chars; keep it under ~72" % len(c["subject"]),
                commit=ref, detail=c["subject"][:100],
            ))
        body_lines = c["body"].split("\n")[1:]
        long_body = [b for b in body_lines if len(b) > 80 and " " in b]
        if long_body:
            out.append(finding(
                "commit-body-wrap", "note",
                "commit body has %d line(s) over 80 chars; wrap bodies to ~75"
                % len(long_body), commit=ref, detail=long_body[0][:100],
            ))
    return out


_GROUPINFO = re.compile(r"AP_(?:GROUPINFO|SUBGROUPINFO|GROUPINFO_FLAGS)\w*\s*\(\s*\"([^\"]+)\"")


def check_params(scope):
    """New AP_Param entries need a doc block, and names are length-limited."""
    out = []
    touched = {}
    for path, lineno, text in added_lines(scope["rev_range"]):
        if not path.endswith((".cpp", ".h", ".hpp", ".cc")):
            continue
        m = _GROUPINFO.search(text)
        if m:
            touched.setdefault(path, []).append((m.group(1), lineno))
    for path, entries in touched.items():
        full = ""
        abspath = os.path.join(REPO_ROOT, path)
        if os.path.exists(abspath):
            with open(abspath, "r", errors="replace") as fh:
                full = fh.read()
        documented = set(re.findall(r"//\s*@Param(?:\{[^}]*\})?:\s*(\S+)", full))
        for name, lineno in entries:
            if len(name) > 16:
                out.append(finding(
                    "param-name-length", "must-fix",
                    "parameter name '%s' is %d chars; the limit is 16"
                    % (name, len(name)), file=path, line=lineno,
                ))
            if name not in documented:
                out.append(finding(
                    "param-undocumented", "must-fix",
                    "parameter '%s' has no // @Param: documentation block" % name,
                    file=path, line=lineno,
                ))
    # doc blocks missing the mandatory fields
    for path in {f["path"] for f in scope["files"]}:
        if not path.endswith((".cpp", ".h", ".hpp", ".cc")):
            continue
        abspath = os.path.join(REPO_ROOT, path)
        if not os.path.exists(abspath):
            continue
        with open(abspath, "r", errors="replace") as fh:
            lines = fh.read().split("\n")
        new_here = {n for n, _ in touched.get(path, [])}
        for i, line in enumerate(lines):
            m = re.match(r"\s*//\s*@Param(?:\{[^}]*\})?:\s*(\S+)", line)
            if not m or m.group(1) not in new_here:
                continue
            block = []
            j = i + 1
            while j < len(lines) and re.match(r"\s*//\s*@", lines[j]):
                block.append(lines[j])
                j += 1
            text = "\n".join(block)
            for field in ("@DisplayName", "@Description", "@User"):
                if field not in text:
                    out.append(finding(
                        "param-doc-incomplete", "should-fix",
                        "@Param: %s block is missing %s" % (m.group(1), field),
                        file=path, line=i + 1,
                    ))
    return out


def check_new_file_headers(scope):
    out = []
    for f in scope["files"]:
        if f["status"] != "A" or not f["path"].endswith((".cpp", ".h", ".hpp", ".cc")):
            continue
        abspath = os.path.join(REPO_ROOT, f["path"])
        if not os.path.exists(abspath):
            continue
        with open(abspath, "r", errors="replace") as fh:
            head = fh.read(2000)
        # Vendored headers legitimately carry their upstream licence (ST and
        # ChibiOS files are Apache-2.0), so require *a* licence, not GPLv3.
        if not re.search(r"Copyright|Licen[cs]e|SPDX-License-Identifier", head):
            out.append(finding(
                "new-file-license", "should-fix",
                "new source file has no licence or copyright header",
                file=f["path"], line=1,
            ))
    return out


def astyle_scope():
    """The paths CI actually astyle-checks, read from Tools/scripts/run_astyle.py.

    ArduPilot is NOT astyle-clean repo-wide - run_astyle.py names three
    libraries and six files. Running astyle over anything else reports
    reformatting that no reviewer will ask for and no CI job enforces.
    """
    path = os.path.join(REPO_ROOT, "Tools/scripts/run_astyle.py")
    if not os.path.exists(path):
        return None, None
    with open(path, "r", errors="replace") as fh:
        text = fh.read()

    def listed(name):
        m = re.search(name + r"\s*=\s*\[(.*?)\]", text, re.S)
        if not m:
            return []
        return [a or b for a, b in
                re.findall(r"'([^']+)'|\"([^\"]+)\"", m.group(1))]

    return listed("directories_to_check"), listed("files_to_check")


def check_flake8(scope):
    """Changed .py files marked AP_FLAKE8_CLEAN must still pass flake8.

    This is a real CI gate (Tools/scripts/run_flake8.py walks the tree for the
    marker), and it is the cheapest red-CI cause to catch before pushing.
    """
    targets = []
    for f in scope["files"]:
        if f["status"] == "D" or not f["path"].endswith(".py"):
            continue
        abspath = os.path.join(REPO_ROOT, f["path"])
        if not os.path.exists(abspath):
            continue
        with open(abspath, "r", errors="replace") as fh:
            if "AP_FLAKE8_CLEAN" in fh.read():
                targets.append(f["path"])
    if not targets:
        return []
    if not shutil.which("flake8"):
        return [finding(
            "flake8", "note",
            "%d changed file(s) are marked AP_FLAKE8_CLEAN but flake8 is not "
            "installed - CI will still check them" % len(targets))]
    proc = subprocess.run(
        ["flake8"] + targets, capture_output=True, text=True, cwd=REPO_ROOT)
    out = []
    for line in proc.stdout.split("\n"):
        m = re.match(r"^(.+?):(\d+):(\d+): (\S+) (.*)$", line)
        if m:
            out.append(finding(
                "flake8", "must-fix",
                "%s %s" % (m.group(4), m.group(5)),
                file=m.group(1), line=int(m.group(2))))
    if len(out) > 20:
        extra = len(out) - 20
        out = out[:20]
        out.append(finding("flake8", "must-fix",
                           "... and %d more flake8 violation(s)" % extra))
    return out


def check_astyle(scope):
    """Report astyle changes that land on lines this PR added, within CI's scope."""
    if not shutil.which("astyle"):
        return [finding("astyle", "note", "astyle not installed - style check skipped")]
    rc = os.path.join(REPO_ROOT, "Tools/CodeStyle/astylerc")
    if not os.path.exists(rc):
        return [finding("astyle", "note", "Tools/CodeStyle/astylerc not found - skipped")]
    dirs, files = astyle_scope()
    if dirs is None:
        return [finding("astyle", "note",
                        "Tools/scripts/run_astyle.py not found - style check skipped")]
    added = {}
    for path, lineno, _ in added_lines(scope["rev_range"], ["*.cpp", "*.h", "*.hpp", "*.cc"]):
        in_scope = path in files or any(
            path.startswith(d.rstrip("/") + "/") for d in dirs)
        if in_scope:
            added.setdefault(path, set()).add(lineno)
    out = []
    for path, lines in added.items():
        abspath = os.path.join(REPO_ROOT, path)
        if not os.path.exists(abspath):
            continue
        with open(abspath, "r", errors="replace") as fh:
            original = fh.read()
        proc = subprocess.run(
            ["astyle", "--options=" + rc], input=original,
            capture_output=True, text=True, cwd=REPO_ROOT,
        )
        if proc.returncode != 0 or proc.stdout == original:
            continue
        orig_lines = original.split("\n")
        new_lines = proc.stdout.split("\n")
        sm = difflib.SequenceMatcher(None, orig_lines, new_lines, autojunk=False)
        hit = []
        for tag, i1, i2, _, _ in sm.get_opcodes():
            if tag == "equal":
                continue
            for n in range(i1 + 1, max(i2, i1 + 1) + 1):
                if n in lines:
                    hit.append(n)
        if hit:
            out.append(finding(
                "astyle", "should-fix",
                "astyle would reformat %d line(s) this PR added (%s)"
                % (len(hit), ", ".join(str(n) for n in sorted(hit)[:8])),
                file=path, line=sorted(hit)[0],
            ))
    return out


# Agent playbooks, editor backups and captured output are working files. They
# get swept into a commit by a directory-scoped "git add", and once tracked a
# later checkout deletes them from the working tree - so the loss is silent.
STRAY_NAMES = ("CLAUDE.md", "AGENT.md", "GEMINI.md", "AGENTS.md", "GROK_CRSF_MENU.md", "GROK_VEHICLE_CONTROL.md", ".cursorrules")
STRAY_SUFFIXES = (".bak", ".orig", ".rej", ".swp", ".pyc", ".log", ".BFL")
STRAY_DIRS = (".claude/", ".grok/", ".gemini/", "__pycache__/")


def check_stray_files(scope):
    out = []
    for f in scope["files"]:
        if f["status"] != "A":
            continue
        p = f["path"]
        base = p.rsplit("/", 1)[-1]
        why = None
        if base in STRAY_NAMES:
            why = "an agent playbook"
        elif p.endswith(STRAY_SUFFIXES):
            why = "an editor backup or captured output"
        elif any(d in p + "/" for d in STRAY_DIRS):
            why = "agent/tooling state"
        if why:
            out.append(finding(
                "stray-file", "must-fix",
                "commit adds %s (%s); it is a working file, not a "
                "contribution - drop it from the commit and keep it untracked"
                % (p, why),
                file=p, line=1,
            ))
    return out


# Lines worth a reviewer's question, not breaches. Keep a pattern only while it is
# rare: together these fire on about one upstream commit in six.
RULE_QUESTIONS = [
    ("ARCH-24", "a number in a condition - what is its reason?", r"if \(.*[<>]=?\s*-?\d*\.?\d*[1-9]\d*f?\b"),
    ("ARCH-23", "a new parameter - what else could carry the choice?", r"AP_(SUB)?GROUPINFO|GSCALAR\("),
    ("ARCH-9", "can this block the main loop?", r"scheduler->delay|take_blocking"),
    ("ARCH-10", "which values can reach this maths?", r"\b(sqrtf?|logf|log10f|acosf|asinf|powf)\("),
    ("ARCH-12", "is the allocation checked, and its absence handled?", r"NEW_NOTHROW|\bnew \w|\b[mc]alloc\("),
    ("ARCH-17", "vehicle-specific code in a library?", r"APM_BUILD_\w+"),
    ("flight-state flag", "how is it set on each vehicle, and when is it wrong?",
     r"\b(onGround|inFlight|takeOffDetected|land_complete|likely_flying|is_flying|get_time_flying_ms)\b"),
    ("STYLE-4", "a feature macro tested with #ifdef?", r"^\s*#\s*ifn?def|defined\("),
    ("STYLE-5", "does this default: hide a new enum value?", r"^\s*default:"),
    ("STYLE-9", "elapsed time compared by hand?", r"(now|millis\(\)|micros\(\)|_ms|_us)\s*-\s*[\w.\[\]>-]+\s*[<>]"),
    ("LOG-2", "is this text rate-limited, and does it say what to do?", r"GCS_SEND_TEXT|send_text\("),
]


def check_rules(scope):
    hits = {}
    for path, lineno, text in added_lines(scope["rev_range"]):
        if not path.endswith((".cpp", ".h")) or is_vendored(path) or "/tests/" in path:
            continue
        code = re.sub(r'//.*|"[^"]*"', "", text)
        for rule, ask, pattern in RULE_QUESTIONS:
            if rule == "ARCH-17" and not path.startswith("libraries/"):
                continue
            if re.search(pattern, code):
                hits.setdefault((rule, ask), []).append("%s:%d %s" % (path, lineno, text.strip()[:100]))
    return [finding("rules", "note", "%s: %s" % key,
                    detail="\n        ".join(rows[:12] + ["... %d more" % (len(rows) - 12)] * (len(rows) > 12)))
            for key, rows in hits.items()]


def check_size(scope):
    out = []
    t = scope["totals"]
    if t["added"] + t["deleted"] > 1500:
        out.append(finding(
            "diff-size", "note",
            "%d changed lines across %d files - large enough that a reviewer "
            "will ask for it to be split" % (t["added"] + t["deleted"], t["files"]),
        ))
    if scope["dirty"]:
        out.append(finding(
            "uncommitted", "note",
            "%d tracked file(s) have uncommitted changes; they are NOT part of "
            "this review: %s" % (len(scope["dirty"]), ", ".join(scope["dirty"][:5])),
        ))
    return out


CHECKS = {
    "whitespace": check_whitespace,
    "non-ascii": check_non_ascii,
    "printf": check_printf,
    "commits": check_commits,
    "params": check_params,
    "new-file-license": check_new_file_headers,
    "flake8": check_flake8,
    "defensive-init": check_defensive_init,
    "astyle": check_astyle,
    "rules": check_rules,
    "size": check_size,
    "stray-file": check_stray_files,
}

SEVERITY_ORDER = {"must-fix": 0, "should-fix": 1, "note": 2}


def run_checks(scope, skip=()):
    findings = []
    for name, fn in CHECKS.items():
        if name in skip:
            continue
        try:
            findings += fn(scope)
        except Exception as exc:                      # a broken check is a note
            findings.append(finding(
                name, "note", "check failed to run: %s: %s"
                % (type(exc).__name__, exc)))
    findings.sort(key=lambda f: (
        SEVERITY_ORDER.get(f["severity"], 3), f["check"],
        f.get("file") or "", f.get("line") or 0))
    return findings


# ------------------------------------------------------------------ PR thread


def fetch_thread(pr):
    """Return the PR's comments, reviews and review comments, oldest first.

    Every list is paginated: an active PR easily exceeds the 30-item first page
    and the newest items - the ones that answer your last round of findings -
    are exactly the ones that fall off it.
    """
    if not pr:
        return []
    repo = pr.get("repo")
    if not repo:
        out = gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner",
                 check=False)
        repo = out.strip() or "ArduPilot/ardupilot"
    n = pr["number"]
    items = []
    counts = {}

    def collect(path, kind, jq):
        raw = gh("api", "--paginate", path % (repo, n), "--jq", jq)
        counts[kind] = 0
        for line in raw.split("\n"):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            rec["kind"] = kind
            counts[kind] += 1
            items.append(rec)

    collect("repos/%s/issues/%d/comments", "comment",
            '.[] | {when: .created_at, who: .user.login, body: .body}')
    collect("repos/%s/pulls/%d/reviews", "review",
            '.[] | {when: .submitted_at, who: .user.login, state: .state, body: .body}')
    collect("repos/%s/pulls/%d/comments", "review-comment",
            r'.[] | {when: .created_at, who: .user.login, '
            r'where: "\(.path):\(.line)", body: .body}')
    items.sort(key=lambda r: r.get("when") or "")
    return items, counts


# ArduPilot's automated reviewer (tridge's /reviewprs, now ArduPilot/APReview)
# opens every comment with this marker and quotes the head it reviewed. Only
# the AP-Review login's comments are the bot's: the command used to post as
# tridge, and APReview has ignored those since 2026-09-30 - it neither reads
# their findings nor deprecates them, so one can sit undeprecated above a
# current review. It does not delete an older review: it wraps it under a
# leading blockquote, whose wording has changed more than once ("Deprecated",
# "Superseded", a [!NOTE] admonition), so match the shape rather than the
# sentence.
AI_MARKER = "AI-generated"
AI_LOGINS = ("ap-review",)
_AI_SUPERSEDED = re.compile(r"\b(deprecated|superseded)\b", re.I)
# "Reviewed at head `54cd8177fa`", "Re-reviewed at head `X` (previously `Y`)"
# and the older unquoted "head b4e5e1cba9" - the first match is the review's.
_AI_HEAD = re.compile(r"\bhead[^`\n]{0,20}?`?\b(?=[0-9a-f]*\d)([0-9a-f]{7,40})\b", re.I)
# Since 2026-09-28 line 2, under the marker line, is "**Verdict: REQUEST
# CHANGES**" and nothing else; APReview's delivery refuses a review without
# it. ACCEPT and APPROVE are one verdict. A few comments from the two days
# before carry an invisible marker instead. A followup note that only says
# the code moved states no verdict at all, so the newest comment is not
# necessarily the current review. This follows apreview_verdict.py.
_AI_VERDICT_LINE = re.compile(
    r"^\s*\**\s*Verdict\s*:\s*\**\s*(ACCEPT|APPROVE|COMMENT|REQUEST[\s_]+CHANGES)[\s*.]*$",
    re.I)
_AI_VERDICT_MARKER = re.compile(
    r"<!--\s*apreview:[^>]*?\bverdict=(ACCEPT|APPROVE|COMMENT|REQUEST_CHANGES)\b", re.I)
# Older comments APReview did not rewrite - those on PRs closed before the
# backfill - say it in prose, in several phrasings. Shown, marked as a guess.
_AI_VERDICT_PROSE = re.compile(r"\bverdict\b", re.I)
_AI_VERDICT_WORD = re.compile(
    r"^#+\s*\**\s*(APPROVE|COMMENT|REQUEST CHANGES)\b|\*\*(APPROVE|COMMENT|REQUEST CHANGES)\b")
_AI_REPORT = re.compile(r"Full report[^:\n]*:\s*(https?://\S+)")


def ai_review_head(body):
    """The head a bot comment reviewed.

    A superseded comment's banner names the review that replaced it ("see
    the review at head X"), so read the head from the kept original below it.
    """
    start = body.find("<details") if body.lstrip().startswith(">") else -1
    m = _AI_HEAD.search(body, max(start, 0))
    return m.group(1).lower() if m else None


def ai_review_verdict(body):
    """ACCEPT, COMMENT or REQUEST CHANGES as the comment states it, else None."""
    word = None
    for line in body.split("\n")[:5]:
        m = _AI_VERDICT_LINE.match(line)
        if m:
            word = m.group(1)
            break
    else:
        m = _AI_VERDICT_MARKER.search(body)
        word = m.group(1) if m else None
    if not word:
        return None
    word = re.sub(r"[\s_]+", " ", word.upper())
    return "ACCEPT" if word == "APPROVE" else word


def is_ai_comment(r):
    return (r["kind"] == "comment" and AI_MARKER in (r.get("body") or "")
            and (r.get("who") or "").lower() in AI_LOGINS)


def ai_reviews(items):
    """Split the review bot's comments into (current, [the rest]).

    The current review is the newest one not superseded that states a
    verdict; a followup note after it does not replace it.
    """
    bot = [r for r in items if is_ai_comment(r)]

    def superseded(r):
        body = (r.get("body") or "").lstrip()
        return body.startswith(">") and bool(_AI_SUPERSEDED.search(body[:400]))

    live = [r for r in bot if not superseded(r)]
    stated = [r for r in live if ai_review_verdict(r.get("body") or "")]
    current = (stated or live or [None])[-1]
    return current, [r for r in bot if r is not current]


def ai_review_prose_verdict(body):
    line = next((line.strip().lstrip("#").strip() for line in body.split("\n")
                 if _AI_VERDICT_PROSE.search(line) or _AI_VERDICT_WORD.search(line)), None)
    return "%s (read from prose)" % line[:200] if line else None


def ai_review_summary(current, pr):
    body = current.get("body") or ""
    head = ai_review_head(body)
    report = _AI_REPORT.search(body)
    local = git("rev-parse", "HEAD").strip()
    pr_head = pr.get("headRefOid") or ""
    return {
        "who": current.get("who"), "when": current.get("when"),
        "head": head,
        "verdict": ai_review_verdict(body) or ai_review_prose_verdict(body),
        "report": report.group(1) if report else None,
        "pr_head": pr_head[:10], "local_head": local[:10],
        "at_pr_head": bool(head and pr_head.startswith(head)),
        "at_local_head": bool(head and local.startswith(head)),
    }


def print_ai_review(summary, current, earlier):
    print("AI review bot: current review by %s at %s, of head %s"
          % (summary["who"], (summary["when"] or "")[:16].replace("T", " "),
             summary["head"] or "(no head quoted)"))
    if summary["verdict"]:
        print("  verdict:  %s" % summary["verdict"])
    else:
        print("  verdict:  none stated")
    if summary["report"]:
        print("  report:   %s" % summary["report"])
    if summary["at_pr_head"]:
        print("  PR head:  %s - the review is of the PR as it stands" % summary["pr_head"])
    else:
        print("  PR head:  %s - pushed since the review; the bot re-reviews it"
              " on its next pass" % summary["pr_head"])
    if summary["at_local_head"]:
        print("  local:    %s - the code the review read" % summary["local_head"])
    else:
        print("  local:    %s - NOT the code the review read: triage every finding"
              " against this HEAD, not against the review's quotes" % summary["local_head"])
    if earlier:
        print("  earlier:  %d other AI comment(s) - superseded reviews and followup"
              " notes - one line each in the thread below" % len(earlier))
    print("")
    for line in (current.get("body") or "").strip().split("\n"):
        print("    %s" % line)
    print("")


def thread_cmd(args):
    pr = lookup_pr(args.target)
    if not pr:
        print("no open PR for this branch - nothing to read")
        return
    items, counts = fetch_thread(pr)
    current, earlier = ai_reviews(items)
    summary = ai_review_summary(current, pr) if current else None
    if args.json:
        print(json.dumps({"pr": pr["number"], "counts": counts,
                          "ai_review": summary, "ai_superseded": len(earlier),
                          "items": items}, indent=2))
        return
    print("PR #%s %s" % (pr["number"], pr.get("title", "")))
    # Per-source counts, so "nothing to read" is visibly a fetched result
    # rather than a fetch that quietly failed.
    print("fetched: %s" % ", ".join("%d %s" % (v, k) for k, v in counts.items()))
    print("%d thread item(s)\n" % len(items))
    if summary:
        print_ai_review(summary, current, earlier)
    else:
        print("AI review bot: no review on this PR\n")
    for r in items:
        head = "[%s] %s %s" % (r["kind"], (r.get("when") or "")[:19], r.get("who", ""))
        if r.get("state"):
            head += " %s" % r["state"]
        if r.get("where"):
            head += " %s" % r["where"]
        # The bot's reviews run to a hundred lines each, and a PR that has been
        # through a few rounds carries every one of them. Print the current one
        # once, above, and the rest as a line so the humans are not buried.
        if r is current:
            print(head + "  AI review, current - printed in full above\n")
            continue
        if any(r is e for e in earlier):
            body = r.get("body") or ""
            what = ("followup note, no verdict"
                    if (r.get("when") or "") > (current.get("when") or "")
                    and not ai_review_verdict(body) else "superseded")
            print(head + "  AI review, %s (head %s)\n"
                  % (what, ai_review_head(body) or "?"))
            continue
        if AI_MARKER in (r.get("body") or "") and r["kind"] == "comment" \
                and (r.get("who") or "").lower() == "tridge":
            print(head + "  AI review posted as tridge before AP-Review - APReview"
                  " ignores it; triage the current review instead\n")
            continue
        print(head)
        body = (r.get("body") or "").strip()
        for line in body.split("\n"):
            print("    %s" % line)
        print("")


# ------------------------------------------------------------------ goals


# The labels the review bot sweeps. A PR carrying none of them is never reviewed.
AI_REVIEW_LABELS = ("AIReview", "DevCallTopic", "DevCallEU")
# Check conclusions that count as green. CANCELLED, TIMED_OUT and the rest do not.
CI_GREEN = ("SUCCESS", "SKIPPED", "NEUTRAL")
GOALS_FIELDS = ("number,title,url,state,isDraft,labels,mergeable,baseRefName,"
                "headRefName,headRefOid,headRepositoryOwner,headRepository,"
                "statusCheckRollup")


def ci_status(rollup):
    """Sort a PR's status checks into passed, pending and failed.

    CI is green only when every check passed, was skipped or was neutral. A PR
    with no checks at all is "none" rather than green: nothing has said it builds.
    """
    passed, pending, failed = 0, [], []
    for c in rollup or []:
        name = c.get("name") or c.get("context") or "?"
        if c.get("__typename") == "StatusContext":
            state = (c.get("state") or "").upper()
            if state == "SUCCESS":
                passed += 1
            elif state in ("PENDING", "EXPECTED"):
                pending.append(name)
            else:
                failed.append({"name": name, "conclusion": state,
                               "url": c.get("targetUrl")})
        elif (c.get("status") or "").upper() != "COMPLETED":
            pending.append(name)
        elif (c.get("conclusion") or "").upper() in CI_GREEN:
            passed += 1
        else:
            failed.append({"name": name, "conclusion": c.get("conclusion"),
                           "url": c.get("detailsUrl")})
    overall = "fail" if failed else "pending" if pending else "pass" if passed else "none"
    return {"overall": overall, "passed": passed, "pending": pending, "failed": failed}


def local_relation(pr_head):
    """How the checkout's HEAD stands against the PR's head: (relation, ahead, behind).

    "rewritten" is a local rebase or squash of the PR: the branch has diverged
    from the PR head but once pointed at it, which its reflog remembers.
    "diverged" means the PR has commits this branch never had, pushed from
    somewhere else. "unknown" means the PR head is not in this checkout yet.
    """
    head = git("rev-parse", "HEAD").strip()
    if head == pr_head:
        return "same", 0, 0
    if not git_ok("cat-file", "-e", pr_head + "^{commit}"):
        return "unknown", 0, 0
    ahead = int(git("rev-list", "--count", "%s..%s" % (pr_head, head)).strip())
    behind = int(git("rev-list", "--count", "%s..%s" % (head, pr_head)).strip())
    if not behind:
        return "ahead", ahead, 0
    if not ahead:
        return "behind", 0, behind
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    seen = git("reflog", "show", "--format=%H", branch, check=False).split()
    return ("rewritten" if pr_head in seen else "diverged"), ahead, behind


def remote_for(owner, repo):
    """The remote that pushes to github.com/<owner>/<repo>, or None."""
    want = ("%s/%s" % (owner, repo)).lower()
    for line in git("remote", "-v").splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[2] != "(push)":
            continue
        m = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", parts[1])
        if m and m.group(1).lower() == want:
            return parts[0]
    return None


def recorded_review():
    """The last `state save`, or None."""
    try:
        with open(state_path()) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def diff_lines(base, head):
    """(added, deleted) lines between two commits, binaries left out."""
    rows = [row.split("\t") for row in git("diff", "--numstat", base, head).splitlines()]
    return tuple(sum(int(r[i]) for r in rows if r[i] != "-") for i in (0, 1))


def growth(review, head, branch):
    """How far the diff has grown since the branch's first recorded review, as text."""
    if not review or not review.get("first") or review.get("branch") != branch:
        return ""
    try:
        now = diff_lines(resolve_base(review.get("base_ref") or None, refresh=False)[1], head)
    except GitError:
        return ""
    first = review["first"]
    return ("+%d/-%d now, +%d/-%d at the first recorded review (%s), %+d lines net"
            % (now + (first["added"], first["deleted"], first["head"][:10],
                      (now[0] - now[1]) - (first["added"] - first["deleted"]))))


def next_step(g):
    """The one thing a --shepherd round does next, as (action, reason).

    The order matters: nothing is fixed on top of work the user has not
    committed or of commits pushed from elsewhere, local commits are reviewed
    and handed over before anything new is started, and the bot's verdict is
    only acted on when it is about the PR's head.
    """
    pr, local, bot, ci, reviewed = g["pr"], g["local"], g["bot"], g["ci"], g["reviewed"]
    if pr["state"] != "OPEN":
        return "stop", "the PR is %s" % pr["state"].lower()
    if local["dirty"]:
        return "stop", "the checkout has uncommitted changes; a round works on committed code only"
    relation = local["relation"]
    if relation == "unknown":
        return "stop", ("the PR head %s is not in this checkout; fetch it from %s and run goals again"
                        % (pr["head"][:10], pr["remote"] or "the PR's remote"))
    if relation in ("behind", "diverged"):
        if local["branch"] != pr["branch"]:
            return "stop", ("the checkout is on %s, not the PR's branch %s; check the PR out first"
                            % (local["branch"], pr["branch"]))
        return "stop", ("the PR has %d commit(s) this branch never had - pushed from elsewhere;"
                        " bring them in before starting a round" % local["behind"])
    if relation in ("ahead", "rewritten"):
        if not reviewed:
            return "review", "this branch has commits the PR does not, and no review at this head"
        if reviewed["verdict"] == "REQUEST_CHANGES":
            return "fix", "the local review at this head is REQUEST CHANGES"
        return "push", "reviewed at this head (%s, %s)" % (reviewed["depth"], reviewed["verdict"] or "no verdict")
    if pr["mergeable"] == "CONFLICTING":
        return "rebase", "GitHub reports a conflict with %s" % pr["base"]
    if ci["overall"] == "fail":
        return "fix", "CI failed at the PR head"
    if not pr["labelled"]:
        return "label", ("the PR carries none of %s, so the bot will not review it"
                         % ", ".join(AI_REVIEW_LABELS))
    if not bot or not bot["at_pr_head"]:
        return "wait", "the bot has not reviewed the PR head yet"
    if bot["verdict"] == "COMMENT":
        return "triage", "the bot's review is COMMENT: done if only low-priority findings are left, else fix"
    if bot["verdict"] != "ACCEPT":
        return "fix", "the bot's review of the PR head is %s" % (bot["verdict"] or "without a verdict")
    if ci["overall"] == "none":
        return "wait", "no CI check has reported at the PR head yet"
    if ci["overall"] != "pass":
        return "wait", "CI is %s at the PR head" % ci["overall"]
    return "done", "ACCEPT and green CI at the PR head"


def goals_cmd(args):
    pr = lookup_pr(args.target)
    if not pr:
        sys.exit("no open PR for this branch - --shepherd works on a pushed PR")
    view = ["pr", "view", str(pr["number"]), "--json", GOALS_FIELDS]
    if pr.get("repo"):
        view += ["--repo", pr["repo"]]
    info = json.loads(gh(*view))
    items, _ = fetch_thread(pr)
    current, _ = ai_reviews(items)
    pr_head = info["headRefOid"]
    head = git("rev-parse", "HEAD").strip()
    relation, ahead, behind = local_relation(pr_head)
    labels = [lab.get("name", "") for lab in info.get("labels") or []]
    wanted = {name.lower() for name in AI_REVIEW_LABELS}
    review = recorded_review()
    verdict = re.sub(r"[\s_]+", "_", ((review or {}).get("verdict") or "").upper())
    g = {
        "pr": {
            "number": info["number"], "title": info.get("title", ""), "url": info.get("url"),
            "state": info.get("state", ""), "draft": info.get("isDraft", False),
            "labels": labels, "labelled": any(lab.lower() in wanted for lab in labels),
            "mergeable": info.get("mergeable", ""), "base": info.get("baseRefName", ""),
            "branch": info.get("headRefName", ""), "head": pr_head,
            "remote": remote_for((info.get("headRepositoryOwner") or {}).get("login", ""),
                                 (info.get("headRepository") or {}).get("name", "")),
        },
        "local": {
            "head": head, "branch": git("rev-parse", "--abbrev-ref", "HEAD").strip(),
            "relation": relation, "ahead": ahead, "behind": behind,
            "dirty": bool(git("status", "--porcelain", "--untracked-files=no").strip()),
        },
        "bot": ai_review_summary(current, info) if current else None,
        # Every review the bot has posted that states a verdict, oldest first:
        # a verdict that does not move over several rounds is not converging.
        "bot_rounds": [
            {"head": ai_review_head(r.get("body") or ""),
             "verdict": ai_review_verdict(r.get("body") or "")}
            for r in items if is_ai_comment(r) and ai_review_verdict(r.get("body") or "")
        ],
        "ci": ci_status(info.get("statusCheckRollup")),
        "reviewed": ({"verdict": verdict, "depth": review.get("depth", "full")}
                     if review and review.get("head") == head else None),
        "growth": growth(review, head, git("rev-parse", "--abbrev-ref", "HEAD").strip()),
    }
    action, reason = next_step(g)
    g["next"] = {"action": action, "reason": reason}
    if args.json:
        print(json.dumps(g, indent=2))
        return
    p, loc, bot, ci = g["pr"], g["local"], g["bot"], g["ci"]
    print("PR #%s %s" % (p["number"], p["title"]))
    draft = ", draft" if p["draft"] else ""
    print("  %s%s, labels: %s" % (p["state"].lower(), draft, ", ".join(labels) or "none"))
    remote = p["remote"] or "(none pushes there)"
    print("  branch %s, remote %s, base %s" % (p["branch"], remote, p["base"]))
    print("  PR head  %s" % pr_head)
    where = {"same": "the PR head", "ahead": "%d commit(s) ahead of the PR" % ahead,
             "behind": "%d commit(s) behind the PR" % behind,
             "rewritten": "a local rewrite of the PR (%d ahead, %d behind)" % (ahead, behind),
             "diverged": "diverged from the PR (%d ahead, %d behind)" % (ahead, behind),
             "unknown": "unknown - the PR head is not in this checkout"}[relation]
    tree = "uncommitted changes" if loc["dirty"] else "tree clean"
    print("  local    %s  %s; %s" % (head, where, tree))
    print("goals:")
    if not bot:
        print("  bot       no review yet")
    else:
        at = " (the PR head)" if bot["at_pr_head"] else " (not the PR head)"
        print("  bot       %s at %s%s" % (bot["verdict"] or "no verdict", bot["head"] or "?", at))
        if bot["report"]:
            print("            %s" % bot["report"])
    line = "  ci        %s - %d passed" % (ci["overall"], ci["passed"])
    if ci["pending"]:
        line += ", %d pending" % len(ci["pending"])
    if ci["failed"]:
        line += ", %d failed: %s" % (len(ci["failed"]),
                                     ", ".join(f["name"] for f in ci["failed"][:8]))
        if len(ci["failed"]) > 8:
            line += ", ..."
    print(line)
    print("  merge     %s" % (p["mergeable"] or "unknown"))
    if g["reviewed"]:
        print("  local     %s review at this head: %s"
              % (g["reviewed"]["depth"], g["reviewed"]["verdict"] or "no verdict"))
    elif review:
        print("  local     last review was at %s, not this head"
              % review.get("head_short", "?"))
    else:
        print("  local     no review recorded")
    if g["bot_rounds"]:
        print("bot rounds: %d - %s" % (len(g["bot_rounds"]), ", ".join(
            "%s %s" % ((r["head"] or "?")[:10], r["verdict"]) for r in g["bot_rounds"])))
    if g["growth"]:
        print("growth:     %s" % g["growth"])
    print("next: %s - %s" % (action, reason))


# ----------------------------------------------------------------- flash review
def elf_sections(elf):
    """(flash, ram) bytes: text and data are stored in flash, data and bss take RAM."""
    out = subprocess.run(["arm-none-eabi-size", elf], capture_output=True, text=True, check=True).stdout
    text, data, bss = (int(v) for v in out.splitlines()[1].split()[:3])
    return text + data, data + bss


def elf_symbols(elf):
    """{name: bytes in flash}, with a function's compiler-made clones added together."""
    out = subprocess.run(["arm-none-eabi-nm", "-S", "-C", elf], capture_output=True, text=True, check=True).stdout
    sizes = {}
    for line in out.splitlines():
        m = re.match(r"[0-9a-f]+ ([0-9a-f]+) ([a-zA-Z]) (.+)", line)
        if m and m.group(2) not in "bB":
            name = re.sub(r" \[clone [^]]*\]|\.(constprop|part|isra|cold)(\.\d+)?", "", m.group(3))
            sizes[name] = sizes.get(name, 0) + int(m.group(1), 16)
    return sizes


def flash_cmd(args):
    try:
        (flash0, ram0), (flash1, ram1) = elf_sections(args.base_elf), elf_sections(args.head_elf)
        before, after = elf_symbols(args.base_elf), elf_symbols(args.head_elf)
    except FileNotFoundError:
        sys.exit("arm-none-eabi-size and arm-none-eabi-nm are needed, from the ArduPilot toolchain")
    except subprocess.CalledProcessError as e:
        sys.exit(e.stderr.strip())
    print("flash %+d bytes (%d -> %d)" % (flash1 - flash0, flash0, flash1))
    print("ram   %+d bytes (%d -> %d), heap not counted" % (ram1 - ram0, ram0, ram1))
    moved = [(after.get(n, 0) - before.get(n, 0), n) for n in set(before) | set(after)]
    moved = sorted((m for m in moved if m[0]), key=lambda m: (-abs(m[0]), m[1]))
    for delta, name in moved[:args.top]:
        kind = "new" if name not in before else "gone" if name not in after else ""
        print("  %+7d  %-4s %s" % (delta, kind, name))
    if len(moved) > args.top:
        print("  %+7d       %d smaller changes" % (sum(d for d, _ in moved[args.top:]), len(moved) - args.top))


# ------------------------------------------------------------------ codex pool


def pool_paths(directory):
    return (
        os.path.join(directory, "tasks"),
        os.path.join(directory, "logs"),
        os.path.join(directory, "POOL_DONE"),
        os.path.join(directory, "summary.json"),
    )


def pool_tasks(tasks_dir):
    if not os.path.isdir(tasks_dir):
        return []
    return sorted(
        f[:-5] for f in os.listdir(tasks_dir) if f.endswith(".task")
    )


def session_members(sid):
    """Live PIDs in session sid, from /proc; empty where there is no /proc."""
    pids = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return pids
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % entry) as fh:
                stat = fh.read()
        except OSError:
            continue
        # state is the first field after the ")" closing comm; session the fourth
        fields = stat[stat.rfind(")") + 2:].split()
        if len(fields) > 3 and fields[0] != "Z" and int(fields[3]) == sid:
            pids.append(int(entry))
    return pids


def reap_session(sid, grace=5.0):
    """Kill everything left in a codex run's session; return how many there were.

    Our timeout kills codex itself, and what codex started is left to codex to
    clean up. APReview has seen that fail - an orphaned git storm ran on for
    45 minutes after its pool reported done. 0.153.4 under the read-only
    sandbox does clean up, so this is a backstop, and the log says when it
    fires. The session catches a command that moved to a group of its own.
    """
    left = session_members(sid)
    found = len(left)
    if not left:
        try:
            os.killpg(sid, signal.SIGKILL)   # no /proc: the group is the best we have
        except (ProcessLookupError, PermissionError):
            pass
        return 0
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in left:
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        deadline = time.time() + grace
        while left and time.time() < deadline:
            time.sleep(0.2)
            left = session_members(sid)
        if not left:
            break
    return found


def run_one(name, tasks_dir, logs_dir, timeout, sandbox):
    with open(os.path.join(tasks_dir, name + ".task"), "r") as fh:
        prompt = fh.read()
    log = os.path.join(logs_dir, name + ".log")
    started = time.time()
    cmd = ["codex", "exec", "--skip-git-repo-check"]
    if sandbox:
        cmd += ["--sandbox", sandbox]
    cmd.append(prompt)
    leftover = 0
    with open(log, "w") as out, open(os.devnull, "r") as devnull:
        try:
            # Its own session, so everything it starts can be found afterwards.
            proc = subprocess.Popen(
                cmd, stdin=devnull, stdout=out, stderr=subprocess.STDOUT,
                cwd=REPO_ROOT, start_new_session=True,
            )
        except FileNotFoundError:
            out.write("[pr_review] codex CLI not found on PATH\n")
            proc = None
            rc = 127
        if proc:
            try:
                rc = proc.wait(timeout=timeout)
                leftover = reap_session(proc.pid)
                if leftover:
                    out.flush()
                    out.write("\n[pr_review] codex exited leaving %d process(es)"
                              " running; killed them\n" % leftover)
            except subprocess.TimeoutExpired:
                reap_session(proc.pid)
                proc.wait()
                out.flush()
                out.write("\n[pr_review] TIMEOUT after %ds\n" % timeout)
                rc = 124
    return {
        "task": name, "rc": rc,
        "seconds": round(time.time() - started, 1),
        "bytes": os.path.getsize(log) if os.path.exists(log) else 0,
        "leftover": leftover,
    }


def pool_run(args):
    tasks_dir, logs_dir, done, summary = pool_paths(args.dir)
    names = pool_tasks(tasks_dir)
    if not names:
        sys.exit("error: no *.task files in %s" % tasks_dir)
    os.makedirs(logs_dir, exist_ok=True)
    if args.retry:
        names = [
            n for n in names
            if not os.path.exists(os.path.join(logs_dir, n + ".log"))
            or os.path.getsize(os.path.join(logs_dir, n + ".log")) == 0
        ]
        if not names:
            print("nothing to retry - every task has a non-empty log")
            return
    if os.path.exists(done):
        os.remove(done)

    if not args.foreground:
        # Detach so the pool outlives the tool call that started it. The
        # sentinel file, not the process table, is the completion signal.
        if os.fork() != 0:
            print("pool started: %d task(s), %d at a time, sandbox %s, dir=%s"
                  % (len(names), args.jobs, args.sandbox or "codex default", args.dir))
            print("poll with: pr_review.py codex status --dir %s" % args.dir)
            return
        os.setsid()
        if os.fork() != 0:
            os._exit(0)
        fd = os.open(os.devnull, os.O_RDWR)
        for target in (0, 1, 2):
            os.dup2(fd, target)

    from concurrent.futures import ThreadPoolExecutor
    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [
            pool.submit(run_one, n, tasks_dir, logs_dir, args.timeout, args.sandbox)
            for n in names
        ]
        for fut in futures:
            results.append(fut.result())
    with open(summary, "w") as fh:
        json.dump({"tasks": results, "finished": int(time.time())}, fh, indent=2)
    with open(done, "w") as fh:
        fh.write("%d\n" % len(results))
    if args.foreground:
        print(json.dumps({"tasks": results}, indent=2))
    else:
        os._exit(0)


def pool_status(args):
    tasks_dir, logs_dir, done, summary = pool_paths(args.dir)
    names = pool_tasks(tasks_dir)
    rows = []
    for n in names:
        log = os.path.join(logs_dir, n + ".log")
        size = os.path.getsize(log) if os.path.exists(log) else 0
        if not os.path.exists(log):
            state = "pending"
        elif os.path.exists(done):
            state = "done" if size else "EMPTY"
        else:
            state = "running" if size == 0 else "writing"
        rows.append({"task": n, "state": state, "bytes": size, "log": log})
    finished = os.path.exists(done)
    if finished:
        for r in rows:
            if r["state"] in ("running", "writing", "pending"):
                r["state"] = "done" if r["bytes"] else "EMPTY"
    detail = {}
    if os.path.exists(summary):
        with open(summary) as fh:
            detail = {t["task"]: t for t in json.load(fh).get("tasks", [])}
    for r in rows:
        if r["task"] in detail:
            r["rc"] = detail[r["task"]]["rc"]
            r["seconds"] = detail[r["task"]]["seconds"]
    bad = [r for r in rows if r["state"] == "EMPTY" or r.get("rc") not in (None, 0)]
    if args.json:
        print(json.dumps({"finished": finished, "tasks": rows, "failed": len(bad)},
                         indent=2))
    else:
        for r in rows:
            extra = ""
            if "rc" in r:
                extra = "  rc=%s  %ss" % (r["rc"], r["seconds"])
            print("%-28s %-8s %8d bytes%s" % (r["task"], r["state"], r["bytes"], extra))
        print("---")
        print("pool %s; %d/%d task(s) produced output%s"
              % ("finished" if finished else "still running",
                 len([r for r in rows if r["bytes"]]), len(rows),
                 ", %d FAILED" % len(bad) if bad else ""))
    if not finished:
        sys.exit(3)
    sys.exit(4 if bad else 0)


# ------------------------------------------------------------------ state file


def _git_common_file(name):
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        capture_output=True, text=True, cwd=REPO_ROOT,
    ).stdout.strip() or ".git"
    if not os.path.isabs(common):
        common = os.path.join(REPO_ROOT, common)
    return os.path.join(common, name)


def state_path():
    return _git_common_file("pr-review-state.json")


def evidence_path():
    return _git_common_file("pr-review-evidence.json")


def evidence_read():
    path = evidence_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path) as fh:
            return json.load(fh)
    except (ValueError, OSError):
        return None


def evidence_summary():
    """One line for print_scope: what measured record this checkout knows about."""
    blob = evidence_read()
    if blob is None:
        return "not recorded - ask the user once, then `evidence set` or `evidence none`"
    if blob.get("none"):
        return "none (user has no separate analysis record)"
    return ", ".join(blob.get("paths") or []) or "recorded but empty"


def evidence_cmd(args):
    path = evidence_path()
    if args.action == "clear":
        if os.path.exists(path):
            os.remove(path)
        print("cleared %s" % path)
        return
    if args.action == "show":
        blob = evidence_read()
        if blob is None:
            print("no evidence sources recorded for this checkout")
            print("ask the user once whether they keep analysis or measured data for"
                  " this work, then record the answer - including a plain no")
            sys.exit(1)
        if blob.get("none"):
            print("none - the user has no separate analysis record (asked %s)"
                  % time.strftime("%Y-%m-%d", time.localtime(blob.get("when", 0))))
        else:
            print("evidence sources (read before the diff, outranks source reasoning):")
            for item in blob.get("paths") or []:
                print("  %s" % item)
        if blob.get("note"):
            print("note: %s" % blob["note"])
        return
    blob = {"when": int(time.time()), "note": args.note,
            "none": args.action == "none",
            "paths": [] if args.action == "none" else args.paths}
    with open(path, "w") as fh:
        json.dump(blob, fh, indent=2)
    print("recorded in %s" % path)


def state_cmd(args):
    path = state_path()
    if args.action == "show":
        if not os.path.exists(path):
            print("no recorded review")
            sys.exit(1)
        print(open(path).read())
        return
    if args.action == "clear":
        if os.path.exists(path):
            os.remove(path)
        print("cleared %s" % path)
        return
    head = git("rev-parse", "HEAD").strip()
    if args.action == "save":
        # The merge-base is what lets a later diff tell the branch's own
        # change apart from what a rebase brought in underneath it.
        try:
            base_ref, merge_base = resolve_base(args.base or None, refresh=False)
        except GitError:
            base_ref, merge_base = args.base or "", ""
        blob = {
            "head": head, "head_short": head[:10],
            "branch": git("rev-parse", "--abbrev-ref", "HEAD").strip(),
            "verdict": args.verdict, "findings": args.findings,
            "depth": args.depth,
            "base_ref": base_ref, "merge_base": merge_base,
            "when": int(time.time()),
        }
        # The first review of this branch is what later rounds' growth is measured from.
        previous = recorded_review() or {}
        if previous.get("branch") == blob["branch"] and previous.get("first"):
            blob["first"] = previous["first"]
        elif merge_base:
            added, deleted = diff_lines(merge_base, head)
            blob["first"] = {"head": head, "added": added, "deleted": deleted}
        with open(path, "w") as fh:
            json.dump(blob, fh, indent=2)
        print("recorded %s review of %s at %s (base %s)"
              % (args.depth, blob["branch"], blob["head_short"], base_ref))
        grown = growth(blob, head, blob["branch"])
        if grown:
            print("growth: %s" % grown)
        return
    # diff: what changed since the recorded review
    if not os.path.exists(path):
        print("no recorded review - review everything")
        sys.exit(1)
    with open(path) as fh:
        blob = json.load(fh)
    if blob["head"] == head:
        print("unchanged since the recorded %s review at %s (verdict: %s)"
              % (blob.get("depth", "full"), blob["head_short"], blob.get("verdict")))
        sys.exit(0)
    # One state file per checkout, not per branch.
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    if blob.get("branch") and blob["branch"] != branch:
        print("WARNING: the recorded review was of branch %s, not %s - what"
              " follows compares two different branches\n" % (blob["branch"], branch))
    if not git_ok("rev-parse", "--verify", "--quiet", blob["head"] + "^{commit}"):
        print("recorded head %s is gone (rebased?) - re-review everything"
              % blob["head_short"])
        sys.exit(2)
    try:
        base_ref, new_mb = resolve_base(args.base or blob.get("base_ref") or None,
                                        refresh=False)
        old_mb = (blob.get("merge_base")
                  or git("merge-base", base_ref, blob["head"]).strip())
    except GitError:
        base_ref = old_mb = new_mb = None   # no base to separate them by
    if old_mb == new_mb:
        print("head moved %s -> %s since the last review, on the same base;"
              " changed since then:" % (blob["head_short"], head[:10]))
        print(git("diff", "--stat", blob["head"], head).rstrip())
        sys.exit(2)
    # The branch was rebased onto a newer base. A plain diff between the two
    # heads would now carry everything the base gained in between, so compare
    # the branch's own patch at each head instead.
    print("head moved %s -> %s and the base moved under it (%s merge-base %s -> %s)"
          % (blob["head_short"], head[:10], base_ref, old_mb[:10], new_mb[:10]))
    delta = patch_delta(old_mb, blob["head"], new_mb, head)
    changed = {p: why for p, why in delta.items() if why != "unchanged"}
    print("comparing the branch's own patch at each head, over %d file(s):"
          % len(delta))
    for p, why in sorted(changed.items()):
        print("  %-26s %s" % (why, p))
    print("  %-26s %d file(s)" % ("unchanged", len(delta) - len(changed)))
    if not changed:
        print("rebase only: the patch is the same apart from line offsets."
              " Nothing to re-review, but rebuild and rerun the tests - the"
              " code around it moved.")
        sys.exit(0)
    if any("binary" in why for why in changed.values()):
        print("  (range-diff shows a binary as unchanged whatever its content;"
              " the blob check above is the one to trust for those)")
    print("")
    print("what moved, commit by commit (git range-diff):")
    print(git("range-diff", "--no-color", "%s..%s" % (old_mb, blob["head"]),
              "%s..%s" % (new_mb, head)).rstrip())
    sys.exit(2)


def patch_by_file(base, head, paths):
    """{path: patch text} for base..head, without what a rebase alone moves.

    Hunk offsets and the index line change whenever the base edits the same
    file above the hunk, while the author's content stays byte-identical.
    """
    out = {}
    current = None
    raw = git("diff", "--no-color", "--no-ext-diff", "--no-renames", base, head,
              "--", *paths)
    for line in raw.split("\n"):
        if line.startswith("diff --git "):
            current = line.split(" b/", 1)[-1]
            out[current] = []
        elif current is None or line.startswith("index "):
            continue
        elif line.startswith("@@"):
            out[current].append("@@")
        else:
            out[current].append(line)
    return {p: "\n".join(lines) for p, lines in out.items()}


def blob_id(rev, path):
    return git("rev-parse", "--quiet", "--verify", "%s:%s" % (rev, path),
               check=False).strip() or None


def patch_delta(old_mb, old_head, new_mb, new_head):
    """Classify every file the branch touches at either head.

    Normalising the text is what makes a rebase read as no change, and it is
    also what hides a binary: git prints "Binary files differ" with no
    content, so once the index line is gone a regenerated .hex looks the same.
    Binaries are compared by blob instead.
    """
    def files(base, tip):
        return {f for f in git("diff", "--name-only", "--no-renames", base, tip)
                .split("\n") if f.strip()}

    before, after = files(old_mb, old_head), files(new_mb, new_head)
    paths = sorted(before | after)
    old_p = patch_by_file(old_mb, old_head, paths) if paths else {}
    new_p = patch_by_file(new_mb, new_head, paths) if paths else {}
    binary = set()
    for base, tip in ((old_mb, old_head), (new_mb, new_head)):
        for line in git("diff", "--numstat", "--no-renames", base, tip).split("\n"):
            bits = line.split("\t")
            if len(bits) == 3 and bits[0] == "-":
                binary.add(bits[2])
    delta = {}
    for p in paths:
        if p not in before:
            delta[p] = "added to the branch"
        elif p not in after:
            delta[p] = "dropped from the branch"
        elif p in binary:
            if blob_id(old_head, p) == blob_id(new_head, p):
                delta[p] = "unchanged"
            elif blob_id(old_mb, p) == blob_id(new_mb, p):
                delta[p] = "changed (binary)"
            else:
                # The base moved this file too, so the new blob may be the
                # rebase rather than the author. Re-reviewing costs less than
                # missing it.
                delta[p] = "changed (binary, base moved)"
        else:
            delta[p] = "unchanged" if old_p.get(p) == new_p.get(p) else "changed"
    return delta


# ----------------------------------------------------------------- presentation


def print_scope(scope):
    pr = scope["pr"]
    for w in scope.get("warnings", []):
        print("WARNING:  %s" % w)
        print("")
    print("branch:   %s @ %s" % (scope["branch"], scope["head_short"]))
    print("base:     %s (merge-base %s)" % (scope["base_ref"], scope["merge_base"][:10]))
    if pr:
        print("PR:       #%s %s [%s%s]" % (
            pr.get("number"), pr.get("title", ""), pr.get("state", ""),
            ", draft" if pr.get("isDraft") else ""))
        print("          %s" % pr.get("url", ""))
    else:
        print("PR:       none open for this branch (pre-submission review)")
    t = scope["totals"]
    print("diff:     %d commit(s), %d file(s), +%d/-%d"
          % (t["commits"], t["files"], t["added"], t["deleted"]))
    print("subsystems: %s" % (", ".join(scope["subsystems"]) or "-"))
    print("evidence: %s" % evidence_summary())
    if scope["dirty"]:
        print("dirty:    %d uncommitted tracked file(s) - excluded from the review"
              % len(scope["dirty"]))
    print("")
    for c in scope["commits"]:
        print("  %s  %s" % (c["short"], c["subject"][:88]))
    print("")
    for f in scope["files"]:
        print("  %s  +%-5s -%-5s %s" % (
            f["status"], f["added"], f["deleted"], f["path"]))


def print_findings(findings):
    if not findings:
        print("mechanical gate: clean")
        return
    counts = {}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    print("mechanical gate: %s" % ", ".join(
        "%d %s" % (counts[s], s) for s in ("must-fix", "should-fix", "note")
        if s in counts))
    print("")
    current = None
    for f in findings:
        if f["severity"] != current:
            current = f["severity"]
            print("== %s ==" % current.upper())
        where = f.get("file", "")
        if where and f.get("line"):
            where += ":%d" % f["line"]
        if f.get("commit"):
            where = "commit %s" % f["commit"]
        print("  [%s] %s%s" % (f["check"], where + " - " if where else "", f["message"]))
        if f.get("detail"):
            print("        %s" % f["detail"])


# ------------------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("scope", "checks"):
        p = sub.add_parser(name)
        p.add_argument("target", nargs="?", help="PR number/URL (default: current branch)")
        p.add_argument("--base", help="base ref to diff against")
        p.add_argument("--pr", action="store_true", help="force a gh PR lookup")
        p.add_argument("--json", action="store_true")
        # Skill-level flags: the SKILL.md passes $ARGUMENTS through verbatim, so
        # these have to be accepted and ignored here rather than crashing the
        # first command of the pipeline.
        p.add_argument("--fix", action="store_true",
                       help=argparse.SUPPRESS)
        p.add_argument("--no-codex", dest="no_codex", action="store_true",
                       help=argparse.SUPPRESS)
        p.add_argument("--quick", action="store_true", help=argparse.SUPPRESS)
        p.add_argument("--shepherd", action="store_true", help=argparse.SUPPRESS)
        if name == "checks":
            p.add_argument("--skip", default="", help="comma-separated checks to skip")

    t = sub.add_parser("thread")
    t.add_argument("target", nargs="?")
    t.add_argument("--json", action="store_true")

    g = sub.add_parser("goals")
    g.add_argument("target", nargs="?", help="PR number/URL (default: current branch)")
    g.add_argument("--json", action="store_true")

    fl = sub.add_parser("flash")
    fl.add_argument("base_elf", help="ELF built at the merge-base")
    fl.add_argument("head_elf", help="ELF built at HEAD, for the same board and vehicle")
    fl.add_argument("--top", type=int, default=25, help="symbols to list")

    c = sub.add_parser("codex")
    csub = c.add_subparsers(dest="action", required=True)
    cr = csub.add_parser("run")
    cr.add_argument("--dir", required=True, help="pool directory holding tasks/")
    cr.add_argument("--jobs", type=int, default=4)
    cr.add_argument("--timeout", type=int, default=900)
    cr.add_argument("--retry", action="store_true", help="only re-run empty/missing logs")
    # codex exec runs a trusted project workspace-write by default, and the
    # pool's working directory is the user's own checkout. A reviewer has no
    # business writing to it; one that needs to build gets its own worktree.
    cr.add_argument("--sandbox", default="read-only",
                    choices=["read-only", "workspace-write"],
                    help="codex sandbox for every task (default: read-only)")
    cr.add_argument("--foreground", action="store_true")
    cs = csub.add_parser("status")
    cs.add_argument("--dir", required=True)
    cs.add_argument("--json", action="store_true")

    e = sub.add_parser("evidence")
    esub = e.add_subparsers(dest="action", required=True)
    eset = esub.add_parser("set")
    eset.add_argument("paths", nargs="+",
                      help="where the measured record for this work lives")
    eset.add_argument("--note", default="")
    enone = esub.add_parser("none")
    enone.add_argument("--note", default="")
    esub.add_parser("show")
    esub.add_parser("clear")

    s = sub.add_parser("state")
    s.add_argument("action", choices=["save", "show", "diff", "clear"])
    s.add_argument("--verdict", default="")
    s.add_argument("--findings", type=int, default=0)
    s.add_argument("--depth", choices=["full", "quick"], default="full",
                   help="full: the whole pipeline; quick: gate, thread and one cold read of the new commits")
    s.add_argument("--base", default="")

    args = ap.parse_args()

    if args.cmd == "codex":
        return pool_run(args) if args.action == "run" else pool_status(args)
    if args.cmd == "evidence":
        return evidence_cmd(args)
    if args.cmd == "state":
        return state_cmd(args)
    if args.cmd == "thread":
        return thread_cmd(args)
    if args.cmd == "flash":
        return flash_cmd(args)
    if args.cmd == "goals":
        return goals_cmd(args)

    scope = build_scope(args)
    if args.cmd == "scope":
        print(json.dumps(scope, indent=2)) if args.json else print_scope(scope)
        return
    findings = run_checks(scope, skip=[s for s in args.skip.split(",") if s])
    if args.json:
        print(json.dumps({"scope": {k: scope[k] for k in
                                    ("branch", "head_short", "base_ref", "totals",
                                     "warnings")},
                          "findings": findings}, indent=2))
    else:
        print_scope(scope)
        print("")
        print_findings(findings)
    if any(f["severity"] == "must-fix" for f in findings):
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except GitError as exc:
        sys.exit("error: %s" % exc)
    except BrokenPipeError:
        pass
