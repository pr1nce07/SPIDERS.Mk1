#!/usr/bin/env python3
"""Build the PUSHPAK firmware for many boards and report what works.

Runs fwbuild.py once per board (sequentially: all builds share one tree) and writes
validation/firmware_builder/matrix.md + matrix.json.

    python3 test_matrix.py                     # the default board set
    python3 test_matrix.py --boards CubeOrange:copter,MatekH743:heli
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "validation" / "firmware_builder"

# board, vehicle, what it represents
DEFAULT = [
    ("sitl", "copter", "SITL multicopter (attack lab target)"),
    ("sitl", "heli", "SITL helicopter"),
    ("Pixhawk6C", "copter", "Holybro Pixhawk 6C, STM32H743"),
    ("Pixhawk6C", "heli", "Pixhawk 6C, traditional helicopter"),
    ("Pixhawk6X", "copter", "Holybro Pixhawk 6X, STM32H753"),
    ("CubeOrange", "copter", "CubePilot Cube Orange, STM32H743"),
    ("CubeOrangePlus", "copter", "CubePilot Cube Orange+, STM32H757"),
    ("Durandal", "copter", "Holybro Durandal, STM32H743"),
    ("Pixhawk4", "copter", "Holybro Pixhawk 4, STM32F765"),
    ("CUAVv5", "copter", "CUAV V5, STM32F765"),
    ("fmuv3", "copter", "Pixhawk 2.4.8 / Pixhawk 1 2 MB, STM32F427"),
    ("MatekH743", "copter", "Matek H743 FPV/racer, STM32H743"),
    ("KakuteH7", "copter", "Holybro Kakute H7, STM32H743"),
    ("speedybeef4v4", "copter", "SpeedyBee F405 V4, STM32F405 1 MB"),
    ("Pixhawk1-1M", "copter", "Pixhawk 1 with 1 MB flash limit, STM32F427"),
    ("pxfmini", "copter", "Erle-Brain 3 / PXFmini, Linux (Raspberry Pi)"),
    ("navigator", "copter", "Blue Robotics Navigator, Linux (Raspberry Pi 4)"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boards", help="comma list of board:vehicle (default: the built-in set)")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--tree", default="~/spiders-fwbuild/ardupilot")
    ap.add_argument("--report", default="matrix", help="report name: validation/firmware_builder/<report>.md/.json")
    args = ap.parse_args()
    matrix = DEFAULT
    if args.boards:
        matrix = [(b.split(":")[0], (b.split(":") + ["copter"])[1], "") for b in args.boards.split(",")]

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    rows = []
    for board, vehicle, what in matrix:
        out = ROOT / "firmware" / "build_out" / "matrix" / stamp / f"{board}-{vehicle}"
        cmd = [sys.executable, str(HERE / "fwbuild.py"), "--tree", args.tree, "build", "--board", board,
               "--vehicle", vehicle, "--jobs", str(args.jobs), "--out", str(out)]
        print(f"\n===== {board} / {vehicle} =====", flush=True)
        t0 = time.time()
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        dur = time.time() - t0
        tail = r.stdout.strip().splitlines()[-15:]
        print("\n".join(tail), flush=True)
        info = {}
        if (out / "build.json").exists():
            info = json.loads((out / "build.json").read_text())
        err = next((l.split("ERROR:", 1)[1].strip() for l in r.stdout.splitlines() if "[fwbuild] ERROR:" in l), None)
        checks = info.get("symbol_checks", {})
        ok = r.returncode == 0 and bool(info) and all(checks.values())
        size = next((l for l in info.get("size_summary", []) if l.startswith("bin/")), "")
        rows.append({"board": board, "vehicle": vehicle, "what": what, "ok": ok, "rc": r.returncode,
                     "minutes": round(dur / 60, 1), "flash_kb": info.get("flash_kb"), "scripting": info.get("scripting"),
                     "scripts": info.get("scripts"), "embedded": len(info.get("embedded_scripts", [])),
                     "checks": checks, "size": size, "warnings": info.get("warnings", []), "error": err,
                     "artifacts": [a["file"] for a in info.get("artifacts", [])], "out": str(out)})
        (OUT / f"{args.report}.json").write_text(json.dumps({"generated": stamp, "rows": rows}, indent=2))
        write_md(rows, stamp, args.report)
    bad = [r for r in rows if not r["ok"]]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} builds passed", flush=True)
    sys.exit(1 if bad else 0)


def write_md(rows, stamp, report="matrix"):
    lines = [f"# Firmware builder board matrix ({stamp} UTC)", "",
             "Each row is a full build by `firmware/builder/fwbuild.py` (ArduPilot dbe79216 + AP_IDS + fw13/fw01/fw01b/fw14/fw14b). "
             "**Pass** means the build succeeded and the ELF contains every IDS piece the board can have: native AP_IDS, the fw14 parameter seed, "
             "the fw01 timing records, the GNSS integrity engine and (when the board has Lua scripting) the `ids` binding.", "",
             "| Board | Vehicle | What | Result | Flash used / free (B) | Lua scripts | IDS checks | Time |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        parts = r["size"].split()
        flash = f"{parts[4]} / {parts[5]}" if len(parts) >= 6 else "—"
        scripts = "no scripting (≤1 MB flash)" if r["scripting"] is False else f"{r['scripts']}" + (f" ({r['embedded']} in ROMFS)" if r["embedded"] else "")
        checks = ", ".join(("✓ " if v else "✗ ") + k for k, v in r["checks"].items()) or "—"
        res = "PASS" if r["ok"] else f"FAIL: {r['error'] or 'rc ' + str(r['rc'])}"
        lines.append(f"| {r['board']} | {r['vehicle']} | {r['what']} | {res} | {flash} | {scripts} | {checks} | {r['minutes']} min |")
    warn = [(r["board"], w) for r in rows for w in r["warnings"]]
    if warn:
        lines += ["", "Warnings:", ""] + [f"* {b}: {w}" for b, w in warn]
    (OUT / f"{report}.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
