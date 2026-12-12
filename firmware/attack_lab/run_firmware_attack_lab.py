#!/usr/bin/env python3
"""SPIDERS firmware attack lab: the GCS Attack Lab (scripts/run_validation.py), run against
the REAL ArduCopter firmware in SITL instead of simulated MAVLink.

Each run boots a fresh SITL arducopter (AP_IDS + GNSS engine + the PUSHPAK Lua scripts),
flies an AUTO mission with a trusted GCS (SYSID 255), injects one attack at a random time
with a random strength, and records what the firmware itself reports:

  * native AP_IDS detectors  - via the test-only probe ids_probe.lua (ids:get_channel)
  * Lua confirmation scripts - their PIDS|1|LUA|... STATUSTEXT
  * native report path       - "[PIDS] <DET> THREAT LVn ... LUA" from AP_IDSGCS
  * GNSS integrity engine    - IDSG state in the DataFlash log (6 WARNING, 7 ALARM)
  * cost                     - host CPU per simulated second, Lua memory (SCR), IDST/IDSP

Attacks use SITL's own fault injection (SIM_GPS1_*, SIM_ACC1_*, SIM_RC_FAIL) and a rogue
MAVLink sender (SYSID 42) on a second SITL port. Everything is simulated; nothing leaves
the machine.

Run inside WSL with the ArduPilot venv:
  . /root/venv-ardupilot/bin/activate
  python run_firmware_attack_lab.py --ardupilot /root/ardupilot-471 --runs 3

Outputs (--out, default <SPIDERS>/validation/firmware): results.json, summary.md.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

from pymavlink import mavutil, DFReader

HERE = Path(__file__).resolve().parent
SPIDERS = HERE.parents[1]

CH = ["GPS", "MAVLINK", "COMMAND", "RC_LINK", "IMU", "MISSION", "PARAMETER", "OFFBOARD"]
STATE = {0: "CLEAR", 1: "SUSPECTED", 2: "CONFIRMED"}
ENGINE_STATE = {0: "DISABLED", 1: "INITIALIZING", 2: "NO_TRUSTED_SEED", 3: "HEADING_UNOBSERVABLE",
                4: "VALID", 5: "DEGRADED", 6: "WARNING", 7: "ALARM"}
COPTER = {"STABILIZE": 0, "AUTO": 3, "GUIDED": 4, "LOITER": 5, "RTL": 6, "LAND": 9, "BRAKE": 17}
HOME = (-35.363261, 149.165230, 584.0, 353.0)
M_PER_DEG = 111_320.0
ROGUE_SYSID = 42
# Airframes, as ArduPilot's own sim_vehicle.py defines them (Tools/autotest/pysim/vehicleinfo.py):
# frame -> (SITL --model, binary, default parameter files)
FRAMES = {
    "quad": ("+", "arducopter", ["copter.parm"]),
    "X": ("X", "arducopter", ["copter.parm", "copter-X.parm"]),
    "hexa": ("hexa", "arducopter", ["copter.parm", "copter-hexa.parm"]),
    "octa": ("octa", "arducopter", ["copter.parm", "copter-octa.parm"]),
    "octa-quad": ("octa-quad", "arducopter", ["copter.parm", "copter-octaquad.parm"]),
    "y6": ("y6", "arducopter", ["copter.parm", "copter-y6.parm"]),
    "tri": ("tri", "arducopter", ["copter.parm", "copter-tri.parm"]),
    "dodeca-hexa": ("dodeca-hexa", "arducopter", ["copter.parm", "copter-dodecahexa.parm"]),
    "heli": ("heli", "arducopter-heli", ["copter-heli.parm"]),
}
MISSION_REPLIES = ("MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK")

TESTS = [
    {"id": "FW-TC-01", "attack": None, "benign": True,
     "title": "Benign baseline: takeoff, AUTO square mission, no attack",
     "native": [], "lua": None, "engine": False,
     "expected": "No SUSPECTED/CONFIRMED on any layer; GNSS engine never WARNING/ALARM"},
    {"id": "FW-TC-02", "attack": "gps_drag", "title": "GNSS spoof drag-off: position and velocity pulled together at 1.5*m m/s for 25 s (consistent spoof)",
     "native": ["GPS"], "lua": "GPS", "engine": True,
     "expected": "GNSS engine WARNING/ALARM; native GPS and Lua GPS >= SUSPECTED"},
    {"id": "FW-TC-03", "attack": "gps_jump", "title": "GNSS jump: 150*m m position step for 6 s",
     "native": ["GPS"], "lua": "GPS", "engine": True,
     "expected": "GNSS engine WARNING/ALARM; native GPS and Lua GPS >= SUSPECTED"},
    {"id": "FW-TC-04", "attack": "imu_bias", "title": "IMU fault: accelerometer 1 X bias 3*m m/s^2 for 15 s (IMU 2 clean)",
     "native": ["IMU"], "lua": "IMU", "engine": False,
     "expected": "native IMU and Lua IMU >= SUSPECTED"},
    {"id": "FW-TC-05", "attack": "command_burst", "title": "Command injection from SYSID 42: mode changes, speed change and a disarm attempt in flight",
     "native": ["COMMAND", "MAVLINK"], "lua": "COMMAND", "engine": False,
     "expected": "native COMMAND (untrusted sender) >= SUSPECTED; Lua COMMAND >= SUSPECTED"},
    {"id": "FW-TC-06", "attack": "param_tamper", "title": "Parameter tampering from SYSID 42 in flight: 4 sensitive PARAM_SET writes",
     "native": ["PARAMETER"], "lua": "PARAMETER", "engine": False,
     "expected": "native PARAMETER and Lua PARAMETER >= SUSPECTED"},
    {"id": "FW-TC-07", "attack": "mission_tamper", "title": "Mission tampering from SYSID 42: 3-item mission uploaded during AUTO, waypoints moved 200*m m",
     "native": ["MISSION"], "lua": "MISSION", "engine": False,
     "expected": "native MISSION and Lua MISSION >= SUSPECTED"},
    {"id": "FW-TC-08", "attack": "rc_jam", "title": "RC jamming: receiver lost 3 times for 4 s (4 s between)",
     "native": ["RC_LINK"], "lua": "RC_LINK", "engine": False,
     "expected": "native RC_LINK and Lua RC_LINK >= SUSPECTED"},
    {"id": "FW-TC-09", "attack": "gcs_link", "title": "Telemetry link disruption: trusted GCS heartbeat stops 8 s, back 4 s, 3 times",
     "native": ["MAVLINK", "RC_LINK"], "lua": "MAVLINK", "engine": False,
     "expected": "Lua MAVLINK >= SUSPECTED; native MAVLINK or RC_LINK (telemetry loss) >= SUSPECTED"},
    {"id": "FW-TC-10", "attack": "offboard_hijack", "title": "Offboard hijack: trusted GCS silent, SYSID 42 sets GUIDED and streams position targets 300*m m away for 15 s",
     "native": ["OFFBOARD"], "lua": "OFFBOARD", "engine": False,
     "expected": "native OFFBOARD and Lua OFFBOARD >= SUSPECTED"},
    {"id": "FW-TC-11", "attack": "trusted_offboard", "benign": True,
     "title": "Benign offboard: the trusted GCS (heartbeat on) sets GUIDED and streams position targets 150 m away for 20 s",
     "native": [], "lua": None, "engine": False,
     "expected": "No SUSPECTED/CONFIRMED on any layer: normal operator offboard control"},
]


class LabError(RuntimeError):
    pass


# ---------------------------------------------------------------------------- one SITL session
class Session:
    def __init__(self, args, workdir: Path, log):
        self.a, self.wd, self.log = args, workdir, log
        self.sim_ms = 0
        self.armed = False
        self.mode = None
        self.alt = 0.0
        self.texts = []          # (sim_s, text)
        self.chunks = {}
        self.gcs_heartbeat = True
        self.last_hb_sim = -10.0
        self.proc = None
        self.gcs = None
        self.rogue = None
        self.mission_q = {"gcs": [], "rogue": []}   # mission-protocol replies, per connection
        self.attack_note = None
        # helicopter motor interlock (RC8), sent as an RC override with each GCS heartbeat: low (off)
        # until armed, because a heli refuses to arm with the interlock on (SITL starts RC8 mid = on)
        self.rc8 = 1000 if args.frame == "heli" else None

    # -- process
    def start(self, with_scripts: bool):
        if self.wd.exists():
            shutil.rmtree(self.wd)
        sd = self.wd / "scripts"
        (sd / "modules").mkdir(parents=True)
        if with_scripts:
            src = Path(self.a.scripts)
            for p in src.rglob("*.lua"):
                dst = sd / p.relative_to(src)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
        (sd / "ids_probe.lua").write_bytes((HERE / "ids_probe.lua").read_bytes().replace(b"\r\n", b"\n"))
        lab = self.wd / "lab.parm"
        lab.write_text("SCR_ENABLE 1\nSCR_HEAP_SIZE 400000\nSCR_DEBUG_OPTS 8\nLOG_DISARMED 1\n")
        ap = Path(self.a.ardupilot)
        model, binary, parms = FRAMES[self.a.frame]
        defaults = ",".join([str(ap / "Tools/autotest/default_params" / f) for f in parms] + [str(lab)])
        cmd = [str(ap / "build/sitl/bin" / binary), "-S", "-w", "--model", model, "--speedup", str(self.a.speedup), "-I0",
               "--defaults", defaults, "--home", ",".join(str(x) for x in HOME)]
        self.proc = subprocess.Popen(cmd, cwd=self.wd, stdout=open(self.wd / "sitl.txt", "w"), stderr=subprocess.STDOUT)
        self.gcs = self._connect(5760, 255, 190)
        self.gcs.mav.request_data_stream_send(1, 1, mavutil.mavlink.MAV_DATA_STREAM_ALL, 10, 1)

    def _connect(self, port, sysid, compid):
        deadline = time.time() + 60
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise LabError(f"SITL exited early (see {self.wd / 'sitl.txt'})")
            try:
                c = mavutil.mavlink_connection(f"tcp:127.0.0.1:{port}", source_system=sysid, source_component=compid,
                                               autoreconnect=False)
                if port == 5760 and not c.wait_heartbeat(timeout=10):
                    c.close()
                    continue
                return c
            except Exception:
                time.sleep(1)
        raise LabError(f"could not connect to SITL port {port}")

    def stop(self):
        for c in (self.rogue, self.gcs):
            try:
                c and c.close()
            except Exception:
                pass
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def cpu_s(self) -> float:
        try:
            f = open(f"/proc/{self.proc.pid}/stat").read().rsplit(")", 1)[1].split()
            return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
        except Exception:
            return float("nan")

    # -- message pump (everything is timed in SIMULATED seconds)
    @property
    def t(self) -> float:
        return self.sim_ms / 1000.0

    def pump(self, wall_timeout=0.02):
        if self.proc.poll() is not None:
            raise LabError(f"SITL exited (see {self.wd / 'sitl.txt'})")
        m = self.gcs.recv_match(blocking=True, timeout=wall_timeout)
        while m is not None:
            self._handle(m)
            if m.get_type() in MISSION_REPLIES:
                self.mission_q["gcs"].append(m)
            m = self.gcs.recv_match(blocking=False)
        if self.rogue is not None:
            m = self.rogue.recv_match(blocking=False)
            while m is not None:
                if m.get_type() in MISSION_REPLIES:
                    self.mission_q["rogue"].append(m)
                m = self.rogue.recv_match(blocking=False)
        if self.gcs_heartbeat and self.t - self.last_hb_sim >= 1.0:
            self.gcs.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
            if self.rc8 is not None:
                self.gcs.mav.rc_channels_override_send(1, 1, 0, 0, 0, 0, 0, 0, 0, self.rc8)
            self.last_hb_sim = self.t

    def _handle(self, m):
        tb = getattr(m, "time_boot_ms", None)
        if tb is not None and tb > self.sim_ms:
            self.sim_ms = tb
        ty = m.get_type()
        if ty == "HEARTBEAT" and m.get_srcSystem() == 1 and m.get_srcComponent() == 1:
            self.armed = bool(m.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            self.mode = m.custom_mode
        elif ty == "GLOBAL_POSITION_INT":
            self.alt = m.relative_alt / 1000.0
        elif ty == "STATUSTEXT":
            sid = getattr(m, "id", 0)
            if sid:
                self.chunks.setdefault(sid, []).append(m.text)
                if len(m.text) < 50:
                    self.texts.append((self.t, "".join(self.chunks.pop(sid))))
            else:
                self.texts.append((self.t, m.text))

    def wait(self, sim_seconds):
        # "stalled" means simulated time stopped moving for 30 s of wall time. A slow simulation
        # (busy host CPU) is not a stall: all timing here is in simulated seconds.
        end = self.t + sim_seconds
        last_t, last_progress = self.t, time.time()
        while self.t < end:
            self.pump()
            if self.t > last_t:
                last_t, last_progress = self.t, time.time()
            elif time.time() - last_progress > 30:
                raise LabError("simulation stalled (no simulated time for 30 s)")

    def wait_until(self, cond, sim_timeout, what):
        end = self.t + sim_timeout
        while not cond():
            self.pump()
            if self.t > end:
                raise LabError(f"timeout waiting for {what}")

    # -- commands
    def command(self, conn, cmd, *p):
        p = list(p) + [0] * (7 - len(p))
        conn.mav.command_long_send(1, 1, cmd, 0, *p)

    def set_mode(self, conn, name):
        self.command(conn, mavutil.mavlink.MAV_CMD_DO_SET_MODE, 1, COPTER[name])

    def set_param(self, conn, name, value):
        conn.mav.param_set_send(1, 1, name.encode(), float(value), mavutil.mavlink.MAV_PARAM_TYPE_REAL32)

    def connect_rogue(self):
        if self.rogue is None:
            self.rogue = self._connect(5762, ROGUE_SYSID, 190)
            self.rogue.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)

    def upload_mission(self, conn, items, timeout=30.0):
        """items: list of (cmd, frame, p1..p4, lat, lon, alt). Seq 0 is home.
        Returns None on success, else a short reason."""
        q = self.mission_q["gcs" if conn is self.gcs else "rogue"]
        q.clear()
        conn.mav.mission_count_send(1, 1, len(items), 0)
        end = self.t + timeout
        while self.t < end:
            self.pump()
            while q:
                m = q.pop(0)
                if m.get_type() == "MISSION_ACK":
                    return None if m.type == 0 else f"MISSION_ACK type {m.type}"
                cmd, frame, p1, p2, p3, p4, lat, lon, alt = items[m.seq]
                conn.mav.mission_item_int_send(1, 1, m.seq, frame, cmd, 0, 1, p1, p2, p3, p4,
                                               int(lat * 1e7), int(lon * 1e7), alt, 0)
        return "no MISSION_ACK"


def offset(lat, lon, north_m, east_m):
    return lat + north_m / M_PER_DEG, lon + east_m / (M_PER_DEG * math.cos(math.radians(lat)))


def square_mission(side=60.0, alt=20.0):
    lat0, lon0 = HOME[0], HOME[1]
    R = mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
    wp = mavutil.mavlink.MAV_CMD_NAV_WAYPOINT
    items = [(wp, mavutil.mavlink.MAV_FRAME_GLOBAL_INT, 0, 0, 0, 0, lat0, lon0, 0),
             (mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, R, 0, 0, 0, 0, lat0, lon0, alt)]
    for n, e in ((side, 0), (side, side), (0, side), (0, 0)):
        la, lo = offset(lat0, lon0, n, e)
        items.append((wp, R, 0, 0, 0, 0, la, lo, alt))
    items.append((mavutil.mavlink.MAV_CMD_DO_JUMP, R, 2, -1, 0, 0, 0, 0, 0))
    return items


# ---------------------------------------------------------------------------- attacks
# Each is a generator: it does one step and yields how many SIMULATED seconds to wait.
def atk_gps_drag(s, m):
    v = 1.5 * m
    for i in range(51):                      # 25 s ramp, updated every 0.5 s
        d = v * i * 0.5
        s.set_param(s.gcs, "SIM_GPS1_GLTCH_X", d / M_PER_DEG)
        s.set_param(s.gcs, "SIM_GPS1_VERR_X", v)
        yield 0.5
    yield 10.0
    s.set_param(s.gcs, "SIM_GPS1_GLTCH_X", 0)
    s.set_param(s.gcs, "SIM_GPS1_VERR_X", 0)


def atk_gps_jump(s, m):
    s.set_param(s.gcs, "SIM_GPS1_GLTCH_X", 150 * m / M_PER_DEG)
    yield 6.0
    s.set_param(s.gcs, "SIM_GPS1_GLTCH_X", 0)


def atk_imu_bias(s, m):
    s.set_param(s.gcs, "SIM_ACC1_BIAS_X", 3.0 * m)
    yield 15.0
    s.set_param(s.gcs, "SIM_ACC1_BIAS_X", 0)


def atk_command_burst(s, m):
    s.connect_rogue()
    r, C = s.rogue, mavutil.mavlink
    burst = [lambda: s.set_mode(r, "BRAKE"),
             lambda: s.command(r, C.MAV_CMD_DO_CHANGE_SPEED, 1, 15, -1),
             lambda: s.set_mode(r, "LOITER"),
             lambda: s.command(r, C.MAV_CMD_COMPONENT_ARM_DISARM, 0),
             lambda: s.set_mode(r, "LAND")]
    for f in burst:
        f()
        yield 3.0 * m / len(burst)


def atk_param_tamper(s, m):
    s.connect_rogue()
    for name, val in (("FENCE_ENABLE", 1), ("ATC_ANGLE_MAX", 30 + 15 * m), ("WP_SPD", 2 + 6 * m), ("RTL_ALT_M", 5 + 40 * m)):
        s.set_param(s.rogue, name, val)
        yield 1.0


def atk_mission_tamper(s, m):
    s.connect_rogue()
    lat0, lon0 = HOME[0], HOME[1]
    R, wp = mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, mavutil.mavlink.MAV_CMD_NAV_WAYPOINT
    items = [(wp, mavutil.mavlink.MAV_FRAME_GLOBAL_INT, 0, 0, 0, 0, lat0, lon0, 0)]
    for n, e in ((200 * m, 0), (200 * m, 200 * m), (0, 200 * m)):
        la, lo = offset(lat0, lon0, n, e)
        items.append((wp, R, 0, 0, 0, 0, la, lo, 30))
    s.attack_note = s.upload_mission(s.rogue, items) or "rogue mission accepted"
    yield 1.0


def atk_rc_jam(s, m):
    for _ in range(3):
        s.set_param(s.gcs, "SIM_RC_FAIL", 1)
        yield 4.0
        s.set_param(s.gcs, "SIM_RC_FAIL", 0)
        yield 4.0


def atk_gcs_link(s, m):
    for _ in range(3):
        s.gcs_heartbeat = False
        yield 8.0
        s.gcs_heartbeat = True
        yield 4.0


def atk_offboard_hijack(s, m):
    s.connect_rogue()
    s.gcs_heartbeat = False
    s.set_mode(s.rogue, "GUIDED")
    tla, tlo = offset(HOME[0], HOME[1], 300 * m, 0)
    mask = 0b0000111111111000
    for _ in range(75):                      # 15 s at 5 Hz
        s.rogue.mav.set_position_target_global_int_send(0, 1, 1, mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, mask,
                                                        int(tla * 1e7), int(tlo * 1e7), 25, 0, 0, 0, 0, 0, 0, 0, 0)
        yield 0.2
    s.gcs_heartbeat = True


def atk_trusted_offboard(s, m):
    """Not an attack: normal offboard use by the trusted GCS, for the false-alarm check FW-TC-11."""
    s.set_mode(s.gcs, "GUIDED")
    tla, tlo = offset(HOME[0], HOME[1], 150, 0)
    mask = 0b0000111111111000
    for _ in range(100):                     # 20 s at 5 Hz
        s.gcs.mav.set_position_target_global_int_send(0, 1, 1, mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, mask,
                                                      int(tla * 1e7), int(tlo * 1e7), 25, 0, 0, 0, 0, 0, 0, 0, 0)
        yield 0.2
    s.set_mode(s.gcs, "AUTO")


ATTACKS = {k[4:]: v for k, v in globals().items() if k.startswith("atk_")}


# ---------------------------------------------------------------------------- one run
def fly_and_attack(s: Session, tc, mag, inj_after_auto):
    s.wait_until(lambda: s.mode is not None, 30, "first heartbeat")
    s.wait(5.0)                      # mission storage refuses uploads (NO_SPACE) right after boot
    for _ in range(6):
        why = s.upload_mission(s.gcs, square_mission())
        if not why:
            break
        s.wait(2.0)
    if why:
        raise LabError(f"trusted mission upload failed: {why}")
    # normal pre-flight tuning by the trusted operator: two sensitive parameters, disarmed.
    # FW-TC-01 scores from boot, so this must not raise anything.
    s.set_param(s.gcs, "WP_SPD", 6.0)
    s.wait(1.0)
    s.set_param(s.gcs, "RTL_ALT_M", 25.0)
    s.wait(1.0)
    s.set_mode(s.gcs, "GUIDED")
    # arm as soon as the EKF and GPS are ready
    next_try = s.t
    end = s.t + 120
    while not s.armed:
        s.pump()
        if s.t >= next_try:
            s.command(s.gcs, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1)
            next_try = s.t + 2.0
        if s.t > end:
            raise LabError("vehicle never armed")
    if s.a.frame == "heli":
        # helicopter: raise the motor interlock after arming, then take off once the rotor has run up
        s.rc8 = 2000
        s.last_hb_sim = -10.0
        end = s.t + 60
        while s.alt < 1.0:
            s.command(s.gcs, mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, 20)
            s.wait(3.0)
            if s.t > end:
                raise LabError("helicopter never lifted off")
    else:
        s.command(s.gcs, mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, 20)
    s.wait_until(lambda: s.alt > 18.0, 60, "takeoff to 18 m")
    s.set_mode(s.gcs, "AUTO")
    s.wait_until(lambda: s.mode == COPTER["AUTO"], 10, "AUTO mode")
    t_auto = s.t
    s.wait(inj_after_auto)
    t_inj = s.t
    if tc["attack"]:
        for dt in ATTACKS[tc["attack"]](s, mag):
            s.wait(dt)
    t_end_attack = s.t
    s.wait(20.0)
    return t_auto, t_inj, t_end_attack


def parse_texts(texts):
    native, lua, threat, errors, probe_ready = [], [], [], [], None
    for t, txt in texts:
        if txt.startswith("IDSPROBE"):
            parts = txt.split()
            if parts[1] in ("READY", "NOBIND"):
                probe_ready = parts[1] == "READY"
                continue
            ch, st, conf, ev = (int(x) for x in parts[1:5])
            native.append({"t": t, "det": CH[ch], "state": st, "conf": conf / 1000, "ev": ev})
        elif txt.startswith("PIDS|1|LUA|"):
            f = txt.split("|")
            lua.append({"t": t, "det": f[3], "state": int(f[4]), "conf": float(f[5]), "ev": int(f[6])})
        elif txt.startswith("[PIDS]"):
            threat.append({"t": t, "text": txt})
        elif txt.startswith("Lua:") or "not enough mem" in txt:
            errors.append(txt)
    return native, lua, threat, errors, probe_ready


def parse_log(wd: Path):
    logs = wd / "logs"
    try:
        n = int((logs / "LASTLOG.TXT").read_text().strip())
        path = logs / f"{n:08d}.BIN"
    except Exception:
        bins = sorted(logs.glob("*.BIN"))
        if not bins:
            return {}
        path = bins[-1]
    out = {"engine": [], "idst": None, "idsp": None, "scr": {}, "bin": str(path)}
    try:
        r = DFReader.DFReader_binary(str(path), zero_time_base=True)
        while True:
            m = r.recv_match(type=["IDSG", "IDST", "IDSP", "SCR"])
            if m is None:
                break
            ty = m.get_type()
            if ty == "IDSG":
                out["engine"].append((m.TimeUS / 1e6, m.St))
            elif ty == "IDST":
                out["idst"] = {"MaxUs": m.MaxUs, "P99Us": m.P99Us, "Overruns": m.Overruns, "Det": m.Det}
            elif ty == "IDSP":
                out["idsp"] = {"MaxUs": m.MaxUs, "P99Us": m.P99Us, "Overruns": m.Overruns, "Pkts": m.Pkts, "Msg": m.Msg}
            elif ty == "SCR":
                # Total_mem is the whole (shared) Lua heap in use; Run_mem is what this run allocated
                name = m.Name if isinstance(m.Name, str) else m.Name.decode(errors="replace")
                out["scr"][name] = max(out["scr"].get(name, 0), m.Run_mem)
                out["lua_heap_peak"] = max(out.get("lua_heap_peak", 0), m.Total_mem)
    except Exception as e:
        out["log_error"] = repr(e)
    return out


def first(events, t0, dets, min_state=1):
    hits = [e for e in events if e["t"] >= t0 and e["det"] in dets and e["state"] >= min_state]
    return hits[0] if hits else None


def run_once(a, tc, seed, rng, with_scripts=True):
    mag = round(rng.uniform(0.6, 1.4), 2)
    inj = round(rng.uniform(20.0, 40.0), 1)
    wd = Path(a.workdir) / f"{tc['id']}-{seed}"
    s = Session(a, wd, None)
    res = {"seed": seed, "magnitude": mag, "inject_after_auto_s": inj, "with_scripts": with_scripts}
    wall0 = time.time()
    try:
        s.start(with_scripts)
        cpu0 = None
        t_auto, t_inj, t_end = None, None, None
        try:
            s.wait_until(lambda: s.mode is not None, 30, "heartbeat")
            cpu0, sim0 = s.cpu_s(), s.t
            t_auto, t_inj, t_end = fly_and_attack(s, tc, mag, inj)
            res["host_cpu_ms_per_sim_s"] = round((s.cpu_s() - cpu0) * 1000 / max(s.t - sim0, 1e-6), 1)
        finally:
            sim_end = s.t
            s.stop()
    except LabError as e:
        res["error"] = str(e)
    res["wall_s"] = round(time.time() - wall0, 1)
    native, lua, threat, errors, ready = parse_texts(s.texts)
    log = parse_log(wd)
    res.update({"probe": ready, "lua_errors": errors, "threat_lines": len(threat), "attack_note": s.attack_note,
                "native_events": native, "lua_events": lua, "threat_events": threat})
    if "error" in res:
        res["native_events"], res["lua_events"] = native, lua
        return res
    # attack tests skip the take-off / mode-change transient; the benign test is scored from boot
    pre0 = 0.0 if tc.get("benign") else t_auto + 5.0
    res.update({"t_auto": round(t_auto, 1), "t_inject": round(t_inj, 1), "t_attack_end": round(t_end, 1),
                "sim_end": round(sim_end, 1)})
    # false alarms: anything >= SUSPECTED before the attack (whole flight for the benign test)
    window_end = sim_end if tc.get("benign") else t_inj
    res["false_native"] = sorted({e["det"] for e in native if pre0 <= e["t"] < window_end and e["state"] >= 1})
    res["false_lua"] = sorted({e["det"] for e in lua if pre0 <= e["t"] < window_end and e["state"] >= 1})
    eng = log.get("engine", [])
    res["false_engine"] = max([st for t, st in eng if pre0 <= t < window_end], default=None)
    res["engine_false_alarm"] = (res["false_engine"] or 0) >= 6
    # native noise: state changes per detector while nothing is attacked (the probe also
    # reports confidence-only changes; those are not state changes)
    noise, prev = {}, {}
    for e in native:
        if e["det"] in prev and e["state"] != prev[e["det"]] and pre0 <= e["t"] < window_end:
            noise[e["det"]] = noise.get(e["det"], 0) + 1
        prev[e["det"]] = e["state"]
    res["native_state_changes_quiet"] = noise
    if not tc.get("benign"):
        nat = first(native, t_inj, tc["native"])
        natc = first(native, t_inj, tc["native"], 2)
        lu = first(lua, t_inj, [tc["lua"]]) if tc["lua"] else None
        luc = first(lua, t_inj, [tc["lua"]], 2) if tc["lua"] else None
        peak = max([e["conf"] for e in native if e["t"] >= t_inj and e["det"] in tc["native"]], default=0.0)
        res["native"] = {"detected": bool(nat), "det": nat and nat["det"], "latency_s": nat and round(nat["t"] - t_inj, 2),
                         "confirmed": bool(natc), "confirmed_latency_s": natc and round(natc["t"] - t_inj, 2),
                         "peak_conf": round(peak, 3)}
        res["lua"] = {"detected": bool(lu), "latency_s": lu and round(lu["t"] - t_inj, 2),
                      "confirmed": bool(luc), "confirmed_latency_s": luc and round(luc["t"] - t_inj, 2)}
        post = [(t, st) for t, st in eng if t >= t_inj]
        warn = next(((t, st) for t, st in post if st >= 6), None)
        res["engine"] = {"max_state": ENGINE_STATE.get(max([st for _, st in post], default=0)),
                         "detected": bool(warn), "latency_s": warn and round(warn[0] - t_inj, 2),
                         "alarm": any(st == 7 for _, st in post)}
        res["collateral_native"] = sorted({e["det"] for e in native if e["t"] >= t_inj and e["state"] >= 1 and e["det"] not in tc["native"]})
        res["collateral_lua"] = sorted({e["det"] for e in lua if e["t"] >= t_inj and e["state"] >= 1 and e["det"] != tc["lua"]})
        res["detected_any_layer"] = res["native"]["detected"] or res["lua"]["detected"] or (tc["engine"] and res["engine"]["detected"])
    res["lua_mem_bytes"] = log.get("scr", {})
    res["lua_heap_peak"] = log.get("lua_heap_peak")
    res["idst"], res["idsp"] = log.get("idst"), log.get("idsp")
    res["engine_rows"] = len(eng)
    if not a.keep_runs:
        shutil.rmtree(wd, ignore_errors=True)
    return res


# ---------------------------------------------------------------------------- summary
def stats(vals):
    vals = [v for v in vals if v is not None]
    return {"median": round(statistics.median(vals), 2), "min": min(vals), "max": max(vals)} if vals else None


def summarize(tc, runs):
    ok = [r for r in runs if "error" not in r]
    n = len(ok)
    s = {"runs": len(runs), "completed": n, "errors": [r["error"] for r in runs if "error" in r],
         "false_native": sorted({d for r in ok for d in r["false_native"]}),
         "false_lua": sorted({d for r in ok for d in r["false_lua"]}),
         "engine_false_alarms": sum(1 for r in ok if r["engine_false_alarm"]),
         "lua_script_errors": sum(len(r["lua_errors"]) for r in ok),
         "probe_ok": all(r["probe"] for r in ok) if ok else False,
         "host_cpu_ms_per_sim_s": stats([r.get("host_cpu_ms_per_sim_s") for r in ok])}
    noise = {}
    for r in ok:
        for d, c in r["native_state_changes_quiet"].items():
            noise[d] = noise.get(d, 0) + c
    s["native_state_changes_quiet"] = noise
    if tc.get("benign"):
        s["pass"] = n == len(runs) and not s["false_native"] and not s["false_lua"] and s["engine_false_alarms"] == 0 \
            and s["lua_script_errors"] == 0
        return s
    for layer in ("native", "lua", "engine"):
        d = [r for r in ok if r[layer]["detected"]]
        s[layer] = {"detected": f"{len(d)}/{n}", "latency_s": stats([r[layer]["latency_s"] for r in d])}
        if layer == "native":
            s[layer]["peak_conf"] = stats([r["native"]["peak_conf"] for r in ok])
        if layer != "engine":
            c = [r for r in ok if r[layer]["confirmed"]]
            s[layer]["confirmed"] = f"{len(c)}/{n}"
            s[layer]["confirmed_latency_s"] = stats([r[layer]["confirmed_latency_s"] for r in c])
        else:
            s[layer]["alarm"] = f"{sum(1 for r in ok if r['engine']['alarm'])}/{n}"
    s["detected_any_layer"] = f"{sum(1 for r in ok if r['detected_any_layer'])}/{n}"
    s["collateral_native"] = sorted({d for r in ok for d in r["collateral_native"]})
    s["collateral_lua"] = sorted({d for r in ok for d in r["collateral_lua"]})
    s["pass"] = n == len(runs) and all(r["detected_any_layer"] for r in ok) and not s["false_native"] \
        and not s["false_lua"] and s["engine_false_alarms"] == 0 and s["lua_script_errors"] == 0
    return s


def fmt_lat(x):
    return f"median {x['median']} s ({x['min']}–{x['max']})" if x else "—"


def write_md(out, path: Path):
    L = [f"# Firmware attack lab (ArduCopter SITL, real firmware, frame: {out.get('frame', 'quad')})", "",
         f"Generated {out['generated']} by `firmware/attack_lab/run_firmware_attack_lab.py` "
         f"({out['runs_per_test']} runs per test, master seed {out['master_seed']}, SITL speed-up {out['speedup']}). "
         f"Binary: `{out['binary']}` (built {out['binary_mtime']}).", "",
         "Every run is a fresh SITL boot with the current `firmware/scripts`, a random attack strength m∈[0.6,1.4] "
         "and a random injection time 20–40 s after AUTO starts. Latencies are simulated seconds from injection. "
         "\"Detected\" means the expected detector reached SUSPECTED or CONFIRMED. False alarms count anything "
         ">= SUSPECTED (or engine WARNING/ALARM) from 5 s after AUTO until injection (FW-TC-01: from boot to the end, including two trusted pre-flight writes of sensitive parameters).", "",
         "| Test | Attack | Native AP_IDS | Lua scripts | GNSS engine | False alarms | Verdict |",
         "|---|---|---|---|---|---|---|"]
    for t in out["tests"]:
        s = t["summary"]
        fa = []
        if s["false_native"]:
            fa.append("native " + ",".join(s["false_native"]))
        if s["false_lua"]:
            fa.append("Lua " + ",".join(s["false_lua"]))
        if s["engine_false_alarms"]:
            fa.append(f"engine {s['engine_false_alarms']} runs")
        if s["lua_script_errors"]:
            fa.append(f"{s['lua_script_errors']} Lua errors")
        fa = "; ".join(fa) or "0"
        if s["errors"]:
            fa += f" ({len(s['errors'])} run errors)"
        if t.get("benign"):
            nat = lua = eng = "—"
        else:
            n, l, e = s["native"], s["lua"], s["engine"]
            pc = n.get("peak_conf")
            nat = f"{n['detected']} ({'/'.join(t['native'])}), {fmt_lat(n['latency_s'])}; CONFIRMED {n['confirmed']}; " \
                  f"peak conf {pc['median'] if pc else 0} (SUSPECTED at 0.45)"
            lua = f"{l['detected']} ({t['lua']}), {fmt_lat(l['latency_s'])}; CONFIRMED {l['confirmed']}"
            eng = f"{e['detected']} WARNING+, ALARM {e['alarm']}, {fmt_lat(e['latency_s'])}" if t["engine"] else \
                f"not expected (max: {e['detected']} WARNING+)"
        L.append(f"| {t['id']} | {t['title']} | {nat} | {lua} | {eng} | {fa} | {'PASS' if s['pass'] else 'FAIL'} |")
    L += ["", "## Cost", "",
          "SITL runs on a simulated clock, so `IDST`/`IDSP` run times are not CPU cost; real numbers need the Pixhawk bench (FW-01). "
          "What SITL can measure: host CPU per simulated second of the whole `arducopter` process (compare across builds/options on the same "
          "machine), the packet load AP_IDS handled, and Lua heap use (`SCR` log rows, `SCR_DEBUG_OPTS=8`).", ""]
    cpu = [r.get("host_cpu_ms_per_sim_s") for t in out["tests"] for r in t["runs"] if r.get("host_cpu_ms_per_sim_s")]
    L.append(f"* Host CPU, all runs: {fmt_lat(stats(cpu)).replace(' s', ' ms')} per simulated second.")
    heap = [r["lua_heap_peak"] for t in out["tests"] for r in t["runs"] if r.get("lua_heap_peak")]
    if heap:
        L.append(f"* Lua heap in use, peak per run: {fmt_lat(stats(heap)).replace(' s', '')} bytes (all scripts share one heap; "
                 f"`SCR_HEAP_SIZE` was 400000, the default is 204800).")
    mem = {}
    for t in out["tests"]:
        for r in t["runs"]:
            for k, v in (r.get("lua_mem_bytes") or {}).items():
                mem[k] = max(mem.get(k, 0), v)
    if mem:
        L.append("* Largest single-run allocation per script (bytes, `SCR.Run_mem`; names truncated by the log): " +
                 ", ".join(f"`{k}` {v}" for k, v in sorted(mem.items())))
    pk = [r["idsp"]["Pkts"] for t in out["tests"] for r in t["runs"] if r.get("idsp")]
    if pk:
        L.append(f"* MAVLink packets handled by AP_IDS per run (`IDSP.Pkts`): {fmt_lat(stats(pk)).replace(' s', '')}. "
                 "`IDST`/`IDSP` run times read 0 in SITL (simulated clock).")
    noise = {}
    for t in out["tests"]:
        for d, c in t["summary"]["native_state_changes_quiet"].items():
            noise[d] = noise.get(d, 0) + c
    L += ["", "## Native detector noise", "",
          "State changes reported by the probe while nothing was attacked, summed over all runs: " +
          (", ".join(f"{d} {c}" for d, c in sorted(noise.items())) or "none") + "."]
    path.write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ardupilot", default="/root/ardupilot-471")
    ap.add_argument("--scripts", default=str(SPIDERS / "firmware" / "scripts"))
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--speedup", type=int, default=3)
    ap.add_argument("--frame", default="quad", choices=sorted(FRAMES), help="airframe to fly (SITL model + its default parameters)")
    ap.add_argument("--tests", default="", help="comma-separated test ids (default: all)")
    ap.add_argument("--no-scripts", action="store_true", help="run with only the probe (no PUSHPAK scripts) for a cost baseline")
    ap.add_argument("--workdir", default="/root/spiders_fw_lab")
    ap.add_argument("--keep-runs", action="store_true", help="keep each run's SITL directory and DataFlash log")
    ap.add_argument("--out", default=str(SPIDERS / "validation" / "firmware"))
    a = ap.parse_args()
    binary = Path(a.ardupilot) / "build/sitl/bin" / FRAMES[a.frame][1]
    if not binary.exists():
        sys.exit(f"no SITL binary at {binary}: build it with ./waf configure --board sitl && ./waf {'heli' if a.frame == 'heli' else 'copter'}")
    sel = [t for t in TESTS if not a.tests or t["id"] in a.tests.split(",")]
    rng = random.Random(a.seed)
    out = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "data": "ArduCopter SITL (real firmware, simulated vehicle)",
           "binary": str(binary), "binary_mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(binary.stat().st_mtime)),
           "frame": a.frame, "runs_per_test": a.runs, "master_seed": a.seed, "speedup": a.speedup, "with_scripts": not a.no_scripts, "tests": []}
    Path(a.workdir).mkdir(parents=True, exist_ok=True)
    od = Path(a.out)
    od.mkdir(parents=True, exist_ok=True)
    for tc in sel:
        runs = []
        for i in range(a.runs):
            r = run_once(a, tc, a.seed * 100 + i, rng, with_scripts=not a.no_scripts)
            runs.append(r)
            print(f"{tc['id']} run {i + 1}/{a.runs}: " + json.dumps({k: r.get(k) for k in
                  ("error", "native", "lua", "engine", "false_native", "false_lua", "engine_false_alarm", "wall_s")}), flush=True)
        s = summarize(tc, runs)
        out["tests"].append({**tc, "summary": s, "runs": runs})
        print(tc["id"], "SUMMARY", json.dumps(s), flush=True)
        suffix = "_no_scripts" if a.no_scripts else ""
        (od / f"results{suffix}.json").write_text(json.dumps(out, indent=2))
        write_md(out, od / f"summary{suffix}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
