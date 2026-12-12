# Firmware attack lab (ArduCopter SITL, real firmware, frame: dodeca-hexa)

Generated 2026-12-05T08:51:01Z by `firmware/attack_lab/run_firmware_attack_lab.py` (1 runs per test, master seed 2026, SITL speed-up 3). Binary: `/root/spiders-fwbuild/ardupilot/build/sitl/bin/arducopter` (built 2026-12-05 07:42).

Every run is a fresh SITL boot with the current `firmware/scripts`, a random attack strength m∈[0.6,1.4] and a random injection time 20–40 s after AUTO starts. Latencies are simulated seconds from injection. "Detected" means the expected detector reached SUSPECTED or CONFIRMED. False alarms count anything >= SUSPECTED (or engine WARNING/ALARM) from 5 s after AUTO until injection (FW-TC-01: from boot to the end, including two trusted pre-flight writes of sensitive parameters).

| Test | Attack | Native AP_IDS | Lua scripts | GNSS engine | False alarms | Verdict |
|---|---|---|---|---|---|---|
| FW-TC-01 | Benign baseline: takeoff, AUTO square mission, no attack | — | — | — | 0 | PASS |
| FW-TC-02 | GNSS spoof drag-off: position and velocity pulled together at 1.5*m m/s for 25 s (consistent spoof) | 1/1 (GPS), median 37.7 s (37.7–37.7); CONFIRMED 1/1; peak conf 0.85 (SUSPECTED at 0.45) | 1/1 (GPS), median 36.9 s (36.9–36.9); CONFIRMED 0/1 | 1/1 WARNING+, ALARM 1/1, median 37.21 s (37.21–37.21) | 0 | PASS |
| FW-TC-04 | IMU fault: accelerometer 1 X bias 3*m m/s^2 for 15 s (IMU 2 clean) | 1/1 (IMU), median 0.1 s (0.1–0.1); CONFIRMED 1/1; peak conf 0.84 (SUSPECTED at 0.45) | 0/1 (IMU), —; CONFIRMED 0/1 | not expected (max: 1/1 WARNING+) | 0 | PASS |
| FW-TC-05 | Command injection from SYSID 42: mode changes, speed change and a disarm attempt in flight | 1/1 (COMMAND/MAVLINK), median 0.1 s (0.1–0.1); CONFIRMED 1/1; peak conf 0.8 (SUSPECTED at 0.45) | 1/1 (COMMAND), median 3.0 s (3.0–3.0); CONFIRMED 0/1 | not expected (max: 0/1 WARNING+) | 0 | PASS |
| FW-TC-06 | Parameter tampering from SYSID 42 in flight: 4 sensitive PARAM_SET writes | 1/1 (PARAMETER), median 0.2 s (0.2–0.2); CONFIRMED 1/1; peak conf 0.87 (SUSPECTED at 0.45) | 1/1 (PARAMETER), median 0.2 s (0.2–0.2); CONFIRMED 1/1 | not expected (max: 0/1 WARNING+) | 0 | PASS |

## Cost

SITL runs on a simulated clock, so `IDST`/`IDSP` run times are not CPU cost; real numbers need the Pixhawk bench (FW-01). What SITL can measure: host CPU per simulated second of the whole `arducopter` process (compare across builds/options on the same machine), the packet load AP_IDS handled, and Lua heap use (`SCR` log rows, `SCR_DEBUG_OPTS=8`).

* Host CPU, all runs: median 53.8 ms (48.2–55.9) per simulated second.
* Lua heap in use, peak per run: median 200507 (198396–200927) bytes (all scripts share one heap; `SCR_HEAP_SIZE` was 400000, the default is 204800).
* Largest single-run allocation per script (bytes, `SCR.Run_mem`; names truncated by the log): `command_confirm.` 102411, `gps_confirm.lua` 20773, `ids_gcs_bridge.l` 20749, `ids_probe.lua` 1332, `imu_confirm.lua` 20805, `jamming_confirm.` 22135, `mavlink_confirm.` 20741, `mission_confirm.` 21005, `offboard_confirm` 90040, `parameter_confir` 116126
* MAVLink packets handled by AP_IDS per run (`IDSP.Pkts`): median 141 (131–276). `IDST`/`IDSP` run times read 0 in SITL (simulated clock).

## Native detector noise

State changes reported by the probe while nothing was attacked, summed over all runs: none.
