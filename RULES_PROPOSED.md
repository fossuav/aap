# Proposed architectural rules

Candidates for the playbooks, waiting for the user to confirm, edit or
reject them. This file is never installed: nothing here is a standard, and
no review holds a change against it. The process is in the root playbook,
"Subsystem Playbooks", under "Architectural rules".

- A **confirmed** rule moves to the playbook for the code it constrains,
  with the date, and the playbook version is bumped. Then
  `python3 rules/generate.py` writes its page under `rules/` and its row
  in the README index; it finds the rule by its
  `(ARCH-n, confirmed <date>):` marker, so keep that form. Re-run it after
  editing a confirmed rule too: `--check` reports a page that has fallen
  behind the playbook.
- A **rejected** rule moves to "Rejected" below with the user's reason, so
  the next session does not propose it again.
- A rule that holds only on a fork's own branches goes in that fork's
  repository, not here.
- Style rules are numbered STYLE-n, logging and GCS rules LOG-n, replay
  rules REPLAY-n, parameter rules PARAM-n and testing rules TEST-n. Once
  confirmed they go in the root playbook's Code Style and Logging and GCS
  Messages sections and the EKF3 playbook's DAL and Replay section, with a
  `(STYLE-n, confirmed <date>):` marker or its equivalent and without
  their example. `rules/generate.py` finds ARCH, STYLE, LOG and REPLAY; add
  PARAM and TEST to it when the first of each is confirmed.

## What a rule looks like

A rule is a general principle that a maintainer would agree with on reading
it, with no knowledge of the incident that exposed it. The incident is its
example, not its subject. If the rule only makes sense with the incident
attached, it is a note for the analysis record, not a rule. Keep it to the
length of the confirmed rules, 25 to 60 words; the detail of the incident
belongs in the analysis record too.

```
### ARCH-n: <the principle, in one plain sentence>

<Two or three sentences: what it asks of code, and why.>

Example: <one line - the incident or review that exposed it>
Check:   <what a reviewer looks at to see it is kept>
Status:  proposed <date>
```

## Proposed

### ARCH-30: A stage a controller bypasses restarts at the demand or at the vehicle, not between

When a controller skips a stateful stage - input shaping, a filter, a
trajectory generator - its reset leaves the stage at one consistent state:
the demand at rest, or the vehicle's measured state. Seeding the demand
together with the motion towards it counts the error twice and carries the
stage past the demand when it runs again.

Example: a flying wing, 2026-12-05: Plane's pitch shaper, reset to the
         demand moving at error/tau while the controller took the wing for
         inverted, ran its target to -67 deg and flew the wing in.
Check:   for each path that skips a stateful stage, what its reset leaves
         the state at, and whether the stage can pass the demand on its
         first steps after it runs again.
Status:  proposed 2026-12-05 from the flight wing's TAKEOFF crash; held 2027-01-01:
         IamPete1 questions on #35564, still open, whether a reset to the
         demand is right, since it passes the accel and jerk limits

### ARCH-34: The pilot has the final say

Software warns, refuses to arm or offers a failsafe rather than stopping
the pilot from changing mode or overriding a check in flight. The pilot
can see what the code cannot, and a block that is wrong leaves no way out.
A restriction that regulations or an operator need is opt-in.

Example: #35315, rmackay9: "one of our golden rules which is to trust the
         pilot", on the fence blocking mode changes; also #35190 and
         peterbarker on #35704.
Check:   each new refusal of a pilot command, what the pilot can do when
         it is wrong, and whether a warning or a pre-arm check would do.
Status:  proposed 2027-01-01 from the review mining (all-author sweep, 3
         PRs)

### ARCH-35: State lives in one variable, set where the action succeeds

Several booleans that depend on each other, or two copies of one state,
can disagree. Use one enum-class state, and change it in the code that
performs the action, after the checks that can refuse it and once it has
worked, so the state never claims something that did not happen.

Example: #35171, peterbarker: "We have duplicate state floating around",
         two mode-change reasons that could differ; #12810, #31521.
Check:   each new flag, what it duplicates, and whether it is still right
         when the action it records is refused or fails.
Status:  proposed 2027-01-01 from the review mining
         (explicit_state_machines, 9 PRs, and #35171; extends ARCH-7)

### ARCH-36: A mode declares how it differs; callers do not test which mode it is

Behaviour that varies by flight mode is a virtual method on the mode, with
a default where most modes agree and pure virtual where each must decide.
Callers ask the mode rather than compare mode numbers or pointers, so a
new mode cannot be missed.

Example: #35636, peterbarker: "I'm not keen on the pointer comparison
         here. Use a virtual"; #32391, rmackay9's requires_level_on_arming
         accessor.
Check:   each comparison with a mode number or pointer outside the mode,
         and what a new mode would get from it.
Status:  proposed 2027-01-01 from the review mining (vehicle_modes_hooks,
         7 PRs, and 2 new)

### PARAM-1: Code does not change a parameter the user set

A parameter holds the user's choice. A value code writes is captured when
the user saves their parameters and comes back later as if they had chosen
it. A choice made at run time lives in its own state; a calibration saves
only the results the user asked for.

Example: #35366, peterbarker: "an anti-pattern we're trying to eliminate",
         on a switch that set EK3_PRIMARY; also #35413 and #35614.
Check:   each set(), set_and_save() and set_and_notify() on a user's
         parameter, and whether the user asked for that write.
Status:  proposed 2027-01-01 from the review mining
         (dont_modify_user_params, 7 PRs, and 3 new)

### PARAM-2: A parameter's meaning does not change; a new meaning gets a new parameter

Stored values and old parameter files outlive the code that wrote them.
Turning an enable into a bitmask, changing units or overloading a value
makes an old setting mean something its user never chose.

Example: #25875, tridge: "dangerous to change FENCE_ENABLE to a bitmask as
         users may load old parameters".
Check:   for each changed parameter, what every value an old file can hold
         now does.
Status:  proposed 2027-01-01 from the review mining
         (dont_change_param_meaning, 4 PRs; narrows ARCH-6)

### PARAM-3: Independent options go in a 32-bit _OPTIONS bitmask

On/off choices that do not depend on each other share one _OPTIONS
bitmask, 32 bits wide because options grow. A bit means the same on every
vehicle and is not reused, and where a switch controls the same thing the
precedence is stated.

Example: #23237, tridge: "options tend to expand over time"; #32391,
         rmackay9 on not reusing bits between vehicles.
Check:   the width of a new bitmask, each bit's meaning on every vehicle,
         and its precedence against any switch.
Status:  proposed 2027-01-01 from the review mining
         (options_bitmask_parameters, 6 PRs; goes with ARCH-23)

### PARAM-4: A renamed or re-encoded parameter brings a dated conversion

Users keep their settings across an update. The conversion carries the old
value over with its meaning intact, disabled staying disabled, and a
PARAMETER_CONVERSION comment with its date lets it be removed once
upgrades from about three releases back are no longer supported.

Example: #26887, peterbarker, on the tag and date; #33878, rmackay9: "I
         think the agreement was 3 versions".
Check:   for each renamed or re-encoded parameter, the conversion, its
         date, and what the old default and disabled values become.
Status:  proposed 2027-01-01 from the review mining
         (param_conversion_needed, 4 PRs; goes with ARCH-22)

### TEST-1: A fix brings a test that fails without it

What broke once can break again. A bug fix adds or extends an autotest or
unit test that fails on the code before the fix and passes after, and the
PR says both were run. Where no test can show it, the PR says why.

Example: #35169, peterbarker: "If it has regressed once then it can
         regress twice."
Check:   that the test was run without the fix, and failed for the reason
         the PR gives.
Status:  proposed 2027-01-01 from the review mining (tests_cover_new_code,
         6 PRs, and 6 new)

## Confirmed

- **ARCH-37** - confirmed 2027-01-01 from the user, without its examples, in
  the root playbook after ARCH-7 (1.7.88/1.3.74/1.1.7). ARCH-7 limits
  mechanisms; this limits how much of the problem to solve. `/pr-review`
  applies it. Its examples: #34456 grew to eleven commits, and the version
  that merged mostly refuses the request; #35614 ended as a fixed default
  and a pre-arm check; #32768's repeated reset while disarmed caused the
  problems that resetting only at arming avoids; #33585 withdrew four of
  its own review fixes in six rounds.

- **The 2027-01-01 batch** - from the user, without the examples
  (1.7.86/1.3.72/1.1.5). **ARCH-31** is in the root playbook after ARCH-18
  and **LOG-8** after LOG-6. **ARCH-28** and **ARCH-32** are in the EKF3
  playbook's Filter Rules. **REPLAY-5** was proposed as ARCH-27, and gained
  #35366 as a second case: an EKF primary switch logged inside the frame
  replayed an update early. Three numbers are retired, not to be reused:
  ARCH-29 is now ARCH-26's second bullet, ARCH-33 is ARCH-32's second
  bullet, and LOG-7 is LOG-2's second bullet.

- **STYLE-13** - confirmed 2026-12-09 from the user, without its example
  (#34362's touchdown progress heights, one array holding the height since
  takeoff and the height above ground), in the root playbook's Code Style
  section after STYLE-12, and as item 13 of the Antigravity summary
  (1.7.80/1.3.70/1.1.3).

- **REPLAY-1 to REPLAY-4** - confirmed 2026-11-14 from the user, without their
  examples, at the head of the EKF3 playbook's DAL and Replay section
  (1.7.71). REPLAY-4 was added at confirmation, from tridge's RISJ ask on
  #32399, and REPLAY-1 points to it. The section's "Never grow an existing
  DAL struct" and "Add a new message instead" paragraphs, which said the
  opposite and predated Replay's short-record copy, were rewritten to
  match, as was the line calling RFRN's retired bit reusable. Corrected
  the same day: REPLAY-4 first said "written only when it changes"; a
  message written outside `start_frame()` is then missing from the next
  log of the power cycle (#32471's and #34292's records), so it now says
  "when it changes and at the start of each log".

- **LOG-1 to LOG-6**, the logging and GCS batch from the review mining -
  confirmed 2026-11-14 from the user with the LOG prefix, without their
  examples, as a new Logging and GCS Messages section of the root playbook
  before Comments and Documentation (1.7.70). LOG-4 stays its own rule, and
  LOG-5 keeps TimeUS monotonic with the sample time as a field, against
  lthall's preference on #28005 for TimeUS as the data's time.

- **ARCH-11, ARCH-20, ARCH-21, ARCH-25 and ARCH-26**, with ARCH-3a as a
  refinement of ARCH-3 - confirmed 2026-11-14 from the user, without their
  examples (1.7.69). ARCH-11 came off the shelf on its shorter wording,
  which leaves out the checks for unusual settings that lthall and tridge
  disagree on. ARCH-20, 11 and 25 are in the root playbook after ARCH-2,
  ARCH-5 and ARCH-24; ARCH-21 and 26 open the EKF3 playbook's Filter
  Rules; ARCH-3a is ARCH-3's third bullet.

- **STYLE-1 to STYLE-12**, the style batch from the review mining -
  confirmed 2026-11-14 from the user, in the root playbook's Code Style
  section before Style Verification, without their examples (1.7.67). The
  open points: members follow the file's underscore convention, and
  STYLE-7, 11 and 12 stay rules of their own. deg/s stays `_dps`, against
  the proposal: `_degs` reads as degrees (the user), and the code bears
  that out, with `yaw_rate_degs` a rate but `roll_degs` an angle. At the
  user's request STYLE-9 points to `AP_HAL::timeout_expired()` and
  `timeout_remaining()`.

- **ARCH-24** "A threshold in flight code has a reason a reviewer can
  check" - confirmed 2026-11-05 from the user, with log evidence across
  scenarios accepted as a reason, parameters last, and every surviving
  threshold a named constant, in the root playbook after ARCH-8, whose
  reuse it applies to constants (1.7.60). Prompted by peterbarker's "0.25?"
  and "0.3?" on #34457's AGL KF coast stop and floor hold.

- **ARCH-23** "A new parameter has to earn its flash, and a feature costing
  1 KB or more sits behind its own define" - confirmed 2026-11-02 from the
  user, with 1 KB on a 1 MB board as the threshold, in the root playbook
  after ARCH-4, which it extends (1.7.59). Prompted by #34543's EKF lane OSD
  items (1,036 bytes on JHEM_JHEF405 with optical flow), now behind
  `AP_OSD_EKF_LANES_ENABLED`, off upstream and on in SFD.

- **ARCH-22** "A parameter index any released build used is never given to
  another parameter" - confirmed 2026-10-31 from SFD-O4 log66, in the root
  playbook after ARCH-6, with the project conventions' `AP_GROUPINFO` line
  pointing to it (1.7.58). The fork's own fix put VALT_POS_EXPO back on its
  June index, var_info2 30, moved TKOFF_CPU_AVG/PEAK to 41/42, and marked
  29 and 31.

- **ARCH-17 refined** 2026-10-18 from the user: Replay, built as its own
  vehicle type, may follow the logged vehicle class (`dal.get_vehicle_class()`,
  compiled only under `APM_BUILD_Replay`) so that code compiled out of a
  vehicle's build replays that vehicle's logs as it ran them. Prompted by
  AP-Review on #34292: Replay built the focus floor and fused zero flow on
  Rover logs; with the Replay-only gate SITL Rover logs replay exactly (worst
  speed difference 0.000 m/s, from 0.48 m/s). The bot's suggested runtime
  class test in the vehicle build stays ruled out (1.7.48).
- **ARCH-16** "Use the weakest spatial reference the job needs, and name
  the one you use" - confirmed 2026-10-16 on its second draft (the user's
  Copter/Plane and position/location points, checked against the code),
  in the root playbook before the Coordinate System Convention (1.7.47).
  The user: #32768 works towards making the origin fully immutable; the
  altitude re-referencing the rule describes is the current behaviour.
- **ARCH-14** "Do not add code before it is used, and remove what your
  change leaves unused" - confirmed 2026-10-16, in the root playbook after
  ARCH-8, with the Surgical Modification Principle's "never remove existing
  code" line pointing to it (1.7.46). User-visible removals stay under
  ARCH-6; untouched dead code is a separate PR; a helper first used by a
  later PR belongs in it or the later PR stacks.
- **ARCH-18** "Data crosses from a driver's thread to the main loop only at
  the frontend's copy" - confirmed 2026-10-16 on its second draft (the
  user's backend/frontend point, checked against AP_Baro, AP_Compass,
  AP_InertialSensor, AP_RangeFinder, AP_Airspeed and AP_OpticalFlow), in
  the root playbook after ARCH-13 (1.7.44). PX4Flow, which breaks the
  pattern, gets its own fix PR.
  Corrected the same day (1.7.45): the confirmed text named Pixart and the
  range finders as keeping the pattern. A review of the PX4Flow fix found
  Pixart reads the AHRS gyro in its callback, PulsedLightLRF writes the
  frontend's state from its, and the compass publishes its raw field from
  the bus thread. The examples are now BMP280, VL53L1X and HereFlow, with
  those named as not following it yet.
- **ARCH-19** "New behaviour is opt-in, and lands as the last and smallest
  commits of a PR" - confirmed 2026-10-16 from the user, with the user's
  addition that a maintainer can agree to a change being on by default. In
  the root playbook after ARCH-6, with a "Structure before behaviour" line
  in Commit Conventions (1.7.43).
- **ARCH-17** "Libraries carry no vehicle-specific code; the vehicle
  moderates them" - confirmed 2026-10-16 on its second draft, in the root
  playbook under Architectural Principles after ARCH-15, with the EKF3
  playbook's "No vehicle-specific code in the EKF" and the root's
  flight-state flags line pointing to it (1.7.42).
- **ARCH-12** "Memory is paid for only where it is used", **ARCH-13** "A
  driver change holds for every variant and failure it can meet" and
  **ARCH-15** "internal_error is for the impossible, not the unexpected" -
  confirmed 2026-10-16 from the second batch: ARCH-12 as a bullet in the
  root playbook's Memory section, ARCH-13 and ARCH-15 under Architectural
  Principles after ARCH-10 (1.7.41).
- **ARCH-3** "Lower layers detect, higher layers decide", **ARCH-6** "Do not
  break what users already have", **ARCH-7** "Prefer the simplest design
  that does the job", **ARCH-8** "Reuse before you write" and **ARCH-10**
  "Nothing from outside is trusted" - confirmed 2026-10-14 from the first
  mined batch, in the root playbook under Architectural Principles
  (1.7.38).
- **ARCH-5** "Safety logic is judged by what it does when it is wrong" -
  confirmed 2026-10-14 with the second draft's wording, in the root
  playbook under Architectural Principles (1.7.39).
- **ARCH-4** "A feature costs nothing to the users who do not use it" and
  **ARCH-9** "The main loop never waits" - confirmed 2026-10-14 and merged
  into the existing "Compile-Time Dependency Analysis" and "Scheduler
  Integration" entries (1.7.38).
- **ARCH-1**, "Shared state is a contract between subsystems" - confirmed
  2026-10-13 after three drafts (the scope from the user: vehicle state is
  read directly, libraries and AP_Vehicle use accessors, the contract holds
  everywhere), in the root playbook under Architectural Principles (1.7.37).
- **ARCH-2**, "Test for what you need, not for something that usually comes
  with it" - confirmed 2026-10-13, in the root playbook under Architectural
  Principles (1.7.36).

## Rejected

- **ARCH-17, first draft** "Behaviour that cannot apply to a vehicle type
  is compiled out of that build" (2026-10-16). Too permissive about
  compiling out, and it framed the choice as compile-time against a runtime
  class test. The user: vehicle-specific code in libraries is to be avoided
  in general - it slows multi-vehicle builds, and the library may be used by
  that vehicle in future - so compiling out is only for something that makes
  no sense for the vehicle and could never be used, and only if strictly
  necessary; runtime vehicle checks in libraries are universally bad, and
  belong in vehicle code with a mechanism for the vehicle to moderate the
  library.
- **ARCH-5 with rmackay9's #32514 trigger** (2026-10-14), "the EKF
  failsafe should trigger without a good position whatever sources are in
  use": rejected by the user, who holds that this view of #32514 is not
  correct. A failsafe triggers on the loss of what the current flight
  depends on, and a source set with no horizontal source does not depend
  on a position.
- **ARCH-5 first draft** (2026-10-14), "Safety logic fails safe, and
  stays one mechanism": needed refinement (the user); its trigger wording
  was Randy's #32514 view unscoped.
- **First drafts of ARCH-1 and SFD-1** (2026-10-13): too specific. They
  named the signals and the incident instead of the principle; SFD-1's
  title quoted a GCS message, which read as if code acted on message text.
  Rewritten as ARCH-1 and ARCH-2 above.
