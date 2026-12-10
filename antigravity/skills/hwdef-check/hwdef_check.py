#!/usr/bin/env python3
"""ArduPilot hwdef PR check helper for Antigravity.

Run from the root of an ArduPilot checkout that has the PR branch checked out
(typically a `git worktree` populated via `gh pr checkout`).

The helper performs the deterministic portion of an hwdef PR review and emits
a markdown report. The /hwdef-check skill is responsible for the heavy
configure step, layering the playbook-driven judgment checks on top, and
posting the final comment.

Usage:
    python3 hwdef_check.py detect  [--base BASE]
    python3 hwdef_check.py files   <Board>
    python3 hwdef_check.py boardid <Board>
    python3 hwdef_check.py hwdef   <Board>
    python3 hwdef_check.py dma     <Board>
    python3 hwdef_check.py commits [--base BASE] [--board BOARD]
    python3 hwdef_check.py all     [--base BASE] [--skip-configure]

`all` runs the full sequence: detect new board(s), check files / board id /
hwdef.dat patterns / commit structure, run ./waf configure, then parse the
generated hwdef.h for DMA allocations. Use `--skip-configure` when the caller
has already run waf separately.

Defaults: --base origin/master (ArduPilot uses master, not main).
Markdown is written to stdout. Exit status is non-zero only on internal
errors (missing files, bad arguments) — finding review issues is not an error.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HWDEF_DIR = Path("libraries/AP_HAL_ChibiOS/hwdef")
BOARD_TYPES = Path("Tools/AP_Bootloader/board_types.txt")
BOOTLOADER_DIR = Path("Tools/bootloaders")
STATE_FILE = Path(".git/hwdef-check-state.json")

REQUIRED_COMMIT_PREFIXES = ("AP_Bootloader", "bootloaders", "hwdef")

# Defines that should NOT appear in hwdef.dat because they only restate the
# default. From .agents/references/hwdef.md section 7.7. Each entry maps
# the define name to the value that matches the default (or None for "any
# value is redundant — codebase doesn't consume the symbol").
REDUNDANT_DEFINES = {
    "HAL_HAVE_SAFETY_SWITCH": ("0",  "Already the default when no HAL_GPIO_PIN_SAFETY_IN is defined"),
    "HAL_WITH_RTC_SRAM":      (None, "Not consumed by the codebase"),
    # HAL_WITH_DSP defaults enabled on boards >1MB flash (H7, F7). Setting it
    # to TRUE / 1 / enabled on those boards is redundant; setting FALSE is
    # the legitimate non-default case.
    "HAL_WITH_DSP":           ("TRUE", "Defaults enabled on boards >1MB flash (H7, F7); only set to disable"),
}

# 32-bit timers usable for the system tick. From .agents/references/hwdef.md section 7.2.
VALID_SYSTEM_TIMERS = {"2", "5", "TIM2", "TIM5"}

# Invensensev3 IMUs whose FIFO supports high-resolution samples, and the bit
# depth the driver gets from them. Keep in sync with the switch in
# AP_InertialSensor_Invensensev3.cpp (search HAL_INS_HIGHRES_SAMPLE). Chips
# absent from this map (ICM40609, ICM42605, ICM40605) have no hi-res FIFO;
# ICM42670 has one but the driver marks it "not working" and skips it.
HIGHRES_CAPABLE_IMUS = {
    "icm42688": "19-bit",
    "iim42652": "19-bit",
    "iim42653": "19-bit",
    "icm45686": "20-bit",
    "icm56686": "20-bit",
}

# Default STM32_ST_USE_TIMER per MCU family when an hwdef does NOT override it.
# Sourced from libraries/AP_HAL_ChibiOS/hwdef/common/stm32*_mcuconf.h.
# Keep in sync with that header set.
DEFAULT_SYSTEM_TIMER = {
    "F1": "2", "F3": "2", "F4": "2", "F7": "2",
    "G4": "2", "L4": "2",
    "H7": "5",
}

# Source files a hwdef `define` can be read from. hwdef .dat/.inc files are
# left out on purpose: another board defining the same name is not a reader.
SOURCE_GLOBS = ("*.h", "*.c", "*.cpp", "*.hpp", "*.py", "*.mk", "*.ld", "wscript")

# SERVOn_FUNCTION values that drive an LED strip (SRV_Channel.h: NeoPixel1-4,
# ProfiLED1-3 and the ProfiLED clock). These outputs need the timer's UP DMA.
LED_SERVO_FUNCTIONS = {120, 121, 122, 123, 129, 130, 131, 132}


# ---------- shell helpers ----------

def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def git(*args):
    proc = run(["git", *args])
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


# ---------- board detection ----------

def detect_new_boards(base):
    out = git("diff", "--name-status", f"{base}...HEAD")
    boards = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status, path = parts[0], parts[-1]
        m = re.match(r"^libraries/AP_HAL_ChibiOS/hwdef/([^/]+)/hwdef\.dat$", path)
        if m and status.startswith("A"):
            boards.append(m.group(1))
    return sorted(set(boards))


# ---------- variant boards ----------

INCLUDE_RE = re.compile(r"^include\s+(\S+)", re.MULTILINE)
BOOTLOADER_FROM_RE = re.compile(r"^USE_BOOTLOADER_FROM_BOARD\s+(\S+)", re.MULTILINE)


def resolve_hwdef(path, _depth=0):
    """Read a hwdef and inline its ``include`` directives.

    Variant targets (``-bdshot``) and AP_Periph families keep the real content
    in a parent ``hwdef.dat``/``hwdef.inc`` and carry only an ``include`` plus
    their own overrides. Static checks run against the thin file would silently
    check nothing at all.
    """
    if _depth > 8 or not path.exists():
        return ""
    out = []
    for line in path.read_text(errors="replace").splitlines():
        m = INCLUDE_RE.match(line.strip())
        if m:
            out.append(resolve_hwdef(path.parent / m.group(1), _depth + 1))
        else:
            out.append(line)
    return "\n".join(out)


def variant_parent(board):
    """Return the board this one inherits from, or None if it is standalone.

    Only a cross-directory ``include ../Other/...`` or an explicit
    ``USE_BOOTLOADER_FROM_BOARD`` makes a board a variant. A same-directory
    ``include hwdef.inc`` is just file layout, not inheritance. ``Other`` must
    be a board or family base (it has a hwdef.dat or hwdef.inc): the shared
    ``../include/minimize_*.inc`` snippets that ~100 boards pull in are not a
    parent, and treating them as one skipped most checks on those boards.
    """
    hwdef = HWDEF_DIR / board / "hwdef.dat"
    if not hwdef.exists():
        return None
    text = hwdef.read_text(errors="replace")
    m = BOOTLOADER_FROM_RE.search(text)
    if m:
        return m.group(1)
    for inc in INCLUDE_RE.findall(text):
        m2 = re.match(r"^\.\./([^/]+)/", inc)
        if m2:
            pdir = HWDEF_DIR / m2.group(1)
            if (pdir / "hwdef.dat").exists() or (pdir / "hwdef.inc").exists():
                return m2.group(1)
    return None


# ---------- individual checks ----------

def check_files(board):
    issues = []
    bdir = HWDEF_DIR / board
    parent = variant_parent(board)
    required = [bdir / "hwdef.dat"]
    if parent is None:
        required += [
            bdir / "hwdef-bl.dat",
            bdir / "README.md",
            BOOTLOADER_DIR / f"{board}_bl.bin",
            BOOTLOADER_DIR / f"{board}_bl.hex",
        ]
    for f in required:
        if not f.exists():
            issues.append(f"Missing required file: `{f}`")
    if parent is not None:
        # A variant reuses the parent's bootloader by design -- 24 in-tree
        # boards do this. Only check that the parent actually has one. Most
        # variants ship no README either (32 of 35 -bdshot targets), so a
        # pointer back to the parent is enough.
        if not (BOOTLOADER_DIR / f"{parent}_bl.bin").exists():
            issues.append(
                f"`{board}` inherits its bootloader from `{parent}`, but "
                f"`{BOOTLOADER_DIR}/{parent}_bl.bin` is missing"
            )
    # ELF file should NOT be committed
    elf = BOOTLOADER_DIR / f"{board}_bl.elf"
    if elf.exists():
        issues.append(f"`{elf}` should not be committed (build artifact only)")
    return issues


def check_board_id(board):
    issues = []
    hwdef = HWDEF_DIR / board / "hwdef.dat"
    if not hwdef.exists():
        return [f"`{hwdef}` not found"]
    text = resolve_hwdef(hwdef)
    m = re.search(r"^APJ_BOARD_ID\s+(\S+)", text, re.MULTILINE)
    if not m:
        if variant_parent(board):
            # Inherited from the parent board, which carries the real ID. A
            # shared ID is required by USE_BOOTLOADER_FROM_BOARD, not a bug.
            return []
        return [f"`{hwdef}`: no APJ_BOARD_ID directive"]

    token = m.group(1)
    if not BOARD_TYPES.exists():
        return [f"`{BOARD_TYPES}` not found — cannot validate APJ_BOARD_ID"]
    bt_lines = BOARD_TYPES.read_text().splitlines()

    if token.isdigit():
        # Numeric ID — should be looked up in board_types.txt
        matches = [l for l in bt_lines if re.match(rf"^\S+\s+{token}\b", l)]
        if not matches:
            issues.append(f"APJ_BOARD_ID `{token}` not registered in `{BOARD_TYPES}`")
        elif len(matches) > 1:
            issues.append(f"APJ_BOARD_ID `{token}` registered to multiple symbols: {matches}")
        # Range check
        try:
            n = int(token)
            if n > 7199 and n < 10000:
                issues.append(f"APJ_BOARD_ID `{token}` is outside the regular range (1000-7199)")
        except ValueError:
            pass
        return issues

    # Symbolic ID — look up its number, then check for collisions.
    pat = re.compile(rf"^{re.escape(token)}\s+(\d+)")
    found = None
    for line in bt_lines:
        m2 = pat.match(line)
        if m2:
            found = m2.group(1)
            break
    if found is None:
        issues.append(f"APJ_BOARD_ID `{token}` not defined in `{BOARD_TYPES}`")
        return issues

    # Check for any other symbol with the same numeric id
    collide = []
    for line in bt_lines:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == found and parts[0] != token:
            collide.append(parts[0])
    if collide:
        issues.append(f"APJ_BOARD_ID `{token}` (=`{found}`) collides with: {', '.join(collide)}")

    # Range check
    try:
        n = int(found)
        if n > 7199 and n < 10000:
            issues.append(f"APJ_BOARD_ID `{token}` (=`{found}`) is outside the regular range (1000-7199)")
    except ValueError:
        pass
    return issues


def parse_mcu_family(hwdef_text):
    """Return the MCU family token (e.g. 'F7', 'H7') from an MCU line."""
    m = re.search(r"^MCU\s+STM32([A-Z]\d)", hwdef_text, re.MULTILINE)
    return m.group(1) if m else None


def effective_system_timer(hwdef_text):
    """Return the system tick timer in effect for this hwdef.

    Returns a tuple ``(value, source)``: ``source`` is ``"explicit"`` when the
    hwdef sets ``STM32_ST_USE_TIMER`` (with or without ``define`` prefix), or
    ``"default"`` when it falls back to the MCU-family default in
    ``stm32*_mcuconf.h``. Returns ``(None, None)`` when neither can be
    determined.
    """
    m = re.search(r"^(?:define\s+)?STM32_ST_USE_TIMER\s+(\S+)",
                  hwdef_text, re.MULTILINE)
    if m:
        return m.group(1), "explicit"
    fam = parse_mcu_family(hwdef_text)
    if fam and fam in DEFAULT_SYSTEM_TIMER:
        return DEFAULT_SYSTEM_TIMER[fam], "default"
    return None, None


def pwm_timers(hwdef_text):
    """Return the set of timer names used as ``PWM(n)`` outputs."""
    timers = set()
    for line in hwdef_text.splitlines():
        # Strip leading whitespace and comments.
        line = re.sub(r"#.*", "", line).strip()
        if not line:
            continue
        # "P<port><pin> <alt_func> TIMn PWM(...) ..."
        m = re.match(r"^P\S+\s+\S+\s+(TIM\d+)\b.*\bPWM\(", line)
        if m:
            timers.add(m.group(1))
    return timers


def parse_highres_mask(text):
    """Return the HAL_INS_HIGHRES_SAMPLE bitmask, or None if not defined."""
    m = re.search(
        r"^\s*define\s+HAL_INS_HIGHRES_SAMPLE\s+(0[xX][0-9a-fA-F]+|\d+)",
        text, re.MULTILINE,
    )
    if not m:
        return None
    return int(m.group(1), 0)


def check_highres_sampling(text):
    """Note hi-res-capable SPI IMUs when HAL_INS_HIGHRES_SAMPLE is off.

    Deliberately advisory and coarse. The mask is indexed by *runtime* IMU
    instance, assigned in order of successful probe -- not by hwdef line. Boards
    that support several populations list every candidate chip (Pixhawk6X lists
    13 IMU lines against a 3-instance cap), so a per-bit check would fire on
    lines that can never become that instance. All we can say statically is
    whether hi-res is plausible for the board and switched off.
    """
    imu_lines = re.findall(r"^\s*IMU\s+(\S+)\s+(\S+)", text, re.MULTILINE)
    if not imu_lines:
        return []

    capable, unknown = set(), False
    for driver, devspec in imu_lines:
        # hi-res comes out of the FIFO over SPI only; the driver ignores the
        # bit for an I2C-attached IMU.
        if driver != "Invensensev3" or not devspec.startswith("SPI:"):
            continue
        devname = devspec.split(":", 1)[1].lower()
        chip = next((c for c in HIGHRES_CAPABLE_IMUS if c in devname), None)
        if chip:
            capable.add(chip)
        else:
            # generic SPIDEV name (imu1, imu2, ...) -- chip is only known at
            # runtime from WHOAMI, so we cannot rule hi-res in or out.
            unknown = True

    mask = parse_highres_mask(text)
    if mask:
        return []
    state = "is 0" if mask == 0 else "is not defined"

    if capable:
        listed = ", ".join(
            f"{c.upper()} ({HIGHRES_CAPABLE_IMUS[c]})" for c in sorted(capable)
        )
        return [
            f"`HAL_INS_HIGHRES_SAMPLE` {state}, but this board has {listed} on "
            f"SPI, which supports hi-res FIFO sampling. Boards that enable it "
            f"conventionally set the same bits as `HAL_DEFAULT_INS_FAST_SAMPLE` "
            f"(bits are runtime IMU instances, not hwdef line numbers). It keeps "
            f"each chip's normal range and costs a 20-byte FIFO sample instead "
            f"of 16, so declining it is legitimate -- just confirm it is "
            f"deliberate (.agents/references/hwdef.md §7.4)."
        ]
    if unknown:
        return [
            f"`HAL_INS_HIGHRES_SAMPLE` {state} and the IMU SPIDEV names do not "
            f"identify the chips (the driver probes by WHOAMI). If any is an "
            f"ICM42688, IIM42652, IIM42653 or ICM45686, hi-res FIFO sampling "
            f"is available and is usually enabled (.agents/references/hwdef.md §7.4)."
        ]
    return []


# Bi-directional DShot is driven per timer channel-pair: CH1/CH2 and CH3/CH4.
BIDIR_PAIR = {"1": "1/2", "2": "1/2", "3": "3/4", "4": "3/4"}

# Timers with no independent DMA request generation. Per the STM32H743
# datasheet (DS12110 Rev 8) Table 5 "Timer feature comparison", TIM12/13/14 are
# the only PWM-capable timers whose "DMA request generation" column reads No --
# TIM15/16/17 read Yes and do produce a working input-capture config (verified:
# AnyleafH7 generates HAL_IC15_CH1_DMA_CONFIG as true). Without a DMA request
# there is no input capture, so bi-directional DShot cannot work at all.
NO_DMA_TIMERS = {"TIM12", "TIM13", "TIM14"}

PWM_CHANNEL_RE = re.compile(
    r"^(P\S+)\s+(TIM(\d+)_CH(\d+)(N?))\s+TIM\d+\b.*?\bPWM\((\d+)\)(.*)$"
)


def pwm_channels(hwdef_text):
    """Return the PWM output lines as dicts, with their BIDIR flag."""
    out = []
    for line in hwdef_text.splitlines():
        line = re.sub(r"#.*", "", line).strip()
        if not line:
            continue
        m = PWM_CHANNEL_RE.match(line)
        if m:
            out.append({
                "pin": m.group(1),
                "timer": f"TIM{m.group(3)}",
                "chan": m.group(4),
                "complementary": m.group(5) == "N",
                "pwm": int(m.group(6)),
                "bidir": bool(re.search(r"\bBIDIR\b", m.group(7))),
            })
    return out


def check_bidir(hwdef_text):
    """BIDIR placement rules (§3.5).

    Bi-directional DShot needs the timer's input-capture DMA, which is
    allocated per channel *pair* (CH1/CH2, CH3/CH4). One BIDIR tag per pair is
    what the driver acts on; tagging both channels of a pair adds nothing.
    """
    issues = []
    for c in [c for c in pwm_channels(hwdef_text) if c["bidir"]]:
        where = f"`{c['timer']}_CH{c['chan']}{'N' if c['complementary'] else ''}` ({c['pin']}, PWM{c['pwm']})"
        if c["timer"] in NO_DMA_TIMERS:
            issues.append(
                f"`BIDIR` on {where} -- {c['timer']} has no independent DMA "
                f"request generation (H743 datasheet Table 5), so there is no "
                f"input capture and bi-directional DShot cannot work. Move "
                f"these motors to TIM1-TIM8 or TIM15 (§3.5)."
            )
        if c["timer"] == "TIM4" and c["chan"] == "4":
            issues.append(
                f"`BIDIR` on {where} -- never valid on `TIM4_CH4`, it has a DMA "
                f"conflict (§3.5)."
            )
        if c["complementary"]:
            issues.append(
                f"`BIDIR` on {where} -- complementary (`CHxN`) outputs cannot do "
                f"bi-directional DShot (§3.5)."
            )

    pairs = {}
    for c in [c for c in pwm_channels(hwdef_text) if c["bidir"]]:
        pair = BIDIR_PAIR.get(c["chan"])
        if pair:
            pairs.setdefault((c["timer"], pair), []).append(c)
    for (timer, pair), members in sorted(pairs.items()):
        if len(members) > 1:
            names = ", ".join(
                f"`{m['timer']}_CH{m['chan']}` (PWM{m['pwm']})" for m in members
            )
            issues.append(
                f"`BIDIR` set on both channels of the {timer} CH{pair} pair: "
                f"{names}. One tag per pair is what the driver uses -- configure "
                f"BIDIR on channel pairs, not on every channel (§3.5)."
            )
    return issues


def check_bdshot_target(board, hwdef_text):
    """H7 flight controllers are expected to offer bi-directional DShot (§3.5).

    Scoped to boards that actually drive motors: AP_Periph nodes, CAN adapters
    and eval boards have no use for it.
    """
    if parse_mcu_family(hwdef_text) != "H7":
        return []
    if board.endswith("-bdshot") or re.search(r"\bBIDIR\b", hwdef_text):
        return []
    if (HWDEF_DIR / f"{board}-bdshot").exists():
        return []
    if variant_parent(board):
        # A variant (-ODID, -SimOnHardWare, ...) inherits its parent's motor
        # layout; the finding belongs to the parent, not here.
        return []
    if re.search(r"AP_PERIPH|HAL_PERIPH", hwdef_text):
        return []
    if len(pwm_channels(hwdef_text)) < 4:
        return []
    return [
        f"`{board}` is an H7 board with no `BIDIR` outputs and no "
        f"`{board}-bdshot` target. H7 boards are expected to offer "
        f"bi-directional DShot -- either tag the motor channel pairs `BIDIR` "
        f"here, or add a separate `-bdshot` variant that remaps the timers "
        f"(§3.5)."
    ]


DEFINE_RE = re.compile(r"^\s*define\s+([A-Za-z_]\w*)")


def names_read_by_source(names):
    """Return the subset of `names` that some source file mentions as a word.

    Returns None when the search itself fails, so callers report nothing
    rather than calling every define unread.
    """
    if not names:
        return set()
    pattern = "(" + "|".join(re.escape(n) for n in sorted(names)) + ")"
    proc = run(["git", "grep", "--recurse-submodules", "-I", "-h", "-o", "-w",
                "-E", pattern, "--", *SOURCE_GLOBS])
    if proc.returncode not in (0, 1):
        return None
    return set(proc.stdout.split())


def check_unread_defines(files):
    """Flag `define NAME` lines that nothing reads.

    `files` is a list of ``(label, own_text, resolved_text)``. A name counts as
    read if a source file mentions it, or if another line of the same hwdef
    uses it (an IMU line naming a DRDY define, say). Anything else has no
    effect: a misspelling, a missing `_DEFAULT` suffix, or an invented define
    such as `HAL_BUZZER_ACTIVE_LOW` (PR #34844).
    """
    candidates = []
    for label, own_text, resolved in files:
        for lineno, line in enumerate(own_text.splitlines(), 1):
            m = DEFINE_RE.match(line)
            if not m:
                continue
            name = m.group(1)
            word = re.compile(rf"\b{re.escape(name)}\b")
            own_def = re.compile(rf"^\s*(?:define|undef)\s+{re.escape(name)}\b")
            others = [ln for ln in resolved.splitlines()
                      if word.search(ln) and not own_def.match(ln)]
            if not others:
                candidates.append((label, lineno, name))
    read = names_read_by_source({name for _, _, name in candidates})
    if read is None:
        return []
    issues = []
    for label, lineno, name in candidates:
        if name not in read:
            issues.append(
                f"`define {name}` ({label}:{lineno}) is read by nothing in the "
                f"source, so it has no effect: a misspelling, a missing "
                f"`_DEFAULT` suffix, or a define that does not exist."
            )
    return issues


SERIAL_DEFAULT_RE = re.compile(r"^\s*define\s+DEFAULT_SERIAL(\d+)_PROTOCOL\b", re.MULTILINE)


def check_serial_defaults(text):
    """Flag DEFAULT_SERIALn_PROTOCOL defines that set nothing.

    A SERIALn past the end of SERIAL_ORDER, or one that is EMPTY, has no port
    to configure. This is how an index error from a non-natural SERIAL_ORDER
    shows up (PR #34844 set SERIAL8 on a board whose order stops at SERIAL7).
    Matching a define to the UART pin block above it was tried and dropped:
    most boards group their defines after the last UART, so it misfires.
    """
    m = re.search(r"^SERIAL_ORDER\s+(.+)$", text, re.MULTILINE)
    if not m:
        return []
    entries = m.group(1).split("#")[0].split()
    issues = []
    for dm in SERIAL_DEFAULT_RE.finditer(text):
        n = int(dm.group(1))
        if n >= len(entries):
            issues.append(
                f"`DEFAULT_SERIAL{n}_PROTOCOL` sets nothing: SERIAL_ORDER only "
                f"has SERIAL0-SERIAL{len(entries) - 1}."
            )
        elif entries[n] == "EMPTY":
            issues.append(
                f"`DEFAULT_SERIAL{n}_PROTOCOL` sets nothing: SERIAL{n} is EMPTY "
                f"in SERIAL_ORDER."
            )
    return issues


def parm_servo_functions(board):
    """Return {n: function} for SERVOn_FUNCTION lines in the board's defaults.parm."""
    parm = HWDEF_DIR / board / "defaults.parm"
    if not parm.exists():
        return {}
    out = {}
    for line in parm.read_text(errors="replace").splitlines():
        m = re.match(r"^\s*SERVO(\d+)_FUNCTION[\s,=]+(-?\d+)", line)
        if m:
            out[int(m.group(1))] = int(m.group(2))
    return out


def check_servo_outputs(board, text):
    """Check defaults.parm SERVOn_FUNCTION lines against the PWM outputs.

    A function set on an output the hwdef never defines does nothing (PR
    #34844's LED pad had no PWM(n)). An LED function needs its timer's UP DMA,
    which the generator drops when every PWM pin on that timer is NODMA; the
    output then falls back to PWM ("failed, no DMA" in RCOutput.cpp).
    """
    funcs = parm_servo_functions(board)
    if not funcs:
        return []
    chans = pwm_channels(text)
    by_pwm = {c["pwm"]: c for c in chans}
    # With an IOMCU, SERVO1-8 are its outputs and hwdef PWM(n) is SERVO(n+8).
    offset = 8 if re.search(r"^\s*IOMCU_UART\b", text, re.MULTILINE) else 0
    nodma_timers = set()
    for t in {c["timer"] for c in chans}:
        lines = [ln for ln in text.splitlines()
                 if re.match(rf"^\s*P\S+\s+{t}_CH\d+N?\s+{t}\b.*\bPWM\(", ln)]
        if lines and all(re.search(r"\bNODMA\b", re.sub(r"#.*", "", ln)) for ln in lines):
            nodma_timers.add(t)
    issues = []
    for n, func in sorted(funcs.items()):
        if func == 0 or (offset and n <= 8):
            continue
        c = by_pwm.get(n - offset)
        if c is None:
            issues.append(
                f"defaults.parm sets `SERVO{n}_FUNCTION {func}`, but the hwdef "
                f"has no `PWM({n - offset})` -- that output does not exist."
            )
        elif func in LED_SERVO_FUNCTIONS and c["timer"] in nodma_timers:
            issues.append(
                f"`SERVO{n}_FUNCTION {func}` drives an LED strip from "
                f"`{c['timer']}`, but every PWM pin on that timer is `NODMA`, so "
                f"it gets no UP DMA and the LED output falls back to PWM."
            )
    return issues


def check_storage_layout(text):
    """H7 `FLASH_RESERVE_START_KB 384` exists to hold storage in sectors 1-2.

    With storage at the end of flash as well, sectors 1-2 sit unused and the
    app loses 256 KB; the bootloader built from it also caps firmware at the
    smaller size (PR #34844). No in-tree board does this.
    """
    if parse_mcu_family(text) != "H7":
        return []
    r = re.search(r"^FLASH_RESERVE_START_KB\s+(\d+)", text, re.MULTILINE)
    p = re.search(r"^STORAGE_FLASH_PAGE\s+(\d+)", text, re.MULTILINE)
    if not (r and p) or int(r.group(1)) != 384 or int(p.group(1)) < 3:
        return []
    return [
        f"`FLASH_RESERVE_START_KB 384` reserves sectors 1-2 for storage, but "
        f"`STORAGE_FLASH_PAGE {p.group(1)}` puts storage at the end of flash, "
        f"so sectors 1-2 sit unused and the app loses 256 KB. Use "
        f"`STORAGE_FLASH_PAGE 1` (or `FLASH_RESERVE_START_KB 128` with page 14) "
        f"and rebuild the bootloader, which takes its size limit from the "
        f"storage page. Moving storage after release wipes users' parameters."
    ]


def check_hwdef_patterns(board):
    """Static checks against hwdef.dat for things the playbook flags."""
    issues = []
    hwdef = HWDEF_DIR / board / "hwdef.dat"
    bl_hwdef = HWDEF_DIR / board / "hwdef-bl.dat"
    if not hwdef.exists():
        return [f"`{hwdef}` not found"]
    parent = variant_parent(board)
    own_text = hwdef.read_text()
    # Inline `include` directives so families keeping their content in a shared
    # hwdef.inc are actually checked rather than silently skipped.
    text = resolve_hwdef(hwdef)
    # A -bdshot variant redefines the whole motor block, so check its own
    # outputs rather than the parent's superseded ones.
    pwm_text = own_text if (parent and re.search(r"\bPWM\(", own_text)) else text

    issues.extend(check_bidir(pwm_text))
    issues.extend(check_bdshot_target(board, text))

    # A variant's own defines are its own, so check those even for variants.
    define_files = [("hwdef.dat", own_text, text)]
    if parent is None and bl_hwdef.exists():
        define_files.append(("hwdef-bl.dat", bl_hwdef.read_text(errors="replace"),
                             resolve_hwdef(bl_hwdef)))
    issues.extend(check_unread_defines(define_files))

    if parent is not None:
        # Everything below belongs to `parent`; checking it here would just
        # duplicate findings already reported against that board.
        return issues

    bl_text = bl_hwdef.read_text() if bl_hwdef.exists() else ""

    # 16-bit system timer without ChibiOS 16-bit tick mode enabled.
    # A 16-bit timer (TIM3/TIM4/TIM12/…) is fine only when CH_CFG_ST_RESOLUTION 16
    # is also set; otherwise ChibiOS treats the counter as 32-bit and wraps badly
    # (see .agents/references/hwdef.md §7.2).
    m = re.search(r"^(?:define\s+)?STM32_ST_USE_TIMER\s+(\S+)", text, re.MULTILINE)
    if m and m.group(1) not in VALID_SYSTEM_TIMERS:
        has_16bit_res = re.search(
            r"^\s*define\s+CH_CFG_ST_RESOLUTION\s+16\b", text, re.MULTILINE
        )
        if not has_16bit_res:
            issues.append(
                f"`STM32_ST_USE_TIMER {m.group(1)}` is a 16-bit timer but "
                f"`define CH_CFG_ST_RESOLUTION 16` is not set — either switch "
                f"to a 32-bit timer (TIM2/TIM5) or add the resolution define "
                f"(see .agents/references/hwdef.md §7.2)"
            )

    # System timer vs PWM conflict.
    st_val, st_source = effective_system_timer(text)
    if st_val and st_val in VALID_SYSTEM_TIMERS:
        st_timer = f"TIM{st_val.replace('TIM', '')}"
        used = pwm_timers(text)
        if st_timer in used:
            if st_source == "default":
                fam = parse_mcu_family(text)
                issues.append(
                    f"`{st_timer}` is used for `PWM(...)` outputs but it is also "
                    f"the {fam} ChibiOS default `STM32_ST_USE_TIMER` "
                    f"(see `stm32*_mcuconf.h`). Set `STM32_ST_USE_TIMER` "
                    f"explicitly in both `hwdef.dat` and `hwdef-bl.dat` to the "
                    f"other 32-bit timer (see .agents/references/hwdef.md §7.2)."
                )
            else:
                issues.append(
                    f"`STM32_ST_USE_TIMER {st_val}` collides with `{st_timer}` "
                    f"PWM assignment(s) — system tick and PWM cannot share a timer."
                )

    # Bootloader timer agreement (§7.2). The bootloader runs no PWM, so it has
    # no reason to override the system tick: 176 in-tree boards set
    # STM32_ST_USE_TIMER in hwdef.dat and leave hwdef-bl.dat alone, against a
    # single genuine disagreement. Only flag when both files set it to
    # different values.
    if bl_text:
        m_main = re.search(r"^(?:define\s+)?STM32_ST_USE_TIMER\s+(\S+)", text, re.MULTILINE)
        m_bl   = re.search(r"^(?:define\s+)?STM32_ST_USE_TIMER\s+(\S+)", bl_text, re.MULTILINE)
        main_val = m_main.group(1) if m_main else None
        bl_val   = m_bl.group(1)   if m_bl   else None
        if main_val and bl_val and main_val != bl_val:
            issues.append(
                f"`STM32_ST_USE_TIMER` disagrees between `hwdef.dat` "
                f"(`{main_val}`) and `hwdef-bl.dat` (`{bl_val}`) — when both "
                f"files set it they must match (§7.2)."
            )

    # Redundant defines — value-aware so we don't flag legitimate non-default uses.
    for name, (default_val, why) in REDUNDANT_DEFINES.items():
        for m_def in re.finditer(rf"^define\s+{re.escape(name)}(?:\s+(\S+))?", text, re.MULTILINE):
            value = m_def.group(1)
            if default_val is None or (value is not None and value.upper() == default_val.upper()):
                shown = f" {value}" if value else ""
                issues.append(f"Redundant `define {name}{shown}` — {why}")

    # SERIAL_ORDER convention check.
    # Two conventions are valid (§7.3): UART-numbered (SERIALn → UARTn) used by
    # most non-Pixhawk boards, and Pixhawk-family (SERIALn matches the physical
    # port label, e.g. TELEM1/GPS/FrSky, not the underlying UART). The right
    # convention depends on how the README labels ports — we can't decide that
    # from the .dat alone, so this is advisory, not a "fix this" finding.
    m = re.search(r"^SERIAL_ORDER\s+(.+)$", text, re.MULTILINE)
    if m:
        entries = m.group(1).split()
        natural = True
        for idx, entry in enumerate(entries):
            if entry in ("EMPTY", "OTG1", "OTG2"):
                continue
            em = re.match(r"^U(S?ART)(\d+)$", entry)
            if not em:
                continue
            if idx != int(em.group(2)):
                natural = False
                break
        if not natural:
            issues.append(
                "SERIAL_ORDER does not follow UART-numbered ordering "
                "(SERIALn → U(S)ARTn). This is fine if the README uses "
                "Pixhawk-style port labels (Telem1/GPS/FrSky/...) — the index "
                "is then expected to track the printed label, not the UART "
                "number. Confirm the README's labelling matches the chosen "
                "convention (§7.3)."
            )

    issues.extend(check_serial_defaults(text))
    issues.extend(check_servo_outputs(board, text))
    issues.extend(check_storage_layout(text))

    # High-resolution IMU sampling (.agents/references/hwdef.md §7.4).
    # HAL_INS_HIGHRES_SAMPLE is a per-instance bitmask over the IMU lines, and
    # the driver only honours it for a hi-res-capable chip on SPI. Flag capable
    # SPI IMUs whose bit is clear — it is free resolution otherwise left on the
    # table.
    issues.extend(check_highres_sampling(text))

    # CS / DRDY pin labels must not start with SPIx_ or I2Cx_ — the parser
    # treats those as alternate-function lookups.
    bad_labels = re.findall(
        r"^\s*P[A-Z]\d+\s+((?:SPI|I2C)\d+_(?:CS|DRDY)\w*)\b",
        text, re.MULTILINE,
    )
    for label in sorted(set(bad_labels)):
        issues.append(
            f"Pin label `{label}` uses peripheral-style prefix — rename to "
            f"`IMUx_CS`/`BARO_CS`/etc (.agents/references/hwdef.md §7.3 SPI)"
        )

    return issues


def board_id_on_base(base, token):
    """True if board_types.txt on `base` already has this APJ_BOARD_ID."""
    proc = run(["git", "show", f"{base}:{BOARD_TYPES}"])
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and (parts[0] == token or (token.isdigit() and parts[1] == token)):
            return True
    return False


def required_commit_prefixes(base, boards):
    """Commit prefixes a PR adding `boards` should carry.

    The `AP_Bootloader:` commit only registers the board ID, so it is not
    expected when every ID is already on `base` (reserved ahead of the board,
    as for #34826 and #34831) or inherited from a parent. A variant reuses its
    parent's bootloader, so a PR of variants alone needs no `bootloaders:`.
    """
    required = list(REQUIRED_COMMIT_PREFIXES)
    if not boards:
        return required
    if all(variant_parent(b) for b in boards):
        required.remove("bootloaders")
    ids_on_base = True
    for b in boards:
        m = re.search(r"^APJ_BOARD_ID\s+(\S+)",
                      resolve_hwdef(HWDEF_DIR / b / "hwdef.dat"), re.MULTILINE)
        if m:
            ids_on_base &= board_id_on_base(base, m.group(1))
        else:
            ids_on_base &= variant_parent(b) is not None
    if ids_on_base:
        required.remove("AP_Bootloader")
    return required


def check_commits(base, boards=None):
    out = git("log", "--pretty=%s", f"{base}..HEAD")
    subjects = [s for s in out.splitlines() if s.strip()]
    issues = []
    prefixes = []
    for s in subjects:
        m = re.match(r"^([A-Za-z][A-Za-z0-9_]*)\s*:", s)
        prefixes.append(m.group(1) if m else None)

    required = required_commit_prefixes(base, boards)
    seen = {p for p in prefixes if p}
    missing = [p for p in required if p not in seen]
    if missing:
        issues.append(
            "Commit structure: a new-board PR is expected to ship as separate "
            f"per-subsystem commits prefixed `{'`, `'.join(required)}` "
            f"(missing: `{'`, `'.join(missing)}`). Observed subjects: "
            + "; ".join(f"`{s}`" for s in subjects)
        )

    unprefixed = [s for s, p in zip(subjects, prefixes) if p is None]
    if unprefixed:
        issues.append(
            "Commit subjects without a subsystem prefix: "
            + ", ".join(f"`{s}`" for s in unprefixed)
        )
    return issues


# ---------- DMA parsing (post-configure) ----------

DMA_SHARE_RE = re.compile(r"//.*\bSHARED\b", re.IGNORECASE)
# dma_resolver.py's only report of a peripheral it found no stream for:
# "// Note: The following peripherals can't be resolved for DMA: ['TIM4_UP']".
# NODMA-tagged peripherals are never requested, so they do not appear here.
DMA_UNRESOLVED_RE = re.compile(r"can't be resolved for DMA:\s*\[([^\]]*)\]")


def parse_dma_section(hwdef_h):
    """Return (unresolved, shared) from build/<Board>/hwdef.h.

    `unresolved` lists the peripherals the DMA resolver asked for but could
    not give a stream; `shared` holds the `#define` lines of shared streams.
    """
    if not hwdef_h.exists():
        return None, [f"`{hwdef_h}` missing — was `./waf configure` run?"]
    text = hwdef_h.read_text(errors="replace")

    unresolved = []
    for m in DMA_UNRESOLVED_RE.finditer(text):
        unresolved += re.findall(r"'([A-Za-z0-9_]+)'", m.group(1))
    shared = []
    for line in text.splitlines():
        if DMA_SHARE_RE.search(line) and line.lstrip().startswith("#define"):
            # Only #define lines are real allocations; the block header
            # "// Mask of DMA streams which are shared" is not an entry.
            shared.append(line.strip())
    return (unresolved, shared), []


def unresolved_dma_effect(periph):
    """Say what losing DMA costs a peripheral, or None when it is usually fine."""
    m = re.match(r"^TIM(\d+)_UP$", periph)
    if m:
        return (f"DShot and LED output on TIM{m.group(1)}'s PWM outputs fall back "
                f"to PWM (\"failed, no DMA\" in RCOutput.cpp)")
    if re.match(r"^TIM\d+_CH\d+$", periph):
        return "bi-directional DShot input capture on that channel has no DMA"
    if re.match(r"^U(?:S)?ART\d+_RX$", periph):
        return "must not be RC input (CRSF/ELRS, SBUS) or a high-rate GPS"
    if periph.startswith("SPI"):
        return "check what is on that bus; an IMU needs DMA"
    return None


def check_dma(board):
    hwdef_h = Path("build") / board / "hwdef.h"
    parsed, errors = parse_dma_section(hwdef_h)
    if errors:
        return errors
    unresolved, shared = parsed

    issues = []
    if unresolved:
        crit = [(p, unresolved_dma_effect(p)) for p in unresolved
                if unresolved_dma_effect(p)]
        if crit:
            issues.append("The DMA resolver found no stream for these (`can't be "
                          "resolved for DMA` in hwdef.h). Free one with `NODMA` on a "
                          "slow port or `DMA_PRIORITY`, and check the result:")
            for p, why in crit:
                issues.append(f"  - `{p}`: {why}")
        rest = [p for p in unresolved if not unresolved_dma_effect(p)]
        if rest:
            issues.append("Also left without DMA, usually acceptable (UART TX, I2C, "
                          "ADC): " + ", ".join(f"`{p}`" for p in rest))
    if shared:
        issues.append(f"Peripherals sharing DMA streams ({len(shared)}) — review for contention on time-critical paths:")
        for l in shared[:20]:
            issues.append(f"  - {l}")
    return issues


def run_waf_configure(board):
    """Run ./waf configure --board <board>. Returns (success, combined_output)."""
    if not Path("waf").exists():
        return False, "./waf not found in current directory"
    proc = subprocess.run(
        ["./waf", "configure", "--board", board],
        capture_output=True, text=True,
    )
    return proc.returncode == 0, proc.stdout + proc.stderr


# ---------- markdown output ----------

def section(title, issues, ok_msg="No issues found."):
    print(f"### {title}")
    print()
    if issues:
        for it in issues:
            if it.startswith("  "):
                print(it)
            else:
                print(f"- {it}")
    else:
        print(ok_msg)
    print()


# ---------- subcommands ----------

def cmd_detect(args):
    boards = detect_new_boards(args.base)
    if not boards:
        print(f"No new hwdef boards added between `{args.base}` and HEAD.")
        return 0
    print("New boards added in this branch:")
    for b in boards:
        print(f"- {b}")
    return 0


def cmd_files(args):
    section(f"Required files for `{args.board}`", check_files(args.board))


def cmd_boardid(args):
    section(f"APJ_BOARD_ID for `{args.board}`", check_board_id(args.board))


def cmd_hwdef(args):
    section(f"hwdef.dat patterns for `{args.board}`", check_hwdef_patterns(args.board))


def cmd_dma(args):
    section(f"DMA allocation for `{args.board}`", check_dma(args.board))


def cmd_commits(args):
    boards = [args.board] if args.board else detect_new_boards(args.base)
    section("Commit structure", check_commits(args.base, boards))


# ---------- in-place PR checkout state machine ----------

def _current_ref():
    """Return (ref, is_detached). ``ref`` is the branch name when on a branch,
    or the HEAD SHA when detached."""
    proc = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    if proc.returncode != 0:
        raise RuntimeError(f"git rev-parse failed: {proc.stderr.strip()}")
    name = proc.stdout.strip()
    if name == "HEAD":
        sha = git("rev-parse", "HEAD").strip()
        return sha, True
    return name, False


def _in_progress_op():
    """Return a label for any in-progress git operation, else None."""
    git_dir = Path(".git")
    for d in ("rebase-merge", "rebase-apply"):
        if (git_dir / d).is_dir():
            return f"rebase (.git/{d})"
    for f, label in (("MERGE_HEAD", "merge"),
                     ("CHERRY_PICK_HEAD", "cherry-pick"),
                     ("REVERT_HEAD", "revert"),
                     ("BISECT_LOG", "bisect")):
        if (git_dir / f).exists():
            return label
    return None


def _has_tracked_changes():
    """True iff the working tree has staged/unstaged changes to tracked files.
    Deliberately ignores untracked files so that .agents/ (the skill's own
    install root) is not swept up by a stash."""
    out = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        text=True,
    )
    return bool(out.strip())


def _stash_top():
    """Commit hash of the newest stash entry, or None if there is none."""
    proc = run(["git", "rev-parse", "-q", "--verify", "refs/stash"])
    return proc.stdout.strip() or None


def _stash_entry(sha):
    """The `stash@{n}` name of the entry with commit `sha`, or None if it has
    gone. Entries shift down as others are pushed, so look it up by hash rather
    than assuming it is still on top."""
    proc = run(["git", "stash", "list", "--format=%H"])
    for i, entry in enumerate(proc.stdout.split()):
        if entry == sha:
            return f"stash@{{{i}}}"
    return None


def cmd_prepare(args):
    if not Path(".git").exists():
        sys.exit("Not in a git repository root.")

    if STATE_FILE.exists():
        prev = json.loads(STATE_FILE.read_text())
        sys.exit(
            f"hwdef-check is already in progress for PR {prev['pr']} "
            f"(branch `{prev['pr_branch']}`). Run "
            f"`python3 .agents/skills/hwdef-check/hwdef_check.py restore` first."
        )

    op = _in_progress_op()
    if op:
        sys.exit(f"Refusing to proceed: {op} in progress. Resolve it first.")

    original_ref, is_detached = _current_ref()

    # `git stash push` succeeds without making an entry when the only change is
    # one it cannot save, such as a submodule pointer, so only a new entry on
    # top counts as ours. Popping on the strength of the exit code alone popped
    # whatever older stash the user had on top.
    stash_sha = None
    if _has_tracked_changes():
        before = _stash_top()
        msg = f"hwdef-check: auto-stash for PR {args.pr}"
        proc = run(["git", "stash", "push", "-m", msg])
        if proc.returncode != 0:
            sys.exit(f"git stash push failed: {proc.stderr.strip()}")
        after = _stash_top()
        if after is not None and after != before:
            stash_sha = after
        if _has_tracked_changes():
            print("Note: tracked changes git cannot stash (e.g. a submodule "
                  "pointer) are left in place.")
    stashed = stash_sha is not None

    pr_branch = f"hwdef-check-pr{args.pr}"
    gh_cmd = ["gh", "pr", "checkout", str(args.pr), "--branch", pr_branch]
    if args.repo:
        gh_cmd += ["--repo", args.repo]
    proc = subprocess.run(gh_cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        # Roll back the stash so the user is left where they started.
        entry = _stash_entry(stash_sha) if stashed else None
        if entry:
            run(["git", "stash", "pop", entry])
        sys.exit(
            "gh pr checkout failed — leaving working tree as it was.\n"
            f"  cmd: {' '.join(gh_cmd)}\n"
            f"  stderr: {proc.stderr.strip()}"
        )

    STATE_FILE.write_text(json.dumps({
        "pr":           args.pr,
        "original_ref": original_ref,
        "is_detached":  is_detached,
        "pr_branch":    pr_branch,
        "stashed":      stashed,
        "stash_sha":    stash_sha,
    }, indent=2))

    print(f"Prepared review of PR {args.pr}")
    print(f"  Original ref: {original_ref}{' (detached)' if is_detached else ''}")
    print(f"  PR branch:    {pr_branch}")
    if stashed:
        print(f"  Stashed tracked changes (will be popped by `restore`)")
    print()
    print(f"State written to {STATE_FILE}.")
    print(f"When done, run `python3 .agents/skills/hwdef-check/hwdef_check.py restore`.")


def cmd_restore(args):
    if not STATE_FILE.exists():
        print("No hwdef-check state file — nothing to restore.")
        return 0
    state = json.loads(STATE_FILE.read_text())

    # 1. Checkout the original ref.
    proc = run(["git", "checkout", state["original_ref"]])
    if proc.returncode != 0:
        print(f"git checkout {state['original_ref']} failed:")
        print(f"  {proc.stderr.strip()}")
        print()
        print(f"State file kept at `{STATE_FILE}` — fix the working tree (likely")
        print(f"uncommitted changes blocking the switch) and re-run `restore`.")
        return 1
    print(f"Restored ref: {state['original_ref']}"
          f"{' (detached)' if state.get('is_detached') else ''}")

    # 2. Delete the PR branch (best effort).
    pr_branch = state["pr_branch"]
    proc = run(["git", "branch", "-D", pr_branch])
    if proc.returncode == 0:
        print(f"Deleted branch: {pr_branch}")
    elif "not found" in proc.stderr.lower() or "did not match" in proc.stderr.lower():
        pass  # branch already gone, nothing to clean
    else:
        print(f"Warning: could not delete {pr_branch}: {proc.stderr.strip()}")

    # 3. Pop the stash, if we made one, by hash: never whatever is on top.
    if state.get("stashed"):
        sha = state.get("stash_sha")
        entry = _stash_entry(sha) if sha else None
        if entry is None:
            # A state file from before stash_sha was recorded, or the entry
            # was dropped since. Popping the top entry could apply someone
            # else's stash, so leave the stash list alone.
            print("Not popping: the auto-stash `prepare` recorded is not in "
                  "`git stash list`.")
            print(f"Look for \"hwdef-check: auto-stash for PR {state['pr']}\" "
                  "there and pop it by hand if it is.")
            STATE_FILE.unlink()
            return 1
        proc = run(["git", "stash", "pop", entry])
        if proc.returncode != 0:
            print(f"git stash pop {entry} failed (likely a merge conflict):")
            print(f"  {proc.stderr.strip()}")
            print("Your stashed changes are still in `git stash list` — resolve by hand.")
            # Don't delete the state file; the user may want to know what we did.
            return 1
        print(f"Popped auto-stash {entry} (tracked changes restored)")

    STATE_FILE.unlink()
    print("hwdef-check state cleared.")
    return 0


def cmd_all(args):
    boards = detect_new_boards(args.base)
    if not boards:
        print(f"No new hwdef boards added between `{args.base}` and HEAD — nothing to check.")
        print()
        print("If the PR modifies an existing board rather than adding a new one, run individual subcommands by board name.")
        return 0

    print(f"# Automated hwdef PR review")
    print()
    print(f"Detected new boards: {', '.join(f'`{b}`' for b in boards)}  ")
    print(f"Base: `{args.base}`")
    print()

    section("Commit structure", check_commits(args.base, boards))

    for board in boards:
        print(f"## Board: `{board}`")
        print()
        section("Required files",         check_files(board))
        section("APJ_BOARD_ID",           check_board_id(board))
        section("hwdef.dat patterns",     check_hwdef_patterns(board))

        if args.skip_configure:
            print(f"### Build configure")
            print()
            print(f"Skipped (`--skip-configure`). Assuming `build/{board}/hwdef.h` is present from a prior run.")
            print()
        else:
            print(f"### Build configure")
            print()
            ok, out = run_waf_configure(board)
            if ok:
                print(f"`./waf configure --board {board}` succeeded.")
            else:
                print(f"`./waf configure --board {board}` **FAILED** — fix this before proceeding. Output (tail):")
                print()
                print("```")
                for line in out.splitlines()[-40:]:
                    print(line)
                print("```")
            print()

        section("DMA allocation",         check_dma(board))

    return 0


# ---------- main ----------

def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("detect", help="list new boards added vs --base")
    s.add_argument("--base", default="origin/master")
    s.set_defaults(func=cmd_detect)

    s = sub.add_parser("files", help="check required files for a board")
    s.add_argument("board")
    s.set_defaults(func=cmd_files)

    s = sub.add_parser("boardid", help="check APJ_BOARD_ID uniqueness")
    s.add_argument("board")
    s.set_defaults(func=cmd_boardid)

    s = sub.add_parser("hwdef", help="static hwdef.dat pattern checks")
    s.add_argument("board")
    s.set_defaults(func=cmd_hwdef)

    s = sub.add_parser("dma", help="parse build/<Board>/hwdef.h for DMA issues")
    s.add_argument("board")
    s.set_defaults(func=cmd_dma)

    s = sub.add_parser("commits", help="check commit structure (per-subsystem)")
    s.add_argument("--base", default="origin/master")
    s.add_argument("--board")
    s.set_defaults(func=cmd_commits)

    s = sub.add_parser("all", help="run the full sequence and emit markdown")
    s.add_argument("--base", default="origin/master")
    s.add_argument("--skip-configure", action="store_true",
                   help="skip ./waf configure (use when caller has already run it)")
    s.set_defaults(func=cmd_all)

    s = sub.add_parser("prepare",
                       help="stash + check out a PR branch into the current repo")
    s.add_argument("--pr", type=int, required=True,
                   help="PR number to fetch and switch to")
    s.add_argument("--repo",
                   help="<owner>/<repo>; defaults to gh's auto-detected remote")
    s.set_defaults(func=cmd_prepare)

    s = sub.add_parser("restore",
                       help="undo `prepare`: switch back to the saved ref and pop the stash")
    s.set_defaults(func=cmd_restore)

    args = p.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
