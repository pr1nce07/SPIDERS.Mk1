# Firmware attack lab

The firmware counterpart of the GCS Attack Lab (`scripts/run_validation.py`). The GCS lab feeds
**simulated MAVLink** to the GCS pipeline. This lab runs the **real ArduCopter firmware** in SITL
(AP_IDS, the GNSS integrity engine and the PUSHPAK Lua scripts), attacks it, and scores what the
firmware itself reports. Everything is simulated: no vehicle or radio is involved.

| File | What it is |
|---|---|
| `run_firmware_attack_lab.py` | the runner: boots SITL, flies, attacks, scores, writes the report |
| `ids_probe.lua` | **test-only** script that exposes native AP_IDS detector states (`ids:get_channel`). The runner installs it in the SITL `scripts/` folder only; never put it on a vehicle |

## Run it

Inside WSL, from any folder, with a built SITL binary (`./waf configure --board sitl && ./waf copter`):

```bash
. /root/venv-ardupilot/bin/activate
python /mnt/c/Users/princ/Downloads/SPIDERS_OFFLINE/SPIDERS.Mk1-main/firmware/attack_lab/run_firmware_attack_lab.py --runs 3
```

| Option | Default | Meaning |
|---|---|---|
| `--ardupilot` | `/root/ardupilot-471` | ArduPilot tree with `build/sitl/bin/arducopter` |
| `--scripts` | `firmware/scripts` | Lua scripts under test |
| `--runs` | 3 | runs per test (each run: new seed, attack strength m∈[0.6,1.4], injection 20–40 s after AUTO) |
| `--tests` | all | e.g. `--tests FW-TC-02,FW-TC-06` |
| `--speedup` | 3 | SITL speed-up; all timing is in simulated seconds |
| `--no-scripts` | off | probe only, no PUSHPAK scripts: a cost baseline (`results_no_scripts.json`) |
| `--keep-runs` | off | keep each run's SITL folder and DataFlash log under `--workdir` |
| `--out` | `validation/firmware` | where `results.json` and `summary.md` go |

One run takes about 35–45 s of wall time at speed-up 3, so the full lab (11 tests × 3 runs) takes about 25 minutes.

## What a run does

1. Boots a fresh SITL (`-w`, Copter `copter.parm` + `SCR_ENABLE=1`, `SCR_HEAP_SIZE=400000`, `SCR_DEBUG_OPTS=8`, `LOG_DISARMED=1`).
2. A trusted GCS (SYSID 255, port 5760) uploads a 60 m square mission, arms, takes off to 20 m and switches to AUTO. It sends a heartbeat every simulated second.
3. After a random 20–40 s, the attack starts. SITL fault injection (`SIM_GPS1_*`, `SIM_ACC1_*`, `SIM_RC_FAIL`) is set by the test harness; MAVLink attacks come from a **rogue sender, SYSID 42, on port 5762**.
4. 20 s after the attack ends, SITL is stopped and its DataFlash log is read.

## Tests

| ID | Attack | Expected detector(s) |
|---|---|---|
| FW-TC-01 | none (benign flight, including two trusted pre-flight writes of sensitive parameters; scored from boot) | nothing: no SUSPECTED on any layer, engine never WARNING/ALARM |
| FW-TC-02 | GNSS drag-off: position and velocity pulled together at 1.5·m m/s for 25 s | engine WARNING/ALARM; native GPS; Lua GPS |
| FW-TC-03 | GNSS jump: 150·m m step for 6 s | engine; native GPS; Lua GPS |
| FW-TC-04 | accelerometer 1 bias 3·m m/s² for 15 s | native IMU; Lua IMU |
| FW-TC-05 | rogue commands: BRAKE, speed change, LOITER, disarm attempt, LAND | native COMMAND/MAVLINK; Lua COMMAND |
| FW-TC-06 | rogue PARAM_SET of four sensitive parameters, once each | native PARAMETER; Lua PARAMETER |
| FW-TC-07 | rogue mission upload during AUTO | native MISSION; Lua MISSION |
| FW-TC-08 | RC receiver lost 3 × 4 s | native RC_LINK; Lua RC_LINK |
| FW-TC-09 | trusted GCS heartbeat stops 8 s, 3 times | Lua MAVLINK; native MAVLINK or RC_LINK |
| FW-TC-10 | trusted GCS silent; rogue sets GUIDED and streams targets 300·m m away | native OFFBOARD; Lua OFFBOARD |
| FW-TC-11 | none: the trusted GCS (heartbeat on) flies GUIDED with a 5 Hz setpoint stream for 20 s (scored from boot) | nothing: normal operator offboard use must not alarm |

## What is scored

| Layer | Observed through | "Detected" |
|---|---|---|
| Native AP_IDS | `ids_probe.lua` → `IDSPROBE <ch> <state> <conf> <ev>` | expected channel reaches SUSPECTED (confidence ≥ 0.45); peak confidence is reported too |
| Lua scripts | `PIDS|1|LUA|<DET>|<state>|…` STATUSTEXT | expected detector reaches SUSPECTED |
| Native report path | `[PIDS] <DET> THREAT LVn … LUA` (AP_IDSGCS) | counted per run (`threat_lines`) |
| GNSS engine | DataFlash `IDSG.St` | state 6 WARNING or 7 ALARM |

Latencies are simulated seconds from the first attack step. **False alarms** are anything ≥ SUSPECTED
(or engine WARNING/ALARM) from 5 s after AUTO until the attack starts, or from boot to the end in
FW-TC-01. A test **passes** when every run completed, at least one layer detected the attack in every
run, and there were no false alarms or Lua script errors. The per-layer rates show which layer did the work.

## Cost ("efficiency") in SITL, and its limits

SITL runs on a simulated clock, so the AP_IDS timing records (`IDST`, `IDSP`) read 0 µs there: they
need the Pixhawk bench (FW-01). The lab reports what SITL can measure honestly:

* **Host CPU per simulated second** of the `arducopter` process. Only meaningful as a comparison on the
  same machine: run once normally and once with `--no-scripts`, or with a build that has the GNSS
  engine compiled out, and compare.
* **Lua heap**: peak heap in use (`SCR.Total_mem`, shared by all scripts) and the largest single-run
  allocation per script (`SCR.Run_mem`).
* **Packet load**: MAVLink packets AP_IDS handled (`IDSP.Pkts`).
