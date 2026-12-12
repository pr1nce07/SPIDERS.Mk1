# Pixhawk 6C bench checklist — SPIDERS PUSHPAK IDS firmware

Flash and bench-test `firmware/build_out/arducopter_fw14b_mfix.apj` on a real Pixhawk 6C.
Goal of the bench: confirm it boots cleanly, the IDS runs with no errors, measure the real
run-time on the H743 (FW-01), and check the attack detections on real hardware.

**This is a bench image, not a release. Do every step with PROPS OFF / motors unpowered.**
The 6C is a flight controller — flashing is reversible (reload stock ArduCopter anytime), the
risk is arming with props on, not flashing.

Key difference from SITL and the Erle-Brain: the 6C is a ChibiOS flight controller. There is no
SSH. You reach it over **USB (a COM port)** or a telemetry radio, through a GCS. The 9 PUSHPAK
Lua scripts are already embedded in this image (ROMFS); you only add the test probe on the SD card.

---

## 0. What you need
- [ ] Pixhawk 6C, USB-C cable. A GPS module helps (see step 5); not essential.
- [ ] `firmware/build_out/arducopter_fw14b_mfix.apj` (SHA-256 `a3f2b38a…`, see `build_out/BUILD_INFO.txt`).
- [ ] Mission Planner or QGroundControl on the PC.
- [ ] MicroSD card in the 6C (for logs and the test probe).
- [ ] Python with pymavlink (`.venv\Scripts\python.exe` in the project) and MAVProxy, for the attack tests.
- [ ] **Props off / motors disconnected.**

---

## 1. Flash the firmware
- [ ] Mission Planner → Setup → Firmware → **Load custom firmware** → pick `arducopter_fw14b_mfix.apj`.
      (QGC: Vehicle Setup → Firmware → Advanced settings → Custom firmware file.)
- [ ] Plug in the 6C over USB when prompted; wait for "Upload Done".
- [ ] It reboots itself after flashing.
- [ ] To undo later: load stock ArduCopter 4.7.1 the same way.

---

## 2. First boot — does it survive on real hardware? (the main unknown)
This is what SITL could not test. The 19 Nov work found a stack overflow that showed ONLY on the
ARM build, so watch this closely.
- [ ] Connect the GCS over USB. It should connect and show a steady heartbeat.
- [ ] **No boot loop / no watchdog reset:** the board stays connected for 2–3 minutes, no repeated
      reboots, no "INTERNAL ERROR" or "Watchdog" messages in the GCS Messages tab.
- [ ] Check Messages for any `PANIC`, `Hard Fault`, or `IMU` errors. There should be none.
- [ ] Setup → Mandatory/Optional Hardware shows the accels/gyros/baro present and healthy.

If it boot-loops or hard-faults: **stop**, pull a log if you can, and report it. That is a real
hardware bug to fix before anything else. Reload stock firmware to confirm the board itself is fine.

---

## 3. Confirm it's the PUSHPAK IDS build
- [ ] Full Parameter List loads.
- [ ] In the Messages tab after boot you should see the bridge announce itself once scripting is on
      (step 4): `PUSHPAK IDS: BRIDGE binding=report_confirmed,event_sequence v=2`.

---

## 4. Enable scripting and the IDS
Set these parameters (Config → Full Parameter List), then reboot:
- [ ] `SCR_ENABLE = 1`
- [ ] `SCR_HEAP_SIZE = 400000`  (the 9 scripts use ~98% of the 200 KB default — this is required)
- [ ] `SCR_DEBUG_OPTS = 8`  (logs Lua memory to the SCR log message)
- [ ] `LOG_DISARMED = 1`  (so the bench logs while disarmed)
- [ ] `DISARM_DELAY = 0`  (no auto-disarm during a test)
- [ ] Reboot.

After reboot, in the Messages tab:
- [ ] **No `Lua: ...` error lines.**
- [ ] **No `not enough mem, increase SCR_HEAP_SIZE`.** If you see this, raise `SCR_HEAP_SIZE` further.
- [ ] You see `PUSHPAK IDS: BRIDGE ... v=2`, a `STATEMAP` line, and periodic `SYNC` lines.

---

## 5. GPS / arming for the bench
Several detectors only score while armed, so the attack tests arm the board (props off).
Indoors you usually have no GPS fix. Pick one:
- [ ] **A GPS module near a window** — simplest; wait for 3D fix, then arm normally; or
- [ ] **Force-arm** — the attack tool arms with the force-arm magic value, which works on real
      ArduPilot; keep `ARMING_CHECK` as is. Props must be off.
- [ ] Optional, to also run the GNSS tests: set `GPS1_TYPE = 14` (MAVLink GPS) and let the attack
      tool inject GPS (`--gps-inject`), same as the bench lab.

---

## 6. Add the test probe (shows native detector states)
The probe is not in the embedded image; put it on the SD card:
- [ ] Copy `firmware/attack_lab/ids_probe.lua` to the SD card at `APM/scripts/ids_probe.lua`.
      (Create the `APM/scripts/` folder if it isn't there. The 9 PUSHPAK scripts are already in
      ROMFS — do NOT copy those too, or they run twice.)
- [ ] Reboot. In Messages you should see `IDSPROBE READY` within ~30 s.
      `IDSPROBE NOBIND` means the wrong firmware; no line at all means scripting/heap trouble (step 4).

---

## 7. Bridge the USB link to UDP (so the attack tools can connect)
The attack tools speak UDP MAVLink. The 6C is on a USB COM port, so split it with MAVProxy. Find the
COM port in Mission Planner's connection dropdown (e.g. COM7), close Mission Planner, then:
```
mavproxy.py --master COM7,115200 --out udp:127.0.0.1:14550 --out udp:127.0.0.1:14551
```
- [ ] MAVProxy connects and shows the heartbeat.
- [ ] 14550 = trusted GCS link, 14551 = attack link, for the tools below.
      (Alternative: in Mission Planner, connect, Ctrl+F → MAVLink → add two UDP outputs.)

---

## 8. Measure the real run-time (FW-01 — the number we don't have)
- [ ] Let the board run armed (props off) for a minute with MAVProxy connected, so it logs.
- [ ] Disarm, pull the newest `.BIN` from the SD card (or over MAVLink log download).
- [ ] Read it:
```
.venv\Scripts\python.exe scripts\read_idst_log.py <path-to>.BIN
```
- [ ] Record `IDST` MaxUs / P99Us / Overruns (the 5 Hz IDS task) and `IDSP` (per MAVLink packet).
      **These are the first real H743 timing numbers.** Target: well under the task budgets the tool
      prints (no overruns). If there are overruns, that's an FW-01 finding.

---

## 9. Run the attack detections on hardware
With MAVProxy running (step 7), run the link check first, then the session:
```
.venv\Scripts\python.exe firmware\attack_lab\check_link.py udpin:0.0.0.0:14551
.venv\Scripts\python.exe firmware\attack_lab\bench_attacks.py --test param --arm --props-removed --force-arm --gps-inject --gcs udpin:0.0.0.0:14550 --rogue udpin:0.0.0.0:14551
```
- [ ] `check_link.py` shows `TWO-WAY comms OK`.
- [ ] Run each test (param, command, mission, gcs-link, offboard; gps-jump/gps-drag need `GPS1_TYPE 14`).
      Or run them all with `bench_session.py` (it can't SSH to the 6C, so use `--no-ssh` and read the
      board console in Mission Planner / MAVProxy instead).
- [ ] For each, watch Messages / MAVProxy for the detection: `[PIDS] <DET> THREAT` and
      `PUSHPAK IDS: ...` lines, and the probe's `IDSPROBE` state changes.
- [ ] **Expect lower scores than SITL:** several Lua checks only fire while actually flying, which a
      bench can't do. Native AP_IDS (armed-based) is the main thing to confirm here.

---

## 10. Pass / fail for the bench
- [ ] Boots and runs with no reset, hard fault, or IMU error (step 2).
- [ ] Scripts load, 0 Lua errors, bridge announces v2 (step 4).
- [ ] `IDST.MaxUs` under budget, 0 overruns (step 8).
- [ ] Each attack raises its expected native detector (step 9).
- [ ] No alarms while nothing is being attacked (the benign test, and the quiet baseline in each test).

If all of these hold, the firmware is validated on the 6C bench. **Flight still needs** a clean
signed release build (FW-00) and HITL — the bench does not clear it to fly.

---

## 11. Restore when done
- [ ] Remove `APM/scripts/ids_probe.lua` from the SD card.
- [ ] Put back any parameter a test changed (the tools restore what they change; double-check
      `FENCE_ENABLE`, `ARMING_CHECK`, `ATC_ANGLE_MAX`, `WP_SPD`, `RTL_ALT_M`).
- [ ] To return the board to normal, reload stock ArduCopter 4.7.1.
