# GNSS integrity in SPIDERS Mk1

How SPIDERS Mk1 decides whether a GPS/GNSS signal can be trusted: the ground detector in `gps.py`, the onboard C++ physics engine, the two other onboard GPS checks, and how their results become incidents and stored evidence.

Written 2026-12-12 from the source code. Numbers are the values in the code or in `configs/default.yaml`. Where something was measured, the source is named.

## Contents

1. [The short version](#1-the-short-version)
2. [The four GPS checks](#2-the-four-gps-checks)
3. [Ground detector: `gps.py`](#3-ground-detector-gpspy)
4. [Onboard physics engine: GNSSIntegrity](#4-onboard-physics-engine-gnssintegrity)
5. [Onboard native GPS detector](#5-onboard-native-gps-detector)
6. [Lua confirmation: `gps_confirm.lua`](#6-lua-confirmation-gps_confirmlua)
7. [Other GPS-related checks on the ground](#7-other-gps-related-checks-on-the-ground)
8. [From detection to incident](#8-from-detection-to-incident)
9. [Log records: IDSG and IDSR](#9-log-records-idsg-and-idsr)
10. [Where the data is stored](#10-where-the-data-is-stored)
11. [Evidence so far](#11-evidence-so-far)
12. [Known limits and open work](#12-known-limits-and-open-work)
13. [File map](#13-file-map)

---

## 1. The short version

A spoofed GPS signal can look healthy: good fix, many satellites, low HDOP. So the system does not ask "is the signal good?" but "does this position agree with something else?". Two different comparisons are used:

| Comparison | Used by | Weakness |
|---|---|---|
| GPS against the autopilot's navigation estimate (EKF) | `gps.py`, native GPS detector, Lua script | The EKF itself uses GPS. A slow, consistent spoof drags the EKF along, and the difference stays small. |
| GPS against a prediction made from motion sensors only | GNSSIntegrity engine | Needs a trusted starting point, and its uncertainty grows with time. |

Three facts to keep in mind:

- **Everything is detect-only.** Nothing here changes navigation, flight mode, arming or failsafes.
- **No GPS check proves spoofing.** Disagreement means a loss of integrity. Multipath, receiver faults and IMU faults can cause it too.
- **The physics engine is not yet connected to the live onboard GPS alert.** Its results are only written to the flight controller's log, and reach the ground station when that log is imported ([section 12](#12-known-limits-and-open-work)).

## 2. The four GPS checks

```text
 FLIGHT CONTROLLER
   IMU + baro + compass ──► GNSSIntegrity engine ──► IDSG / IDSR records in the onboard log
   GPS ────────────────┬──►   (physics prediction)          │
                       │                                    │ imported later
                       ├──► native GPSDetector ──► PIDS     │
   EKF ────────────────┤     (5 Hz)               text      │
                       └──► gps_confirm.lua ────► text      │
                             (5 Hz)                │        │
 ──────────────────────────── MAVLink ─────────────┼────────┼────────
 GROUND STATION                                    ▼        ▼
   GPS_RAW_INT, GLOBAL_POSITION_INT,          PUSHPAK_FC detector
   EKF_STATUS_REPORT, GPS2_RAW                      │
        └──────► GPS_INTEGRITY (gps.py) ──► correlator ──► incident ──► case files
```

| Check | Runs on | Reference | Highest state it reports |
|---|---|---|---|
| `GPS_INTEGRITY` (`gps.py`) | Ground | EKF, plus a second receiver if present | SUSPECTED |
| GNSSIntegrity engine | Flight controller | IMU-only prediction, baro, ground state | Engine ALARM, shown on the ground as SUSPECTED |
| Native `GPSDetector` | Flight controller | EKF and second receiver | CONFIRMED |
| `gps_confirm.lua` | Flight controller scripting | EKF and second receiver | CONFIRMED |

---

## 3. Ground detector: `gps.py`

Source: [backend/app/ids/gps.py](../backend/app/ids/gps.py). It runs on live telemetry, replays and imported logs.

### 3.1 Inputs

| Message | What is used | Handling |
|---|---|---|
| `GPS_RAW_INT` | Fix, satellites, HDOP, speed, position | **Triggers an evaluation** |
| `GLOBAL_POSITION_INT` | EKF position and velocity | Stored; used if under 1.5 s old |
| `EKF_STATUS_REPORT` | Velocity and position variance | Stored; used if under 3 s old |
| `GPS2_RAW` | Second receiver position | Stored; used if under 2 s old |

Messages from any system other than the monitored vehicle are ignored. "Unknown" markers (255 satellites, 65535 HDOP or speed) become empty values, not numbers.

### 3.2 What happens for each GPS fix

1. **Quality check.** The fix is *degraded* if it is below 3D, has fewer than 6 satellites, or has HDOP above 2.5. Going from good to degraded reports `OBSERVED`, severity LOW: "GPS quality change". If the first fix seen is already degraded, nothing is reported.
2. **Stop if there is no usable position** (fix below 2D, or latitude/longitude of zero). Also stop while the vehicle is disarmed and the fix is degraded, or was within the last 15 s (`ground_settle_s`): a poor fix on the bench wanders, so the jump and residual checks would only raise false alerts.
3. **Jump check** against the previous fix ([3.3](#33-jump-check)).
4. **Stop if there is no fresh EKF position.** Only the quality and jump checks work without one.
5. **Measure the residuals**: the GPS-to-EKF distance in metres and the difference in ground speed.
6. **Evaluate seven indicators** ([3.4](#34-the-seven-indicators)).
7. **Apply persistence, score and report** ([3.5](#35-score-and-state)).

### 3.3 Jump check

A jump is reported when all of these hold:

- the two fixes are more than 30 m apart;
- they are less than 5 s apart;
- the implied speed is above `3 × reference speed + 5 m/s`.

The reference speed is the highest of GPS speed, EKF speed and 2 m/s, so the lowest possible limit is 11 m/s.

The result is `ANOMALOUS`, "GPS position jump". It is sent immediately, with no persistence requirement and no rate limit. By design a single jump is never called spoofing.

### 3.4 The seven indicators

Each active indicator has a strength from 0 to 1. For most, strength is 0.5 at the threshold and 1.0 at twice the threshold.

| Indicator | Active when | Weight | Most it can add to the score |
|---|---|---|---|
| Position residual | GPS–EKF distance > 15 m | 0.25 | 0.50 |
| Velocity residual | Speed difference > 3 m/s | 0.20 | 0.40 |
| Robust z | \|z\| > 4 and distance > 3 m | 0.15 | 0.30 |
| CUSUM drift | Accumulated drift > 12 | 0.15 | 0.30 |
| EKF innovation | Velocity or position variance > 0.8 | 0.15 | 0.30 |
| Quality mismatch | Distance > 9 m while the receiver claims good quality (≥ 10 satellites or HDOP < 1.5) and is not degraded | 0.10 | 0.16 (fixed strength 0.8) |
| Receiver disagreement | Two receivers > 10 m apart | 0.05 | 0.10 (strength = distance / 30) |

What the statistical ones do:

- **Robust z** asks whether this distance is unusual compared with the last 30. It uses the median and the median absolute deviation (MAD), which a few outliers cannot distort: `z = (distance − median) / (1.4826 × MAD)`. It needs at least 5 earlier samples. A constant offset stops looking unusual once it fills half the window.
- **CUSUM** adds up small, repeated excesses, to catch slow drift: `S = max(0, S + (distance − median) / max(1.4826 × MAD, 1) − 1.0)`. The sum is capped at 48 (4 × `cusum_h`), so a brief jump cannot keep it active for minutes.
- **Quality mismatch** captures a typical spoofing pattern: a wrong position with excellent reported quality.
- **EWMA**, a smoothed residual (factor 0.15), is calculated and displayed, but is **not** used in the decision.

### 3.5 Score and state

```text
contribution = weight × strength × 2
confidence   = sum of contributions, limited to 0…1
```

At its threshold, a position residual adds 0.25. At 30 m or more it adds 0.50.

| Condition | Result |
|---|---|
| No indicator, or active for less than 1 s | Nothing reported |
| At least one indicator for 1 s | `ANOMALOUS` |
| Active for 3 s **and** at least 2 indicators now **and** confidence ≥ 0.45 | `SUSPECTED`, severity HIGH |

- Persistence counts time during which *any* indicator is active. It does not have to be the same one.
- Each state is reported at most once every 5 s.
- The detector returns to NORMAL after 20 s without a new alert.
- `SUSPECTED` is the ceiling. `gps.py` never reports `CONFIRMED`.

**Worked example.** GPS is 24 m from the EKF, with a 4.5 m/s speed difference, 14 satellites and HDOP 0.8:

| Indicator | Strength | Contribution |
|---|---|---|
| Position residual | 24 / 30 = 0.80 | 0.25 × 0.80 × 2 = 0.40 |
| Velocity residual | 4.5 / 6 = 0.75 | 0.20 × 0.75 × 2 = 0.30 |
| Quality mismatch | 0.80 | 0.10 × 0.80 × 2 = 0.16 |
| **Confidence** | | **0.86** |

After 1 s this is `ANOMALOUS`. After 3 s it is `SUSPECTED`.

Every result also carries a plain-language reason, the inputs, thresholds, contributions, packet references and limitations, so an analyst can trace it.

### 3.6 Alert titles

The first matching row wins:

| Active indicators | Title |
|---|---|
| Velocity residual with EKF innovation or position residual | GPS / EKF velocity consistency anomaly |
| CUSUM without velocity residual | Slow GPS drift (CUSUM) |
| Quality mismatch | GPS quality-vs-navigation mismatch |
| Receiver disagreement | GPS receiver disagreement |
| EKF innovation | EKF innovation anomaly |
| Anything else | GPS / EKF position consistency anomaly |

The title is only a label. A sudden held offset is also titled "Slow GPS drift (CUSUM)", because it trips CUSUM without a speed difference. Read the indicator list rather than the title.

### 3.7 Settings

In [configs/default.yaml](../configs/default.yaml), under `ids.detectors.GPS_INTEGRITY`:

| Setting | Value | Meaning |
|---|---|---|
| `severity` | HIGH | Severity of ANOMALOUS and SUSPECTED results |
| `position_residual_m` | 15 | Position threshold |
| `velocity_residual_ms` | 3.0 | Speed threshold |
| `jump_speed_factor`, `jump_min_m` | 3.0, 30 | Jump check |
| `robust_z`, `window` | 4.0, 30 | Robust z threshold and sample count |
| `cusum_k`, `cusum_h` | 1.0, 12.0 | CUSUM allowance and alarm level; the cap is always 4 × `cusum_h` |
| `ewma_alpha` | 0.15 | Smoothing (display only) |
| `ekf_variance_threshold` | 0.8 | EKF innovation threshold |
| `min_sats`, `max_hdop` | 6, 2.5 | Degraded-quality limits |
| `persistence_s` | 3.0 | Time needed for SUSPECTED |
| `ground_settle_s` | 15 | While disarmed, how long the fix must have been good before jumps and residuals are checked |

The quality-mismatch limits, the 10 m receiver limit, the 0.45 score, the weights and the 5 s repeat interval are fixed in the code.

### 3.8 Behaviour measured for this document

The real detector class was run with the default settings on synthetic 5 Hz data: a vehicle at 10 m/s, 0.4 m GPS noise, 14 satellites. This illustrates the logic; it is not flight evidence.

| Case | Result |
|---|---|
| Clean, 10 minutes | No alerts |
| 20 m offset, held | ANOMALOUS after 1 s, SUSPECTED after 3 s |
| Residual growing 0.8 m/s up to 60 m | ANOMALOUS after 5.4 s, SUSPECTED after 10.8 s |
| Residual growing 0.2 m/s up to 12 m | Never SUSPECTED; ANOMALOUS only after 49 s (quality mismatch) |
| GPS speed 18.4 against 10 m/s, plus high EKF variance, 8 s | ANOMALOUS after 1 s, SUSPECTED after 3 s, confidence 0.63 |
| Same speed error without the EKF variance | ANOMALOUS only: a single indicator never reaches SUSPECTED |
| 180 m jump lasting 6 s | Jump alert at once, SUSPECTED after 3 s, then quiet once it ended |
| 180 m jump lasting 1 s | Jump alerts, then quiet within 5 s of the end. Before the cap: about 3 minutes of "Slow GPS drift" alerts |
| 180 m jump lasting 2 s | As above. Before the cap: about 6 minutes |

The last two rows are why CUSUM is capped (added 2026-12-12). Without a cap, a brief large jump filled it, and it drained by only about 1 per sample. The cap size is a trade-off, tested at 2, 5 and 10 fixes per second:

- **Tail after a 180 m jump:** at most 15 s, seen at 2 Hz; 5 s or less at 5 and 10 Hz.
- **Held offsets of 10–17 m:** still SUSPECTED in 20 of 20 runs at every rate. A cap of 24 or 36 lost some of these at 10 Hz.
- **Held offsets of about 8 m:** SUSPECTED less often than before: 4 of 20 runs instead of 9 at 5 Hz, and 2 instead of 9 at 10 Hz.
- **Held offsets below 15 m** stay SUSPECTED for less time than before, then continue as ANOMALOUS while above 9 m.

### 3.9 Limits of `gps.py`

- It depends on the EKF, which uses GPS. The residuals in the table above assume the EKF does **not** follow the spoof; a consistent slow spoof can stay below every threshold.
- It compares speed, not direction. A wrong heading at the right speed shows up only as position error.
- GPS and EKF messages are compared as they arrive, without time alignment. At 20 m/s, a 0.2 s offset looks like 4 m of error.
- In imported ArduPilot DataFlash logs, EKF variance is not converted to `EKF_STATUS_REPORT`, so the EKF innovation indicator is inactive there.

---

## 4. Onboard physics engine: GNSSIntegrity

Source: [firmware/native/AP_IDS/GNSSIntegrity/](../firmware/native/AP_IDS/GNSSIntegrity/), connected to ArduPilot by [AP_IDS_GNSSIntegrity.cpp](../firmware/native/AP_IDS/AP_IDS_GNSSIntegrity.cpp). Project reference: FW-13.

### 4.1 The idea

Start from a trusted position and velocity. Use only the motion sensors to predict where the vehicle should be. Compare each GPS fix with that prediction. While a prediction is running, GPS is never allowed to correct it, so a spoofer cannot pull the reference along.

The cost is that inertial predictions drift. The engine therefore tracks its own uncertainty, and stops using a test when the uncertainty becomes too large.

### 4.2 Processing steps

| Stage | Rate | Work |
|---|---|---|
| Capture | Every main loop, right after the IMU update | Put the IMU sample in a 64-slot queue |
| Observe | 50 Hz task, after the GPS update | Integrate queued samples, read baro and compass, test each new fix once |
| Log | 5 Hz call; writes at 1 Hz and on every state change | Write `IDSG` and `IDSR` records |

It uses fixed memory and no heap. The project documents give about 15 KB of code and 18 KB of RAM.

### 4.3 Trusted starting point (seed)

The wrapper offers a seed only when all of these are true:

- disarmed, landed, and not marked as a moving platform;
- still for 5 s;
- 3D fix, at least 8 satellites, HDOP of 2.0 or better;
- an absolute heading from the compass;
- the latest fix was evaluated, and a seed is actually needed.

Velocity is set to zero because the vehicle is known to be still, not because GPS says so. The **position does come from GPS**. An attack that is already active at this moment therefore becomes the reference and cannot be detected.

| Seed source | Accepted normally | Accepted during WARNING or ALARM |
|---|---|---|
| `PREFLIGHT_STATIONARY` | Yes | No: its GPS fix is what is in doubt |
| `EXTERNAL_REFERENCE`, `OPERATOR` | Yes | Yes |
| `VALIDATED_GNSS_PERIOD` | Never from outside; internal re-arm only | No |

### 4.4 Motion prediction

For each IMU sample ([InertialPropagator.cpp](../firmware/native/AP_IDS/GNSSIntegrity/InertialPropagator.cpp)):

1. Rotate the velocity change into north-east-down axes, using the autopilot's roll and pitch and the engine's own yaw.
2. Add gravity back (accelerometers measure it as an upward force).
3. Add to the running velocity `V` and position `P`.
4. Update `M1` and `M2`, which describe how an accelerometer bias would affect the result, and the noise totals.

All five horizons share this one integration. A horizon that started at `t0` with seed `(p0, v0)` and bias `b` predicts, for elapsed time `T`:

```text
v(t) = v0 + [V(t) − V0] − [M1(t) − M1₀]·b
p(t) = p0 + v0·T + [P(t) − P0 − V0·T] − [M2(t) − M2₀ − M1₀·T]·b
```

GPS appears nowhere after the seed. A host test checks this: identical IMU data with different GPS data gives identical predictions.

**Yaw.** Taken from gyro propagation, corrected by the compass at 10 Hz. The autopilot's yaw is not used because it may be GPS-aided. A compass reading is ignored if the field strength is over 25% away from its learned value, or if the heading is more than 3 sigma from the prediction. Heading counts as valid while its uncertainty is 10° or less.

**Accelerometer bias.** A small Kalman filter learns it when the 5 s and 15 s horizons expire, and only while the trust gate is open. Each update is limited to 0.02 m/s², so a sudden spoof cannot be absorbed as "bias".

**Bad samples.** Duplicates are dropped. Gaps over 20 ms, queue overflow, accelerometer clipping or invalid attitude disable the affected horizons rather than guessing.

### 4.5 Five horizons

Horizons run for 2, 5, 15, 30 and 60 s. Short ones have little uncertainty and react to sudden changes. Long ones accumulate small errors, so they can reveal slower drift, but with wider tolerance.

They share the same sensors, so they are **not five independent witnesses**. The engine uses the worst result across them.

### 4.6 Time alignment

GPS fixes arrive late. The engine keeps 0.8 s of history and compares each fix with the prediction for the time it was *measured*. Duplicate, out-of-order, too old or future fixes are rejected ([TimeAligner.cpp](../firmware/native/AP_IDS/GNSSIntegrity/TimeAligner.cpp)).

### 4.7 The tests

| Test | Compares | Needs heading | Can raise |
|---|---|---|---|
| Position | GPS and predicted position, 3 axes | Yes | ALARM |
| Velocity | GPS and predicted velocity, 3 axes | Yes | ALARM |
| Speed change | Size of the velocity change since the seed | No | ALARM |
| Baro | Change in GPS altitude and change in baro altitude | No | WARNING only |
| Stationary ground | GPS speed above 1 m/s while landed and still | No | WARNING only |

The first four divide the squared error by its expected variance:

```text
D² = Σ (error² / expected variance)
```

The variance includes starting uncertainty, IMU noise (higher with vibration), bias, 0.5° of tilt error, yaw error, GPS noise and 20 ms of timing error. The receiver's own accuracy claim can raise the GPS noise, but only between the built-in value and twice that value, so a receiver cannot widen its tolerance without limit.

| Level | Position and velocity (3 axes) | Speed change and baro | Chance per test if all is well |
|---|---|---|---|
| Clear | below 11.34 | below 6.63 | 1 in 100 |
| Warning | 16.27 | 10.83 | 1 in 1,000 |
| Alarm | 25.90 | 19.51 | 1 in 100,000 |

A test is switched off when the prediction's uncertainty exceeds 50 m or 5 m/s.

### 4.8 Decision rules

| Event | Requirement |
|---|---|
| Raise WARNING | 3 consecutive tested fixes over a warning level |
| Raise ALARM | 5 consecutive tested fixes over an alarm level |
| Clear WARNING | 10 clean fixes. If a motion test raised it, a horizon at most 2× less sensitive must agree, with nothing above the clear level |
| Clear ALARM | Only an external or operator seed |
| Re-arm horizons from GPS | Trust gate open (25 clean fixes), using a fix that 2 later clean fixes confirmed |

- **ALARM stays latched in practice.** The wrapper offers only the preflight seed, which is refused under suspicion. With the current code, an ALARM therefore lasts until the engine restarts.
- **Horizons are extended during suspicion.** They keep running past their normal length, because they are the last reference free of suspect GPS data.
- **Why re-arming waits.** The first spoofed fix can pass every test. Re-arming from it would hand the attacker the reference.

### 4.9 States

| Code | State | Meaning |
|---|---|---|
| 0 | DISABLED | Switched off |
| 1 | INITIALIZING | No IMU history yet |
| 2 | NO_TRUSTED_SEED | No active horizon |
| 3 | HEADING_UNOBSERVABLE | Only heading-free tests available |
| 4 | VALID | Testing normally |
| 5 | DEGRADED | No motion test can be supported. **Not evidence of spoofing** |
| 6 | WARNING | Persistent disagreement |
| 7 | ALARM | Persistent strong disagreement with the motion prediction |

Confidence is `r / (1 + r)`, where `r` is the worst statistic divided by its alarm level. So 0.5 means "exactly at the alarm level". It is **not** a probability of spoofing. Baro results do not feed into it.

### 4.10 Settings

Parameters are named `IDS_GI_*`. They are **not registered in the current firmware**, so they cannot be changed from a ground station and the built-in defaults apply.

| Parameter | Default | Meaning |
|---|---|---|
| `EN` | 0 in this repository, 1 in the development snapshot | Enable |
| `MASK` | 31 | Which horizons run |
| `LAT_MS` | 0 | Extra GPS delay correction |
| `POS_MAX`, `VEL_MAX` | 50 m, 5 m/s | Largest usable uncertainty |
| `GROUND` | 1 | Stationary-ground test |
| `MOVING` | 0 | Set for launches from boats or vehicles |
| `LOG` | 1 | 0 none, 1 normal, 2 every fix |
| `DV_SF` | 1 | Whether IMU data includes gravity; must be proven on the bench |

The noise model and thresholds are in [GNSSIntegrityTypes.h](../firmware/native/AP_IDS/GNSSIntegrity/GNSSIntegrityTypes.h), which describes them as initial values to validate, not specifications.

---

## 5. Onboard native GPS detector

Source: `GPSDetector.cpp`, inside `firmware/GNSSIntegrity_snapshot/ardupilot_untracked_AP_IDS_and_ROMFS.tar.gz`. It is separate from the physics engine and runs at 5 Hz in `AP_IDS::update()`. The description below is of that snapshot.

It compares GPS with the EKF and combines eight scores:

| Score | Weight | Full strength at |
|---|---|---|
| Position residual | 0.18 | 25 m |
| Robust deviation | 0.12 | z = 6 |
| EWMA change | 0.13 | 4 sigma |
| CUSUM drift | 0.15 | 12 m accumulated; upward drift is capped at half strength |
| Velocity residual (3D) | 0.15 | 5 m/s |
| Second receiver | 0.13 | 25 m apart |
| Quality mismatch | 0.07 | Good quality with 8 m residual |
| EKF innovation | 0.07 | 10 m |

- **Suspicious** means confidence ≥ 0.55, or any one strong limit: z ≥ 6, 25 m position, 5 m/s velocity, or 25 m between receivers.
- **SUSPECTED** at confidence ≥ 0.55. **CONFIRMED** once the suspicious counter reaches 5, which also raises confidence to at least 0.85.
- Within 1.5 s of an EKF reset, confidence is cut by up to 75%, because a reset can look like a jump.

Results travel as short text messages, for example `PIDS|2|FC|GPS|2|0.910|24|12.50|0|<boot>|<sequence>`.

## 6. Lua confirmation: `gps_confirm.lua`

Source: [firmware/scripts/gps_confirm.lua](../firmware/scripts/gps_confirm.lua). It runs every 200 ms with a 3D fix.

| Part | Weight | Full strength at |
|---|---|---|
| Position residual | 0.25 | 12 m |
| Velocity residual | 0.20 | 4 m/s |
| Robust deviation (8 samples) | 0.15 | 3 MADs (with a 0.5 m floor added) |
| CUSUM (capped at 6) | 0.15 | 6 |
| Quality mismatch | 0.10 | 0.65–0.85 when over 8 m |
| EKF variance | 0.10 | 1.0 |
| Second receiver | 0.05 | 10 m |

- **SUSPECTED** at 0.45. **CONFIRMED** at 0.78 for 3 consecutive cycles.
- It cannot confirm on quality alone. It needs a residual over 6 m or 2 m/s, or a CUSUM score over 0.65.
- The confirmation text is longer than one MAVLink text message, so it arrives in pieces and the ground station reassembles it.

## 7. Other GPS-related checks on the ground

| Check | Trigger | Source |
|---|---|---|
| Rule `GPS-CONSISTENCY-001` | Speed difference > 5 m/s for 3 s **and** EKF velocity variance > 0.5 | [builtin_rules.py](../backend/app/ids/builtin_rules.py) |
| GPS/baro altitude divergence | More than 25 m from the learned offset (first 40 samples), for 4 s | [imu.py](../backend/app/ids/imu.py) |
| GPS sensor unhealthy | Autopilot reports it unhealthy for 2 s | [vehicle.py](../backend/app/ids/vehicle.py) |
| EKF solution degraded | Navigation flags lost, or GPS glitch flag set, in flight | [vehicle.py](../backend/app/ids/vehicle.py) |
| ML baseline | Uses GPS speed, velocity residual, satellites and HDOP among its features; cannot open an incident | [ml.py](../backend/app/ids/ml.py) |

## 8. From detection to incident

Source: [correlation.py](../backend/app/ids/correlation.py) and [lineage.py](../backend/app/ids/lineage.py).

**An incident opens when** one of these happens:

- a rule with an incident output fires;
- the flight controller or Lua reports SUSPECTED or higher;
- at least two detectors agree within 10 s with combined confidence ≥ 0.45;
- a single detector reports SUSPECTED at HIGH severity. A `gps.py` SUSPECTED result does this on its own.

**Scoring.** Each source adds `weight × its confidence`: ground 0.35, flight controller 0.25, Lua 0.20, rules 0.30.

**Independence.** Each result is tagged with the sensors it depends on. Results that share a sensor form one *evidence line*. Only the strongest in a line counts fully; the others count at 35%.

| Result | Depends on |
|---|---|
| `gps.py`, native GPS, Lua GPS | GNSS, EKF |
| Physics engine | GNSS, IMU (plus baro when used) |
| IMU consistency | IMU |
| GPS/baro altitude | Baro, GNSS, EKF |

**CONFIRMED needs** confidence ≥ 0.75 **and** at least two independent lines. All the GPS checks share the GNSS receiver, so GPS evidence alone stops at CORRELATED, however many layers agree. The physics engine also joins the GPS and IMU lines into one, since it uses both.

**Physics engine results on the ground** ([pushpak_fc.py](../backend/app/ids/pushpak_fc.py)), reported only when the state changes:

| Engine state | Ground result |
|---|---|
| WARNING | ANOMALOUS |
| ALARM | SUSPECTED (never CONFIRMED) |
| Back from WARNING or ALARM | Recovery note |
| DEGRADED, HEADING_UNOBSERVABLE, NO_TRUSTED_SEED | Health note: reduced coverage, not an attack |

The IDS page shows the latest engine state, flags and per-horizon values in its FC GNSS INTEGRITY panel.

## 9. Log records: IDSG and IDSR

Defined in [GNSSIntegrityLog.h](../firmware/native/AP_IDS/GNSSIntegrity/GNSSIntegrityLog.h), decoded in [pushpak.py](../backend/app/mavlink/pushpak.py). Five `IDSR` rows are written first, then the `IDSG` summary with the same `Seq`.

**IDSG: one summary per evaluation** (format `QIIBBBBBBIHhffff`)

| Field | Meaning |
|---|---|
| `TimeUS`, `Boot`, `Seq`, `Ver` | Time, boot number (currently always 0), evaluation number, record version |
| `St` | State, 0–7 ([4.9](#49-states)) |
| `AM`, `VM`, `WM`, `XM` | Armed, valid, warning and alarm horizons; bit 0 is 2 s, bit 4 is 60 s |
| `Fl` | Flags, below |
| `FAge`, `Lag` | Fix age and applied delay correction, ms |
| `Conf` | Confidence, `r / (1 + r)` |
| `DvR`, `BrR` | Worst speed-change residual (m/s) and baro residual (m) |
| `BiN` | Size of the estimated accelerometer bias, m/s² |

**IDSR: one row per horizon** (format `QIIBBBBfffffffff`)

| Field | Meaning |
|---|---|
| `TimeUS`, `Boot`, `Seq` | As above |
| `H`, `Dur`, `El` | Horizon index, nominal length, elapsed time (s) |
| `St` | Bits 0–7: armed, valid, expired, warn, alarm, heading-free only, baro valid, extended |
| `Rsn` | Why it is limited, below |
| `RP`, `RV` | Position (m) and velocity (m/s) residual |
| `TP`, `TV`, `TD` | Position, velocity and speed-change statistics |
| `SP`, `SV`, `YSd` | Position, velocity and yaw uncertainty |

**`Fl` bits**

| Bit | Flag | Bit | Flag |
|---|---|---|---|
| 0 | TRUSTED_SEED | 12 | GRAVITY_FAULT |
| 1 | HEADING_VALID | 13 | GROUND_WARN |
| 2 | BIAS_VALID | 14 | BARO_WARN |
| 3 | GROUND_TEST_VALID | 15 | BIAS_CHANGE_POINT |
| 4 | BARO_TEST_VALID | 16 | NED_FIXED_PREFERRED |
| 5 | TRUST_GATE_OPEN | 17 | HEADING_DISTURBED |
| 6 | IMU_GAP | 18 | RESEED_REQUIRED |
| 7 | IMU_OVERFLOW | 19 | SEED_REJECTED |
| 8 | IMU_DUPLICATE | 20 | ORIGIN_RESET |
| 9 | ACCEL_CLIPPING | 21 | ALARM_LATCHED |
| 10 | HIGH_VIBRATION | 22 | CLEAR_BLOCKED |
| 11 | FIX_UNALIGNABLE | | |

**`Rsn` values:** 0 none, 1 not armed, 2 IMU gap, 3 IMU overflow, 4 accelerometer clipping, 5 position uncertainty too large, 6 velocity uncertainty too large, 7 heading invalid, 8 attitude invalid, 9 heading reference changed, 10 origin reset, 11 expired.

The formats are fixed by `test_firmware_contract.py`. Change the firmware and the ground decoder together.

## 10. Where the data is stored

Main store: `data/database/pushpak_gcs.db` (SQLite).

| Location | Content |
|---|---|
| Table `gps_points` | Track points: `GPS` (raw) and `EKF` |
| Table `mavlink_messages` | Every decoded message, including the GPS ones |
| Table `telemetry` | Vehicle state snapshots |
| Tables `detector_states`, `detector_results` | Detector health and results |
| Tables `ids_events`, `incidents`, `incident_evidence` | Alerts, incidents and their evidence |
| `data/captures/*.tlog` | Raw MAVLink recordings |
| `data/cases/INC-…/gps_track.csv` | Track for one incident: position, altitude, speed, fix, satellites, HDOP |
| `data/cases/INC-…/rules/GPS-CONSISTENCY-001_v1.json` | The rule version in force |
| `data/imports/` | Imported flight logs |

`gps_points` skips points with a zero latitude or longitude. The full messages are still kept in `mavlink_messages`.

## 11. Evidence so far

**Automated tests, run 2026-12-12 for this document:** 61 passed, 1 skipped, across the native engine, firmware contract, lineage, core and Lua script tests. This included compiling and running the C++ engine's host test suite.

**Engine alone, synthetic data** (from [firmware/native/README.md](../firmware/native/README.md), not repeated separately):

| Scenario | Result |
|---|---|
| 30 clean 5-minute flights | No WARNING, no ALARM |
| 3 m/s drag-off | ALARM after about 1.1 s |
| 2 m/s drag-off | WARNING after about 0.7 s |
| 25 m position step | ALARM after about 1.1 s |
| 30 m altitude-only offset | WARNING from baro |
| About 0.5 m/s pull-off | **Not detected** |

**Real firmware with a simulated vehicle (SITL), 2 December 2026, 3 runs per test** ([summary](../validation/firmware/summary.md), [findings](../validation/firmware/FINDINGS.md)):

| Attack | Native GPS | Lua GPS | Physics engine |
|---|---|---|---|
| Slow consistent drag, about 1.5 m/s for 25 s | 3/3, but only at about 37 s, when the spoof **ended** | 3/3 at about 37 s, SUSPECTED only | WARNING 3/3 at 9.9–24.1 s; ALARM 1/3 |
| Jump of about 150 m | 3/3 at 0.2 s, CONFIRMED | 3/3 at 0.2 s, SUSPECTED only | ALARM 3/3 at 0.6 s |
| Accelerometer fault, GPS healthy | Not a GPS event | Not a GPS event | **Also reacted 3/3**: ALARM in the original run, WARNING or higher in the re-run |
| Normal flight | No false alarms | No false alarms | No false alarms |

In the original run that day, the engine caught the drag in flight in 2 of 3 runs, with times of 10.5, 24.7 and 37.4 s. The table shows the later re-run. Three runs are too few to treat either as a reliable detection time.

What this shows:

- The physics engine is the only layer that sees a consistent spoof **while it is happening**.
- An engine ALARM on its own does not mean spoofing. Check the IMU detectors too.

**Hardware:** the project documents record no flight or Pixhawk validation of this engine.

## 12. Known limits and open work

**What the methods cannot see**

- Spoofing that is already active when the engine is seeded.
- Very slow spoofing that stays within the expected uncertainty.
- Radio-level signs. No independent RF measurement is available.

**Not finished**

| Item | Effect |
|---|---|
| Engine result is not fed to the native GPS detector | No live onboard alert comes from the physics engine; its findings need a log import. The code to supply evidence bits 4096 and 8192 exists but nothing calls it |
| `IDS_GI_*` parameters not registered | The engine cannot be tuned or switched off from a ground station |
| No operator or external reseed path in the wrapper | A latched ALARM lasts until the engine restarts |
| Engine alarms on IMU faults | Needs cross-checking against the native IMU detector |
| Thresholds not calibrated on real flights | The real false-alarm rate is unknown |
| Run time and stack use not measured on the Pixhawk 6C | Needed before flight use |
| Snapshot archive predates the stack-overflow fix | Apply `fw13_propagator_reset_stack.patch` when rebuilding from it |

**Documentation that disagrees with the code or with itself**

- The header of `AP_IDS_GNSSIntegrity.h` and the main `README.md` still call the wrapper an uncompiled template. It has since been built and run in SITL.
- `FIRMWARE_WORK_REQUIRED.md` mentions 25 host tests; later notes say 30.

## 13. File map

| Purpose | File |
|---|---|
| Ground GPS detector | [backend/app/ids/gps.py](../backend/app/ids/gps.py) |
| Statistics: CUSUM, EWMA, MAD, persistence | [backend/app/ids/stats.py](../backend/app/ids/stats.py) |
| Shared detector behaviour | [backend/app/ids/base.py](../backend/app/ids/base.py) |
| Flight controller and engine results | [backend/app/ids/pushpak_fc.py](../backend/app/ids/pushpak_fc.py) |
| Message and record decoding | [backend/app/mavlink/pushpak.py](../backend/app/mavlink/pushpak.py) |
| Incident correlation | [backend/app/ids/correlation.py](../backend/app/ids/correlation.py) |
| Evidence independence | [backend/app/ids/lineage.py](../backend/app/ids/lineage.py) |
| Log import | [backend/app/sources/files.py](../backend/app/sources/files.py) |
| Database tables | [backend/app/storage/db.py](../backend/app/storage/db.py) |
| Case files | [backend/app/forensic/snapshot.py](../backend/app/forensic/snapshot.py) |
| Settings | [configs/default.yaml](../configs/default.yaml) |
| Engine decision logic | [GNSSIntegrity.cpp](../firmware/native/AP_IDS/GNSSIntegrity/GNSSIntegrity.cpp) |
| Engine horizons | [HorizonManager.cpp](../firmware/native/AP_IDS/GNSSIntegrity/HorizonManager.cpp) |
| Engine tests and variance | [ResidualTests.cpp](../firmware/native/AP_IDS/GNSSIntegrity/ResidualTests.cpp) |
| Engine heading | [HeadingManager.cpp](../firmware/native/AP_IDS/GNSSIntegrity/HeadingManager.cpp) |
| Engine bias filter | [BiasEstimator.cpp](../firmware/native/AP_IDS/GNSSIntegrity/BiasEstimator.cpp) |
| ArduPilot wrapper | [AP_IDS_GNSSIntegrity.cpp](../firmware/native/AP_IDS/AP_IDS_GNSSIntegrity.cpp) |
| Lua confirmation | [firmware/scripts/gps_confirm.lua](../firmware/scripts/gps_confirm.lua) |
| Engine design notes | [firmware/native/README.md](../firmware/native/README.md) |
| Open firmware work | [firmware/FIRMWARE_WORK_REQUIRED.md](../firmware/FIRMWARE_WORK_REQUIRED.md) |
| Engine host tests | [test_gnss_integrity.cpp](../firmware/native/tests/test_gnss_integrity.cpp) |
| Ground tests | [test_native_gnss_integrity.py](../backend/tests/test_native_gnss_integrity.py), [test_firmware_contract.py](../backend/tests/test_firmware_contract.py), [test_lineage.py](../backend/tests/test_lineage.py) |
