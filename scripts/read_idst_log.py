#!/usr/bin/env python
"""Summarise the AP_IDS run-time records (FW-01) in an ArduPilot DataFlash .bin log.

    python scripts/read_idst_log.py path\\to\\00000001.BIN

IDST = the 5 Hz update_ids task, IDSP = one run per MAVLink packet (handle_mavlink).
Both are cumulative since boot, so the LAST row of each is the session summary. See
firmware/FIRMWARE_WORK_REQUIRED.md (FW-01) for the field meanings and budgets.
Needs pymavlink (already in backend/requirements.txt).
"""
import argparse
import sys

from pymavlink import DFReader

# IDST "Det": the stage that took longest in the run that set MaxUs.
STAGES = {0: "GPS detector", 1: "MAVLINK detector", 2: "COMMAND detector", 3: "RC_LINK detector", 4: "IMU detector",
          5: "MISSION detector", 6: "PARAMETER detector", 7: "OFFBOARD detector", 8: "GNSS engine logging",
          9: "adapters (RC poll + event publishes)", 65535: "unmarked / unknown"}
# Overrun budgets (us). IDST: FW-01 text says 900, the Copter scheduler entry says 500.
IDST_BUDGETS = ((900, "FW-01 text"), (500, "Copter scheduler entry"))
IDSP_BUDGET = (180, "declared GCS update_receive task")
WORRYING = ("stack", "overflow", "panic", "internal", "fault", "watchdog", "lua:", "crash")


def msg_name(msgid):
    if msgid == 65535:
        return "unknown / id >= 65535"
    try:
        from pymavlink.dialects.v20 import ardupilotmega as mav
        cls = mav.mavlink_map.get(msgid)
        return f"{cls.msgname} ({msgid})" if cls is not None else f"id {msgid}"
    except Exception:
        return f"id {msgid}"


def verdict(value, budgets):
    return ", ".join(f"{'UNDER' if value <= b else 'OVER '} {b} us ({why})" for b, why in budgets)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", help="DataFlash .bin log")
    ap.add_argument("--rows", type=int, default=8, help="how many rows of each series to print (default 8)")
    args = ap.parse_args()

    r = DFReader.DFReader_binary(args.log, zero_time_base=False)
    rows = {"IDST": [], "IDSP": []}
    other = {"IDSG": 0, "ERR": [], "MSG": []}
    while True:
        m = r.recv_match(type=["IDST", "IDSP", "IDSG", "ERR", "MSG"])
        if m is None:
            break
        t = m.get_type()
        if t in rows:
            rows[t].append(m)
        elif t == "IDSG":
            other["IDSG"] += 1
        elif t == "ERR":
            other["ERR"].append((m.Subsys, m.ECode))
        else:
            other["MSG"].append(m.Message)

    print(f"log: {args.log}")
    print(f"records: IDST={len(rows['IDST'])}  IDSP={len(rows['IDSP'])}  IDSG={other['IDSG']}  MSG={len(other['MSG'])}  ERR={len(other['ERR'])}")
    if not rows["IDST"] and not rows["IDSP"]:
        print("\nNo IDST/IDSP rows. Likely causes: the image is not the FW-01 build; or the vehicle never armed and "
              "LOG_DISARMED is 0 (set LOG_DISARMED=1 and reboot); or this is a different log.")
        return 1

    for name in ("IDST", "IDSP"):
        series = rows[name]
        if not series:
            print(f"\n{name}: none (is the image built with fw01b for IDSP?)")
            continue
        span = (series[-1].TimeUS - series[0].TimeUS) / 1e6
        print(f"\n=== {name}: {len(series)} rows over {span:.0f} s (first at {series[0].TimeUS / 1e6:.1f} s after boot) ===")
        extra = "Pkts" if name == "IDSP" else "Det"
        print(f"  {'t(s)':>7} {'MaxUs':>7} {'P99Us':>7} {'Overruns':>9} {extra:>6}")
        picks = sorted(set(list(range(min(args.rows // 2, len(series)))) +
                           [int(i * (len(series) - 1) / max(1, args.rows // 2 - 1)) for i in range(args.rows // 2)] +
                           [len(series) - 1]))
        for i in picks:
            x = series[i]
            print(f"  {x.TimeUS / 1e6:7.1f} {x.MaxUs:7d} {x.P99Us:7d} {x.Overruns:9d} {getattr(x, extra):6d}")
        last = series[-1]
        mono = all(b.MaxUs >= a.MaxUs and b.Overruns >= a.Overruns for a, b in zip(series, series[1:]))
        print(f"  cumulative figures never decrease: {mono}")
        print(f"  LAST ROW  MaxUs={last.MaxUs} us  P99Us={last.P99Us} us  Overruns={last.Overruns}")
        if name == "IDST":
            print(f"            MaxUs: {verdict(last.MaxUs, IDST_BUDGETS)}")
            print(f"            slowest stage in the worst run: {STAGES.get(last.Det, 'stage ' + str(last.Det))}")
            if last.MaxUs == 0:
                print("            (all zeros = the clock did not advance inside the call: typical of SITL, not hardware)")
        else:
            print(f"            MaxUs: {verdict(last.MaxUs, (IDSP_BUDGET,))}")
            print(f"            packets handled: {last.Pkts}   slowest message: {msg_name(last.Msg)}")
            if last.MaxUs >= 252:
                print("            (252 us and above share the histogram's overflow bin; P99Us is then reported as MaxUs)")

    bad = [m for m in other["MSG"] if any(w in m.lower() for w in WORRYING)]
    print("\n=== health ===")
    print(f"  messages that look like trouble: {bad[:8] if bad else 'none'}")
    print(f"  ERR records: {other['ERR'][:8] if other['ERR'] else 'none'}")
    print(f"  first messages: {other['MSG'][:4]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
