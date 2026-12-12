# Firmware attack lab (ArduCopter SITL, real firmware)

Generated 2026-12-01T19:19:43Z by `firmware/attack_lab/run_firmware_attack_lab.py` (3 runs per test, master seed 7, SITL speed-up 3). Binary: `/root/ardupilot-471/build/sitl/bin/arducopter` (built 2026-12-01 18:48).

Every run is a fresh SITL boot with the current `firmware/scripts`, a random attack strength m∈[0.6,1.4] and a random injection time 20–40 s after AUTO starts. Latencies are simulated seconds from injection. "Detected" means the expected detector reached SUSPECTED or CONFIRMED. False alarms count anything >= SUSPECTED (or engine WARNING/ALARM) from 5 s after AUTO until injection (until the end for FW-TC-01).

| Test | Attack | Native AP_IDS | Lua scripts | GNSS engine | False alarms | Verdict |
|---|---|---|---|---|---|---|
| FW-TC-01 | Benign baseline: takeoff, AUTO square mission, no attack | — | — | — | 0 | PASS |

## Cost

SITL runs on a simulated clock, so `IDST`/`IDSP` run times are not CPU cost; real numbers need the Pixhawk bench (FW-01). What SITL can measure: host CPU per simulated second of the whole `arducopter` process (compare across builds/options on the same machine), the packet load AP_IDS handled, and Lua heap use (`SCR` log rows, `SCR_DEBUG_OPTS=8`).

* Host CPU, all runs: median 116.8 ms (116.4–117.8) per simulated second.
* Lua heap in use, peak per run: median 18551 (18551–18551) bytes (all scripts share one heap; `SCR_HEAP_SIZE` was 400000, the default is 204800).
* Largest single-run allocation per script (bytes, `SCR.Run_mem`; names truncated by the log): `ids_probe.lua` 1728
* MAVLink packets handled by AP_IDS per run (`IDSP.Pkts`): median 126 (120–129). `IDST`/`IDSP` run times read 0 in SITL (simulated clock).

## Native detector noise

State changes reported by the probe while nothing was attacked, summed over all runs: none.
