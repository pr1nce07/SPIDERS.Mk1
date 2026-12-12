#!/usr/bin/env python3
"""Check whether a drone's MAVLink actually reaches this PC on a given connection string.

    python check_link.py udpin:0.0.0.0:6000

Prints whether a heartbeat arrives, the drone's system/component id, and its address.
A tool that only *binds* a socket ("Connected") is not the same as the drone *sending* to it:
if target_system stays 0, no telemetry is arriving and PARAM_SET / commands go nowhere.
"""
import sys
import time

from pymavlink import mavutil

conn = sys.argv[1] if len(sys.argv) > 1 else "udpin:0.0.0.0:6000"
print(f"[*] opening {conn} and listening 10 s ...")
m = mavutil.mavlink_connection(conn)

hb = m.wait_heartbeat(timeout=10)
if hb is None:
    print("[-] NO heartbeat in 10 s. The socket opened, but no MAVLink is arriving.")
    print("    -> the drone is not sending to this PC on this port/address.")
    print("    Check: the board's ArduPilot output points at THIS PC's IP and this port,")
    print("           and that IP matches 'ipconfig'. Nothing else (Mission Planner/QGC) is")
    print("           already holding the UDP port.")
    sys.exit(1)

print(f"[+] heartbeat received from system {m.target_system}, component {m.target_component}")
try:
    print(f"    peer address seen by this PC: {m.last_address}")
except Exception:
    pass

# count what arrives in 3 s, so you can see the telemetry is really flowing
seen = {}
end = time.time() + 3
while time.time() < end:
    msg = m.recv_match(blocking=True, timeout=0.5)
    if msg:
        seen[msg.get_type()] = seen.get(msg.get_type(), 0) + 1
print(f"[+] messages in 3 s: {dict(sorted(seen.items(), key=lambda x: -x[1]))}")

# round-trip test: ask for one parameter and see if the reply comes back
print("[*] requesting parameter FENCE_ENABLE to test two-way comms (read only, changes nothing) ...")
m.mav.param_request_read_send(m.target_system, m.target_component, b"FENCE_ENABLE", -1)
r = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=3)
if r is not None:
    print(f"[+] reply received: {r.param_id.rstrip(chr(0)) if isinstance(r.param_id, str) else r.param_id} = {r.param_value}")
    print("[+] TWO-WAY comms OK. The parameter tool should work on this connection.")
else:
    print("[-] no PARAM_VALUE reply. Telemetry arrives but this PC's messages are not reaching the drone.")
    print("    -> this is why the parameter tool got 'no acknowledgment'.")
    print("    With udpin: the drone must send first (it did) AND accept writes from this PC.")
