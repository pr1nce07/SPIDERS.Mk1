"""Normal field conditions must stay quiet, and the same checks must still fire on the real fault.

Derived from LIVE-20261212-045245-656f (normal flight) and LIVE-20261210-133953-6c69 (stationary bench, indoors)."""
from pathlib import Path

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mav

from app.config import PROJECT_ROOT, Config
from app.core.errors import ErrorRegistry
from app.core.pipeline import Pipeline
from app.ids.builtin_rules import BUILTIN_RULES
from app.ids.correlation import IncidentIdAllocator
from app.ids.rules import compile_rule
from app.mavlink.registry import DialectRegistry
from app.mavlink.decoder import tlog_record
from app.sources.files import SourceItem, detect_format, iter_tlog_file, open_source

CFG, REG = Config.load(), DialectRegistry()


class Link:
    """One vehicle (SYSID 1) on one link; heartbeats are sent automatically at 1 Hz."""

    def __init__(self, armed):
        self.m = mav.MAVLink(None, srcSystem=1, srcComponent=1)
        self.p = Pipeline(session_id="T", kind="test", source_desc="field", config=CFG, registry=REG, errors=ErrorRegistry(),
                          capabilities={}, allocator=IncidentIdAllocator())
        self.p.set_rules([compile_rule(dict(r, version=1), REG, list(self.p.engine.detectors)) for r in BUILTIN_RULES])
        self.armed, self.t, self.next_hb = armed, 0.0, 0.0

    def send(self, t, *msgs):
        self.t = t
        while self.next_hb <= t:
            self.next_hb += 1.0
            msgs = (mav.MAVLink_heartbeat_message(2, 3, 81 | (128 if self.armed else 0), 0, 4, 3), *msgs)
        for x in msgs:
            self.p.handle_item(SourceItem("frame", 1.7e9 + t, bytes(x.pack(self.m)), link="test", source="LIVE"))
            self.m.seq = (self.m.seq + 1) % 256

    def titles(self, detector):
        return [a["title"] for a in self.p.alerts.values() if a["detector"] == detector]


def text(s):
    return mav.MAVLink_statustext_message(6, s.encode(), 0, 0)


def gps(lat, sats, hdop, vel=0):
    return mav.MAVLink_gps_raw_int_message(0, 3, int(lat * 1e7), 726600000, 100000, int(hdop * 100), 100, int(vel * 100), 0, sats)


def ekf(lat):
    return mav.MAVLink_global_position_int_message(0, int(lat * 1e7), 726600000, 100000, 0, 0, 0, 0, 0)


def wandering_fix(link, sats, hdop, start=0):
    for i in range(60):
        lat = 23.2 + (0.002 if i % 10 == 9 else 0)   # 220 m jump and back
        link.send(start + i * 0.5, ekf(23.2), gps(lat, sats, hdop, vel=15))


def test_indoor_bench_fix_is_not_a_gps_attack():
    link = Link(armed=False)
    wandering_fix(link, sats=4, hdop=14)
    assert link.titles("GPS_INTEGRITY") == [] and not link.p.correlator.incidents


@pytest.mark.parametrize("armed,sats,hdop", [(False, 16, 0.8), (True, 4, 14), (True, 16, 0.8)])
def test_same_fix_is_reported_when_armed_or_when_quality_is_good(armed, sats, hdop):
    link = Link(armed)
    wandering_fix(link, sats, hdop)
    assert "GPS position jump" in link.titles("GPS_INTEGRITY")


def imu_pair(link, skew_s, diverged, n=40):
    """Vehicle rotating hard: the rate changes sign between the two sampling instants when they are skewed."""
    for i in range(n):
        t = 1 + i * 0.5
        rate = 800 if i % 2 else -800
        second = (-rate if skew_s else rate) + (600 if diverged else 0)
        link.send(t, mav.MAVLink_raw_imu_message(int(t * 1e6), 0, 0, -1000, rate, 0, 0, 0, 0, 0))
        link.send(t + skew_s, mav.MAVLink_scaled_imu2_message(int((t + skew_s) * 1000), 0, 0, -1000, second, 0, 0, 0, 0, 0))


def test_imu_samples_from_different_instants_are_not_compared():
    link = Link(armed=True)
    imu_pair(link, skew_s=0.25, diverged=False)
    assert link.titles("IMU_CONSISTENCY") == []


def test_simultaneous_imu_divergence_is_reported():
    link = Link(armed=True)
    imu_pair(link, skew_s=0.0, diverged=True)
    assert link.titles("IMU_CONSISTENCY")


def battery(v):
    return mav.MAVLink_sys_status_message(0, 0, 0, 0, int(v * 1000), 500, 80, 0, 0, 0, 0, 0, 0)


def test_missing_battery_monitor_is_quiet_but_a_lost_one_is_not():
    link = Link(armed=True)
    for i in range(60):
        link.send(i * 0.5, battery(0.176))
    assert link.titles("BATTERY") == []
    for i in range(60, 70):
        link.send(i * 0.5, battery(15.2))
    for i in range(70, 80):
        link.send(i * 0.5, battery(0.176))
    assert "Implausible battery voltage while armed" in link.titles("BATTERY")


def test_lua_gcs_silence_is_context_but_intermittent_loss_is_not():
    link = Link(armed=True)
    link.send(2, text("PIDS|1|LUA|MAVLINK|1|0.700|1536|86.91|0"))      # RATE|CONTEXT: GCS silent
    assert link.titles("PUSHPAK_FC") == [] and not link.p.correlator.incidents
    link.send(4, text("PIDS|1|LUA|MAVLINK|1|0.850|1792|5.00|0"))       # + SEQUENCE: repeated losses
    assert link.titles("PUSHPAK_FC") == ["Lua MAVLINK SUSPECTED"] and link.p.correlator.incidents


@pytest.mark.parametrize("message", ["Crash: Disarming: AngErr=72>30, Accel=0.2<3.0", "Crash detected"])
def test_crash_raises_one_critical_alert_and_no_incident(message):
    link = Link(armed=True)
    link.send(2, text(message), text(message))
    alerts = [(a["title"], a["severity"]) for a in link.p.alerts.values()]
    assert alerts == [("CRASH detected by the autopilot", "CRITICAL")] and not link.p.correlator.incidents
    link = Link(armed=True)
    link.send(2, text("PreArm: crash check disabled"))
    assert not link.p.alerts


def test_capture_starting_mid_frame_is_recognised(tmp_path):
    m = mav.MAVLink(None, srcSystem=1, srcComponent=1)
    frames = [bytes(mav.MAVLink_heartbeat_message(2, 3, 81, 0, 4, 3).pack(m)) for _ in range(5)]
    f = tmp_path / "live.tlog"
    f.write_bytes(tlog_record(1.7e9, frames[0][6:]) + b"".join(tlog_record(1.7e9 + i, x) for i, x in enumerate(frames)))
    assert detect_format(f) == "tlog" and len(list(open_source(f))) >= 5
    f.write_bytes(tlog_record(1.7e9, b"not mavlink " * 50))
    assert detect_format(f) != "tlog"


def test_crash_check_disarm_is_an_alert_but_unexplained_disarm_is_an_incident():
    disarm = text("PIDS|1|LUA|COMMAND|1|0.550|2560|0.00|0")
    link = Link(armed=True)
    link.send(2, text("Crash: Disarming: AngErr=72>30, Accel=0.2<3.0"), disarm)
    assert link.titles("PUSHPAK_FC") == [] and link.titles("FLIGHT_MODE") and not link.p.correlator.incidents
    link = Link(armed=True)
    link.send(2, disarm)
    assert link.titles("PUSHPAK_FC") == ["Lua COMMAND SUSPECTED"] and link.p.correlator.incidents


def statustext_rate(burst):
    link = Link(armed=False)
    for s in range(90):
        link.send(s + 0.5, *[text(f"line {i}") for i in range(burst if s == 80 else 1)])
    return link.titles("MAVLINK_RATE")


def test_bridge_announcement_is_not_a_burst_but_a_flood_is():
    assert "Message burst" not in statustext_rate(8)
    assert "Message burst" in statustext_rate(40)


def test_link_silence_is_reported_once_not_per_message():
    link = Link(armed=False)
    for i in range(120):
        link.send(i * 0.5, battery(15.2), ekf(23.2))
    link.next_hb = 100.0                                 # everything stops for 40 s
    other = mav.MAVLink(None, srcSystem=255, srcComponent=190)
    for s in range(60, 100):                             # another sender keeps the clock running
        hb = mav.MAVLink_heartbeat_message(6, 8, 0, 0, 0, 3)
        link.p.handle_item(SourceItem("frame", 1.7e9 + s, bytes(hb.pack(other)), link="test", source="LIVE"))
    for i in range(200, 240):
        link.send(i * 0.5, battery(15.2), ekf(23.2))
    assert "Heartbeat loss" in link.titles("HEARTBEAT")
    assert "Message rate drop" not in link.titles("MAVLINK_RATE")
    assert "Out-of-order MAVLink frame" not in link.titles("MAVLINK_SEQUENCE")


@pytest.mark.parametrize("capture,max_alerts", [("LIVE-20261212-045245-656f", 1), ("LIVE-20261210-133953-6c69", 8)])
def test_recorded_baselines_open_no_incident(capture, max_alerts):
    path = Path(PROJECT_ROOT) / "data" / "captures" / f"{capture}.tlog"
    if not path.exists():
        pytest.skip("capture not shipped with this checkout")
    p = Link(armed=False).p
    for item in iter_tlog_file(path):
        p.handle_item(item)
    assert not p.correlator.incidents
    assert len(p.alerts) <= max_alerts, [a["title"] for a in p.alerts.values()]
