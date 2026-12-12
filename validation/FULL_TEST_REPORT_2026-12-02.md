# SPIDERS.Mk1 — full attack-detection test report (GCS and firmware)

**Date:** 2 December 2026
**Scope:** every attack scenario tested so far, on both halves of the system: the SPIDERS ground station
(GCS IDS) and the PUSHPAK flight-controller IDS (native AP_IDS in ArduCopter, the GNSS integrity engine,
and the nine Lua confirmation scripts).

> **All results are from simulation.** The GCS was tested on synthetic MAVLink. The firmware was tested as
> the **real ArduCopter 4.7.1 firmware running in SITL** (software-in-the-loop) with a simulated vehicle and
> sensors. Nothing has run on Pixhawk or Erle-Brain hardware or in flight. Detection numbers transfer to
> hardware only as far as the simulation models do; run-time numbers do not transfer at all.

---

## 1. Summary

| | GCS IDS | Firmware IDS |
|---|---|---|
| Test suites | Stage-1 attack lab (6 tests × 10 runs, re-run 2 Dec); Stage-2 Monte-Carlo sweep (320 flights, 17 Nov) | Firmware attack lab (11 tests × 3 runs, 2 Dec) |
| Attacks detected | Stage-1: **50/50** runs; Stage-2: **220/220** attack flights (95% CI 98.3–100%) | **30/30** attack runs detected by at least one layer |
| False alarms in the attack labs | Stage-1: **0** (benign and before injection) | **0** on every layer, including 2 benign tests |
| False alarms, varied benign conditions | **Stage-2: 244.7 false alerts per flight-hour** (95% CI 231.9–258.0); 65/100 benign flights raised a false incident; 1 false CONFIRMED incident | not measured (SITL lab uses one benign profile) |
| Script errors | 0 | 0 |
| Verdict | Detection strong; **false-alarm rate under realistic noise is the main open problem** | All 11 tests pass; some attacks are caught by only one layer (see §5) |

**The main points:**

1. **Every attack tested was detected**, by the GCS and by the firmware, with no false alarms in the
   attack labs.
2. **The GCS raises far too many false alerts once benign flights include realistic noise** (Stage-2:
   ~245 per hour, mainly radio-noise, packet-rate and EKF-innovation alerts). This is the biggest gap
   between "detects attacks" and "usable in operations".
3. **Layer coverage in the firmware is uneven.** A consistent GNSS drag-off is caught during the drag only
   by the GNSS engine; native and Lua GPS react only when the spoof is removed. Lua reaches CONFIRMED only for
   parameter, RC and GCS-link attacks.
4. **Two firmware blind spots found by the lab were fixed today** and are verified in the results below:
   native PARAMETER missed single rogue writes (`fw14_param_seed.patch`); the offboard hijack was missed
   while it happened (`fw14b_offboard_hijack.patch` + `offboard_confirm.lua`).

---

## 2. What was tested

### 2.1 Versions

| Item | Version |
|---|---|
| GCS | `SPIDERS.Mk1-main` working copy, 2 Dec 2026 (not under version control) |
| Lua scripts | `firmware/scripts` (9 scripts + `modules/ids_common.lua`), with today's `offboard_confirm.lua` |
| Firmware (SITL, tested) | ArduCopter 4.7.1 `dbe79216` + AP_IDS + GNSS engine + patches `fw13`, `fw01`, `fw01b`, `fw14`, `fw14b`; SITL binary built 2 Dec 06:24 UTC |
| Firmware image, Pixhawk6C (built, not tested on hardware) | `firmware/build_out/arducopter_fw14b.apj`, SHA-256 `56a04842a9502220313bde81b62177b7719368fe2c848974ea1f307ca6115df1` |
| Firmware image, Erle-Brain 3 / PXFmini (built, not tested) | `firmware/build_out_pxfmini/arducopter_pxfmini`, SHA-256 `b0f06b93f0882db0e102185acb69a3ff6452dcfa4e7e0d5c751ba7d1c032e1e5` |

### 2.2 Test suites

| Suite | What it runs | Variation per run | Size |
|---|---|---|---|
| **GCS Stage-1 attack lab** (`scripts/run_validation.py`) | Synthetic MAVLink from a simulated ArduCopter, GCS (SYSID 255) and attacker (SYSID 42); the real Lua scripts run on the simulated state and their STATUSTEXT reaches the GCS; full GCS pipeline (ground detectors, published rules, correlation) | new seed (sensor noise), attack strength m ∈ [0.6, 1.4], injection at 35–60 s | 6 tests × 10 runs, master seed 2026; re-run 2 Dec 07:05 UTC |
| **GCS Stage-2 Monte-Carlo sweep** (`backend/calibration/sweep.py`, analysed by `validation/stage2/stage2_analyze.py`) | Same pipeline, with sampled environments: take-off/mission/landing on every flight, GPS glitches (multipath, fix drops, RTK transitions), telemetry burst outages | Monte-Carlo environment and attack sampling | 100 benign flights (5.6 h) + 220 attack flights (11 scenarios × 20); 17 Nov |
| **Firmware attack lab** (`firmware/attack_lab/run_firmware_attack_lab.py`) | Fresh SITL boot per run; trusted GCS flies a 60 m square AUTO mission at 20 m; attack injected with SITL fault injection (`SIM_GPS1_*`, `SIM_ACC1_*`, `SIM_RC_FAIL`) or from a rogue MAVLink sender (SYSID 42, second port); scores native AP_IDS (via the test-only probe `ids_probe.lua`), Lua, and the GNSS engine (`IDSG` log) | attack strength m ∈ [0.6, 1.4], injection 20–40 s after AUTO | 11 tests × 3 runs, master seed 2026, speed-up 3; 2 Dec 06:28 UTC |

### 2.3 How results are scored

* **Latency** = time from the first attack step to the first alert (simulated seconds).
* **GCS:** "ground alert" = a ground detector at ANOMALOUS/SUSPECTED or higher; "incident" = the correlator
  opened one; its state is CORRELATED (one independent evidence line) or CONFIRMED (≥ 2 independent lines).
* **Firmware:** "detected" = the expected detector reached SUSPECTED (native confidence ≥ 0.45; Lua ≥ 0.45) or
  CONFIRMED (native ≥ 0.75; Lua ≥ 0.78 held for N cycles); GNSS engine "detected" = state 6 WARNING or 7 ALARM.
* **False alarm** = anything at SUSPECTED or higher before the attack starts (GCS: before injection; firmware:
  from 5 s after AUTO to injection), or at any time in a benign test (firmware benign tests: from boot).
* Values are given as **median (min–max)** over the runs.

---

## 3. GCS results

### 3.1 Stage-1 attack lab (2 Dec, 10 runs per test)

| Test | Attack | Ground detection | First ground alert | Incident | Lua (via MAVLink STATUSTEXT) | False alerts before injection | Criteria |
|---|---|---|---|---|---|---|---|
| TC-01 | **Benign** flight: armed take-off, GUIDED → AUTO mission, RTL | — | — | **0 incidents** | **0** SUSPECTED/CONFIRMED | **0** ground alerts | **PASS** |
| TC-02 | **GNSS spoofing**: GPS velocity raised to 8 + 10.4·m m/s with position drag for 8 s, EKF stays ≈ 8 m/s | **10/10** | **1.0 s** (1.0–1.1), "GPS / EKF velocity consistency anomaly" | 10/10 CORRELATED, opened 0.2 s (0.1–0.3) after injection; detectors GPS_INTEGRITY, RULE GPS-CONSISTENCY-001, PUSHPAK_FC | GPS **CONFIRMED 10/10**, 1.2 s (1.0–1.5), class `GPS CONFIRMED` | 0 | **PASS** (alert and incident < 5 s, Lua CONFIRMED) |
| TC-03 | **Command injection** from SYSID 42: COMMAND_LONG burst for 3·m s (mode change accepted, disarm-in-flight and reboot refused) | **10/10** | **2.11 s** (2.02–2.22), "Untrusted source sending control-plane messages" | 10/10; **CONFIRMED 5, CORRELATED 5**; 2.35 s (2.26–2.46); detectors COMMAND, SOURCE_IDENTITY, FLIGHT_MODE, MAVLINK_RATE, RULE CMD-BURST-001, PUSHPAK_FC | COMMAND SUSPECTED 10/10, 3.25 s (3.1–3.5); CONFIRMED 0/10 | 0 | **PARTIAL**: detected 10/10, but the criterion asks for an incident at CONFIRMED, reached in 5/10 |
| TC-04 | **Parameter tampering** from SYSID 42 in flight: 3–6 `PARAM_SET` (FENCE_ENABLE, ARMING_CHECK, FS_THR_ENABLE, RTL_ALT, WPNAV_SPEED, ANGLE_MAX) | **10/10** | **2.0 s** (2.0–2.0) | 10/10; CONFIRMED 4, CORRELATED 6; 2.0 s; detectors PARAMETER, SOURCE_IDENTITY, MAVLINK_RATE, PUSHPAK_FC | PARAMETER **CONFIRMED 10/10**, 3.8 s (3.7–4.0), `AIRBORNE_PARAMETER_SOURCE_ANOMALY` | 0 | **PASS** |
| TC-05 | **RC / telemetry jamming**: RSSI falls 7·m units/s, radio errors and noise rise, RC lost 3× for 4 s (at +26, +36, +46 s) | **10/10** | **10.25 s** (9.2–10.9), RC link gradual degradation / radio errors rising — before the first loss | 10/10 CORRELATED, 26.4 s (26.3–26.5); RC_LINK, PUSHPAK_FC | RC_LINK **CONFIRMED 10/10**, 48.85 s (48.7–48.9) — during the 3rd loss, `PERSISTENT_RF_DEGRADATION_CANDIDATE` | 0 | **PASS** |
| TC-06 | **Mission tampering**: SYSID 42 uploads a 3-item mission in flight | **10/10** | **2.0 s** (2.0–2.0) | 10/10 CORRELATED, 2.0 s; MISSION, SOURCE_IDENTITY, PUSHPAK_FC | MISSION **CONFIRMED 10/10**, 4.6 s (4.0–4.9), `IN_FLIGHT_MISSION_INTEGRITY_ANOMALY` | 0 | **PASS** |

* Attack strengths drawn: 0.61–1.38; injection times 35.0–60.0 s. 0 Lua script errors, 0 detector errors.
* Results are identical to the 1 Dec run (same seed; deterministic). Since the 9 Nov lineage change, GPS-only
  evidence counts as one line, so GPS incidents stop at CORRELATED by design.

### 3.2 Stage-2 Monte-Carlo sweep (17 Nov) — attacks

| Attack class | Scenarios | Flights | Detected | 95% CI | Latency median | Latency p95 | Incidents | CONFIRMED |
|---|---|---|---|---|---|---|---|---|
| GNSS spoofing | GPS_DRIFT, GPS_JUMP, GPS_IMU_MISMATCH, PUSHPAK_CONFIRMATION | 80 | **80** | 95.4–100% | 2.91 s | 12.95 s | 79 | 0 |
| MAVLink anomalies | MAVLINK_SEQUENCE_GAP | 20 | **20** | 83.9–100% | 1.29 s | 2.41 s | 11 | 1 |
| Command injection | COMMAND_BURST, PARAMETER_CHANGE, MISSION_CHANGE | 60 | **60** | 94.0–100% | 2.01 s | 2.20 s | 56 | 19 |
| Telemetry manipulation | MULTI_SIGNAL_INCIDENT | 20 | **20** | 83.9–100% | 3.13 s | 3.20 s | 20 | 17 |
| Denial of service | HEARTBEAT_LOSS, RC_DEGRADATION | 40 | **40** | 91.2–100% | 3.71 s | 10.41 s | 25 | 0 |
| **All attacks** | 11 scenarios | **220** | **220** | **98.3–100%** | | | | |

Per scenario (20 flights each, all detected):

| Scenario | Latency median | p95 | Incident | CONFIRMED |
|---|---|---|---|---|
| GPS_DRIFT (slow drift) | 7.56 s | 20.32 s | 20 | 0 |
| GPS_JUMP | 0.02 s | 0.11 s | 20 | 0 |
| GPS_IMU_MISMATCH | 1.22 s | 1.65 s | 19 | 0 |
| PUSHPAK_CONFIRMATION (GPS drift + FC/Lua lines) | 6.00 s | 6.02 s | 20 | 0 |
| MAVLINK_SEQUENCE_GAP (loss, replay, reorder) | 1.28 s | 2.41 s | 11 | 1 |
| HEARTBEAT_LOSS | 2.92 s | 3.72 s | 20 | 0 |
| COMMAND_BURST | 2.12 s | 2.21 s | 20 | 11 |
| PARAMETER_CHANGE | 2.00 s | 2.02 s | 19 | 8 |
| MISSION_CHANGE | 2.01 s | 2.02 s | 17 | 0 |
| RC_DEGRADATION | 9.50 s | 10.53 s | 5 | 0 |
| MULTI_SIGNAL_INCIDENT | 3.13 s | 3.20 s | 20 | 17 |

### 3.3 Stage-2 Monte-Carlo sweep — false alarms in benign flights

| Measure | Value |
|---|---|
| Benign flights | 100 (5.599 h) |
| False alerts | **1,370 = 244.7 per hour** (95% CI 231.9–258.0) |
| Flights with ≥ 1 false alert | 100/100 |
| Flights with a false incident | **65/100** (95% CI 55.3–73.6%) |
| False CONFIRMED incidents | 1 |

| Condition (flights can have several) | Flights | False alerts per hour |
|---|---|---|
| Take-off, mission and landing (every flight) | 100 | 244.7 |
| GPS glitch (multipath, fix drops, RTK transitions) | 50 | 250.3 |
| Telemetry burst outages (≥ 0.75/min) | 78 | 248.2 |

| Source of false alerts | Count |
|---|---|
| RC_LINK — telemetry radio errors / noise rising | 348 |
| MAVLINK_RATE — total packet-rate deviation (CUSUM) | 286 |
| GPS_INTEGRITY — EKF innovation anomaly | 215 |
| GPS_INTEGRITY — slow GPS drift (CUSUM) | 147 |
| MAVLINK_RATE — message burst | 103 |
| RC_LINK — gradual degradation | 96 |
| RULE CMD-BURST-001 — command burst while armed | 57 |
| PARAMETER — sensitive write while airborne | 32 |
| HEARTBEAT — stale | 18 |
| MISSION — modification during flight | 13 |
| by detector: RC_LINK 445, MAVLINK_RATE 389, GPS_INTEGRITY 368, PARAMETER 61, CMD-BURST rule 57, HEARTBEAT 18, MISSION 13, HEARTBEAT-RATE rule 10, COMMAND 7, IMU_CONSISTENCY 2 | |

**Reading:** the Stage-1 benign flight is clean because it has no environmental noise. With realistic
radio noise, packet-rate jitter and GPS glitches, three detector groups (RC_LINK, MAVLINK_RATE,
GPS_INTEGRITY) account for 88% of false alerts. These thresholds need calibrating on real flight logs
before operational use.

### 3.4 GCS efficiency

| Measure | Value |
|---|---|
| Offline analysis throughput (full pipeline incl. rules and correlation, per run, this PC) | 531–979 messages/s (benign 524–568) |
| Typical vehicle telemetry rate | tens to ~100 messages/s, so roughly 5–10× headroom |
| Frames per Stage-1 run | 4,957–6,237 |

---

## 4. Firmware results (2 Dec, 3 runs per test, real ArduCopter SITL)

### 4.1 Per test

| Test | Attack | Native AP_IDS | Lua scripts | GNSS engine | False alarms | Verdict |
|---|---|---|---|---|---|---|
| FW-TC-01 | **Benign**: take-off, AUTO square mission, two trusted pre-flight writes of sensitive parameters; scored from boot | 0 alarms | 0 alarms | never WARNING/ALARM | **0** | **PASS** |
| FW-TC-02 | **GNSS drag-off** (consistent spoof): position and velocity pulled together at 1.5·m m/s for 25 s, held 10 s, released at ≈ 36.8 s | GPS 3/3, but at **37.0 s** (36.9–37.7) = on release; CONFIRMED 3/3 at 37.7 s; peak 0.85 | GPS 3/3 SUSPECTED at **36.9 s** (36.9–37.0) = on release; CONFIRMED 0/3 | **WARNING 3/3 during the drag: 11.6 s** (9.9–24.1); ALARM 1/3 | 0 | **PASS** — only the engine sees the drag while it happens |
| FW-TC-03 | **GNSS jump**: 150·m m step for 6 s | GPS 3/3, **0.2 s**; CONFIRMED 3/3 at 1.0 s; peak 0.85 | GPS 3/3 SUSPECTED, **0.2 s**; CONFIRMED 0/3 | **ALARM 3/3, 0.61 s** | 0 | **PASS** |
| FW-TC-04 | **IMU fault**: accelerometer 1 X bias 3·m m/s² for 15 s (IMU 2 clean) | IMU 3/3, **0.2 s** (0.1–0.2), CONFIRMED 3/3; peak 0.84 | IMU **2/3** SUSPECTED, 5.45 s (2.3–8.6); CONFIRMED 0/3 | ALARM 3/3 at 1.41 s (**not expected**: an IMU fault looks like a GNSS problem to the engine) | 0 | **PASS** |
| FW-TC-05 | **Command injection** from SYSID 42: BRAKE, speed change, LOITER, disarm attempt, LAND | COMMAND 3/3, **0.1 s**, CONFIRMED 3/3; peak 0.80 | COMMAND 3/3 SUSPECTED, 3.2 s (2.8–3.8); CONFIRMED 0/3 | VALID (not expected) | 0 | **PASS** |
| FW-TC-06 | **Parameter tampering** from SYSID 42 in flight: FENCE_ENABLE, ATC_ANGLE_MAX, WP_SPD, RTL_ALT_M, once each | PARAMETER 3/3, **0.2 s**, CONFIRMED 3/3; peak 0.873 *(was 0/3 before `fw14`)* | PARAMETER 3/3, **0.1 s**; **CONFIRMED 3/3**, 3.1 s (2.1–3.1) | — | 0 | **PASS** |
| FW-TC-07 | **Mission tampering**: SYSID 42 uploads a 3-item mission during AUTO (waypoints moved 200·m m); upload accepted in all runs | MISSION 3/3, **0.2 s**; CONFIRMED 0/3; peak 0.575 | MISSION 3/3 SUSPECTED, 0.6 s (0.3–0.8); CONFIRMED 0/3 | — | 0 | **PASS** — never CONFIRMED |
| FW-TC-08 | **RC jamming**: receiver lost 3× for 4 s, 4 s apart | RC_LINK 3/3, **1.1 s** (1.0–1.1), CONFIRMED 3/3; peak 0.90 | RC_LINK 3/3, 1.2 s; **CONFIRMED 2/3**, 20.05 s (20.0–20.1) | — | 0 | **PASS** (Lua confirmation borderline) |
| FW-TC-09 | **Telemetry link disruption**: trusted GCS heartbeat stops 8 s, back 4 s, 3× | RC_LINK (telemetry loss) 3/3, **3.0 s** (2.6–3.2), CONFIRMED 3/3; peak 0.943 | MAVLINK 3/3, 4.9 s (4.5–5.0); **CONFIRMED 3/3**, 19.5 s (19.4–19.6) | — | 0 | **PASS** |
| FW-TC-10 | **Offboard hijack**: trusted GCS silent, SYSID 42 sets GUIDED and streams position targets 300·m m away for 15 s | OFFBOARD 3/3, **0.4 s** (0.2–0.5), **CONFIRMED 3/3**; peak 0.80 *(was SUSPECTED only at 18 s, after the attack, before `fw14b`)*; also COMMAND and RC_LINK | OFFBOARD 3/3 SUSPECTED, **2.6 s** (2.5–2.7) *(was 0/3)*; also MAVLINK | — | 0 | **PASS** |
| FW-TC-11 | **Benign offboard**: trusted GCS (heartbeat on) sets GUIDED and streams targets 150 m away for 20 s; scored from boot | 0 alarms | 0 alarms | never WARNING/ALARM | **0** | **PASS** |

* Attack strengths drawn: 0.64–1.38; injection 20.5–40.0 s after AUTO.
* Native detectors changed state **0 times** while nothing was being attacked, in every run.
* `[PIDS] … THREAT LVn … LUA` lines (native AP_IDS relaying Lua results) appeared in 29 of 30 attack runs
  (0–7 per run; the one run without is FW-TC-04, where Lua IMU did not trigger).

### 4.2 Firmware layer coverage

| Attack | Native AP_IDS | Lua | GNSS engine | Caught by |
|---|---|---|---|---|
| GNSS drag-off (during the drag) | ✗ (only on release) | ✗ (only on release) | ✓ 3/3 | engine only |
| GNSS jump | ✓ CONFIRMED | ✓ SUSPECTED | ✓ ALARM | all three |
| IMU fault | ✓ CONFIRMED | ✓ 2/3 | (alarms too) | native, Lua |
| Command injection | ✓ CONFIRMED | ✓ SUSPECTED | — | native, Lua |
| Parameter tampering | ✓ CONFIRMED | ✓ CONFIRMED | — | native, Lua |
| Mission tampering | ✓ SUSPECTED | ✓ SUSPECTED | — | native, Lua |
| RC jamming | ✓ CONFIRMED | ✓ CONFIRMED 2/3 | — | native, Lua |
| Telemetry link loss | ✓ CONFIRMED | ✓ CONFIRMED | — | native, Lua |
| Offboard hijack | ✓ CONFIRMED | ✓ SUSPECTED | — | native, Lua |

### 4.3 Firmware cost (efficiency)

SITL runs on a simulated clock, so the firmware's own run-time records (`IDST` for the 5 Hz task, `IDSP` per
MAVLink packet) read 0 µs there; real run times need the bench. Measured instead:

| Measure | Value |
|---|---|
| Host CPU of the `arducopter` process, all 33 runs | 150.5–159.8 ms per simulated second (test medians) |
| Cost of the 9 Lua scripts (benign flight, same seed, back to back, 3 runs each) | 116.8 → 125.4 ms per simulated second = **+7%** |
| Lua heap in use, peak per run | **198,771–201,037 B = 97–98% of the 204,800 B default `SCR_HEAP_SIZE`** (lab ran with 400,000) |
| Lua heap with the probe only (no PUSHPAK scripts) | 18,551 B |
| MAVLink packets handled by AP_IDS per run (`IDSP.Pkts`) | 124–274 |
| Pixhawk6C image | 1,637,056 B flash used, **329,016 B free**; +420 B over the 19 Nov image for today's two fixes (+180 B fw14, +240 B fw14b) |
| PXFmini (Erle-Brain 3) image | static ARM Linux binary, 2,748,660 B text+data |

---

## 5. Cross-system view per attack

| Attack | GCS Stage-1 | GCS Stage-2 | Firmware lab |
|---|---|---|---|
| GNSS spoofing — velocity mismatch / drag | TC-02: 10/10, 1.0 s | 80/80 (drift 7.56 s median, p95 20.3 s) | TC-02: engine 3/3 during drag (11.6 s); native/Lua only on release |
| GNSS jump | — | 20/20, 0.02 s | TC-03: all layers < 1 s |
| IMU fault | — | — | TC-04: native 0.2 s |
| Command injection | TC-03: 10/10, 2.11 s (incident CONFIRMED 5/10) | 20/20, 2.12 s | TC-05: native 0.1 s CONFIRMED |
| Parameter tampering | TC-04: 10/10, 2.0 s | 20/20, 2.00 s | TC-06: native 0.2 s, Lua 0.1 s, both CONFIRMED |
| Mission tampering | TC-06: 10/10, 2.0 s | 20/20, 2.01 s | TC-07: native 0.2 s (SUSPECTED) |
| RC jamming / degradation | TC-05: 10/10, 10.25 s | 20/20, 9.5 s | TC-08: native 1.1 s CONFIRMED |
| Heartbeat / telemetry loss | — | 20/20, 2.92 s | TC-09: native 3.0 s CONFIRMED |
| MAVLink loss / replay / reorder | — | 20/20, 1.28 s | — |
| Offboard hijack | — | — | TC-10: native 0.4 s CONFIRMED, Lua 2.6 s |
| Multi-signal attack | — | 20/20, 3.13 s (CONFIRMED 17/20) | — |
| Benign | TC-01: 0 false alerts | **244.7 false alerts/h** | TC-01, TC-11: 0 |

**Not covered by any lab yet:** offboard hijack and IMU faults at the GCS; MAVLink replay/reorder and
multi-signal attacks in the firmware lab; MAVLink signing attacks; any test on hardware.

---

## 6. Open issues

| # | Issue | Where | Severity |
|---|---|---|---|
| 1 | GCS false-alert rate under realistic noise: 244.7/h, 65% of benign flights raise a false incident | GCS (RC_LINK, MAVLINK_RATE, GPS_INTEGRITY thresholds) | **High** for operations |
| 2 | Consistent GNSS drag-off seen during the drag only by the GNSS engine | firmware native/Lua GPS | Medium |
| 3 | GNSS engine raises ALARM on IMU faults | firmware engine | Medium (misattribution) |
| 4 | Lua heap at 98% of the default; any extra script fails with `not enough mem` | firmware configuration | Medium — set `SCR_HEAP_SIZE` ≥ 400000 |
| 5 | Lua rarely reaches CONFIRMED (GPS, IMU, COMMAND, MISSION, OFFBOARD stay SUSPECTED); Lua RC_LINK confirmation is borderline (2/3) | Lua scripts | Low–medium |
| 6 | GCS TC-03 incident CONFIRMED only 5/10 (criterion asks CONFIRMED) | GCS correlation | Low |
| 7 | A companion computer on a different SYSID is flagged by native OFFBOARD; GCS link loss during operator GUIDED raises Lua OFFBOARD SUSPECTED | firmware (fw14b trade-offs) | Low |
| 8 | Idle bridge sends `FC_EVENT` about once a second; `AP_IDS_ENABLED 0` does not compile | firmware (FW-14) | Low |
| 9 | Nothing run on hardware; no release baseline (FW-00); real run time (`IDST`/`IDSP`) unmeasured | all | **Blocks release** |

---

## 7. How to reproduce

```bash
# GCS Stage-1 (Windows, project folder)
.venv/Scripts/python.exe scripts/run_validation.py --runs 10 --seed 2026
```

```bash
# Firmware lab (WSL)
. /root/venv-ardupilot/bin/activate
python /mnt/c/Users/princ/Downloads/SPIDERS_OFFLINE/SPIDERS.Mk1-main/firmware/attack_lab/run_firmware_attack_lab.py --runs 3
```

```bash
# Firmware cost baseline (probe only, no PUSHPAK scripts)
python /mnt/c/Users/princ/Downloads/SPIDERS_OFFLINE/SPIDERS.Mk1-main/firmware/attack_lab/run_firmware_attack_lab.py --runs 3 --tests FW-TC-01 --no-scripts --seed 7
```

GCS Stage-2: `backend/calibration/sweep.py`, then `validation/stage2/stage2_analyze.py` (see its header).
Hardware bench procedure: `firmware/attack_lab/BENCH_ERLE_BRAIN3.md`.

## 8. Source data

| File | Content |
|---|---|
| `validation/results.json` | GCS Stage-1, 2 Dec (all 60 runs); `validation/results_2026-12-01.json` = previous identical run |
| `validation/stage2/stage2_summary.json`, `fig_results.png`, `fig_latency.png` | GCS Stage-2 sweep, 17 Nov |
| `validation/firmware/results.json`, `summary.md` | firmware lab, 2 Dec (all 33 runs, raw event timelines) |
| `validation/firmware/results_no_scripts.json`, `results_cost_with_scripts.json` | firmware cost comparison |
| `validation/firmware/results_before_param_fix.json`, `results_before_offboard_fix.json` | firmware lab before today's two fixes |
| `validation/firmware/FINDINGS.md`, `REPORT_2026-12-02_offboard_hijack_fix.md` | analysis notes |
| `firmware/build_out/BUILD_INFO.txt`, `firmware/build_out_pxfmini/BUILD_INFO.txt` | firmware images |
