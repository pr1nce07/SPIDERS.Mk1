"""Flight-mode names must follow the vehicle type, not always ArduCopter's table.

custom_mode numbers mean different modes per vehicle: 10 is AUTO on Plane and Rover but
OF_LOITER on Copter; 3 is AUTO on Copter but TRAINING on Plane.
Detectors key on names such as AUTO and GUIDED, so a wrong table mislabels modes and
misleads the mission/offboard/flight-mode checks.
"""
from pathlib import Path

import pytest

from app.ids.base import AnalysisContext
from app.mavlink.normalizer import VehicleState
from app.models.events import TelemetryEvent
from app.sources.files import iter_dataflash

# MAV_TYPE, MAV_AUTOPILOT
QUADROTOR, FIXED_WING, GROUND_ROVER, SUBMARINE, GENERIC = 2, 1, 10, 12, 0
AP_ARDUPILOT, AP_PX4 = 3, 12


class _Cfg:
    def get(self, key, default=None):
        return default


def _heartbeat(mav_type, custom_mode, autopilot=AP_ARDUPILOT, base_mode=0x81):
    return TelemetryEvent(idx=0, t=1.0, mono_ns=0, source="LIVE", link="t", sysid=1, compid=1, msg_id=0,
                          msg_name="HEARTBEAT", sequence=0,
                          fields={"type": mav_type, "autopilot": autopilot, "base_mode": base_mode,
                                  "custom_mode": custom_mode, "system_status": 4, "mavlink_version": 3})


def _mode(mav_type, custom_mode, **kw):
    ctx = AnalysisContext(registry=None, config=None)
    vs = VehicleState(ctx, _Cfg())
    vs.update(_heartbeat(mav_type, custom_mode, **kw))
    return ctx.mode


@pytest.mark.parametrize("mav_type,custom_mode,name", [
    (QUADROTOR, 3, "AUTO"), (QUADROTOR, 4, "GUIDED"), (QUADROTOR, 6, "RTL"),
    (FIXED_WING, 10, "AUTO"), (FIXED_WING, 15, "GUIDED"), (FIXED_WING, 11, "RTL"), (FIXED_WING, 3, "TRAINING"),
    (GROUND_ROVER, 10, "AUTO"), (GROUND_ROVER, 15, "GUIDED"), (GROUND_ROVER, 4, "HOLD"),
    (SUBMARINE, 3, "AUTO"), (SUBMARINE, 19, "MANUAL"),
])
def test_ardupilot_mode_names_follow_vehicle_type(mav_type, custom_mode, name):
    assert _mode(mav_type, custom_mode) == name


def test_unknown_vehicle_type_is_not_guessed_as_copter():
    assert _mode(GENERIC, 3) == "MODE_3"


def test_px4_modes_use_px4_decoding():
    # PX4 custom_mode: main mode in bits 16-23, sub mode in bits 24-31; AUTO(4)/MISSION(4)
    assert _mode(QUADROTOR, (4 << 16) | (4 << 24), autopilot=AP_PX4) == "MISSION"


def _df_text_log(tmp_path: Path, firmware: str, mode_num: int) -> Path:
    p = tmp_path / "log.log"
    p.write_text("\n".join([
        "FMT, 128, 89, FMT, BBnNZ, Type,Length,Name,Format,Columns",
        "FMT, 129, 75, MSG, QZ, TimeUS,Message",
        "FMT, 130, 14, MODE, QMBB, TimeUS,Mode,ModeNum,Rsn",
        f"MSG, 1000, {firmware} V4.7.1 (dbe79216)",
        f"MODE, 2000, {mode_num}, {mode_num}, 1",
    ]) + "\n")
    return p


@pytest.mark.parametrize("firmware,mode_num,name", [
    ("ArduPlane", 10, "AUTO"), ("ArduPlane", 3, "TRAINING"),
    ("ArduCopter", 3, "AUTO"), ("ArduRover", 4, "HOLD"),
])
def test_dataflash_mode_names_follow_firmware(tmp_path, firmware, mode_num, name):
    modes = [i.data["fields"]["mode"] for i in iter_dataflash(_df_text_log(tmp_path, firmware, mode_num))
             if isinstance(i.data, dict) and i.data.get("msg_name") == "DF_MODE"]
    assert modes == [name]
