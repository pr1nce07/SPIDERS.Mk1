"""Bounded ArduPilot stream subscriptions for explicitly selected serial links."""
from pymavlink.dialects.v20 import ardupilotmega as mav


def ports():
    from serial.tools import list_ports
    return [{"device": p.device, "description": p.description or ""}
            for p in sorted(list_ports.comports())]


class Subscription:
    def __init__(self, port, target=None):
        self.rx = mav.MAVLink(None)
        self.rx.robust_parsing = True
        self.tx = mav.MAVLink(port, srcSystem=255, srcComponent=190)
        self.target = target
        self.seen = set()
        self.attempts = 0
        self.next_at = 0

    def feed(self, data, now):
        if self.attempts >= 3:
            return
        for msg in self.rx.parse_buffer(data) or ():
            if msg.get_type() == "BAD_DATA":
                continue
            if msg.get_signed() or (msg.get_msgbuf()[0] == 253 and msg.get_msgbuf()[2] & 1):
                self.attempts = 3
                return
            sid = msg.get_srcSystem()
            if not 0 < sid < 255 or msg.get_srcComponent() != 1 or self.target not in (None, sid):
                continue
            if msg.get_type() != "HEARTBEAT":
                if self.target == sid:
                    self.seen.add(msg.get_type())
                continue
            if msg.autopilot != mav.MAV_AUTOPILOT_ARDUPILOTMEGA or msg.type == mav.MAV_TYPE_GCS:
                continue
            self.target = sid
            if now < self.next_at:
                continue
            if self.attempts and "ATTITUDE" in self.seen and self.seen.intersection({"SYS_STATUS", "BATTERY_STATUS"}):
                self.attempts = 3
                return
            self.attempts += 1
            self.next_at = now + 5
            for group, hz in ((mav.MAV_DATA_STREAM_EXTENDED_STATUS, 2),
                              (mav.MAV_DATA_STREAM_EXTRA1, 5),
                              (mav.MAV_DATA_STREAM_EXTRA2, 2),
                              (mav.MAV_DATA_STREAM_EXTRA3, 2),
                              (mav.MAV_DATA_STREAM_POSITION, 3),
                              (mav.MAV_DATA_STREAM_RAW_SENSORS, 1),
                              (mav.MAV_DATA_STREAM_RC_CHANNELS, 2),
                              (mav.MAV_DATA_STREAM_RAW_CONTROLLER, 1)):
                self.tx.request_data_stream_send(sid, 1, group, hz, 1,
                                                 force_mavlink1=msg.get_msgbuf()[0] == 254)
