# Bench-testing the firmware IDS on an Erle-Brain 3 (over SSH)

How to run the firmware attack-lab tests (`run_firmware_attack_lab.py`, built for SITL) against the real
PUSHPAK firmware on an **Erle-Brain 3** — a Raspberry Pi 3 with Erle's PXFmini autopilot shield, which runs
ArduPilot as a Linux program that you start over SSH.

> **Status (2 Dec 2026):** the step-by-step command version of this guide is
> **`BENCH_ERLE_BRAIN3_GUIDE.pdf`** (same folder). The Erle-Brain 3 firmware is built
> (`firmware/build_out_pxfmini/arducopter_pxfmini`, static, 0 warnings) but has not run on a board yet.
> Tests are run with `bench_attacks.py` (one command per test); the board is started with
> `start_bench_erle.sh` and `bench.parm`. All three were checked end to end against an ArduPilot SITL
> wired like the board (UDP 14550/14551, GPS by injection only).

## 0. Safety first

* **Remove the propellers.** Better: leave the ESCs unpowered or the motor wires disconnected. Several tests
  arm the vehicle, and a rogue command test changes flight modes.
* Test indoors with the vehicle restrained. Never run these tests on a vehicle that could fly.
* GNSS attacks are done by **injecting GPS data over MAVLink** (below), never by radio. Transmitting fake GNSS
  signals is illegal outside a licensed, shielded facility.

## 1. What a bench can and cannot test

SITL flies a simulated vehicle and can fake sensors (`SIM_*` parameters). Real hardware on a bench has no
`SIM_*` parameters and does not fly, so:

| Lab test | On the bench | How |
|---|---|---|
| FW-TC-01 benign | **Yes** (on the ground) | armed, props off, real sensor noise — the most valuable bench check: false alarms on real sensors |
| FW-TC-02 GNSS drag-off | **Yes, via GPS injection** | `GPS1_TYPE=14` (MAVLink GPS), lab sends `GPS_INPUT`; drag position and velocity together |
| FW-TC-03 GNSS jump | **Yes, via GPS injection** | step the injected position |
| FW-TC-04 IMU bias | **No** | a physical IMU cannot be biased in software; shaking the board is not equivalent |
| FW-TC-05 rogue commands | **Yes** | MAVLink from SYSID 42 |
| FW-TC-06 rogue parameters | **Yes** | MAVLink from SYSID 42, while armed |
| FW-TC-07 rogue mission | **Yes** | MAVLink from SYSID 42 |
| FW-TC-08 RC loss | **Yes, by hand** | switch the RC transmitter off/on 3× (4 s off, 4 s on) |
| FW-TC-09 GCS link loss | **Yes** | stop the trusted GCS heartbeat |
| FW-TC-10 offboard hijack | **Partly** | rogue GUIDED + setpoints; the vehicle cannot move on the bench |
| FW-TC-11 trusted offboard | **Partly** | as above, from the trusted GCS |

Expect **different scores from SITL**. Many Lua checks only count "while flying"
(`vehicle:get_likely_flying()`), which is false on a bench, so Lua COMMAND, OFFBOARD and parts of PARAMETER
will score lower or not trigger. Native AP_IDS mostly uses "armed", so it is less affected. A bench answers
three questions SITL cannot:

1. Does the IDS build and run on this real board and OS?
2. Does it stay quiet on **real** sensor noise (false alarms)?
3. **Real run time**: on Linux, `AP_HAL::micros()` is the real clock, so the `IDST` (5 Hz task) and `IDSP`
   (per MAVLink packet) records are meaningful here, unlike in SITL. They describe a Raspberry Pi 3, not the
   Pixhawk's STM32H743, so do not use them as Pixhawk numbers.

## 2. Build the firmware for Erle-Brain 3

ArduPilot 4.7.1 has a `pxfmini` target (MPU9250 + AK8963 + MS5611, the PXFmini sensor set). In WSL:

```bash
cd /root/ardupilot-471
./waf configure --board pxfmini --static
./waf copter
```

* `--static` matters: Erle-Brain images run an old OS, and a binary built on Ubuntu 24.04 is otherwise linked
  against a newer glibc than the board has ("GLIBC_2.34 not found"). The cross-compiler
  `arm-linux-gnueabihf-g++` is already installed in WSL.
* The output is `build/pxfmini/bin/arducopter`. The nine PUSHPAK scripts are embedded in it (`ROMFS_custom`;
  only SITL builds leave them out).
* Afterwards switch the tree back for the lab: `./waf configure --board sitl --debug`.
* If your board is actually an Erle-Brain **2** (Raspberry Pi 2), use `--board erlebrain2`; the sensors are
  the same.

## 3. Copy it to the board and prepare a folder

Replace `erle@<BOARD-IP>` with your board's login. From WSL:

```bash
ssh erle@<BOARD-IP> 'mkdir -p ~/pushpak/scripts ~/pushpak/logs'
scp /root/ardupilot-471/build/pxfmini/bin/arducopter erle@<BOARD-IP>:~/pushpak/
scp /mnt/c/Users/princ/Downloads/SPIDERS_OFFLINE/SPIDERS.Mk1-main/firmware/attack_lab/ids_probe.lua erle@<BOARD-IP>:~/pushpak/scripts/
```

* `ids_probe.lua` is the **test-only** probe that reports native detector states; it goes in `scripts/`
  next to the binary (Linux builds load Lua from `./scripts`, relative to the folder you start in). Delete it
  when testing is over.
* The PUSHPAK scripts are already embedded. Do **not** also copy them into `scripts/`, or each runs twice.

Create `~/pushpak/bench.parm` on the board:

```text
SCR_ENABLE 1
SCR_HEAP_SIZE 400000
SCR_DEBUG_OPTS 8
LOG_DISARMED 1
```

(`SCR_HEAP_SIZE`: the nine scripts use 98% of the 200 KB default. `SCR_DEBUG_OPTS 8` logs Lua memory.
`LOG_DISARMED 1` keeps logging while disarmed.)

## 4. Stop Erle's own autopilot service, then start this one over SSH

Erle images start ArduPilot as a system service. Find it (`systemctl list-units | grep -i -E "apm|ardu"`) and
stop it, so two autopilots do not fight over the sensors. Note its command line
(`systemctl cat <service>`): it tells you which `--serial` option your GPS and telemetry use on this board.

Then, with `<PC-IP>` = the address of the PC running the lab:

```bash
ssh -t erle@<BOARD-IP> 'cd ~/pushpak && sudo ./arducopter \
    --serial0 udp:<PC-IP>:14550 \
    --serial1 udp:<PC-IP>:14551 \
    --serial2 udp:<PC-IP>:14552 \
    --defaults bench.parm \
    --log-directory ~/pushpak/logs \
    <your GPS --serial option from Erle's service, unless you inject GPS>'
```

| Port on the PC | Role |
|---|---|
| 14550 | **trusted GCS** (SYSID 255) — the lab's GCS, or Mission Planner/QGC |
| 14551 | **rogue sender** (SYSID 42) — the attack link |
| 14552 | **SPIDERS GCS** watching (`udp:0.0.0.0:14552` in its connection box; it only listens) |

On the PC, listen with pymavlink `udpin:0.0.0.0:14550` / `14551`; ArduPilot sends to those ports and replies
to the sender. Allow UDP 14550–14552 through the Windows firewall. If you run Python inside WSL, enable WSL
mirrored networking or run the Python on Windows instead (`.venv\Scripts\python.exe`), so the board can
reach it.

## 5. GPS indoors: inject it

Arming needs a GPS fix, which a bench indoors usually lacks. It also lets you run the GNSS attacks:

1. Set `GPS1_TYPE 14` (MAVLink GPS) and reboot ArduPilot.
2. From the trusted link, send `GPS_INPUT` at 5–10 Hz: `fix_type` 3, a fixed position, velocity 0,
   `satellites_visible` 12, `hdop` 0.8.
3. **Drag-off (FW-TC-02):** move the injected position at 1–2 m/s **and** set the matching velocity.
   **Jump (FW-TC-03):** add 150 m to the position for 6 s, then restore it.

The GNSS engine compares GNSS with the real IMU. On a still bench a drag looks like motion the IMU does not
feel, which is exactly what it should catch.

## 6. Running the tests

Use `bench_attacks.py`: one command per test, e.g. `python firmware/attack_lab/bench_attacks.py --test param --arm --props-removed --force-arm --gps-inject` (all commands: the PDF guide, step 9). It keeps the trusted heartbeat and GPS injection going, watches a baseline, runs the attack, restores what it changed, and saves the result in `validation/firmware/bench/`. The pymavlink lines below show what it does underneath:

```python
from pymavlink import mavutil
gcs   = mavutil.mavlink_connection("udpin:0.0.0.0:14550", source_system=255)   # trusted
rogue = mavutil.mavlink_connection("udpin:0.0.0.0:14551", source_system=42)    # attacker
gcs.wait_heartbeat(); rogue.wait_heartbeat()
# keep sending a GCS heartbeat once a second from `gcs` for the whole session (FW-TC-09 stops it)

# FW-TC-06 rogue parameter writes (vehicle armed, props off)
for name, val in (("FENCE_ENABLE", 1), ("ATC_ANGLE_MAX", 45), ("WP_SPD", 8), ("RTL_ALT_M", 40)):
    rogue.mav.param_set_send(1, 1, name.encode(), val, mavutil.mavlink.MAV_PARAM_TYPE_REAL32)

# FW-TC-05 rogue mode command
rogue.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_DO_SET_MODE, 0, 1, 17, 0, 0, 0, 0, 0)  # BRAKE
```

For each test, note the time you start it and watch the trusted link's STATUSTEXT messages:

| Message | Meaning |
|---|---|
| `IDSPROBE <ch> <state> <conf×1000> <ev>` | native AP_IDS detector changed (ch: 0 GPS, 1 MAVLINK, 2 COMMAND, 3 RC_LINK, 4 IMU, 5 MISSION, 6 PARAMETER, 7 OFFBOARD; state 0/1/2 = CLEAR/SUSPECTED/CONFIRMED) |
| `PIDS|1|LUA|<DET>|<state>|…` | a Lua script's result |
| `[PIDS] <DET> THREAT LVn …` | native AP_IDS relaying a Lua confirmation |
| `Lua: …` | a script error — should never appear |

Record which layer fired and after how long, as in `validation/firmware/summary.md`.

## 7. Afterwards: logs and timing

```bash
scp erle@<BOARD-IP>:'~/pushpak/logs/*.BIN' /mnt/c/Users/princ/Downloads/SPIDERS_OFFLINE/SPIDERS.Mk1-main/validation/firmware/bench/
```

```bash
.venv/Scripts/python.exe scripts/read_idst_log.py validation/firmware/bench/00000001.BIN
```

* `read_idst_log.py` reads the **last** `IDST` and `IDSP` rows (they are cumulative since boot): worst and p99
  run time of the 5 Hz task and of the per-packet path, and overruns against the 500/900 µs and 180 µs budgets.
* `IDSG` rows show the GNSS engine's state (6 WARNING, 7 ALARM). `SCR` rows show Lua memory.
* Restore Erle's own service when done, and remove `ids_probe.lua`.

## 8. Automation (built)

`bench_attacks.py` is the bench mode: it connects to the board's UDP ports instead of starting SITL, injects GPS, runs the MAVLink-path tests (lab 01, 02, 03, 05, 06, 07, 09, 10, 11) and prompts you for the RC steps (08); IMU (04) is not possible on hardware. It refuses to arm without `--props-removed`. Copy the logs with `scp` afterwards (PDF step 10).

**On a bench, two results differ from flight:** Lua COMMAND stays quiet (it scores mode changes only while flying), and the benign trusted-offboard test raises Lua OFFBOARD "not converging" because the vehicle cannot fly to its target (the runner reports this as a bench-only PASS). Also seen on the SITL stand-in: if the trusted GCS stops a setpoint stream but leaves the vehicle in GUIDED, native OFFBOARD briefly reports SUSPECTED (stale stream); the runner switches back to the previous mode right after the stream, as the SITL lab does.
