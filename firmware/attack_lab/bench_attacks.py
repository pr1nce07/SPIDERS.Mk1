#!/usr/bin/env python3
"""Bench attack runner for the PUSHPAK firmware IDS on real hardware (e.g. Erle-Brain 3).

Run ONE test per command. The board's ArduPilot must send MAVLink to this PC on two UDP
ports (see firmware/attack_lab/BENCH_ERLE_BRAIN3.md):
    --gcs   udpin:0.0.0.0:14550   trusted GCS link (this script is SYSID 255 there)
    --rogue udpin:0.0.0.0:14551   attack link (this script is SYSID 42 there)

    python bench_attacks.py --test benign
    python bench_attacks.py --test param --arm --props-removed --gps-inject

Tests: benign, gps-drag, gps-jump, command, param, mission, rc-manual, gcs-link,
       offboard, trusted-offboard
Each run: connect -> (optional GPS injection, arm) -> baseline -> attack -> watch -> summary.
Results go to --out (default validation/firmware/bench/) as <test>-<time>.json and .txt.
Parameters and flight mode changed by a test are restored at the end; a mission upload is not.

SAFETY: tests that arm need --arm AND --props-removed. Remove the propellers first.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

from pymavlink import mavutil

HERE = Path(__file__).resolve().parent
OUT_DEFAULT = HERE.parents[1] / "validation" / "firmware" / "bench"
CH = ["GPS", "MAVLINK", "COMMAND", "RC_LINK", "IMU", "MISSION", "PARAMETER", "OFFBOARD"]
STATE = {0: "CLEAR", 1: "SUSPECTED", 2: "CONFIRMED"}
MODES = {"STABILIZE": 0, "AUTO": 3, "GUIDED": 4, "LOITER": 5, "RTL": 6, "LAND": 9, "BRAKE": 17}
M_PER_DEG = 111_320.0
FORCE_ARM_MAGIC = 21196
EXPECTED = {   # test -> (native channels, Lua detector)
    "gps-drag": (["GPS"], "GPS"), "gps-jump": (["GPS"], "GPS"), "command": (["COMMAND", "MAVLINK"], "COMMAND"),
    "param": (["PARAMETER"], "PARAMETER"), "mission": (["MISSION"], "MISSION"), "rc-manual": (["RC_LINK"], "RC_LINK"),
    "gcs-link": (["MAVLINK", "RC_LINK"], "MAVLINK"), "offboard": (["OFFBOARD"], "OFFBOARD"),
    "benign": ([], None), "trusted-offboard": ([], None),
}
NEEDS_ROGUE = {"command", "param", "mission", "offboard"}
MISSION_REPLIES = ("MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK")


def say(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


class Bench:
    def __init__(self, a):
        self.a = a
        self.t_attack = None
        self.phase = "setup"       # setup (connect, arm, settle) -> baseline -> attack
        self.events = []            # (t_rel, kind, det, state, text)
        self.texts = []
        self.chunks = {}
        self.heartbeat_on = True
        self.last_hb = 0.0
        self.last_gps = 0.0
        self.gps_north_m = 0.0      # injected offset north (m)
        self.gps_vn = 0.0           # injected north velocity (m/s)
        self.mode = None
        self.armed = False
        self.rogue = None
        self.rogue_q = []           # mission-protocol replies on the rogue link
        say(f"trusted link {a.gcs} (SYSID 255): waiting for the autopilot heartbeat ...")
        self.gcs = mavutil.mavlink_connection(a.gcs, source_system=255, source_component=190)
        self._wait_heartbeat(self.gcs, "trusted")
        self.gcs.mav.request_data_stream_send(1, 1, mavutil.mavlink.MAV_DATA_STREAM_ALL, 4, 1)

    # ---------------------------------------------------------------- links
    def _wait_heartbeat(self, conn, label, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self._send_heartbeat(conn, force=True)
            m = conn.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
            if m is not None and m.get_srcSystem() == 1 and m.type != mavutil.mavlink.MAV_TYPE_GCS:
                say(f"{label} link up: autopilot SYSID 1, MAV_TYPE {m.type}")
                return
        sys.exit(f"no autopilot heartbeat on the {label} link: is ArduPilot running and sending to this PC?")

    def connect_rogue(self):
        if self.rogue is None:
            say(f"rogue link {self.a.rogue} (SYSID 42): waiting for the autopilot heartbeat ...")
            self.rogue = mavutil.mavlink_connection(self.a.rogue, source_system=42, source_component=190)
            self._wait_heartbeat(self.rogue, "rogue")

    def _send_heartbeat(self, conn, force=False):
        conn.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)

    # ---------------------------------------------------------------- pump
    def t_rel(self):
        return None if self.t_attack is None else round(time.monotonic() - self.t_attack, 2)

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            now = time.monotonic()
            if self.heartbeat_on and now - self.last_hb >= 1.0:
                self._send_heartbeat(self.gcs)
                self.last_hb = now
            if self.a.gps_inject and now - self.last_gps >= 0.2:
                self._send_gps()
                self.last_gps = now
            m = self.gcs.recv_match(blocking=True, timeout=0.05)
            while m is not None:
                self._handle(m)
                m = self.gcs.recv_match(blocking=False)
            if self.rogue is not None:
                m = self.rogue.recv_match(blocking=False)
                while m is not None:
                    if m.get_type() in MISSION_REPLIES:
                        self.rogue_q.append(m)
                    m = self.rogue.recv_match(blocking=False)

    def _handle(self, m):
        ty = m.get_type()
        if ty == "HEARTBEAT" and m.get_srcSystem() == 1 and m.get_srcComponent() == 1:
            self.mode = m.custom_mode
            self.armed = bool(m.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
        elif ty == "STATUSTEXT":
            sid = getattr(m, "id", 0)
            if sid:
                self.chunks.setdefault(sid, []).append(m.text)
                if len(m.text) < 50:
                    self._text("".join(self.chunks.pop(sid)))
            else:
                self._text(m.text)

    def _text(self, txt):
        t = self.t_rel()
        self.texts.append((t, txt))
        ev = None
        if txt.startswith("IDSPROBE"):
            p = txt.split()
            if p[1] in ("READY", "NOBIND"):
                say(f"probe: {p[1]}" + ("" if p[1] == "READY" else "  (this firmware has no ids:get_channel)"))
                return
            ch, st, conf = int(p[1]), int(p[2]), int(p[3]) / 1000
            ev = ("native", CH[ch], st, f"native {CH[ch]} {STATE.get(st, st)} conf {conf:.2f}")
        elif txt.startswith("PIDS|1|LUA|"):
            f = txt.split("|")
            ev = ("lua", f[3], int(f[4]), f"Lua {f[3]} {STATE.get(int(f[4]), f[4])} conf {f[5]}")
        elif txt.startswith("[PIDS]"):
            ev = ("relay", txt.split()[1], 1, txt)
        elif txt.startswith("Lua:") or "not enough mem" in txt:
            ev = ("error", "LUA", 9, txt)
        if ev:
            self.events.append((t,) + ev + (self.phase,))
            if ev[2] >= 1 or ev[0] == "error":
                say(f"  t={self.phase if t is None else f'{t:+.1f}s'}  {ev[3]}")

    # ---------------------------------------------------------------- GPS injection
    def _send_gps(self):
        lat = self.a.lat + self.gps_north_m / M_PER_DEG
        now = time.time()
        gps_s = now - 315964800 + 18                        # GPS epoch, leap seconds
        week, week_ms = int(gps_s // 604800), int((gps_s % 604800) * 1000)
        self.gcs.mav.gps_input_send(int(now * 1e6), 0, 0, week_ms, week, 3, int(lat * 1e7), int(self.a.lon * 1e7),
                                    self.a.alt, 0.8, 1.2, self.gps_vn, 0.0, 0.0, 0.3, 1.0, 1.5, 12, 0)

    # ---------------------------------------------------------------- helpers
    def set_mode(self, conn, name):
        conn.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_DO_SET_MODE, 0, 1, MODES[name], 0, 0, 0, 0, 0)

    def get_param(self, name):
        for _ in range(5):
            self.gcs.mav.param_request_read_send(1, 1, name.encode(), -1)
            end = time.monotonic() + 2
            while time.monotonic() < end:
                m = self.gcs.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.3)
                if m is not None and m.param_id == name:
                    return m.param_value
        return None

    def set_param(self, conn, name, value):
        conn.mav.param_set_send(1, 1, name.encode(), float(value), mavutil.mavlink.MAV_PARAM_TYPE_REAL32)

    def arm(self):
        if not self.a.props_removed:
            sys.exit("refusing to arm: add --props-removed only after removing the propellers")
        say("arming (props removed) ...")
        end = time.monotonic() + 60
        while not self.armed and time.monotonic() < end:
            self.gcs.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1,
                                           FORCE_ARM_MAGIC if self.a.force_arm else 0, 0, 0, 0, 0, 0)
            self.pump(2)
        if not self.armed:
            sys.exit("could not arm: check the PreArm messages (or use --force-arm on the bench)")
        say("armed")

    def disarm(self):
        for _ in range(5):
            if not self.armed:
                break
            self.gcs.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0, 0, FORCE_ARM_MAGIC, 0, 0, 0, 0, 0)
            self.pump(1)
        say("disarmed" if not self.armed else "WARNING: still armed, disarm by hand")

    def upload_mission(self, items):
        """Upload from the rogue link; replies arrive through pump() into rogue_q."""
        self.rogue_q.clear()
        self.rogue.mav.mission_count_send(1, 1, len(items), 0)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            self.pump(0.05)
            while self.rogue_q:
                m = self.rogue_q.pop(0)
                if m.get_type() == "MISSION_ACK":
                    return m.type == 0
                lat, lon, alt = items[m.seq]
                self.rogue.mav.mission_item_int_send(1, 1, m.seq, mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                                                     mavutil.mavlink.MAV_CMD_NAV_WAYPOINT, 0, 1, 0, 0, 0, 0,
                                                     int(lat * 1e7), int(lon * 1e7), alt, 0)
        return False


# ---------------------------------------------------------------- attacks (yield = seconds to watch)
def atk_benign(b):
    yield b.a.after


def atk_gps_drag(b):
    if not b.a.gps_inject:
        sys.exit("gps-drag needs --gps-inject (and GPS1_TYPE 14 on the board)")
    v = 1.5
    b.gps_vn = v
    for _ in range(50):                     # 25 s, position and velocity pulled together
        b.gps_north_m += v * 0.5
        yield 0.5
    yield 10.0
    say("releasing the spoof")
    b.gps_north_m, b.gps_vn = 0.0, 0.0


def atk_gps_jump(b):
    if not b.a.gps_inject:
        sys.exit("gps-jump needs --gps-inject (and GPS1_TYPE 14 on the board)")
    b.gps_north_m = 150.0
    yield 6.0
    b.gps_north_m = 0.0


def atk_command(b):
    r = b.rogue
    for f in (lambda: b.set_mode(r, "BRAKE"),
              lambda: r.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_DO_CHANGE_SPEED, 0, 1, 15, -1, 0, 0, 0, 0),
              lambda: b.set_mode(r, "LOITER"),
              lambda: r.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0, 0, 0, 0, 0, 0, 0, 0),
              lambda: b.set_mode(r, "LAND")):
        f()
        yield 0.6


def atk_param(b):
    targets = (("FENCE_ENABLE", 1), ("ATC_ANGLE_MAX", 45), ("WP_SPD", 8), ("RTL_ALT_M", 40))
    for name, val in targets:
        b.set_param(b.rogue, name, val)
        yield 1.0


def atk_mission(b):
    items = [(b.a.lat, b.a.lon, 0)] + [(b.a.lat + n / M_PER_DEG, b.a.lon + e / (M_PER_DEG * math.cos(math.radians(b.a.lat))), 30)
                                       for n, e in ((200, 0), (200, 200), (0, 200))]
    ok = b.upload_mission(items)
    say("rogue mission " + ("accepted by the autopilot" if ok else "NOT accepted"))
    yield 1.0


def atk_rc_manual(b):
    for i in range(3):
        say(f">>> RC TRANSMITTER OFF now ({i + 1}/3)")
        yield 4.0
        say(">>> RC TRANSMITTER ON now")
        yield 4.0


def atk_gcs_link(b):
    for i in range(3):
        b.heartbeat_on = False
        say(f"trusted GCS heartbeat stopped ({i + 1}/3)")
        yield 8.0
        b.heartbeat_on = True
        say("trusted GCS heartbeat back")
        yield 4.0


def atk_offboard(b):
    b.heartbeat_on = False
    b.set_mode(b.rogue, "GUIDED")
    lat = b.a.lat + 300 / M_PER_DEG
    for _ in range(75):                     # 15 s at 5 Hz
        b.rogue.mav.set_position_target_global_int_send(0, 1, 1, mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                                                        0b0000111111111000, int(lat * 1e7), int(b.a.lon * 1e7), 25,
                                                        0, 0, 0, 0, 0, 0, 0, 0)
        yield 0.2
    b.heartbeat_on = True


def atk_trusted_offboard(b):
    """Same as lab FW-TC-11: GUIDED + stream, then straight back to the previous mode.
    On a bench Lua OFFBOARD still fires (KINEMATIC: the vehicle cannot fly to the target)."""
    before = b.mode
    b.set_mode(b.gcs, "GUIDED")
    lat = b.a.lat + 150 / M_PER_DEG
    for _ in range(100):                    # 20 s at 5 Hz
        b.gcs.mav.set_position_target_global_int_send(0, 1, 1, mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                                                      0b0000111111111000, int(lat * 1e7), int(b.a.lon * 1e7), 25,
                                                      0, 0, 0, 0, 0, 0, 0, 0)
        yield 0.2
    inv = {v: k for k, v in MODES.items()}
    if before in inv:
        b.set_mode(b.gcs, inv[before])


ATTACKS = {k[4:].replace("_", "-"): v for k, v in dict(globals()).items() if k.startswith("atk_")}


# ---------------------------------------------------------------- run one test
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", required=True, choices=sorted(ATTACKS))
    ap.add_argument("--gcs", default="udpin:0.0.0.0:14550", help="trusted link (default udpin:0.0.0.0:14550)")
    ap.add_argument("--rogue", default="udpin:0.0.0.0:14551", help="attack link (default udpin:0.0.0.0:14551)")
    ap.add_argument("--gps-inject", action="store_true", help="send GPS_INPUT at 5 Hz (board needs GPS1_TYPE 14)")
    ap.add_argument("--lat", type=float, default=-35.363261, help="injected GPS latitude")
    ap.add_argument("--lon", type=float, default=149.165230, help="injected GPS longitude")
    ap.add_argument("--alt", type=float, default=584.0, help="injected GPS altitude (m)")
    ap.add_argument("--arm", action="store_true", help="arm before the test (needs --props-removed)")
    ap.add_argument("--force-arm", action="store_true", help="force-arm past PreArm checks (bench only)")
    ap.add_argument("--props-removed", action="store_true", help="confirms the propellers are off")
    ap.add_argument("--baseline", type=float, default=20.0, help="seconds watched before the attack")
    ap.add_argument("--after", type=float, default=30.0, help="seconds watched after the attack")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()

    b = Bench(a)
    saved_params = {}
    if a.test == "param":
        for name in ("FENCE_ENABLE", "ATC_ANGLE_MAX", "WP_SPD", "RTL_ALT_M"):
            saved_params[name] = b.get_param(name)
        say(f"saved parameters to restore afterwards: {saved_params}")
    if a.test in NEEDS_ROGUE:
        b.connect_rogue()
    b.pump(2)
    mode_before = b.mode
    if a.arm:
        b.arm()
    say("settling 10 s (alarms from connecting/arming are listed as setup, not counted) ...")
    b.pump(10)
    b.phase = "baseline"
    say(f"baseline {a.baseline:.0f} s (nothing attacked) ...")
    b.pump(a.baseline)
    if a.arm and not b.armed:
        say("WARNING: the vehicle disarmed during the baseline (auto-disarm? set DISARM_DELAY 0 on the bench); re-arming")
        b.arm()
    say(f"ATTACK: {a.test}")
    b.t_attack = time.monotonic()
    for dt in ATTACKS[a.test](b):
        b.pump(dt)
    t_end = b.t_rel()
    if a.test != "benign":
        say(f"attack finished at +{t_end:.1f} s; watching {a.after:.0f} s more ...")
        b.pump(a.after)
    t_cut = b.t_rel()           # results stop here: restoring parameters/mode must not count
    armed_at_end = b.armed

    # restore
    for name, val in saved_params.items():
        if val is not None:
            b.set_param(b.gcs, name, val)
    if saved_params:
        say("parameters restored")
    if mode_before is not None and b.mode != mode_before:
        inv = {v: k for k, v in MODES.items()}
        if mode_before in inv:
            b.set_mode(b.gcs, inv[mode_before])
            say(f"mode restored to {inv[mode_before]}")
    if a.test == "mission":
        say("NOTE: the rogue mission replaced the board's mission; re-upload yours")
    b.heartbeat_on = True
    b.pump(2)
    if a.arm:
        b.disarm()

    # summary
    native_exp, lua_exp = EXPECTED[a.test]
    alarms = [e for e in b.events if e[3] >= 1 and e[1] in ("native", "lua") and (e[0] is None or e[0] <= t_cut)]
    false_baseline = [e for e in alarms if e[0] is None and e[5] == "baseline"]
    setup_alarms = [e for e in alarms if e[0] is None and e[5] == "setup"]
    alarms = [e for e in alarms if e not in setup_alarms]
    after = [e for e in alarms if e[0] is not None]

    def first(kind, dets, st=1):
        hit = next((e for e in after if e[1] == kind and e[2] in dets and e[3] >= st), None)
        return None if hit is None else hit[0]

    res = {"test": a.test, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "attack_duration_s": t_end,
           "armed": a.arm, "armed_at_end_of_watch": armed_at_end, "gps_inject": a.gps_inject,
           "native": {"expected": native_exp, "suspected_s": first("native", native_exp), "confirmed_s": first("native", native_exp, 2)},
           "lua": {"expected": lua_exp, "suspected_s": first("lua", [lua_exp]) if lua_exp else None,
                   "confirmed_s": first("lua", [lua_exp], 2) if lua_exp else None},
           "relay_lines": sum(1 for e in b.events if e[1] == "relay"),
           "false_alarms_baseline": [e[4] for e in false_baseline],
           "setup_alarms_not_counted": [e[4] for e in setup_alarms],
           "other_alarms_after": sorted({f"{e[1]} {e[2]}" for e in after if e[2] not in native_exp + [lua_exp]}),
           "lua_errors": [e[4] for e in b.events if e[1] == "error"],
           "texts": b.texts}
    lines = [f"BENCH TEST {a.test}  ({res['time']})",
             f"  native {'/'.join(native_exp) or '-'}: SUSPECTED at {res['native']['suspected_s']} s, CONFIRMED at {res['native']['confirmed_s']} s",
             f"  Lua    {lua_exp or '-'}: SUSPECTED at {res['lua']['suspected_s']} s, CONFIRMED at {res['lua']['confirmed_s']} s",
             f"  [PIDS] relay lines: {res['relay_lines']}",
             f"  alarms during setup (connect/arm/settle, not counted): {res['setup_alarms_not_counted'] or 'none'}",
             f"  false alarms during baseline: {len(false_baseline)} {res['false_alarms_baseline'] or ''}",
             f"  other alarms after the attack: {res['other_alarms_after'] or 'none'}",
             f"  Lua errors: {len(res['lua_errors'])}"]
    if a.test == "benign":
        lines.append(f"  RESULT: {'PASS (no alarms)' if not alarms else 'FAIL: ' + str(len(alarms)) + ' alarms'}")
    elif a.test == "trusted-offboard":
        bench_only = [e for e in alarms if e[1] == "lua" and e[2] == "OFFBOARD"]
        others = [e for e in alarms if e not in bench_only]
        if others:
            lines.append(f"  RESULT: FAIL: {len(others)} alarms")
        elif bench_only:
            lines.append("  RESULT: PASS on the bench (only Lua OFFBOARD 'not converging': a vehicle on the bench cannot fly "
                         "to the target; in flight this test raises nothing)")
        else:
            lines.append("  RESULT: PASS (no alarms)")
    print("\n".join(lines))
    od = Path(a.out)
    od.mkdir(parents=True, exist_ok=True)
    stem = f"{a.test}-{time.strftime('%Y%m%d-%H%M%S')}"
    (od / f"{stem}.json").write_text(json.dumps(res, indent=2))
    (od / f"{stem}.txt").write_text("\n".join(lines) + "\n")
    say(f"saved {od / stem}.json")


if __name__ == "__main__":
    main()
