# Firmware attack lab — findings (2 Dec 2026)

Run with `firmware/attack_lab/run_firmware_attack_lab.py --runs 3` (master seed 2026, SITL speed-up 3) on the
SITL build of `/root/ardupilot-471` made on 1 Dec 2026 18:48 UTC: AP_IDS with the 19 Nov FW-01 timing patches,
GNSS integrity engine compiled in, and the current `firmware/scripts`. Raw data: `results.json`; generated
table: `summary.md`. This file is the hand-written reading of those numbers and is **not** regenerated.

> **Update 2 (2 Dec 2026):** offboard hijack fixed on both layers (follow-ups 2 and 3; native patch
> `fw14b_offboard_hijack.patch`, Lua change in `firmware/scripts/offboard_confirm.lua`). Full lab re-run, now
> 11 tests × 3 runs: TC-10 native OFFBOARD **SUSPECTED at 18 s after the attack → 3/3 CONFIRMED at 0.4 s**;
> Lua OFFBOARD **0/3 → 3/3 SUSPECTED at 2.6 s**. New benign test FW-TC-11 (the trusted GCS flies GUIDED with a
> setpoint stream): 0 alarms on every layer. All other tests unchanged; all pass. One borderline seen: Lua
> RC_LINK reached CONFIRMED in 2 of 3 runs (it only holds CONFIRMED ~0.3 s at the end of the third RC loss;
> `jamming_confirm.lua` was not changed). Previous results: `results_before_offboard_fix.json`.
>
> **Update (2 Dec 2026, later):** native PARAMETER fixed (follow-up 1, patch
> `firmware/GNSSIntegrity_snapshot/fw14_param_seed.patch`). Full lab re-run, 3 runs per test: TC-06 native
> PARAMETER **0/3 → 3/3, CONFIRMED 0.2 s after the first rogue write**, peak confidence 0.87. FW-TC-01 now also
> makes two trusted pre-flight writes of sensitive parameters and is scored from boot: still 0 false alarms.
> Every other test kept its detection rates. `results.json`/`summary.md` are the re-run; the run described below
> is kept as `results_before_param_fix.json`/`summary_before_param_fix.md`.

Everything here is SITL: real firmware, simulated vehicle and sensors. Detection results transfer to hardware
only as far as SITL's sensor models do. Run times do not transfer at all (see Cost).

## Headline

* **All 10 tests pass** the lab criteria: every attack was detected by at least one layer in 3 of 3 runs, with
  **0 false alarms** on any layer (native, Lua, GNSS engine), **0 Lua script errors**, and **no native detector
  state changes at all while nothing was attacked**.
* Detection is **not** evenly spread across layers. Several attacks are caught by only one layer, and Lua almost
  never reaches CONFIRMED. Details below.

## Per attack

| Test | Native AP_IDS | Lua | GNSS engine | Reading |
|---|---|---|---|---|
| TC-02 GNSS drag-off (consistent position+velocity spoof) | 3/3, but at 36.9–37.7 s | 3/3 SUSPECTED, at 36.9–37.0 s | WARNING 3/3 (10.5 s, 24.7 s, 37.4 s); ALARM 1/3 | Native and Lua fire only on the **snap-back when the spoof is removed** (~36.8 s), never during the 25 s drag. The engine caught the drag while it was happening in 2 of 3 runs. It is the only layer that sees a consistent spoof. |
| TC-03 GNSS jump | 3/3, 0.2 s; CONFIRMED 1.0 s | 3/3 SUSPECTED, 0.2 s | ALARM 3/3, 0.6 s | All layers, fast. |
| TC-04 IMU bias | 3/3, 0.2 s, CONFIRMED | 2/3 SUSPECTED, 2.4–8.6 s | ALARM 3/3, 1.4 s (not expected) | Native IMU is the reliable layer. The GNSS engine **also alarms** on an IMU fault, so an engine ALARM alone does not mean spoofing. |
| TC-05 rogue commands | 3/3 COMMAND CONFIRMED, 0.1 s | 3/3 SUSPECTED, 3.5 s | — | Good. |
| TC-06 rogue parameter writes (4 parameters, once each) | **0/3, peak confidence 0.0** (fixed since: 3/3 CONFIRMED, 0.2 s) | 3/3 CONFIRMED, 3.2 s | — | **Native gap** (fixed, see update above): `ParameterDetector::observe()` returns confidence 0 the first time it sees a parameter (it only opens a track). It learns values only from incoming `PARAM_SET`, so one write per parameter is never scored. Lua catches it because `param:get()` gives it a baseline. |
| TC-07 rogue mission upload | 3/3 SUSPECTED, 0.2 s (peak 0.575, never CONFIRMED) | 3/3 SUSPECTED, 0.6 s | — | Detected, but no layer reaches CONFIRMED. |
| TC-08 RC loss ×3 | 3/3 CONFIRMED, 1.1 s | 3/3, CONFIRMED at 19.9 s | — | Good. |
| TC-09 GCS heartbeat loss ×3 | 3/3 CONFIRMED, 2.9 s (RC_LINK telemetry loss) | 3/3 MAVLINK, CONFIRMED 19.4 s | — | Good. |
| TC-10 offboard hijack | OFFBOARD 3/3 SUSPECTED but at **18 s, after the 16.7 s stream ended** | **OFFBOARD 0/3** | — | While rogue setpoints streamed, native OFFBOARD stayed at 0.17–0.37 (below 0.45). The hijack was caught at once only indirectly: native COMMAND CONFIRMED at 0.2 s (rogue mode change) and RC_LINK/telemetry loss at 2.6 s. Lua OFFBOARD only flags GUIDED when the GCS was **already silent > 3 s at the mode change**; this hijacker switched within the same second. |

**Lua reaches CONFIRMED only for PARAMETER, RC_LINK and MAVLINK.** GPS, IMU, COMMAND and MISSION stayed SUSPECTED in
every run, so the native report path printed `[PIDS] … THREAT LV1` but never `LV2` for them.

## Cost

SITL runs on a simulated clock, so `IDST`/`IDSP` read 0 µs; real run times need the Pixhawk bench (FW-01).
Measured instead, back to back on the same machine, benign flight, 3 runs each (`results_no_scripts.json`,
`results_cost_with_scripts.json`):

| | Host CPU per simulated second | Lua heap in use (peak) |
|---|---|---|
| probe only | 116.8 ms (116.4–117.8) | 18,551 B |
| 9 PUSHPAK scripts + probe | 125.4 ms (123.4–125.8) | 198,523 B |

* The scripts cost about **+7% host CPU** for the whole firmware process in SITL. This is an x86 comparison, not a
  Pixhawk figure.
* The scripts use about **180 KB of Lua heap**. Across all 30 lab runs the peak was **200,789 B: 98% of the
  204,800 B default `SCR_HEAP_SIZE`**. Any additional script, or a script that grows, will hit
  `not enough mem`. The largest single-run allocations are `parameter_confirm` (21.5 KB), `offboard_confirm` and
  `command_confirm` (21 KB each); the others are 1–4 KB.
* AP_IDS handled 123–273 MAVLink packets per run (`IDSP.Pkts`).
* CPU readings across the long 30-run session drifted (114–179 ms) with machine load; compare only runs made
  back to back, as above.

## Follow-ups this suggests

1. ~~**Native PARAMETER:** seed tracks from the current parameter value so the first write is scored.~~ **Done**
   (`fw14_param_seed.patch`): `ParameterDetector::seed()` opens the track from `AP_Param`'s current value before
   an untrusted `PARAM_SET` is applied. Writes from the configured GCS are unchanged, so a trusted operator's
   first in-flight write of a sensitive parameter is still not scored natively (Lua scores it).
2. ~~**Native OFFBOARD:** a stream from an untrusted SYSID should cross 0.45 while it is happening.~~ **Done**
   (`fw14b_offboard_hijack.patch`): ≥ 0.60 while armed, ≥ 0.80 in GUIDED. The vehicle's own SYSID counts as
   expected (onboard companion); a companion on a different SYSID would now be flagged.
3. ~~**Lua OFFBOARD:** flag GUIDED when the trusted GCS goes silent after the mode change.~~ **Done**: silence is
   re-checked for the whole GUIDED period. A genuine GCS link loss during operator GUIDED is also SUSPECTED.
4. **GNSS drag-off:** only the engine sees it, and it caught 2 of 3 drags in flight. Its detection time
   varied from 10.5 s to the end of the attack; that is the number to improve.
5. **Engine ALARM on IMU faults:** correlate with native IMU before reporting an engine ALARM as spoofing.
6. **Lua heap:** raise `SCR_HEAP_SIZE` on the vehicle (400000 worked here), or reduce per-script memory
   (each script loads its own copy of `ids_common`).
