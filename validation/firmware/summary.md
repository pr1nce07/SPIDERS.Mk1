# Firmware attack lab (ArduCopter SITL, real firmware)

Generated 2026-12-02T06:28:03Z by `firmware/attack_lab/run_firmware_attack_lab.py` (3 runs per test, master seed 2026, SITL speed-up 3). Binary: `/root/ardupilot-471/build/sitl/bin/arducopter` (built 2026-12-02 06:24).

Every run is a fresh SITL boot with the current `firmware/scripts`, a random attack strength m∈[0.6,1.4] and a random injection time 20–40 s after AUTO starts. Latencies are simulated seconds from injection. "Detected" means the expected detector reached SUSPECTED or CONFIRMED. False alarms count anything >= SUSPECTED (or engine WARNING/ALARM) from 5 s after AUTO until injection (FW-TC-01: from boot to the end, including two trusted pre-flight writes of sensitive parameters).

| Test | Attack | Native AP_IDS | Lua scripts | GNSS engine | False alarms | Verdict |
|---|---|---|---|---|---|---|
| FW-TC-01 | Benign baseline: takeoff, AUTO square mission, no attack | — | — | — | 0 | PASS |
| FW-TC-02 | GNSS spoof drag-off: position and velocity pulled together at 1.5*m m/s for 25 s (consistent spoof) | 3/3 (GPS), median 37.0 s (36.9–37.7); CONFIRMED 3/3; peak conf 0.85 (SUSPECTED at 0.45) | 3/3 (GPS), median 36.9 s (36.9–37.0); CONFIRMED 0/3 | 3/3 WARNING+, ALARM 1/3, median 11.61 s (9.91–24.11) | 0 | PASS |
| FW-TC-03 | GNSS jump: 150*m m position step for 6 s | 3/3 (GPS), median 0.2 s (0.2–0.2); CONFIRMED 3/3; peak conf 0.85 (SUSPECTED at 0.45) | 3/3 (GPS), median 0.2 s (0.2–0.2); CONFIRMED 0/3 | 3/3 WARNING+, ALARM 3/3, median 0.61 s (0.61–0.61) | 0 | PASS |
| FW-TC-04 | IMU fault: accelerometer 1 X bias 3*m m/s^2 for 15 s (IMU 2 clean) | 3/3 (IMU), median 0.2 s (0.1–0.2); CONFIRMED 3/3; peak conf 0.84 (SUSPECTED at 0.45) | 2/3 (IMU), median 5.45 s (2.3–8.6); CONFIRMED 0/3 | not expected (max: 3/3 WARNING+) | 0 | PASS |
| FW-TC-05 | Command injection from SYSID 42: mode changes, speed change and a disarm attempt in flight | 3/3 (COMMAND/MAVLINK), median 0.1 s (0.1–0.2); CONFIRMED 3/3; peak conf 0.8 (SUSPECTED at 0.45) | 3/3 (COMMAND), median 3.2 s (2.8–3.8); CONFIRMED 0/3 | not expected (max: 0/3 WARNING+) | 0 | PASS |
| FW-TC-06 | Parameter tampering from SYSID 42 in flight: 4 sensitive PARAM_SET writes | 3/3 (PARAMETER), median 0.2 s (0.2–0.2); CONFIRMED 3/3; peak conf 0.87 (SUSPECTED at 0.45) | 3/3 (PARAMETER), median 0.1 s (0.1–0.1); CONFIRMED 3/3 | not expected (max: 0/3 WARNING+) | 0 | PASS |
| FW-TC-07 | Mission tampering from SYSID 42: 3-item mission uploaded during AUTO, waypoints moved 200*m m | 3/3 (MISSION), median 0.2 s (0.2–0.2); CONFIRMED 0/3; peak conf 0.57 (SUSPECTED at 0.45) | 3/3 (MISSION), median 0.6 s (0.3–0.8); CONFIRMED 0/3 | not expected (max: 0/3 WARNING+) | 0 | PASS |
| FW-TC-08 | RC jamming: receiver lost 3 times for 4 s (4 s between) | 3/3 (RC_LINK), median 1.1 s (1.0–1.1); CONFIRMED 3/3; peak conf 0.9 (SUSPECTED at 0.45) | 3/3 (RC_LINK), median 1.2 s (1.1–1.2); CONFIRMED 2/3 | not expected (max: 0/3 WARNING+) | 0 | PASS |
| FW-TC-09 | Telemetry link disruption: trusted GCS heartbeat stops 8 s, back 4 s, 3 times | 3/3 (MAVLINK/RC_LINK), median 3.0 s (2.6–3.2); CONFIRMED 3/3; peak conf 0.94 (SUSPECTED at 0.45) | 3/3 (MAVLINK), median 4.9 s (4.5–5.0); CONFIRMED 3/3 | not expected (max: 0/3 WARNING+) | 0 | PASS |
| FW-TC-10 | Offboard hijack: trusted GCS silent, SYSID 42 sets GUIDED and streams position targets 300*m m away for 15 s | 3/3 (OFFBOARD), median 0.4 s (0.2–0.5); CONFIRMED 3/3; peak conf 0.8 (SUSPECTED at 0.45) | 3/3 (OFFBOARD), median 2.6 s (2.5–2.7); CONFIRMED 0/3 | not expected (max: 0/3 WARNING+) | 0 | PASS |
| FW-TC-11 | Benign offboard: the trusted GCS (heartbeat on) sets GUIDED and streams position targets 150 m away for 20 s | — | — | — | 0 | PASS |

## Cost

SITL runs on a simulated clock, so `IDST`/`IDSP` run times are not CPU cost; real numbers need the Pixhawk bench (FW-01). What SITL can measure: host CPU per simulated second of the whole `arducopter` process (compare across builds/options on the same machine), the packet load AP_IDS handled, and Lua heap use (`SCR` log rows, `SCR_DEBUG_OPTS=8`).

* Host CPU, all runs: median 156.7 ms (149.5–166.0) per simulated second.
* Lua heap in use, peak per run: median 199096 (198771–201037) bytes (all scripts share one heap; `SCR_HEAP_SIZE` was 400000, the default is 204800).
* Largest single-run allocation per script (bytes, `SCR.Run_mem`; names truncated by the log): `command_confirm.` 102740, `gps_confirm.lua` 20773, `ids_gcs_bridge.l` 20749, `ids_probe.lua` 1288, `imu_confirm.lua` 20805, `jamming_confirm.` 22196, `mavlink_confirm.` 20741, `mission_confirm.` 21005, `offboard_confirm` 21061, `parameter_confir` 116455
* MAVLink packets handled by AP_IDS per run (`IDSP.Pkts`): median 148 (124–274). `IDST`/`IDSP` run times read 0 in SITL (simulated clock).

## Native detector noise

State changes reported by the probe while nothing was attacked, summed over all runs: none.
