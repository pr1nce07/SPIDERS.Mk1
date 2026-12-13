from io import BytesIO
import pytest
from app.sources.streams import Subscription, mav, ports


def heartbeat(sid=1, v1=False, signed=False):
    sender = mav.MAVLink(None, srcSystem=sid, srcComponent=1)
    if signed:
        sender.signing.secret_key = bytes(32)
        sender.signing.sign_outgoing = True
    return sender.heartbeat_encode(2, 3, 0, 0, 4).pack(sender, force_mavlink1=v1)


@pytest.mark.parametrize("v1", [True, False])
def test_subscription(v1):
    out = BytesIO()
    sub = Subscription(out, 1)
    sub.feed(heartbeat(2), 0)
    frame = heartbeat(v1=v1)
    sub.feed(frame[:4], 1)
    assert not out.getvalue()
    sub.feed(frame[4:], 2)
    batch = out.getvalue()
    assert batch[0] == (254 if v1 else 253)
    messages = mav.MAVLink(None).parse_buffer(batch)
    assert len(messages) == 8
    assert all(m.get_type() == "REQUEST_DATA_STREAM" and m.target_system == 1
               and m.target_component == 1 and m.start_stop == 1 for m in messages)
    for t in (3, 7, 12, 17, 22, 41):
        sub.feed(frame, t)
    assert len(out.getvalue()) == len(batch) * 3
    sub.feed(frame, 42)  # still no telemetry: keeps asking, slowly
    assert len(out.getvalue()) == len(batch) * 4


def test_success_stops_retries():
    out = BytesIO()
    sub = Subscription(out)
    sub.feed(heartbeat(), 0)
    batch = out.getvalue()
    tx = mav.MAVLink(None, srcSystem=1, srcComponent=1)
    sub.feed(tx.attitude_encode(*([0] * 7)).pack(tx) + tx.sys_status_encode(*([0] * 13)).pack(tx), 1)
    sub.feed(heartbeat(), 6)
    assert out.getvalue() == batch
    sub.feed(heartbeat(), 20)  # telemetry stopped, e.g. the vehicle rebooted
    assert len(out.getvalue()) == len(batch) * 2


def test_write_failure_is_retried():
    class Radio(BytesIO):
        def write(self, data):
            raise OSError("write timeout")
    sub = Subscription(Radio(), 1)
    with pytest.raises(OSError):
        sub.feed(heartbeat(), 0)
    sub.tx.file = out = BytesIO()
    sub.feed(heartbeat(), 6)
    assert out.getvalue()


def test_signed_link():
    out = BytesIO()
    Subscription(out).feed(heartbeat(signed=True), 0)
    assert not out.getvalue()


def test_dropdown(monkeypatch):
    from serial.tools import list_ports
    from serial.tools.list_ports_common import ListPortInfo
    monkeypatch.setattr(list_ports, "comports", lambda: [ListPortInfo("COM10"), ListPortInfo("COM9")])
    assert [p["device"] for p in ports()] == ["COM9", "COM10"]


@pytest.mark.parametrize("enabled", [True, False])
def test_serial_delivery(monkeypatch, enabled):
    import asyncio
    import serial
    from app.sources.live import LiveMavlinkSource, parse_spec

    tx = mav.MAVLink(None, srcSystem=1, srcComponent=1)
    frames = [heartbeat(), tx.attitude_encode(*([0] * 7)).pack(tx),
              tx.sys_status_encode(*([0] * 13)).pack(tx)]
    received = []
    out = BytesIO()

    class Adapter:
        in_waiting = 256
        write = out.write

        def __init__(self, *args, **kwargs):
            self.frames = iter(frames)

        def read(self, size):
            data = next(self.frames, None)
            if data is None:
                raise OSError("adapter removed")
            return data

        def close(self):
            pass

    monkeypatch.setattr(serial, "Serial", Adapter)
    source = LiveMavlinkSource(parse_spec("COM9:57600"),
                               lambda t, data, link: received.append(data),
                               lambda state, detail: None, reconnect=False,
                               request_streams=enabled)
    asyncio.run(source._run_serial())
    assert received == frames
    assert bool(out.getvalue()) == enabled
