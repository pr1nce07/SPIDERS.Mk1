# Firmware builder validation (5 Dec 2026)

Does firmware made by `firmware/builder/fwbuild.py` work, and does it work across airframes and boards?

**Answer:** yes, in SITL and at build level. One real IDS false-positive bug turned up and was fixed (`mission_confirm.lua`, §3). Nothing has been flashed to real hardware yet: that still needs the Pixhawk bench (`firmware/attack_lab/PIXHAWK6C_BENCH_CHECKLIST.md`).

## 1. The builder reproduces the reference firmware

* The builder's source tree is identical to `/root/ardupilot-471`, the tree the reference image `build_out/arducopter_fw14b.apj` was built from: `libraries/AP_IDS/` (diff -r) and all six integrated ArduPilot files (cmp).
* Pixhawk6C image: 1,636,976 B flash vs 1,637,056 B for the reference; all IDS symbols present.

## 2. The builder's image runs and detects attacks (SITL, real firmware)

`attack_quad/summary.md`: the full firmware attack lab (11 tests × 2 runs) on the builder's SITL image, quad `+` frame.

| Result | Detail |
|---|---|
| 9/11 PASS on the first pass | FW-TC-04 and FW-TC-07 each lost one run to "simulation stalled": the lab's wall-clock watchdog fired while 10–15 min hardware builds shared the CPU. Detection worked in the runs that completed. |
| FW-TC-04, FW-TC-07 rerun on an idle machine: PASS 2/2 | `attack_quad_rerun/summary.md`. The watchdog now only fires when simulated time stops (it used to fire when the simulation was merely slow). |
| Latencies match the 2 Dec baseline | e.g. GPS drag-off native 37 s, GPS jump 0.2 s, parameter tamper 0.2 s (`validation/firmware/summary.md`) |

## 3. Airframes (SITL, ArduPilot's own frame models and default parameters)

Tests per frame: benign flight (no false alarms from boot to landing), GNSS spoof, IMU fault, rogue commands, rogue parameter writes (heli also: rogue mission upload).

| Frame | Benign | GPS | IMU | Command | Parameter | Mission | Report |
|---|---|---|---|---|---|---|---|
| quad (+) | PASS | PASS | PASS | PASS | PASS | PASS | `attack_quad` |
| quad X | PASS | PASS | PASS | PASS | PASS | — | `frame_X` |
| hexa | PASS | PASS | PASS | PASS | PASS | — | `frame_hexa` |
| octa | PASS | PASS | PASS | PASS | PASS | — | `frame_octa` |
| octa-quad (X8) | PASS | PASS | PASS | PASS | PASS | — | `frame_octa-quad` |
| Y6 | PASS | PASS | PASS | PASS | PASS | — | `frame_y6` |
| tri | PASS | PASS | PASS | PASS | PASS | — | `frame_tri` |
| dodeca-hexa (12 motors) | PASS | PASS | PASS | PASS | PASS | — | `frame_dodeca-hexa` |
| helicopter | PASS (after fix) | PASS 2/2 | PASS 2/2 | PASS 2/2 | PASS 2/2 | PASS 2/2 | `frame_heli` |

**Bug found and fixed: false MISSION alarm.** On the benign helicopter flight the Lua mission script reported MISSION SUSPECTED. Cause, from the flight log: ArduPilot re-sets HOME (mission item 0) when it arms, and HOME's altitude moved 584.09 → 584.01 m. `mission_confirm.lua` hashed item 0, so the mission "changed" while armed. The quad's home happened to land on the same value, so earlier tests never showed it, but a real barometer can make it happen on any frame. Fix: item 0 is left out of the fingerprint (a mission upload can't change HOME; a rogue SET_HOME is the COMMAND detector's job). New regression test `test_home_reset_at_arming_is_not_tampering` (it fails on the old script with the same values seen in SITL). After the fix: heli benign PASS 2/2, mission tampering still detected on quad and heli (2/2 each). `firmware/ROMFS_custom_fixed.zip` updated.

**Rebuilt with the fix (6 Dec):** `build_out/arducopter_fw14b_mfix.apj` (APJ SHA-256 `a3f2b38a…`); its 10 embedded scripts are byte-identical to `firmware/scripts`. The previous image is in `build_out/superseded_fw14b/`. `build_out_pxfmini/` still embeds the old `mission_confirm.lua`: rebuild it, or run SD-card scripts with `SCR_DIR_DISABLE=1`.

The lab gained `--frame` (`run_firmware_attack_lab.py`); for helicopters it holds the motor interlock (RC8) low until armed and then raises it, as a pilot would.

## 4. Boards (build level)

`matrix.md` + `matrix_retry.md`: 18 builds, all PASS after two fixes. PASS means the build succeeded and the ELF contains native AP_IDS, the fw14 parameter seed, the fw01 timing records, the GNSS engine, and the `ids` Lua binding where the board has scripting.

| Family | Boards (all PASS) |
|---|---|
| STM32H7 | Pixhawk6C (copter + heli), Pixhawk6X, CubeOrange, CubeOrangePlus, Durandal, MatekH743, KakuteH7 |
| STM32F7 | Pixhawk4, CUAVv5 |
| STM32F4, 2 MB | fmuv3 (Pixhawk 2.4.8) |
| 1 MB flash | Pixhawk1-1M, speedybeef4v4: native IDS only, because ArduPilot compiles Lua scripting out on 1 MB boards. The builder detects this and says so. |
| Linux | pxfmini (Erle-Brain 3), navigator (Raspberry Pi 4) |
| SITL | copter, heli |

Fixes found by the matrix:

* **Pixhawk6X failed:** Ubuntu's gcc 13 turns a harmless `-Waddress` warning in ChibiOS's Ethernet driver into an error (ArduPilot 4.7 is tested with gcc 10). The builder now applies `firmware/builder/compat/gcc11plus_chibios_waddress.patch`, which keeps the warning without making it fatal. No IDS code is touched. Pixhawk6X PASS afterwards; CubeOrangePlus rebuilt and still PASS.
* **SpeedyBee preset used a wrong board name:** fixed to `speedybeef4v4`.

## 5. Not covered

* No image has run on real hardware. SITL runs the real flight code but simulated sensors and timing; the AP_IDS CPU cost (`IDST`/`IDSP`) needs the bench (FW-01).
* Plane, Rover and Sub are not supported: AP_IDS is wired into ArduCopter only.
* Linux-board images were built but not run (no Erle-Brain/Navigator here).
