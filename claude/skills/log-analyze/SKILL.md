---
name: log-analyze
description: Analyze ArduPilot DataFlash .bin log files or MAVLink .tlog telemetry logs. Use when the user provides a .bin or .tlog log file path or asks to analyze flight log data.
argument-hint: "<logfile> [focus area]"
allowed-tools: Bash(python3 *), Read, Grep, Glob
---

# ArduPilot Log Analysis

You have a log extraction tool at `.claude/skills/log-analyze/log_extract.py` that handles common analysis tasks without writing one-off scripts. It supports both DataFlash `.bin` logs and MAVLink `.tlog` telemetry logs.

There is also a focused helper at `.claude/skills/log-analyze/flow_cal_check.py` for verifying optical-flow calibration against GPS truth (see "Optical-flow calibration check" below).

Prefer these tools over ad-hoc `mavlogdump.py ...` or `python3 -c "..."` one-liners. Both are pre-authorized (`python3 .claude/skills/log-analyze/log_extract.py ...` and `python3 .claude/skills/log-analyze/flow_cal_check.py ...`), so they run without prompting while every distinct one-liner does not. When you genuinely need a custom extraction the tools can't do, write a small `.py` script and run it as `python3 yourscript.py` - that prompts once (approve it); don't prefix it with `PYTHONUNBUFFERED=1`/`timeout`, and don't try to dodge the prompt with a one-liner.

## Optical-flow calibration check

When verifying or setting `FLOW_FXSCALER`/`FLOW_FYSCALER` (or diagnosing optical-flow Loiter that drifts/leans), use the dedicated helper instead of hand-rolling the comparison - it encodes the lessons that a naive flow-vs-velocity check gets wrong.

```bash
python3 .claude/skills/log-analyze/flow_cal_check.py <log.bin> [--speed-min 1.0] [--qual-min 50] [--height auto|aglkf|rfnd]
```

The **scale** check needs a flight with **GPS** (outdoors, as truth - flow may or may not be the nav source), flow logged (`OF` or `ROFH`), `ATT`, and a height source (`RFND` or the AGL-KF `XKF6`). It compares the gyro-compensated flow rate to the flow rate implied by GPS velocity, per body axis.

The **sensor-rate check** needs only a gyro reference and the flow message, so it runs first and is valid on a GPS-less indoor bring-up flight - which makes it the one check you can get from the first hover on a new airframe. The node reports its gyro averaged over each flow frame, so the reference is the batch sampler's gyro (`INS_LOG_BAT_MASK`, `ISBH`/`ISBD`) averaged over the same frame where the log has it. An `IMU` message logged slower than the flow cannot follow the motion within a frame and reads the node low on its own: SFD-O4 logs with `IMU` at 25 Hz read X 0.62-0.81, and the tool advised `FLOW_HF_RATEF` 1.47, on a node the batches put at 0.94-0.99. From a slow `IMU` alone the check reports the slope but gives no wrong-rate verdict. Between them they report:

- **Sensor-rate check (run this conclusion first).** It regresses the flow node's reported body rate against the flight-controller IMU gyro during rotation. `slope ~1.0` means the sensor clocks its output at the right rate. It doubles as an orientation check: the FC IMU is in the body frame and `FLOW_ORIENT_YAW` is applied to the node's flow *and* gyro alike, so `+1.0` on both axes confirms `FLOW_ORIENT_YAW` - a 180 deg error reads `-1.0` on both, a 90 deg error swaps the axes and collapses the correlation. A slope far from 1 (e.g. ~0.5) means the **whole sensor** - flow AND its own gyro - is mis-rated, typically a DroneCAN flow node (ARK Flow/HereFlow) reporting `integration_interval` wrong or a bad `IMU_INTEG_RATE`/firmware. A `FLOW_*SCALER` **cannot** fix that (it scales `flowRate`, not `bodyRate`), so when the slope is off the helper suppresses the scaler suggestion. The fix for a HereFlow/DroneCAN node is **`FLOW_HF_RATEF = 1/slope`** (e.g. slope 0.52 -> `FLOW_HF_RATEF=1.92`): it scales flow and gyro together via `integralToRate`, so the EKF's gyro compensation stays valid - the thing the scaler can't do. The root cause is still sensor-side (the node's `integration_interval` / `IMU_INTEG_RATE` / firmware), so `FLOW_HF_RATEF` is a flight-controller-side correction, not a substitute for fixing the sensor. (`FLOW_HF_RATEF` is a SmallFastDrone-fork parameter; on stock ArduPilot the only fix is the sensor firmware.) Validated on an ARK Flow vehicle: slope 0.52 -> 1.00 and per-axis `flow/ideal` 0.50 -> 1.0 after setting it.
- **Rotation check, for drivers without their own gyro.** Pixart, CXOF, MAVLink, MSP, Upflow and SITL flow (`FLOW_TYPE` 2, 4, 5, 7, 8, 10) log the flight controller's gyro as `bodyRate`, so the sensor-rate check would compare the IMU with itself and always pass: a MAVLink flow quad (TD25) read slope 0.88/1.06 at corr 0.93, "rate looks correct", on flights where its flow's Y axis did not respond to rotation at all. For these types the helper fits the raw flow against the body rate during rotation instead, above 0.3 m. In flight only the correlation means anything - the translation that follows every tilt pushes a working sensor's slope to 1.2-2.7 - and nine flights of three working airframes read corr 0.81-0.99 against 0.03-0.65 for TD25's failing sensor, so below 0.75 it reports the sensor not measuring and suppresses the scaler suggestions. A log that never arms is taken as a hand-rocking test: rotation alone, so its slope is the scale and a slope off 1 gets a scaler suggestion, unless a cross-axis above 0.25 says the vehicle moved as well. Disarmed samples in a log that arms are the vehicle being carried and are not used; they read slopes 1.3-1.7 and cross-axis 0.3-1.0 on sensors that fly correctly. A sensor that passes by hand and fails in flight (TD25: 0.96/0.91 by hand) points at what flight adds - vibration, prop wash, or the surface at flying height.
- **`flow/ideal`** per axis - measured flow / GPS-implied flow = the scale error; prints the suggested `FLOW_F*SCALER` (forward motion -> `FYSCALER`, sideways -> `FXSCALER`), **only when the sensor-rate check passed**.
- **`corr`** and the **motion split** - each axis is fit only on samples where its own body-frame motion dominates, so a flight that does forward/back and strafe in separate segments calibrates both. An axis with too few samples is reported "not exercised" rather than given a garbage value.
- **`cross-axis`** per axis - flow that leaked onto the other axis during this motion. High (>15%) on a reliable axis means the flow frame is rotated **or the compass/yaw is wrong** - a per-axis scale cal cannot fix a rotation, so fix orientation/compass first. **But read it against the flight profile first.** Each sample is assigned to whichever body axis its motion dominates, so a leg flown diagonally - 30 to 60 degrees off the nose - lands in one axis' bucket while carrying most of its motion on the other, and the helper counts that genuine motion as leakage. The same airframe twenty minutes apart read 1% on a flight of pure fore-aft and strafe legs and 20% on one that flew diagonals. The test that separates them is to bin the off-axis flow by course-relative-to-nose: on `|rel|` within 20 degrees of 0, 90 or 180 the leakage was 5-7% on both flights, and only the 25-65 degree buckets were high. An orientation error also cannot appear between two flights with no hardware change, so a cross-axis figure that moves between sorties is the profile, not the frame.

`--height` picks the range source, and **the default is raw `RFND.Dist`** - the honest reference. `aglkf` uses the AGL-KF height (`XKF6.HAgl`) that the EKF actually feeds the flow fusion when `EK3_OPTIONS` bit 4 is set.

It is tempting to calibrate against `aglkf` on the grounds that matching the height the EKF uses makes the EKF's flow velocity correct by construction. **Do not** - the AGL KF is a filtered product, and any lag or attenuation in it lands directly in the fitted scale. On an ARK Flow octaquad the same flight read `flow/ideal` 0.55 with `corr` 0.87 against `XKF6.HAgl` and 0.97 with `corr` 0.97 against `RFND.Dist`; the AGL KF lagged the rangefinder by 0.7 s, and calibrating against it would have baked a bogus +650 scaler into a sensor that was already correct. Calibrate the sensor against the rangefinder, validate the rangefinder against GPS Doppler (below), and fix the AGL KF as a separate problem. Use `--height aglkf` only to measure how much the AGL KF is distorting things - a big gap between the two runs is a bug report about the AGL KF, not a calibration result.

`--gps-lag` scans for the flow/GPS time alignment and reports what it picked. Treat it as diagnostic, not truth: on one airframe it preferred 0.35-0.45 s while an independent check - raw GPS velocity against the EKF's delay-compensated velocity - put the real lag near 0.10 s. If the fitted scale moves a lot with the lag, the fit is weak; if it barely moves, the alignment is right.

Key interpretation rules (these are why the helper exists - each was a real misdiagnosis):

- **The onboard `FlowCal` is structurally blind to a whole-sensor rate error.** It fits flow against the sensor's *own* gyro (`bodyRate`) and only samples during rotation; if both flow and gyro are scaled by the same factor it sees perfect consistency and reports `no better scalar`. `flowX ~ bodyX` "looking good" is the same trap - it's internal consistency, not absolute scale. Only an external reference (the FC IMU, or GPS over a known height) exposes it. This is exactly what the sensor-rate check is for.
- A `FlowCal` `no better scalar` can ALSO mean the residual is not scale-shaped, i.e. a **rotation/orientation** error it cannot fit. Chase orientation, not the scaler, when cross-axis is high.
- **`flow/ideal != 1` is ambiguous between flow scale and height.** `ratio ~= height_used / true_height` when the flow is actually correct, so a half-reading rangefinder and a half-scale flow look identical. Validate the height independently: regress `dRFND/dt` against GPS-Doppler climb rate (`-VZ`) - terrain- and flow-independent; slope ~1 means RFND is right. Baro climb is often inflated near ground (prop wash), so do not trust baro/EKF altitude as the height reference.
- **Hovering near the rangefinder's max range truncation-biases the scale downward.** Samples above the range cap are dropped, so only the short readings survive, the height used comes out low, the GPS-implied flow comes out high, and `flow/ideal` comes out low. On an octaquad calibrating at 8-9 m against a cap of 8 m this read 0.75 on an axis that was actually 1.03 - and it read "reliable" with `corr` 0.96, because truncation biases the fit without scattering it. The helper now caps at `RNGFND1_MAX` and warns when more than 20% of samples sit within 10% of it; a degenerate height spread (p5 close to the mean) is the fingerprint. Calibrate well inside the sensor's range.
- **The sign convention is not obvious and the helper used to get it wrong.** `writeOptFlowMeas` negates the raw flow before compensating (`AP_NavEKF3_Measurements.cpp`, `flowRadXYcomp = -rawFlow + bodyRate`) while `ROFH`/`OF` log the driver's pre-negation values. Comparing the logged fields straight against the EKF's `losPred` model reports "sign inverted" on every log regardless of `FLOW_ORIENT_YAW`. The helper negates for you; a residual negative slope now means a real orientation problem.
- A scale calibration that "keeps the same values" can mean the flight was **one-directional in the body frame** - yawing the nose to face the direction of travel puts ground left/right onto the forward axis. Strafe (hold heading, translate sideways at >1.5 m/s) to exercise the X axis.
- Comparing the *EKF velocity* (`XKF1.VN/VE`) to GPS overstates the scale error vs the raw flow because of EKF filtering; this helper's body-axis `flow/ideal` is the honest number.

## Does the flow measure motion? (`flow_imu_check.py`)

```bash
python3 .claude/skills/log-analyze/flow_imu_check.py <log.bin> [--window 0.5] [--lag-quality Q] [--lag-max-ms 300] [--lag-trace]
```

Needs no GPS, so it answers the question an indoor flight raises: is the flow measuring the vehicle's motion, or is the EKF navigating on noise? Over short windows it compares the velocity change the flow implies with the velocity change the accelerometers integrate to. Integration drifts, but not over half a second: a 0.1 m/s/s accel bias is 0.05 m/s there.

- Flow side: compensated flow (`bodyRate - flowRate`, as the EKF fuses it) times the raw range finder's slant range gives two body-frame velocity components, averaged over +-0.1 s; with the EKF's vertical velocity they solve for north and east. Single raw samples are too noisy to difference - without the averaging the same log read correlation 0.02 where it reads 0.84.
- IMU side: `R*(acc - bias) + g` integrated over the window, with the EKF's attitude (`XKQ`, else `ATT`) and accel bias (`XKF2`).

It prints slope, correlation and rms error of flow dV against IMU dV, pooled over north and east, by flow quality, height and quality-latch state, with the flow's lag behind the IMU scanned. With GPS in the log it adds GPS dV against the IMU, which validates the reference itself, and flow against GPS.

Reading it:

- **Flow that measures motion reads slope near 1 and correlation well above 0.5.** SITL flow: 1.00 / 0.99. The SFD-O4 flow sensor outdoors: 0.6-0.97 at its quality 100-255. GPS against the IMU on the same logs: 0.92-0.98 wherever the vehicle moved enough to measure.
- **Read the quality rows to find the sensor's own threshold; quality scales are not shared.** The TD25 MAVLink flow sensor (MicoAir743v2) tracked the IMU at 0.72-0.94 at quality 60 and above, about 0.5 at 50-59 and not at all (about 0.1) below 50. That is what `EK3_FLOW_QMIN` should be set from, and it is why its latch was right on the 16 October flights: most of both flew below 50.
- **The EKF row is a control, not a verdict.** The EKF's velocity follows the IMU by construction. When it reads a slope near 1.1, the logged IMU (filtered and decimated) is attenuating dynamic acceleration; divide the flow slope by it before calling the flow scale wrong.
- **Too little motion means nothing to judge.** When the IMU dV rms is below about 0.1 m/s (a steady hover), every correlation drops, flow's included.
- **The lag scan is broad.** With 0.5 s windows the correlation plateaus over about 100 ms. Use `--window 0.25 --lag-quality <a quality the sensor is good at> --lag-trace` to see the shape, and treat the peak as indicative. TD25's MAVLink flow peaked at 80-180 ms, against `EK3_FLOW_DELAY` 30; SFD-O4's at 40-80 ms.
- Windows need a good range above 0.3 m and tilt under 35 deg. SITL logs the IMU and flow at about 7-8 Hz under speedup; use `--window 1.5` there.

**Finding `FLOW_HGT_MIN`, the sensor's focus height.** Flow quality does not show it: on the TD25 sensor quality was flat from 0.1 m to 2.5 m (indoors median 47-58, outdoors 130-150), set by the light and the surface. What fails below the focus height is accuracy, and normal flights spend too little time low, level and moving sideways to measure it. A hand-carried test does, props off and `LOG_DISARMED` 1: hold the vehicle level over the floor it flies on, in its usual light, and slide it briskly back and forth (strokes of 0.5-1 m, forward/back then sideways) for about 15 s at each of 5, 10, 15, 20, 30 and 50 cm on the range finder, pausing still between heights. Then

```bash
python3 .claude/skills/log-analyze/flow_imu_check.py --disarmed --min-range 0.02 <log.bin>
```

and read the height rows: `FLOW_HGT_MIN` is the lowest band where flow against the IMU still reads correlation about 0.7 or more with a slope near 1, with some margin. Below it the flow is discarded in flight (and fused as zero at rest), so it must sit below the lowest height the vehicle is meant to fly on flow; a focus height above that is a sensor or mounting problem, not a parameter to raise. If every band reads low, the light or the surface is the limit, not the height - repeat in good light to separate the two.

## Did the autopilot die, or did the vehicle? (`log_health.py`)

When a log **stops mid-flight**, the first question is whether the flight controller failed
(out of memory, deadlock, watchdog, hard fault) or whether it simply lost power with the
vehicle still airborne. Do not infer this from the shape of the ending -- gather the evidence:

```bash
python3 .claude/skills/log-analyze/log_health.py <log.bin> [--tail N] [--stacks-all]
```

It reports, in one pass: the **time base** (raw `TimeUS` vs the normalised times
`log_extract.py` prints -- confusing the two makes a log look empty in the window you asked
for); **free memory over time** (flat rules out a leak); **internal errors** (`PM.InE/ErrL/ErC`);
**per-thread stacks** (a scripting deadlock or overflow shows here); the **dataflash buffer**
(if it was starving, the ending is a logging failure, not a controller one -- and it bounds how
much data the stop cost); the **last timestamp per message type**; and the final statustexts.

Reading it:

- Every type stopping within a few ms of the others is a **whole-system stop** -- power or
  fault. Slow types trailing off first is a logging problem instead.
- A clean sweep plus an abrupt stop while airborne points at **power**, but "the FC had power"
  is only provable from the *next* boot. Check for a following log, for a zero-length
  `crash_dump.bin` (no hard fault was captured), and for `STAT_BOOTCNT`.
- Startup is not steady state, so the first 10 s are excluded from the trend verdicts: the
  first `PM` carries a boot-transient `MaxT` of hundreds of ms and the first `DSF` samples are
  taken while the buffer is still filling with format headers. Judging a flight on either
  reports a fault that is not there.

## Thrust map: is the calibration wrong, or is the vehicle not delivering? (`thrust_check.py`)

```bash
python3 .claude/skills/log-analyze/thrust_check.py <log.bin> [--spin-max-pwm 1950] [--from S --to S]
```

Specific force along body -z **is** thrust: there is no gravity in an accelerometer reading, so
`IMU.AccZ / -g` is thrust in g at whatever `CTUN.ThO` was commanding, at any attitude. The tool
buckets that by throttle across the whole flight and compares it to the thrust line the vehicle
believed (parsed from a `ThrustCal` statustext when present).

Two filters make it honest, and both matter:

- **Reject samples with a motor at `MOT_SPIN_MAX`.** The mixer has clipped, so the commanded
  throttle is not what was flown, and including them makes a healthy map look short.
- **Read the per-bucket errors, not the least-squares line.** Hover has thousands of samples
  and the high end a handful, so a naive fit is dominated by the end that matters least.

The **hover row is the anchor**: a hovering vehicle makes 1.00 g by definition, so whatever the
map predicts there is its low-end error. Distinguishing the two failure modes is the whole
point -- a map can be accurate across the range the vehicle actually works in while the vehicle
still under-delivers because the *pack* is failing. A slope error and a delivery shortfall look
identical if you only measure at one throttle.

## Baro thrust compensation: what should BARO1_THST_SCALE be? (`baro_thst_cal.py`)

```bash
python3 .claude/skills/log-analyze/baro_thst_cal.py <log.bin> [--filt HZ] [--from S --to S] [--plot out.png]
```

The firmware subtracts `BARO1_THST_SCALE * lpf(throttle_out, BARO_THST_FILT)` from the raw
pressure (`AP_Baro.cpp`, `thrust_pressure_correction`). Calibrate it from a log where the
airframe was **physically fixed** -- clamped, or held nose-down so the wash goes sideways and
nothing lifts -- while the throttle was ramped in ACRO. With the vehicle not moving, every
Pascal the baro moves is the thrust effect, so SCALE is the slope of `BARO.Press - P0` against
the filtered `MOTB.ThrOut`. No altitude truth is needed, which is why this is the method: a
real hover has none (the baro *is* the EKF height source) unless a trusted down-facing
rangefinder is available, and the tool does not implement that variant.

What it does, and why each step matters:

- Fits `BARO.Press` (raw; `CPress` is the compensated one), so the answer is the total value
  to set whatever the log already had. Throttle is `MOTB.ThrOut`, the exact signal the firmware
  filters; `CTUN.ThO` differs under mixer limiting.
- Replicates the firmware low-pass and scans cutoffs, so the same run says whether
  `BARO_THST_FILT` is right. A small quad's baro followed throttle with ~0.1 s delay, so
  1-1.5 Hz won and the 1 Hz default was left alone.
- Fits through the origin on settled samples only; mid-step the model error is filter lag,
  not scale information.
- **Read the bucket column and set the hover-band value.** The response is usually mildly
  convex (-180 Pa/thr at idle to -300 at 0.28 throttle on a 4" quad) and a linear parameter
  cannot follow it. The recommendation is the slope inside `MOT_THST_HOVER +- 0.03`; that
  leaves low throttle slightly over-compensated and the top end under, which is the right
  trade for altitude hold.

Traps:

- The accelerometer cannot tell a clamped vehicle from a free hover (|acc| = g in both). The
  tool prints attitude, |acc| and gyro and warns when the throttle history looks like a hover,
  but only the operator knows how the run was done. If the vehicle moved, the fit is
  meaningless.
- Baseline P0 is taken armed, just before throttle-up, in the run's own attitude. Leave 2-3 s
  armed at idle before ramping.
- Ambient drift aliases straight into the slope because a ramp is monotonic in time. Keep
  runs under a minute and look at the printed baseline std.
- Only sensor 0 has a `THST_SCALE` parameter; BARO2 is fitted for information. Check that
  `BARO_PRIMARY` stays 0.

Reference: FPV-4C-J3, 2026-08-20 -- two nose-down ramps gave -260 and -274 Pa/thr
(BARO2 about -200), hover band -271, recommendation -270. The raw error at hover throttle was
3.7 m, which is what an unexplained climb in a baro-only altitude mode on a small quad
looks like.

## Is the baro usable for altitude control, and is the vertical chain ready? (`baro_health.py`)

```bash
python3 .claude/skills/log-analyze/baro_health.py <log.bin> [--from-time S --to-time S] [--table] \
    [--hover-from S --hover-to S]
```

Run this before judging ALT_HOLD/VALT behaviour, or any time an altitude mode was rough. Per
flight segment (NOT_LANDED..LAND_COMPLETE, motor e-stops flagged) it prints a spool-up table
of throttle against baro-minus-EKF while still landed and through lift-off, then a hover
block: baro-EKF mean/std/min/max, baro high-pass noise and climb-rate std, EKF height test
ratio and height source, GPS fix and VZ noise (and whether EK3_SRC1_VELZ is leaning on it),
VIBE and clip count, accel Z std, throttle against the learned hover throttle, and PSCD/PIDA
tracking with PSC_D_ACC_P against the hover-throttle rule of thumb. `--table` gives a 1 s
trace over each segment.

What it separates, which a CTUN plot does not:

- **Ground effect / prop wash on the static port:** the baro falls metres while the vehicle
  has not moved, snaps back within 2 s of lift-off, and dips again whenever below ~2 m AGL.
  neros 2026-08-21: -3.6 m at ThO 0.06 and -10.3 m at 0.14 still on the ground, EKF dragged
  to -5 m on a slow spool-up, +-2.5 m bounces on the way down, which ALT_HOLD answered with a
  throttle cut, an e-stop and a 4 g impact. The fix is shielding/relocation and a downward
  rangefinder for the last metres. BARO1_THST_SCALE is the wrong tool: it compensates a
  free-air, thrust-proportional error and would put the same metres into free-air altitude.
- **Free-air thrust error:** a baro-EKF offset that scales with throttle away from the
  ground; fit it with `baro_thst_cal.py` (previous section).
- **Vibration-limited vertical loop:** VIBE above ~30 m/s2 or a climbing clip count with PIDA
  Act std >> Tar std means the accel feedback is noise, and PSC_D_ACC_P/I may have been cut
  to keep the throttle quiet. Nothing is tunable vertically until the vibration is fixed;
  `batch_fft.py --type accel` shows where it is (neros: 40 m/s2 RMS at the 133 Hz motor
  fundamental).
- **The vertical gains against the rule of thumb:** P ~ 0.1 x MOT_THST_HOVER and I ~ 2x P on
  4.7, where PSC_ACCZ_P/I became PSC_D_ACC_P/I scaled by 0.1; on 4.6 the same rule reads P ~
  MOT_THST_HOVER. The tool flags P below 0.3x the rule. Until 2026-11-15 it compared the 4.7
  name against the 4.6 rule, which reads every 4.7 vehicle 10x low: a six-airframe 4.7 fleet
  at 0.019-0.025 against hovers of 0.13-0.16 was flagged "strangled" on every log, and the
  neros's 0.01/0.02 against a 0.155 hover, quoted here as the detuned example, is 0.65x the
  rule. It was cut from the 0.05/0.1 defaults, which suit a hover near 0.5.
- **What the EKF is surviving on:** GPS VZ aiding (EK3_SRC1_VELZ=3) carries an outdoor hover
  through baro bounces; indoors or without a fix the same setup falls over.

Segments come from EV ARMED/DISARMED and NOT_LANDED/LAND_COMPLETE; a log that starts armed
(rotated mid-flight) still gets one. The hover window is the quietest 20 s of throttle;
override it with `--hover-from/--hover-to` when the quiet part is not the part you care about.

## Did an EKF change move the flight? (`replay_sweep.py`)

Replay re-runs the estimator on the sensor stream a flight actually recorded, so
for an estimator change it outranks any SITL A/B: the A/B tests the scenario you
thought of, Replay tests the one that happened. Use it whenever a change touches
EKF code that a real flight motivated.

```bash
# before the change, on the current build
python3 .claude/skills/log-analyze/replay_sweep.py --label before --out before.json \
    --keep-dir /tmp/sweep logA.bin logB.bin logC.bin
# ... change the code, ./waf copter ...
python3 .claude/skills/log-analyze/replay_sweep.py --label after --out after.json \
    --keep-dir /tmp/sweep logA.bin logB.bin logC.bin
python3 .claude/skills/log-analyze/replay_sweep.py --compare before.json after.json
```

It reports, per log, the optical-flow recovery statustexts Replay emitted and the
peak horizontal excursion per re-run core, and flags any row that moved.
`--param NAME=VALUE` passes an override through to Replay, `--build` builds the
tool first.

Two things it handles that cost time every time they are met by hand:

- **Replay logs its re-run cores at `C+100`.** `C<100` in the output BIN is the
  original flight passed straight through, so reading `XKF1` unfiltered
  reproduces the flight's own peak excursion exactly and looks like a result.
  The tool reads only `C>=100`, and says so if there are none.
- **Counting resets from statustexts is only sound if the source log carries
  none of its own.** The tool scans the source first and prints a NOTE when it
  does, rather than letting a contaminated count read as clean.

**Copy the log off `/mnt/c` first.** Replay reads the source log message by
message, and over WSL's 9p mount that dominates everything else: log12 took
**3039 s** read from `/mnt/c` and **2 s** from a copy on the WSL filesystem, the
same binary and the same output. A sweep that looks CPU-bound on this machine is
almost always waiting on 9p. `cp` the logs to the scratchpad and pass those paths.

A flight flown without `LOG_REPLAY` has no `RFRH` records and cannot be replayed
at all, however good the data is; those logs are reported as skipped.

Name a log by path, or by bare name with `AP_LOG_ROOTS` set. Names collide - there
are 24 files called `log7.bin` on the primary machine - so an ambiguous name is
refused rather than guessed, and `ardupilot-pr-analysis/find_log.py` resolves it
against a fingerprint.

## What else did it move? (`replay_fleet.py`)

`replay_sweep.py` checks the flight a change was written for. Before an
unflown EKF change ships, replay every replayable log you have through the
build without it and the build with it. A fix can pass its own test, its own
flight and a review, and still cost another airframe seconds of bad velocity
on a flight nobody thought to replay. On SmallFastDrone's refresh16 a PR's
review fix (drop a pending flow velocity set once ordinary fusion has passed
both axes) did exactly that: 336 of 360 logs replayed identically, and in
one of the 24 that moved, a throw quad's, throws took 2.81, 3.28 and 8.68 s
to come within 1 m/s of GPS against 2.01, 0.60 and 1.16 s without it.

```bash
S=.claude/skills/log-analyze/replay_fleet.py
python3 $S find /path/to/logs /path/to/more > fleet.txt     # logs that log RFRH frames
python3 $S cache fleet.txt ~/replay-cache/fleet > local.txt # off the 9p mount, once
./waf replay && cp build/sitl/tool/Replay /tmp/Replay.before
# ... make the change, then the same for /tmp/Replay.after: each build replaces the binary
python3 $S run /tmp/Replay.before local.txt out/before      # --jobs N, default half the cores
python3 $S run /tmp/Replay.after local.txt out/after
python3 $S compare out/before out/after                     # --detail lists EKF messages
python3 $S recover out/before out/after --after "EKF Source Set 2"
```

- `run` replays with `--force-ekf3` (`--no-force-ekf3` keeps the log's own
  choice) in a scratch directory per log. It keeps the re-run cores'
  (`C>=100`) `XKF1` and `XKF5` rows, `GPS`, `MSG` and the EKF3 lines Replay
  printed in `OUTDIR/NNNN.pkl`, and deletes the BIN, so 360 logs take about
  400 MB rather than tens of GB. It resumes where it stopped, and refuses an
  `OUTDIR` holding a sweep of another binary, argument set or list. `compare`
  warns when both runs used the same binary, which is what a forgotten copy
  between builds looks like. Rows too short for their message, a record a
  corrupt log cut off or another message written under `MSG`'s id, are left
  out of `compare` and `recover`, and a NOTE says how many.
- `compare` counts the logs that replayed identically: every re-run `XKF1`
  row and every EKF3 message the same. For each log that moved it reports:
  - when it first moved;
  - the largest velocity, position and yaw difference per core;
  - how long the flow disagreed with the state by more than `--limit` m/s
    (`XKF5` `FIX`/`FIY`, logged in mrad/s, times `HAGL`, above 0.3 m);
  - the velocity error against a 3D-fix GPS.

  The flow measure needs no GPS, so it judges flow-only flights too. The
  report ends with the flow time summed over all the logs that moved.
- `recover` times how long each re-run core takes, from each occurrence of
  a statustext, to come within `--within` m/s of GPS and stay there for
  `--hold` s. Use it for a source switch, a throw, or any event the vehicle
  announces. Pass three runs (old, new, and new without the suspect commit)
  to pin a regression on one commit.

The numbers say what moved, not whether it got worse. Once their cores
diverge, flow-only flights move both ways from one build to the next, and a
total can hide one flight that got much worse. Read the per-log lines, and
A/B a suspect commit by building without it, as the refresh16 regression
was.

## Tuning: is it noise, damping, or gain? (`gyro_fft.py`, `rate_response.py`, `filter_phase.py`, `rate_band.py`, `batch_fft.py`)

The first three answer the question a tuning session actually turns on: **is the vehicle noisy,
or is it over-filtered?** Those demand opposite changes, and a `VIBE` number cannot tell them
apart. Run them in this order -- each one's answer decides whether the next matters. The last
two are for the band above 10 Hz that `rate_response.py` cannot judge, and for logs that carry
batch-sampler blocks instead of raw gyro logging.

All of them take `--from-time/--to-time` on the same clock as `log_extract.py` (the first
message of the log is zero, so effectively `TimeUS/1e6`). Check the sample count each one
prints against window length x log rate: a short count means the window ran off the end of
the log, and the numbers are from the wrong flight segment. An earlier version zeroed the
clock at the first *data* message instead, which put every window 25-30 s late on an
arm-triggered log and analysed the landing when asked for the hover.

### 1. What did the filters remove? (`gyro_fft.py`)

```bash
python3 .claude/skills/log-analyze/gyro_fft.py <log.bin> --from-time S --to-time S [--axis roll]
```

Needs `INS_RAW_LOG_OPT` 9: bit 0 picks the primary gyro and bit 3 logs it before and after the
filters. Bit 3 alone (8) logs nothing. The backend logs raw samples at instance `I` and
filtered samples at `I + gyro_count`, so the difference between the two spectra **is** the
filter chain -- measured, not modelled. It prints per-band attenuation, decodes the notch
configuration, and flags the two config faults below.

**Do not set `LOG_BITMASK` bit 19 (IMU_RAW, 524288) to get this.**
- `INS_RAW_LOG_OPT` bit 0 is enough on its own. Bit 19 (`should_log_imu_raw()`) adds every
  IMU's gyro and accelerometer at the sensor rate, before and after the filters, and stops
  the batch sampler.
- On a 4 kHz H743 quad it asked the logger for about 0.9 MB/s:
  - armed, only 245-310 KB/s reached the card and 850,503 messages were dropped;
  - the raw gyro survived in about 35 ms bursts, too short to resolve a motor line;
  - slow loops doubled, and a Lua applet's analysis ran more than six times slower.
- `INS_RAW_LOG_OPT` 9 alone is about 260 KB/s at 4 kHz: two 32-byte `GYR` records per
  sample. Make room by clearing PID logging (bit 12) for that flight, and check `DSF.Dp` is
  0 afterwards.

- **The 0-10 Hz band is the vehicle moving and must pass through.** Low attenuation there is
  correct. Judge the filters on the motor bands only.
- **Compare a hover window against a loaded window.** A notch that only covers the fundamental
  at one throttle shows up as attenuation that falls off under load.
- **If post-filter noise above 5 Hz is a few tenths of a dps and the controller output above
  10 Hz is under ~0.1% of authority, there is no noise problem.** Filtering harder from there
  buys nothing and costs phase. Say so instead of tightening.

Two faults it detects automatically, both seen together on a 2026-08-04 spray quad:

- `INS_HNTCH_HMNCS` is a bitmask where bit *n* selects harmonic *n+1*, so `10` (`0b1010`) is the
  2nd and 4th **and skips the fundamental**. That left the fundamental the worst-filtered band
  on the aircraft (-20 dB) while the harmonics were superb (-51 to -64 dB).
- `INS_HNTC2_REF=0` with `INS_HNTC2_MODE=1`. `AP_Vehicle::update_dynamic_notch` returns early on
  a zero reference, so **the notch does not track** -- it is a fixed notch at `FREQ` whatever the
  mode claims. It covered the fundamental at hover and lost it as the tank filled.

### 2. Under-damped, under-gained, or saturated? (`rate_response.py`)

```bash
python3 .claude/skills/log-analyze/rate_response.py <log.bin> --from-time S --to-time S
```

Turns `RATE.*Des` -> `RATE.*` into a closed-loop transfer function per axis. A large rate error
has three causes with three different fixes, identical in a standard deviation and obvious here:

| signature | meaning | fix |
|---|---|---|
| peak above 0 dB | under-damped; damping ratio is printed | more D (or less P) |
| below 0 dB from the bottom, no peak | under-gained, never catches up | more P |
| output RMS concentrated above 10 Hz | noise reaching the motors | filter, do not tune |

Target damping ratio is ~0.5; ~0.2 is ringy, above ~0.7 sluggish.

**Do not believe anything above ~10 Hz.** `RATE.*Des` comes from the angle controller acting on
AHRS attitude, which is integrated from the same filtered gyro that produces `RATE.*` -- demand
and response share a noise source, so where both are noise the coherence goes high and the gain
reports the ratio of two noise floors. That manufactured +15 to +29 dB "resonances" at 34-37 Hz
on all three axes of a quad with no mode near there. The peak search is capped for this reason;
corroborate any high-frequency peak in `gyro_fft.py`'s post-filter spectrum, where there is no
shared-source problem.

### 3. What is the filtering costing? (`filter_phase.py`)

```bash
python3 .claude/skills/log-analyze/filter_phase.py <log.bin> [--at-freq 41.6] \
    [--set INS_GYRO_FILTER=40 --set INS_HNTC2_ENABLE=0]
```

Rebuilds the chain from the log's own parameters using ArduPilot's exact coefficient formulas
and reports gain and phase across the control band. `--set` overrides parameters and prints a
side-by-side comparison, so a proposed change can be priced in degrees of phase before flying.

**Validate the model before quoting its phase numbers**: compare its gain column against
`gyro_fft.py`'s measured per-band attenuation on the same window. Agreement to ~1 dB is what
makes the phase column credible.

The usual finding is that `INS_GYRO_FILTER` and `ATC_RAT_*_FLTD` have been walked down to quiet
an axis that was never noisy, and are now the reason it will not damp. Note the ArduCopter
default for `FLTT`/`FLTD` is 20 Hz (`AC_AttitudeControl_Multi.h`); the common guidance to set
`FLTD = INS_GYRO_FILTER / 2` only makes sense when `INS_GYRO_FILTER` is itself at the
noise-driven limit, which the first tool tells you.

### 4. Where is the band, which axis owns it, and is the loop driving it? (`rate_band.py`)

```bash
python3 .claude/skills/log-analyze/rate_band.py <log.bin> --from-time S --to-time S [--band 15 40] \
    [--vs <log2.bin> --vs-from S --vs-to S] [--png out.png]
```

`rate_response.py` stops at ~10 Hz. For a hump above that -- 15-40 Hz on a small quad -- this
reads RATE/PIDR/PIDP/PIDY and prints, for the band: rate, output and demand RMS per axis and at
the dominant peak, the P-against-D split of the output, coherence and phase rate -> output and
axis -> axis, a per-second trend, and with `--vs` the same for a second log plus the deltas.
Two mechanisms live in this band, look alike in a PSD, and need opposite fixes:

| signature | meaning | fix |
|---|---|---|
| one axis dominates; rate -> out coherence ~1 with output lagging 130-150 deg; D term > P term; broad, bursty, no harmonic; frequency moves with gain | that axis's rate-loop crossover with thin phase margin | lower that axis's D (and P with it, to hold the P/D corner), or buy phase (INS_GYRO_FILTER, FLTD up). Not a notch: it moves the crossover and costs phase below it |
| same frequency on roll, pitch and yaw, in phase across axes, pre-filter on every IMU, sharp, often a harmonic; frequency fixed | structural / vibration | static notch (INS_HNTC2) or mechanical |

**Measure a gain change with three numbers that move in different directions if it is wrong:**
in-band rate and output RMS from here, the closed-loop damping at the low-frequency peak from
`rate_response.py` (must not fall), and the rate error RMS it prints (must not rise). On
2026-08-21 an FPV quad flying equal roll and pitch gains had a 25 Hz roll-only band; cutting
roll P/I 12% and D 16% took it down 44% at the peak and 29% across 15-40 Hz with the 9 Hz
damping unchanged (zeta 0.45 -> 0.44), rate error down, and the peak moved 26 -> 24 Hz -- the
loop-mode signature. Roll had less inertia than pitch, so equal gains made roll the hot axis.
ANG_P and P-only cuts barely touch a D-dominated band; read the D/P column before picking the
knob.

### 5. Spectrum per IMU, pre- and post-filter, from the batch sampler (`batch_fft.py`)

```bash
python3 .claude/skills/log-analyze/batch_fft.py <log.bin> --from-time S --to-time S [--type gyro|accel] \
    [--fmax 1000] [--band 15 40]
```

The fallback when a log has `INS_LOG_BAT_MASK` blocks but not `INS_RAW_LOG_OPT` bit 3 (most
logs). Assembles ISBH/ISBD blocks per instance and prints per-band RMS and peaks per axis in
physical units (`ISBH.mul` is the int16 scale factor: `sample / mul` is rad/s or m/s^2), and
where pre- and post-filter blocks both exist the attenuation per band. Use it to:

- see the motor fundamental and harmonics at the sensor rate and check the notch covers them
  on **every** IMU -- `INS_HNTCH_OPTS` without EnableOnAllIMUs (8) notches the primary only,
  and the other IMUs' post-filter spectra still carry the motor line;
- confirm a band `rate_band.py` found is physical: present pre-filter, on more than one IMU.

Blocks are not simultaneous across instances and a 20 s window holds only 2-4 per instance, so
read attenuation as a trend and do not quote narrow-band differences of a few percent.

### Order of operations when the notch is wrong

Fix the notch **first and alone**, then re-measure. Only once the fundamental is genuinely
attenuated can the low-pass cutoffs come back up, and only then is it worth touching gains --
otherwise each change is being judged against a moving noise floor.

## Standard Workflow

### Step 1: Overview (ALWAYS do this first)

```bash
python3 .claude/skills/log-analyze/log_extract.py overview <logfile>
```

This gives you: message types with counts and fields, key parameters (including tuning PID gains, notch filter config, motor settings), flight modes, arm/disarm events, and errors. Read the output carefully before proceeding.

**For .tlog files:** The overview also shows source systems (vehicle, GCS, peripherals), status text messages, and suggests the vehicle system ID. Use `--system <id>` to filter by source system:

```bash
# Show overview filtered to vehicle only (eliminates GCS noise)
python3 .claude/skills/log-analyze/log_extract.py overview <logfile.tlog> --system 5
```

### Step 2: Targeted Extraction

Based on what the overview reveals, extract specific data:

```bash
# EKF data for core 0
python3 .claude/skills/log-analyze/log_extract.py extract <logfile> \
    --types XKF1 --condition "XKF1.C==0"

# Multiple types, specific fields
python3 .claude/skills/log-analyze/log_extract.py extract <logfile> \
    --types BARO,RFND --fields Alt,Dist

# Time window
python3 .claude/skills/log-analyze/log_extract.py extract <logfile> \
    --types ATT --from-time 10.0 --to-time 30.0

# Reduce output for large datasets
python3 .claude/skills/log-analyze/log_extract.py extract <logfile> \
    --types IMU --decimate 10 --limit 0
```

### Step 3: Statistics

Compute min/max/mean/std/percentiles without custom scripts:

```bash
# Stats for specific sources
python3 .claude/skills/log-analyze/log_extract.py stats <logfile> \
    --sources "RATE.YDes,RATE.Y,RATE.YOut,PIDY.P,PIDY.D"

# Stats using types/fields syntax
python3 .claude/skills/log-analyze/log_extract.py stats <logfile> \
    --types RATE --fields YDes,Y,YOut --from-time 10 --to-time 30

# Stats with condition filter
python3 .claude/skills/log-analyze/log_extract.py stats <logfile> \
    --types XKF4 --fields SV,SP,SH --condition "XKF4.C==0"
```

Output includes: Count, Min, Max, Mean, Std, P5, P50, P95 for each field.

### Step 4: Multi-Source Comparison

Compare data from multiple sensors aligned to a common time grid:

```bash
# Altitude: BARO vs RFND vs EKF vs GPS vs CTUN
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe altitude

# Attitude: actual vs desired roll/pitch/yaw
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe attitude

# Vibration: raw accel + VIBE values
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe vibration

# EKF variances and health
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe ekf_health

# RC input vs output
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe rc

# PID components per axis
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe pid_yaw
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe pid_roll
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe pid_pitch

# Rate tracking per axis (desired vs actual vs output)
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe rate_yaw
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe rate_roll
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe rate_pitch
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe rate_all

# Motor outputs
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe motor_output

# Controller RMS values (oscillation indicator)
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> --recipe ctrl_rms

# Custom comparison (prefix with - to negate)
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> \
    --sources "BARO.Alt,RFND.Dist,-XKF1.PD"
```

### Step 5: Plot (when visual analysis helps)

```bash
# Plot a recipe
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --recipe altitude --output /tmp/altitude.png

# Plot PID components (great for oscillation diagnosis)
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --recipe pid_yaw --from-time 30 --to-time 35 --output /tmp/pid_yaw.png

# Plot rate tracking
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --recipe rate_yaw --output /tmp/rate_yaw.png

# Plot controller RMS
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --recipe ctrl_rms --output /tmp/ctrl_rms.png

# Plot custom sources (same syntax as compare --sources)
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --sources "RATE.YDes,RATE.Y" --output /tmp/yaw_tracking.png

# Plot specific fields from a message type
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --types XKF4 --fields SV,SP,SH --output /tmp/ekf_var.png

# Time-windowed plot
python3 .claude/skills/log-analyze/log_extract.py plot <logfile> \
    --recipe altitude --from-time 10 --to-time 60 --output /tmp/takeoff.png
```

After generating a plot, read the image file to view it.

## Available Recipes

| Recipe | Description | Sources |
|--------|-------------|---------|
| `altitude` | Altitude comparison | BARO, RFND, EKF, CTUN/QTUN |
| `attitude` | Attitude actual vs desired | ATT Roll/Pitch/Yaw + Des |
| `vibration` | Vibration analysis | IMU AccXYZ, VIBE XYZ |
| `ekf_health` | EKF variances | XKF4 SV/SP/SH/SM/SVT |
| `rc` | RC input vs output | RCIN/RCOU C1-C4 |
| `pid_roll` | Roll PID components | PIDR P/I/D/FF |
| `pid_pitch` | Pitch PID components | PIDP P/I/D/FF |
| `pid_yaw` | Yaw PID components | PIDY P/I/D/FF |
| `rate_roll` | Roll rate tracking | RATE RDes/R/ROut |
| `rate_pitch` | Pitch rate tracking | RATE PDes/P/POut |
| `rate_yaw` | Yaw rate tracking | RATE YDes/Y/YOut |
| `rate_all` | All axes rate tracking | RATE Des/Act all axes |
| `motor_output` | Motor outputs | RCOU C1-C4 |
| `ctrl_rms` | Controller RMS values | CTRL RMSRollP/D, PitchP/D, Yaw |

## Analysis Methodology

1. **Extract data first, theorize second.** Always run `overview` then targeted extractions before forming hypotheses.
2. **Cross-check multiple sensors.** Never trust a single source. Compare EKF estimate against raw sensors (baro, rangefinder, GPS).
3. **Check the events timeline.** ARM/DISARM, mode changes, and errors give crucial context.
4. **Filter EKF by core.** XKF* messages have a `C` field for core index. Use `--condition "XKF1.C==0"` to isolate one core.
5. **Mind the units.** XKF1 angles are in centidegrees. PD is positive-down (NED). BARO.Alt is meters above origin. RFND.Dist is meters.
6. **Use stats for quantitative comparison.** When comparing axes or checking for oscillation, `stats` gives instant min/max/mean/std without custom scripts.
7. **Verify servo/motor mapping before naming motors.** See "Vehicle Identification Reconnaissance" below. Do not assume `ESC.Instance==N` is "Motor N" — check `SERVO*_FUNCTION` values in the log and translate.
8. **Separate physical vehicles even when the build spec is identical.** Logs from before and after a crash/rebuild are from different hardware. See "Multi-Log and Cross-Flight Analysis" below.
9. **`BAT.Curr` is pack-level, not per-motor.** `ESC.Curr` is often zero on DShot bidir — verify before relying on it.
10. **Aerodynamic body effects pollute in-flight calibration measurements.** On airframes with meaningful body lift, control fins, or significant drag, any in-flight attempt to characterise the thrust curve, hover throttle, or PID plant above low airspeed (~5–10 m/s) is contaminated by speed-dependent non-rotor contributions. Clean measurements for these quantities need static/bench conditions or stable-hover segments at minimal forward speed.
11. **Two-instance sensor analysis: focus on what was the *same* on both instances, not what differed.** When a sensor has two instances (compass, GPS, IMU, baro), the failing instance is rarely the diagnostic target — both instances usually see the same external event with different sensitivity, and the one that drops is just the one with less margin. Pull both, then ask "what was the same on both around the event?" That answer is the root cause; the asymmetric response is downstream of it. Ignoring this leads to "GPS2 is broken, replace it" recommendations when GPS2 is fine and a passing jammer was the cause.
12. **Verify the user's theory rather than inheriting it.** Customer reports often correctly identify the *time and direction* of a failure but mis-name the *cause*. Common substitutions: "GPS glitch" when actually compass; "multipath" when actually interference; "motor failure" when actually mixer saturation. Restate the user's theory as your first step, then build the diagnosis to confirm or disconfirm it explicitly. Do not assume the theory is right and look for confirming evidence — that is the standard route to a wrong fix.

## Vehicle Identification Reconnaissance

Before analysing per-motor data, **always verify the servo-to-motor mapping from the log itself**:

```bash
python3 .claude/skills/log-analyze/log_extract.py extract <logfile> \
    --types PARM --condition "PARM.Name=='SERVO1_FUNCTION' or PARM.Name=='SERVO2_FUNCTION' or PARM.Name=='SERVO3_FUNCTION' or PARM.Name=='SERVO4_FUNCTION'"
```

**The trap:** `ESC.Instance==N` corresponds to the `SERVO(N+1)` output channel, **not** to ArduPilot's motor number. On a vehicle with non-standard `SERVO*_FUNCTION` assignments, `ESC.Instance==3` can be Motor 2 rather than Motor 4 — or any other mapping. The motor roles are the `SERVO_*_FUNCTION` values (33-36 for quad motors 1-4, with higher values for hexa/octa), not the channel index or the ESC instance.

| Log field | What it identifies |
|---|---|
| `ESC.Instance` | Zero-indexed ESC order (0-3 for a quad) |
| `RCOU.CN` | PWM output channel N (1-indexed) — same as SERVO*N* |
| `SERVO_N_FUNCTION` | The motor role assigned to that output channel |

**Consequence of getting it wrong:** you blame a motor that's actually the healthiest while the actual weak channel goes uninvestigated. The symptom is often "the motor I flagged doesn't match what the pilot reports as having felt off."

Hexa, octa, and coax mappings are even easier to misread. On any non-standard build or any diagnosis that names a specific physical motor, make the mapping table explicit in your analysis output.

### Pack Current vs Per-Motor Current

`BAT.Curr` is total pack current. It is **not** per-motor current. Three common errors from conflating them:

1. **Estimating per-motor thermal load during aggressive manoeuvres.** The mixer creates asymmetry under roll/pitch correction — one motor can be at 90% throttle while another is at minimum spin. During such events a single motor may be drawing 35-40% of pack current, not 25%. Worst-case per-motor share is roughly `pack / 3`, not `pack / 4`.
2. **Reasoning about `MOT_BAT_CURR_MAX` as a per-motor limit.** It is a pack-level limit. The mixer cannot enforce per-motor current caps.
3. **Assuming `ESC.Curr` is populated.** On many DShot300/600 bidir setups `ESC.Curr` is zero — the telemetry frame does not include current, only RPM (and sometimes temperature). Verify the stats are non-zero before relying on it; if zero, you only have pack-level current.

## Multi-Log and Cross-Flight Analysis

### Vehicle Identity

**Before correlating observations across multiple logs, establish that the logs are from the same physical vehicle.** Same firmware, same `FRAME_CLASS`, same param file, and even same pilot does not guarantee same hardware. A rebuilt airframe after a crash is a different vehicle regardless of how much of the spec is preserved. Motor/ESC/prop health observations do not transfer across a rebuild.

Heuristics for establishing continuity:

- `STAT_BOOTCNT` and `STAT_FLTTIME` should monotonically increase across logs from the same airframe
- Large gaps in time with `STAT_FLTTIME` reset or dropping indicate a new vehicle (or a flight-time reset, which is itself a reason to double-check)
- A crash event in one log followed by subsequent logs should be treated as a different vehicle until explicitly confirmed otherwise

**Do not** carry forward "Motor X is weak" findings across a rebuild. The *failure mode* may recur (same airframe type under similar maneuvres will have similar failure modes) but the *specific weak channel* is a property of the current physical hardware.

### Chronological Per-Motor Diagnostics

When you have multiple logs from a single confirmed-same vehicle spanning hours or days, per-motor patterns become visible that don't show up in any individual log:

**Per-ESC error-rate sweep.** `ESC.Err` (DShot bidir error rate %) per `ESC.Instance` across a day of flights reveals motor-channel degradation:

```bash
for log in log1.bin log2.bin ... ; do
    for inst in 0 1 2 3; do
        python3 .claude/skills/log-analyze/log_extract.py stats "$log" \
            --sources "ESC.Err" --condition "ESC.Instance==$inst and ESC.RPM>1000"
    done
done
```

Patterns to look for:

- **Baseline outlier:** one instance with `max` error rate 10-100× its peers during a flight where everything else is clean. This is the earliest fingerprint of a weakening channel and often appears in flights the pilot reports as "fine."
- **Single-flight transient > 30%:** a "ground the vehicle" event. Even if nothing catastrophic happened in that flight, a DShot error rate spike that high indicates the ESC-motor link is intermittently losing frames; the next aggressive flight is where it fails. Treat log37-class events (one big spike before a crash) as preventable warnings.
- **Across-flight climb:** per-motor error rate climbing steadily across a day is predictive of imminent desync/burnout.

These patterns require same-vehicle continuity to read correctly — see "Vehicle Identity" above.

**Operating-envelope thresholds.** On a specific vehicle, the pack-current level at which DShot errors begin to cross 1% is an empirical electrical-stress threshold for that combination of motor + ESC + pack + cooling. Cross-reference `BAT.Curr` with `ESC.Err` in the same time window to find it:

```bash
# Pack current trajectory and error rates during a high-stress segment
python3 .claude/skills/log-analyze/log_extract.py compare <logfile> \
    --sources "BAT.Curr,ESC.Err" --interval 0.25 --from-time <peak_start> --to-time <peak_end>
```

This threshold is a **hardware-specific** measurement that drifts down as batteries age and motor runtime accumulates. It is a useful per-vehicle health signal but does **not** transfer across vehicles even of the same build.

## Parameter-Change Safety Rules

These are general rules for when recommending parameter changes from log evidence is or is not appropriate. The underlying principle: a PID or filter value that came out of autotune, a calibration run, or bench measurement represents actual airframe dynamics; overriding it without new measurement evidence replaces data with opinion.

Before recommending any tuning change, ask: *what would I measure in the log to show this specific parameter is the problem, and have I actually measured that?* If the answer is "I'm interpolating from general rules," do not recommend it.

### Rate-Loop Gains Post-Autotune

**Recommend a change when:**
- Rate-tracking data shows sustained error with large I-term accumulation that doesn't decay during the manoeuvre
- `CTRL.RMS` values show sustained oscillation on a specific axis in normal flight
- PID component stats show a specific term saturating at its IMAX/PDMX limit

**Do not recommend a change when:**
- The apparent tracking error is at a flight condition autotune never tested (forward speed, attitude extremes, near-vertical attitude where body-frame rate axes are kinematically coupled). These are often physics, not gain.
- The mean error is small and only the peaks are large — autotune's output already handles the mean correctly, and peaks come from transient disturbances the PID loop is actually doing the right thing about.
- The "error" at peak speed is really the rate loop delivering less output than demanded because **motor authority is saturated**. Raising P does not create thrust headroom.

### ATC_RAT_*_SMAX

**Never recommend setting this on a copter rate PID.** The slew-rate modifier (`Dmod` in `libraries/AC_PID/AC_PID.cpp:263-267`) scales only the rate-loop P and D outputs:

```cpp
_pid_info.Dmod = _slew_limiter.modifier((_pid_info.P + _pid_info.D) * _slew_limit_scale, dt);
P_out *= _pid_info.Dmod;
D_out *= _pid_info.Dmod;
```

The upstream angle P gain (`ATC_ANG_*_P`) is not scaled. When SMAX engages, the angle loop continues commanding full-authority rate demands while the rate loop's ability to follow them has been cut. The loop mismatch can drive oscillation and outright instability, especially on airframes with above-default angle P gains.

**Use `IMAX` for integrator runaway protection and `PDMX` for P-output capping.** Both act honestly in the rate loop without hiding their effect from the angle loop.

### ATC_RAT_YAW_D

Yaw D is a narrow parameter in ArduCopter — typical values are 0.000–0.005. Many airframes converge at `AUTOTUNE_MIN_D` (default 0.0003) during yaw tuning.

**Autotune converging at `MIN_D` is a signal, not an artefact.** Autotune scans D upward looking for damping improvement and stops at the lowest value where the test metric either stops improving or starts oscillating. Landing at the floor means the airframe does not tolerate more yaw D.

**Raising yaw D above autotune's output** puts D-term output into the same order of magnitude as P-term output under buffet or noise. On a quad, yaw torque comes from differential thrust — every unit of yaw D output drives repeated asymmetric motor loading. This is a documented cause of motor/ESC thermal failure on high-TWR quads.

**Recommend raising yaw D only with specific evidence:**
- `PIDY.Dmod`-limited events in hover (indicates the rate loop is actively damping something)
- Sustained yaw-rate oscillation that P-gain changes alone can't explain
- Bench or flight data showing a specific damping deficit

Do not recommend raising it on "it's at the minimum, we have room" reasoning.

### ATC_INPUT_TC

**This is a pilot-feel parameter, not a log-derivable parameter.** `ATC_INPUT_TC` controls the time constant of the angle target's response to stick input in angle modes (STABILIZE, ALT_HOLD, LOITER). Its "right" value is subjective.

**Recommend a change only on pilot report:**
- Pilot reports perceived lag or sluggishness → consider lowering
- Pilot reports overshoot or twitchy feel → consider raising
- If the pilot hasn't complained, don't touch it.

**Do not recommend a change based on:**
- Rate-demand peak data alone (the peaks scale with any TC change, so there's no baseline to compare against)
- Cross-vehicle comparison or "typical for this airframe class"

**Cost of lowering:** halving TC roughly doubles the peak rate demand for the same stick input. On a vehicle already saturating the rate loop or motor output at peak throttle, lowering TC moves more load into the saturation regime. Verify headroom before recommending a decrease.

### MOT_SPIN_MAX vs MOT_BAT_CURR_MAX (Motor Thermal Protection)

When the goal is to protect motors or ESCs from thermal burnout (over-volted motors, marginal continuous current rating, cooling problems), **use `MOT_BAT_CURR_MAX` with a value from component specifications**, not `MOT_SPIN_MAX`.

**Why `MOT_SPIN_MAX` is the wrong tool for thermal protection:**

`MOT_SPIN_MAX` clips at the actuator stage (`libraries/AP_Motors/AP_MotorsMulticopter.cpp:468`) *after* the mixer has computed per-motor thrust contributions assuming the full [0, 1] range was available. When `spin_max < 1.0`, the mixer silently commands more than it gets. The rate loop absorbs the mismatch via attitude error. Invisible on benign flights; growing under saturation.

**Why `MOT_BAT_CURR_MAX` is the right tool:**

`MOT_BAT_CURR_MAX` modulates `_throttle_thrust_max` (`libraries/AP_Motors/AP_MotorsMulticopter.cpp:348-385`), which the mixer uses as its input ceiling at `libraries/AP_Motors/AP_MotorsMatrix.cpp:234-244`. The mixer sees the reduced ceiling and plans around it. No loop mismatch. `ATC_THR_MIX_MAN/MAX` still applies — when the mixer saturates against the reduced ceiling, attitude is still prioritised over throttle.

The mechanism: when measured current exceeds the limit, `_throttle_limit` decreases (smoothed by `MOT_BAT_CURR_TC`, default 5 s), and max throttle is pulled down to `throttle_hover + (1 − throttle_hover) * _throttle_limit`. The floor is `throttle_hover`, so the vehicle can always hover.

**Time-scale caveat:** `MOT_BAT_CURR_MAX` protects against **sustained** over-current (seconds-scale, matching motor thermal failure modes). It does **not** protect against millisecond-scale ESC desync under abrupt PWM step commands — that's ESC firmware territory, not tuning.

**Picking a value:** should come from the *lower* of:

1. Battery continuous C-rating × capacity
2. ESC continuous current rating × motor count (with margin for mixer asymmetry — worst case is pack/3 on one motor, not pack/4)
3. Motor continuous current rating (thermally derated for the actual operating voltage)
4. Empirical operating-envelope threshold from logs, if available

If component specs are unknown, the operating envelope (where DShot errors begin to cross 1% in existing logs) is a data-driven starting point. Always pick the lower of the envelope and the spec.

### MOT_THST_EXPO

**`MOT_THST_EXPO` should be measured on a thrust stand, not derived from flight logs.** It is ArduCopter's inverse of the empirical thrust curve `thrust = (1 − expo) * actuator + expo * actuator²`. A wrong value means every commanded thrust becomes a wrong actuator command, and the PID loop fit *depends on the assumed curve being close to the real one*.

**Recommend a change in direction when:**
- Physics of the prop suggests default doesn't apply. High-pitch props, large-diameter props, or props with notably high static torque draw (heavy drag at low RPM) typically need higher expo than default (0.65). Low-pitch racer props typically match default.
- `ESC.RPM` vs commanded actuator in log data is notably shallower than `RPM ∝ √throttle` would predict — the signature of a drag-loaded prop-motor system where the default curve doesn't fit.

**Do not recommend a specific numerical value from log data alone:**
- In-flight thrust measurements are corrupted by aerodynamic body lift above low airspeeds (~5–10 m/s)
- Vehicles rarely sit in clean stable hover long enough for accurate curve fitting
- Without known mass or a direct thrust measurement, accel integration can't be converted to thrust
- `MOT_THST_HOVER` may be frozen (`MOT_HOVER_LEARN=0`) and unreliable as a cross-check if the curve is wrong

**Required follow-up after any `MOT_THST_EXPO` change:** re-run `AUTOTUNE`. The existing tune was measured against the old thrust model. Changing the model shifts the plant the PID loops see, invalidating the fit. Do not fly aggressive envelopes on pre-change gains.

**Bench procedure (canonical):**
1. Mount one motor+prop+ESC on a thrust stand at the actual operating voltage
2. Sweep actuator from `MOT_SPIN_MIN` to `MOT_SPIN_MAX` in ~20 steps, holding each 2-3 s
3. Record actuator, thrust, RPM, current, voltage
4. Fit to `thrust = (1 − expo) * a + expo * a²` and read off `expo`
5. Apply, re-run `AUTOTUNE`, validate with stable hover across three battery-voltage states before aggressive flight

### EK3_GLITCH_RAD — Two Modes

`EK3_GLITCH_RAD` is not a simple "how aggressive is GPS glitch rejection" knob — it selects between two different code paths in `libraries/AP_NavEKF3/AP_NavEKF3_PosVelFusion.cpp` (branches at lines `819-829`, `894-905`, `942-951`).

- **`EK3_GLITCH_RAD > 0` (default 25):** innovation tests that fail trigger `ResetPosition()` to the GPS fix when position variance grows beyond `GLITCH_RAD²`. Appropriate for hover-class copters where a 25 m innovation is almost certainly a bad GPS fix.
- **`EK3_GLITCH_RAD <= 0` (special case):** innovation variance is scaled by the failed test ratio, bounding the state update without triggering a reset. The EKF stays on its IMU prediction and corrects toward GPS gradually.

**Which to use depends on the vehicle's operational envelope:**

- **Hover-class / slow cruise copters (typical multirotors):** default 25 is correct. Glitch rejection protects against real bad fixes.
- **High-speed vehicles (sustained >30-50 m/s cruise or aggressive acro):** set to **0**. GPS processing latency of ~100 ms is already 5 m of apparent position error at 50 m/s and 10 m at 100 m/s. Combined with covariance growth from high dynamics, the `> 0` path triggers `ResetPosition()` to the *lagged* GPS fix, snapping the state to where the GPS *thinks* the vehicle is. This is a flyaway mechanism at high speed. The `<= 0` path handles the same large innovations bounded-variance style.

**Log diagnostic:** `"GPS Glitch or Compass error"` in `MSG`/`STATUSTEXT` during aggressive flight is the innovation test firing. With `GLITCH_RAD <= 0` the special path handles the update safely and no reset occurs. With `GLITCH_RAD > 0` the same message is followed by position snaps and often `EKF lane switch` events that may look like EKF health failures but are actually the reset mechanism misfiring.

**Do not** recommend "set `GLITCH_RAD` back to 25" on a high-speed platform as a fix for EKF messages during peak-speed flight. On those vehicles, **the default value is the wrong one**, and the messages are a normal consequence of the innovation test at high dynamics — they are not evidence of a bad GPS fix.

## Compass Yaw Sanity Check (180° / 90° Heading Errors)

A compass that reports yaw 90° or 180° wrong is one of the most dangerous and most-missed pre-flight failure modes — pre-arm cannot catch it because the vehicle is stationary and GPS course is undefined. The vehicle arms cleanly, then flies sideways or backwards into the ground at the first commanded position move.

**In-flight signature** (in this order):

1. Position controller commands sustained forward pitch/roll for a position move; vehicle accelerates in the *wrong* direction.
2. EKF GPS innovations (`XKF3.IVN`, `IVE`, `IPN`, `IPE`) ramp continuously and pin at the gate value as the position controller pushes harder.
3. `EKF3 lane switch` events as cores disagree about the right answer.
4. Status text: `"GPS Glitch or Compass error"` — this message is generic and can mean either; the log tells you which.
5. `EKF3 IMU0 emergency yaw reset` (and IMU1) — yaw snaps by ~90° or 180° in one sample as the EKF gives up and aligns to GPS.
6. After disarm: `"PreArm: AHRS: EKF3 Yaw inconsistent N deg. Wait"` where `N` is close to 90 or 180 — direct numerical confirmation of the heading error.

**Diagnostic — compare EKF yaw to GPS ground course during forward flight:**

```bash
python3 .claude/skills/log-analyze/log_extract.py plot <log> \
    --sources "ATT.Yaw,GPS.GCrs" --from-time <move_start> --to-time <move_end>
```

During steady forward flight at >2 m/s, `ATT.Yaw` and `GPS.GCrs` should agree to within ~10° (the residual is wind drift). A flat persistent offset of ~90°, ~180°, or ~270° across the entire moving segment is a compass orientation/calibration error. Stationary segments are not informative — `GCrs` is undefined at zero speed.

**Disambiguating "GPS Glitch or Compass error":**

The EKF cannot distinguish a wrong heading from a wrong GPS fix from inside the filter — both produce GPS innovations the same way. The message names both because either could be the cause; the log tells you which:

| Evidence | Cause |
|---|---|
| `GPS.NSats` stable, `GPS.HDop` stable, both GPS instances agree on position | **Compass** |
| `GPS.NSats` drops, `GPS.HDop` spikes, or two GPS instances disagree on position | **GPS** |
| `ATT.Yaw` differs from `GPS.GCrs` by ~90°/180°/270° during forward flight | **Compass** |
| Post-event `"EKF Yaw inconsistent N deg"` with N near 90 or 180 | **Compass**, but only once you have checked the cores actually agree — the message is a core-vs-core comparison, not compass-vs-EKF. See the next section. |
| uBlox `MON-HW` `agcCnt` drops at the same instant | **GPS** (interference — see uBlox section below) |

**Pre-arm limitation:** the GPS-course/compass consistency check requires forward motion. A stationary vehicle cannot trigger it. Catching this on the ground requires either an external reference (sun compass, known landmark bearing) or a brief taxi/walk-forward step before takeoff to confirm `XKF1.Yaw` matches `GPS.GCrs`.

## "EKF3 Yaw inconsistent N deg" — a core-vs-core check, not a compass check

`AP_AHRS::attitudes_consistent()` compares the **primary EKF core's quaternion against every other core of the same estimator** (`AP_AHRS.cpp`, the `EKF3` branch around line 2757). It never looks at the compass. So `"PreArm: AHRS: EKF3 Yaw inconsistent N deg"` says your lanes disagree by N degrees; it says nothing directly about heading accuracy. Reading it as "the compass is N degrees out" is the standard misdiagnosis — it is only true when one lane happens to be right.

Get the actual numbers before theorising. `--condition` on an instance field is unreliable in `log_extract.py` for some message types, so pull both cores and compare them yourself:

```bash
python3 .claude/skills/log-analyze/log_extract.py extract <log> \
    --types XKF1 --fields C,Yaw,GZ --from-time <t-10> --to-time <t+10> --limit 0
```

The two `XKF1.Yaw` values at the failure timestamp must differ by roughly N. If they do, the compass is a *suspect*, not the answer.

**Two independent references settle it.** Neither depends on the EKF:

- **Tilt-compensated compass heading**, recomputed from `MAG.MagX/Y/Z` (already offset- and scale-corrected in the log) plus `ATT.Roll/Pitch`. Use ArduPilot's own formula from `Compass::calculate_heading()` — `headY = fy*cz - fz*cy`, `headX = fx*(1-cx²) - cx*(fy*cy + fz*cz)`, `hdg = atan2(-headY, headX) + declination`, with `cx = -sin(pitch)`, `cy = sin(roll)cos(pitch)`, `cz = cos(roll)cos(pitch)`. A hand-rolled variant will be tens of degrees off and you will blame the wrong thing. `DCM.Yaw` is a serviceable cross-check on the result.
- **GSF yaw** (`XKY0.YC`) — derived from IMU plus GPS velocity with no compass input at all. Valid only while actually moving.

If those two agree with each other but *both* EKF cores have left them, the compass is fine and the filter is at fault.

**The filter-at-fault mechanism: 3-axis mag fusion on a stationary vehicle is degenerate.** Mode 2 fusion (`XKFS.MAG_FUSION == 2`) estimates yaw, a 3-axis earth field and a 3-axis body-field bias simultaneously. Rotating the yaw estimate and rotating the learned body bias by the compensating amount predict *identical* measurements, so on a vehicle that is not manoeuvring there is nothing in the data to separate them and the yaw is free to wander along that null direction. `AP_NavEKF3_Control.cpp` (the `magCalDenied` line, ~125) blocks field learning on the ground for every `EK3_MAG_CAL` value **except `4` (ALWAYS) and `7` (GROUND_AND_INFLIGHT, a SmallFastDrone-fork value)**. Set either of those and the runaway starts before the props turn.

Measured on a MatekH743 octaquad, disarmed and motionless for 35 s (gyro Z std 0.001 rad/s), with the raw compass field flat at 530 mGauss and `DCM.Yaw` flat at 53.4°:

| | t=20-27s | t=48-55s |
|---|---|---|
| EKF core 0 yaw | 53.8° | **126.7°** |
| learned body-field bias `\|XKF2.MX,MY,MZ\|` | 6 mGauss | **239 mGauss** |

73° of yaw error and a fabricated body bias half the size of the Earth's field, on the ground, with no physical stimulus.

**Fingerprints, in order of how decisive they are:**

1. `XKF2.MX/MY/MZ` magnitude growing steadily to a large fraction of the measured `MAG` field magnitude, while the measured field itself is steady. The filter is explaining a rotation as a bias. Anything past ~30% of Earth field is not a real airframe bias.
2. `XKF1.Yaw` drifting on a **stationary, disarmed** vehicle while `DCM.Yaw` and the raw compass hold. Check the pre-arm and post-disarm windows explicitly; the on-ground drift is usually where the error is born and it is the easiest place to see it.
3. `XKF1.GZ` (gyro-Z bias, deg/s) walking to a value the hardware does not have. Verify against the truth: mean raw `IMU.GyrZ` over a genuinely stationary window (require std < 0.002 rad/s — a vehicle being carried around post-disarm is not stationary). A core claiming -2 deg/s against a measured -0.01 deg/s has dumped its yaw error into the bias state. That also predicts the post-disarm yaw drift rate, so the prearm failure *grows* rather than settling and "Wait or reboot" never clears.
4. Divergence accelerating during any GPS-less phase (optical-flow source set, indoor, jamming). GPS velocity is what makes yaw observable independently of the compass; remove it and only the compass is left, and mode 2 fusion is free to ignore it.

**Do not** recommend a compass recalibration, a `COMPASS_MOT` run, or a new compass off this message alone. Establish first whether the compass and the GSF agree; if they do, the fix is fusion configuration, not hardware.

**Fix:** `EK3_MAG_CAL=3` (the copter default — heading fusion on the ground, 3-axis only after the first in-air yaw and field reset). If `4` or `7` was chosen deliberately, e.g. to learn a battery's magnetic signature before takeoff, this failure is its cost. `EK3_MAG_MASK` is **not** a workaround: the test is `frontend->_magMask & core_index` (`AP_NavEKF3_Control.cpp:45`), so core 0 has `core_index == 0` and can never be masked.

Also check whether anything blocked the EKF from abandoning the sick lane. On the SmallFastDrone fork, `EK3_OPTIONS` bit 1 (`ManualLaneSwitch`) disables automatic lane switching *and* the lane health checks, so the vehicle will fly a diverged core to the ground. Confirm `XKF4.PI` actually moved, or explain why it could not.

## Reversed Yaw / Wrong FRAME_TYPE (Props-In vs Props-Out)

A multirotor whose configured `FRAME_TYPE` has the wrong motor rotation directions for the physical build — most commonly BetaFlightX (`FRAME_TYPE=12`, props-in) flashed onto a props-out airframe that needs BetaFlightXReversed (`FRAME_TYPE=15`), or the reverse — has its **yaw torque sign inverted while roll and pitch are unaffected**. The vehicle then yaws away from any disturbance under positive feedback: the harder the controller corrects, the faster it spins. On a throw, hand-launch, or first takeoff this presents as an uncontrollable yaw spin that "spins itself into the ground" with roll/pitch looking fine the whole way down.

**Why roll/pitch survive but yaw inverts.** Roll and pitch torque come from *which* motors thrust harder — a function of motor *position*, unchanged by reversing spin direction. Yaw torque comes from the net rotor reaction torque — a function of motor *rotation direction*, which flips sign when props/rotation are reversed. So a reversed build flies roll/pitch normally and is divergent in yaw only. "Roll/pitch controlled, yaw runs away" is the fingerprint; do not mistake it for weak yaw authority or an aggressive throw spin.

**The decisive test — command sign vs response sign.** Insufficient yaw authority lets the spin *coast* at a roughly constant rate; inverted yaw makes it *accelerate* in the commanded-against direction. Pick a window where the controller is steadily fighting the spin (yaw demand one sign, not wrapping) and compare the rate-loop output to the actual yaw acceleration:

```bash
python3 .../log_extract.py extract <log> --types RATE --fields YDes,Y,YOut \
    --from-time <t0> --to-time <t1> --limit 0
```

- **Correct frame:** sustained positive `YOut` drives `RATE.Y` *more positive* (toward zero if braking a negative spin). Command and response share sign.
- **Reversed frame:** sustained positive `YOut` drives `RATE.Y` *more negative* — command and response have opposite signs, and `|RATE.Y|` grows while the controller commands maximum opposing torque. That is proof, not inference.

Cross-check the rate-loop output against raw `IMU.GyrZ` (rad/s) so the conclusion does not rest on a single logged field, and confirm `RATE.R`/`RATE.P` track their demands normally (roll/pitch healthy) to complete the asymmetry.

**Heading-wrap red herring.** At multi-rev/s spin the angle loop's wrapped heading error makes `RATE.YDes` periodically dive to *match* the spin (and `YOut` collapse to ~0) once per revolution — see the runaway sweep through the target. That is the angle controller momentarily pointing the same way as the runaway, a *symptom* of the spin, not its cause. Diagnose on the steady-demand segment, not the wrap.

**Confirm and fix.** `FRAME_CLASS` + `FRAME_TYPE` from `PARM`, then make the configured rotation match the hardware: either switch `FRAME_TYPE` between 12 (BetaFlightX) and 15 (BetaFlightXReversed), or reverse all four motor directions (DShot reverse, or swap two phase wires per motor) to match the configured frame. Bench-verify before flight: command yaw in one direction in a motor test and confirm the airframe *wants* to rotate that way. A reversed frame diverges in yaw on **any** takeoff, not only on a spin-throw — so this is a ground-checkable, deterministic fault, not a flight-condition edge case.

## GPS Receiver Health Diagnostics (uBlox MON-HW / MON-HW2)

uBlox-based GPS units (`GPS_TYPE=2`) emit per-instance hardware-monitor messages that distinguish **interference** from **multipath** from **antenna fault** from **constellation outage**. The fields are routinely under-used because the field interpretations are non-obvious — and several of them are counter-intuitive.

**Message names** (logged once every ~5 s per instance):

| Message | Source | Content |
|---|---|---|
| `UBX1` | GPS instance 0 | MON-HW: `noisePerMS`, `jamInd`, `aPower`, `agcCnt` |
| `UBX2` | GPS instance 0 | MON-HW2: `ofsI`, `magI`, `ofsQ`, `magQ` |
| `UBY1` | GPS instance 1 | MON-HW (same fields as UBX1) |
| `UBY2` | GPS instance 1 | MON-HW2 (same fields as UBX2) |

**Field interpretations — the intuitive readings are wrong; read carefully:**

| Field | Healthy | Meaning |
|---|---|---|
| `agcCnt` | 4000–5000 | AGC count. **Lower = strong incoming RF forcing AGC to back off.** The receiver is reducing front-end gain because something is too loud. **The most reliable interference indicator.** |
| `noisePerMS` | 65–95 | Receiver-measured noise. Counter-intuitively *drops* during strong narrowband interference — AGC clamp suppresses everything, including the noise-floor measurement. Do not interpret a drop as "improvement". |
| `jamInd` | 0–30 | Jamming indicator. **Unreliable on its own.** It is calibrated against initial conditions and tends to under-report sustained narrowband interference. Don't trust `jamInd` to decide whether interference is happening — use `agcCnt`. |
| `aPower` | 1 | Antenna power state. 0 = open or short feedline. **Decisive when present** — points at hardware fault, not interference. |
| `magI`, `magQ` | 100–170 | I/Q channel signal magnitudes. **Drop below ~50 = front-end saturated/compressed.** Second most reliable interference indicator after `agcCnt`. |
| `ofsI`, `ofsQ` | -10 to 25 | I/Q DC offsets. Persistent large values point to receiver hardware issues, not interference. |

**Interference vs multipath signature comparison:**

| | Multipath | Interference | Antenna fault |
|---|---|---|---|
| `agcCnt` | unchanged | drops sharply | rises (toward max) |
| `magI` / `magQ` | unchanged | drop sharply (often <50) | drop |
| `noisePerMS` | unchanged or slight rise | drops with AGC clamp | rises |
| `aPower` | 1 | 1 | **0** |
| `NSats` | gradual decrease | full loss possible | progressive loss |
| `HAcc` while fix held | inflated to several metres | stays at cm-level on unaffected receiver | N/A (loss of fix) |
| Affected sky region | low-elevation satellites | whole sky | whole sky |
| Both instances affected? | typically yes, similar magnitude | yes, often *asymmetric* (whichever antenna sees the source more) | typically only the one with the broken cable |
| Recurrence | site-specific | source-of-RF-specific | deterministic, every flight |

**Workflow when a GPS dropout is suspected:**

1. Confirm dropout: extract `GPS.Status`, `GPS.NSats`, `GPS.HDop` (and `GPS2.*` if present). A dropout shows `Status=1`, `NSats=0`, `HDop=99.99`.
2. Plot the hardware monitor data on both receivers across the dropout window:
   ```bash
   python3 .claude/skills/log-analyze/log_extract.py plot <log> \
       --sources "UBX1.agcCnt,UBY1.agcCnt,UBX1.noisePerMS,UBY1.noisePerMS"
   python3 .claude/skills/log-analyze/log_extract.py plot <log> \
       --sources "UBX2.magI,UBX2.magQ,UBY2.magI,UBY2.magQ"
   ```
3. Match the pattern: AGC drop + magI/magQ collapse → interference. Sat count drift but stable AGC → multipath/sky obstruction. `aPower=0` → hardware fault.
4. Check EKF response: `NKF4.GPS` (or `XKF4.GPS`) shows which instance the EKF is using. If the working instance was already primary, the vehicle should be unaffected.
5. Asymmetry between instances (one drops, the other holds) usually means **antenna/feedline placement** difference, not module difference — the two receivers are configured the same and saw the same external event with different physical coupling.

## Before Recommending a Fix — Verification Checklist

Do NOT send a diagnosis or recommendation to the user until you have independently verified it against every corroborating data stream in the log. A plausible-sounding theory is not evidence.

**For every hypothesis, walk through this list before reporting:**

| Claim type | Data you MUST also pull before concluding |
|------------|-------------------------------------------|
| "Sensor X is wrong" | The *other* instance of the same sensor (IMU 0 vs 1, BARO 0 vs 1, GPS 1 vs 2) and the EKF innovation for that sensor. If both instances agree, it is not a sensor fault. |
| "Motor / frame asymmetry" | `RCOU.C1…Cn` at stable hover AND during the event; `ESC[i].RPM` if available. Quantify the diagonal-pair imbalance. |
| "Motor saturation limits authority" | RCOU values vs `MOT_SPIN_MIN` / `MOT_SPIN_MAX` / `MOT_PWM_MIN` / `MOT_PWM_MAX`. A motor pegged at the floor during a climb overshoot is proof, not speculation. |
| "EKF is falsely reporting climb/descent" | XKF3 innovations (IVD, IPD), both IMUs' raw AccZ, and BARO.Alt. All three should disagree with the EKF before you blame the filter. |
| "GPS glitch caused failsafe" | GPS.Spd and GPS.Alt at the instant of the ERR, plus GPS.NSats and HDop to show it wasn't a coverage issue. Show the innovation spike (XKF3.IVE/IVN/IPE/IPN), not just the ERR message. |
| "GPS receiver dropped fix / RTK lost" | uBlox `MON-HW` `agcCnt` and `MON-HW2` `magI`/`magQ` on **both** receivers during the dropout window; the *other* GPS instance's status; the EKF's `NKF4.GPS` (or `XKF4.GPS`) source field; and `aPower`. Distinguish interference (AGC drops) from multipath (no AGC drop) from antenna fault (`aPower=0`) before recommending action. See "GPS Receiver Health Diagnostics" above. |
| "Compass / heading is wrong" | `ATT.Yaw` vs `GPS.GCrs` during steady forward flight at >2 m/s — must agree to ~10°. A flat persistent ~90°/180°/270° offset is direct evidence; "EKF Yaw inconsistent N deg" post-event is the numerical confirmation. Innovation spikes alone are not enough — they only show that *something* disagrees with GPS, not that compass is the wrong something. See "Compass Yaw Sanity Check" above. |
| "EKF Yaw inconsistent N deg" | Both cores' `XKF1.Yaw` at the failure timestamp (the message is core-vs-core, not compass-vs-EKF), **plus** two compass-independent references: a tilt-compensated heading recomputed from `MAG` + `ATT`, and `XKY0.YC` (GSF). If those two agree and both cores have left them, it is fusion config, not the compass. Then `XKF2.MX/MY/MZ` vs the measured field magnitude, and `XKF1.GZ` vs mean raw `IMU.GyrZ` over a stationary window. See "EKF3 Yaw inconsistent N deg" above. |
| "Uncontrolled yaw spin / reversed FRAME_TYPE" | A steady-demand window of `RATE.YDes`/`YOut` vs `RATE.Y` (and raw `IMU.GyrZ`): sustained one-sign `YOut` driving yaw acceleration the *same* sign is inverted yaw, not weak authority (which coasts). Confirm `RATE.R`/`RATE.P` track normally (roll/pitch healthy) and read `FRAME_TYPE`. See "Reversed Yaw / Wrong FRAME_TYPE" above. |
| "Source-set / failover recommendation" | See EKF source-set playbook note in `libraries/AP_NavEKF3/CLAUDE.md` — source sets are manually switched, not automatic failover. Do not recommend `EK3_SRC2_*` as a "fallback" for glitch response. |
| "Fence action caused the crash" | MODE changes AND fence ERR codes AND aircraft state (alt/speed) at fence breach time. |

**Rule of thumb:** If a reviewer asked "how do you know?", you should be able to cite a specific row from the log. If the answer is "it's consistent with the symptom", you have not finished verifying.

### Worked example — "climbs when moving left" misdiagnosis

Initial plausible-but-unverified theory: *"accelerometer misalignment during hard left roll creates a false climb signal in the EKF"*. Evidence that seemed to support it: XKF3.IVD positive (GPS disagrees with EKF), both baro and EKF show climb.

What actually showed up on full verification:
- IMU 0 and IMU 1 AccZ traces were within 0.1 m/s² through the whole event → **not** an IMU fault.
- `RCOU.C1..C4` at hover: `1455, 1475, 1186, 1277` — a ~250 PWM diagonal asymmetry. Motor 3 sat near `MOT_SPIN_MIN` before anything went wrong.
- During left-roll events, the roll mixer drives M3 below its floor; `CTUN.ThO` hits 0.00 but M3 stays pinned at 1150 → the vehicle physically cannot descend.
- On right-roll events M1/M4 are decreased instead, both have headroom, no symptom.

The root cause was a **frame/yaw build asymmetry** leaving M3 at saturation. Recommending EKF parameter changes would have been a dead end. The verification table above is exactly what flushed this out.

## Oscillation Diagnosis Workflow

When investigating oscillation or tuning issues:

1. **Overview** — check ATC_RAT_* gains, SMAX, filter cutoffs, notch config
2. **Is it noise or damping?** — `gyro_fft.py` then `rate_response.py` (see the tuning section
   above). This decides the whole investigation and everything below is detail; do not start
   recommending gains before it is answered.
3. **A hump above 10 Hz?** — `rate_band.py` (tuning section, tool 4): which axis owns it,
   whether D is carrying it, whether it is common-mode across axes. Confirm it is physical
   with `batch_fft.py` (pre-filter, more than one IMU) before calling it a loop mode.
4. **Stats** — `--sources "CTRL.RMSRollD,CTRL.RMSPitchD,CTRL.RMSYaw"` to identify which axis
5. **PID plot** — `--recipe pid_yaw` (or roll/pitch) to see P/I/D/FF components
6. **Rate tracking** — `--recipe rate_yaw` to check desired vs actual tracking quality
7. **Zoom in** — use `--from-time`/`--to-time` on plots to examine specific maneuvers

## Vibration and Harmonic-Notch Analysis (FFT from a log)

When `VIBE.VibeX/Y/Z` is high (over ~15 m/s² sustained / ~30 peak) or you suspect the notch is mistuned, you can FFT the batch-sampled IMU and read the spectrum directly. `VIBE` gives you the magnitude; the FFT gives you the frequency.

**Prefer `gyro_fft.py` (see the tuning section above).** With `INS_RAW_LOG_OPT` 9 (not `LOG_BITMASK` bit 19; see the tuning section), `GYR` carries every raw *and* filtered primary gyro sample at the gyro rate, which is both easier to work with than the batch sampler and the only source that gives a true pre-against-post comparison. Use the ISBH/ISBD route below only when the log predates that setting or has batch data only.

**Fallback source: ISBH/ISBD batch samples -- `batch_fft.py`.** When `INS_LOG_BAT_MASK` is set, the IMU logs raw blocks of 2048 samples at the sensor rate (often ~4 kHz) — far above the 400 Hz `IMU` message and fast enough to FFT the motor fundamental. `gyro_fft.py` reads `GYR`, not `ISBD`; for a batch-only log run `batch_fft.py` (tuning section, tool 5), which assembles the blocks and prints per-IMU, pre- and post-filter band RMS, peaks and attenuation in physical units. Do not write a one-off for this. What it handles, so you do not have to:

- **`ISBH.instance` encodes pre/post-filter.** Pre-filter blocks are instance `0..N-1`; with `INS_LOG_BAT_OPT` pre+post (4) the post-filter blocks of the same IMUs are `N..2N-1` (`BatchSampler::Write_ISBH`). With a 2-IMU mask: 0,1 = pre-filter IMU0/IMU1; 2,3 = post-filter. If only `0..N-1` appear and no post bit is set you have **pre-filter only** and cannot measure notch residual — re-fly with `INS_LOG_BAT_OPT=4`.
- **`ISBH.type`**: 0 = accel, 1 = gyro.
- **`ISBH.mul` is the int16 scale factor the sampler applied, not a MULT-table index.** `sample / mul` is rad/s or m/s^2 (938 = INT16_MAX/radians(2000) for gyro; for accel 209 = INT16_MAX/(16 g), or the backend's own value for a wider range, e.g. 104 on a 32 g part). ISBD magnitudes are physical once divided by `mul`.
- **Blocks are not simultaneous across instances**, and a 20 s window holds only 2-4 per instance: attenuation per band is statistical and narrow-band amplitudes vary block to block.

**Reading the spectrum.** The dominant copter peak is almost always the motor/prop fundamental: `f_fund_Hz = mean(ESC.RPM) / 60` (e.g. 15,000 RPM → 250 Hz), with harmonics at 2x/3x. Four motors at slightly different RPM spread the fundamental into a band tens of Hz wide. Overlay `f_fund` and `INS_HNTCH_FREQ` on the plot.

**The harmonic notch is constant-Q, not constant-Hz** — the single most common misread. `NotchFilter::calculate_A_and_Q()` computes the quality factor *once* from the base `INS_HNTCH_FREQ` and `INS_HNTCH_BW`, and every dynamic frequency update reuses the stored `_Q` (`set_center_frequency` → `init_with_A_and_Q`); the bandwidth is never recomputed. So the absolute −3 dB bandwidth **scales linearly with the tracked center frequency**: `BW(f) ≈ BW_base × f / FREQ_base`. Concretely `BW=10` at a 40 Hz base is `Q≈3.7` and becomes ~55 Hz at 220 Hz, ~64 Hz at 256 Hz. **Do not flag `INS_HNTCH_BW=10` as "too narrow to cover a 40 Hz-wide peak at 250 Hz"** — at the tracked frequency it is ~6x wider than its base value. In ESC/RPM/FFT tracking modes (`INS_HNTCH_MODE` 3/2/4) `FREQ` is only the floor; the notch follows RPM. Decode `INS_HNTCH_OPTS` against the `Options` enum in `libraries/Filter/HarmonicNotchFilter.h` (DoubleNotch=1, DynamicHarmonic=2, LoopRateUpdate=4, EnableOnAllIMUs=8, TripleNotch=16, TreatLowAsMin=32) — values and the presence of a MultiSource bit differ by branch, so read the enum, don't assume.

**The notch cannot fix a vibration-induced altitude problem.** The harmonic notch cleans the gyro (and optionally accel) for the *control loops*. It does not remove the DC bias that high-amplitude accel vibration rectifies onto AccZ (`INS_ACC_VRFB_Z` territory — see the indoor playbook §4.8). So when high `VIBE` correlates with an `XKF2.AZ` bias and EKF-altitude drift, retuning the notch will not help: the fix is mechanical (prop balance, motor-mount integrity, FC soft-mount). Confirm the source frequency with the FFT, then say so plainly rather than recommending notch changes.

## Common Message Types

### Navigation
| Type | Key Fields | Notes |
|------|-----------|-------|
| XKF1 | Roll,Pitch,Yaw,VN,VE,VD,PN,PE,PD | EKF primary output. PD is positive-down. |
| XKF2 | AX,AY,AZ,VWN,VWE | Accel bias, wind estimate |
| XKF3 | IVN,IVE,IVD,IPN,IPE,IPD | Innovations (should be small) |
| XKF4 | SV,SP,SH,SM,SVT,FS,TS,SS | Variances, faults, timeouts |
| ATT | Roll,Pitch,Yaw,DesRoll,DesPitch,DesYaw | Attitude actual vs desired |
| CTUN | Alt,BAlt,DAlt,TAlt,CRt | Alt controller: actual, baro, desired, target, climb rate |

### Sensors
| Type | Key Fields | Notes |
|------|-----------|-------|
| BARO | Alt,Press,Temp | Barometer |
| GPS | Lat,Lng,Alt,Spd,NSats,HDop | GPS fix data |
| RFND | Dist,Stat,Orient | Rangefinder (Stat: 0=NoData, 4=Good) |
| IMU | AccX,AccY,AccZ,GyrX,GyrY,GyrZ | Raw IMU |
| MAG | MagX,MagY,MagZ | Magnetometer |

### Control
| Type | Key Fields | Notes |
|------|-----------|-------|
| RCIN | C1-C16 | RC input channels (PWM) |
| RCOU | C1-C14 | Servo/motor outputs (PWM) |
| RATE | RDes,R,ROut,PDes,P,POut,YDes,Y,YOut | PID rate controller |
| PIDR/PIDP/PIDY | Tar,Act,Err,P,I,D,FF,Dmod,SRate,Limit | PID components per axis |
| CTRL | RMSRollP,RMSRollD,RMSPitchP,RMSPitchD,RMSYaw | Controller RMS values |

### System
| Type | Key Fields | Notes |
|------|-----------|-------|
| MODE | Mode,ModeNum | Flight mode changes |
| EV | Id | Events (10=ARM, 11=DISARM, 18=LAND_COMPLETE, etc.) |
| ERR | Subsys,ECode | Errors (16=EKFCHECK, 12=CRASH_CHECK, etc.) |
| PARM | Name,Value | Parameter changes |
| BAT | Volt,Curr,CurrTot | Battery |
| POWR | Vcc,VServo | Power board |

## XKF4 Status Field Reference

- **FS (Fault Status):** Bitmask of filter faults
- **TS (Timeout Status):** Bit 0=Pos, 1=Vel, 2=Hgt, 3=Mag, 4=Airspeed, 5=Drag
- **SS (Solution Status):** NavFilterStatusBit bitmask
- **PI:** Primary core index

## Tips

- Default output limit is 5000 rows. Use `--limit 0` for all data, `--decimate N` to thin.
- The `compare` command aligns data to a 0.1s grid by default. Use `--interval 0.02` for higher resolution.
- For EKF altitude, use the `altitude` recipe which automatically negates XKF1.PD for you.
- `--condition` uses pymavlink syntax: `"MSG.Field==value"`, `"MSG.Field>value"`, supports `and`/`or`.
- Use `--sources` with both `compare` and `plot` for ad-hoc cross-message-type analysis.
- The `stats` command supports both `--sources "TYPE.Field,..."` and `--types TYPE --fields F1,F2` syntax.
- **Producing a customer-facing PDF report:** write the analysis as a markdown file with adjacent PNG plots referenced as `![](plotname.png)`, then convert with `pandoc <file>.md -o <file>.pdf --pdf-engine=xelatex -V geometry:margin=2cm -V mainfont="DejaVu Serif" -V monofont="DejaVu Sans Mono"`. The DejaVu fonts cover Unicode characters (≈, °, arrows) that the default LaTeX font misses; without them xelatex emits "Missing character" warnings and the symbols vanish from the PDF.

## Telemetry Log (.tlog) Support

The tool supports MAVLink `.tlog` files with the same commands as `.bin` files. Key differences:

- **Message names differ:** tlog uses MAVLink names (e.g., `VFR_HUD`, `GLOBAL_POSITION_INT`, `GPS_RAW_INT`, `EKF_STATUS_REPORT`, `ATTITUDE`) rather than DataFlash names (e.g., `CTUN`, `GPS`, `XKF4`, `ATT`).
- **Field names differ:** tlog uses MAVLink field names (e.g., `alt`, `climb`, `airspeed`) rather than DataFlash names (e.g., `Alt`, `CRt`, `Aspd`). Run `overview` first to see available types and fields.
- **Multiple source systems:** tlog contains messages from vehicle, GCS, and peripherals interleaved. Use `--system <id>` to filter to the vehicle only. The overview command identifies the vehicle system ID.
- **Status text:** tlog overview shows all STATUSTEXT messages with severity and timestamp — often the most useful data for crash investigation.
- **No EV/ERR messages:** tlog doesn't have DataFlash event/error messages. Use STATUSTEXT for equivalent information.
- **Recipes may not work directly:** The built-in recipes use DataFlash message/field names. For tlog, use `--sources` or `--types`/`--fields` with MAVLink names instead.

### Common tlog message types for crash investigation

```bash
# Altitude, speed, heading
python3 .claude/skills/log-analyze/log_extract.py extract <tlog> --types VFR_HUD \
    --fields alt,climb,airspeed,groundspeed,heading --system 5

# Position (lat/lon/alt)
python3 .claude/skills/log-analyze/log_extract.py extract <tlog> --types GLOBAL_POSITION_INT \
    --fields lat,lon,alt,relative_alt,vx,vy,vz --system 5

# GPS fix status
python3 .claude/skills/log-analyze/log_extract.py extract <tlog> --types GPS_RAW_INT \
    --fields fix_type,lat,lon,alt,satellites_visible --system 5

# EKF health
python3 .claude/skills/log-analyze/log_extract.py extract <tlog> --types EKF_STATUS_REPORT \
    --fields flags,velocity_variance,pos_horiz_variance,pos_vert_variance,compass_variance --system 5

# Nav controller
python3 .claude/skills/log-analyze/log_extract.py extract <tlog> --types NAV_CONTROLLER_OUTPUT \
    --fields nav_roll,nav_pitch,alt_error,aspd_error,wp_dist --system 5

# Attitude
python3 .claude/skills/log-analyze/log_extract.py extract <tlog> --types ATTITUDE \
    --fields roll,pitch,yaw --system 5

# Plot altitude with custom sources
python3 .claude/skills/log-analyze/log_extract.py plot <tlog> \
    --sources "VFR_HUD.alt,VFR_HUD.climb" --output /tmp/alt.png --system 5
```

## Traps: when the log lies to you

Each of these has produced a confidently wrong root cause. Check them before building
a theory on a number.

**Accelerometer clipping poisons EKF velocity.** `VIBE.Clip0/1/2` are cumulative clip
counters. Once they climb, the EKF's velocity and attitude in that window are
contaminated, and `XKF2.AZ` (Z accel bias) will walk. Most IMUs clip at 15.5 g
(`AP_InertialSensor_Backend.h`); some at 29.5 g. A sustained 7 g pull plus vibration
punches through the lower limit easily. There is no software recovery: DCM eats the
same accelerometers, and adding an EKF lane does not help when both IMUs clip together
(check them separately - `VIBE` has an `IMU` field).

```bash
# clipping and vibration per IMU, before trusting EKF velocity in a high-g window
python3 .claude/skills/log-analyze/log_extract.py extract <log> --types VIBE \
    --fields IMU,VibeX,VibeY,VibeZ,Clip
```

**Euler angles fold.** `ATT.Pitch` wraps at +/-90 deg (roll flips 180 instead), so
through a loop, a vertical, or any inverted attitude, an "angle difference" built from
Euler pitch is nonsense. It will produce plausible-looking numbers. Build the rotation
matrix from roll/pitch/yaw (or use `SIM`'s quaternion) and work with vectors:

```
thrust axis (body -z) . velocity_unit   ->  is thrust perpendicular to the path?
```

**`XKF1.VN/VE/VD` are unreliable in RealFlight/flightaxis logs** - they have read
10.7 m/s where GPS, the EKF's own position derivative, and the live in-flight estimate
all said 20. Position and altitude are fine. Use `GPS.Spd`, `CTUN.Alt`, or `SIM` truth.
The live estimate the flight code sees is correct; it is the logged field that is wrong,
so do not conclude the autopilot is flying on a bad number.

**Differentiating logged position aliases.** `XKF1` can log duplicate records, so a
short-baseline finite difference alternates between 0 and a huge value. Use a >= 0.5 s
baseline, or `SIM` (25 Hz truth) where available.

**`SIM` is ground truth in a sim log** - attitude (incl. quaternion `Q1..Q4`), position
and altitude, independent of the EKF. Prefer it over any estimator output when the
question is "what did the vehicle actually do".

**Statustext timestamps lag the event** they describe, by up to ~0.7 s in a busy log.
Do not align a control-law analysis to a `MSG` timestamp; find the event in the data
(e.g. the throttle step at the start of a pull).
