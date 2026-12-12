#!/usr/bin/env python3
"""Run a full bench session on a real board and store everything in one folder.

    .venv\\Scripts\\python.exe firmware\\attack_lab\\bench_session.py --board erle@10.0.0.1

Before you run it: the firmware is running on the board (start_bench_erle.sh, window A) and the props are off.

What it does
  1. IMU health check: counts "MPU: temp reset" lines in the board console (logs/console-latest.txt)
     over 30 s. Corrupted IMU reads make every result invalid, so it stops if they occur (see --max-resets).
  2. Runs every bench test with bench_attacks.py (armed, props off, GPS injection), one after another,
     checking IMU health again after each test.
  3. Copies the console log and the newest DataFlash log from the board, reads the IDS run-time records
     (scripts/read_idst_log.py), and writes summary.md.

Everything goes to validation/firmware/bench/session-<time>/:
  summary.md            results table, IMU health per test, run-time records
  <test>-<time>.json/.txt  each test's full result (bench_attacks.py)
  console.txt           the board console for the whole session
  <nnnnnnnn>.BIN        the board's DataFlash log; idst.txt = read_idst_log.py output
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TESTS = ["benign", "gps-jump", "gps-drag", "command", "param", "mission", "gcs-link", "offboard", "trusted-offboard"]
REMOTE = "~/pushpak"


def say(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def count_imu_errors(text: str) -> dict:
    return {"temp_reset": len(re.findall(r"MPU: temp reset", text)),
            "stop_at": len(re.findall(r"MPU: IMU\[\d+\] stop at", text)),
            "fifo_read_error": len(re.findall(r"error in fifo read", text))}


class Board:
    def __init__(self, a):
        self.a = a

    def sh(self, cmd, check=False):
        r = subprocess.run(["ssh", self.a.board, cmd], capture_output=True, text=True, errors="replace")
        if check and r.returncode != 0:
            raise RuntimeError(f"ssh failed: {cmd}\n{r.stderr}")
        return r.stdout

    def console_errors(self) -> dict:
        return count_imu_errors(self.sh(f"cat {REMOTE}/logs/console-latest.txt 2>/dev/null"))

    def fetch(self, remote, local):
        return subprocess.run(["scp", f"{self.a.board}:{remote}", str(local)]).returncode == 0


def health_rate(board, seconds) -> tuple[dict, float]:
    """IMU error lines per minute over `seconds`."""
    a = board.console_errors()
    time.sleep(seconds)
    b = board.console_errors()
    delta = {k: b[k] - a[k] for k in a}
    return delta, delta["temp_reset"] * 60.0 / seconds


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", help="ssh login of the board, e.g. erle@10.0.0.1 (omit with --no-ssh)")
    ap.add_argument("--tests", default=",".join(TESTS), help="comma-separated (default: all except rc-manual)")
    ap.add_argument("--with-rc", action="store_true", help="also run rc-manual (you switch the RC transmitter)")
    ap.add_argument("--max-resets", type=float, default=2.0,
                    help="stop if the IMU logs more 'MPU: temp reset' lines per minute than this (default 2)")
    ap.add_argument("--no-ssh", action="store_true", help="skip health checks and log copying (no board login)")
    ap.add_argument("--gcs", default="udpin:0.0.0.0:14550")
    ap.add_argument("--rogue", default="udpin:0.0.0.0:14551")
    ap.add_argument("--out", default=str(ROOT / "validation" / "firmware" / "bench"))
    a = ap.parse_args()
    if not a.no_ssh and not a.board:
        sys.exit("give --board <user@ip> (or --no-ssh)")

    tests = [t for t in a.tests.split(",") if t]
    if a.with_rc and "rc-manual" not in tests:
        tests.append("rc-manual")
    sd = Path(a.out) / f"session-{time.strftime('%Y%m%d-%H%M%S')}"
    sd.mkdir(parents=True, exist_ok=True)
    say(f"session folder: {sd}")
    board = None if a.no_ssh else Board(a)
    health = {}

    if board:
        say("checking that the firmware is running and the console log exists ...")
        if "arducopter" not in board.sh("pgrep -a -f arducopter_pxfmini || true"):
            sys.exit("arducopter_pxfmini is not running on the board: start it first (start_bench_erle.sh, window A)")
        say("IMU health check: watching the board console for 30 s ...")
        delta, rate = health_rate(board, 30)
        health["before"] = {**delta, "temp_reset_per_min": round(rate, 1)}
        say(f"  MPU temp resets: {delta['temp_reset']} in 30 s ({rate:.1f}/min); stop-at lines: {delta['stop_at']}")
        if rate > a.max_resets:
            (sd / "summary.md").write_text(
                f"# Bench session {sd.name}: STOPPED\n\nIMU health check failed: {rate:.1f} 'MPU: temp reset' lines per "
                f"minute (limit {a.max_resets}). The IMU's FIFO reads are corrupted, so test results would be invalid.\n\n"
                "Check: (1) only one autopilot is running on the board; (2) the board is not overloaded (`top`); "
                "(3) if it continues, the SPI bus is too fast for this board/kernel: use the lower-SPI-speed build.\n")
            sys.exit(f"STOP: IMU unhealthy ({rate:.1f} temp resets/min > {a.max_resets}). Nothing tested. See {sd / 'summary.md'}")

    lab = HERE / "bench_attacks.py"
    for t in tests:
        say(f"===== test {t}")
        cmd = [sys.executable, str(lab), "--test", t, "--arm", "--props-removed", "--force-arm", "--gps-inject",
               "--gcs", a.gcs, "--rogue", a.rogue, "--out", str(sd)]
        before = board.console_errors() if board else None
        t0 = time.time()
        rc = subprocess.run(cmd).returncode
        h = {"exit_code": rc, "seconds": round(time.time() - t0)}
        if board:
            after = board.console_errors()
            h.update({k: after[k] - before[k] for k in after})
            if h["temp_reset"]:
                say(f"  WARNING: {h['temp_reset']} IMU temp resets during this test: its result is not reliable")
        health[t] = h

    files = []
    if board:
        say("copying the console log and the newest DataFlash log from the board ...")
        if board.fetch(f"{REMOTE}/logs/console-latest.txt", sd / "console.txt"):
            files.append("console.txt")
        newest = board.sh(f"ls -t {REMOTE}/logs/*.BIN 2>/dev/null | head -1").strip()
        if newest:
            local = sd / Path(newest).name
            if board.fetch(newest, local):
                files.append(local.name)
                r = subprocess.run([sys.executable, str(ROOT / "scripts" / "read_idst_log.py"), str(local)],
                                   capture_output=True, text=True, errors="replace")
                (sd / "idst.txt").write_text(r.stdout + r.stderr)
                files.append("idst.txt")

    write_summary(sd, tests, health, files)
    say(f"done: {sd / 'summary.md'}")


def write_summary(sd: Path, tests, health, files):
    L = [f"# Bench session {sd.name}", "",
         "Each test: armed with props off, GPS by MAVLink injection, 30 s baseline, attack, 30 s watch. "
         "Times are seconds from the start of the attack. Generated by `firmware/attack_lab/bench_session.py`.", ""]
    if "before" in health:
        h = health["before"]
        L += [f"**IMU health before testing:** {h['temp_reset']} 'MPU: temp reset' lines in 30 s "
              f"({h['temp_reset_per_min']}/min), {h['stop_at']} 'stop at' lines.", ""]
    L += ["| Test | Native detector | Native SUSPECTED / CONFIRMED | Lua detector | Lua SUSPECTED / CONFIRMED | "
          "Baseline false alarms | Other alarms | Lua errors | IMU temp resets during test | Result |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for t in tests:
        res = sorted(sd.glob(f"{t}-*.json"))
        h = health.get(t, {})
        imu = h.get("temp_reset", "n/a")
        if not res:
            L.append(f"| {t} | — | no result (exit code {h.get('exit_code')}) | — | — | — | — | — | {imu} | ERROR |")
            continue
        r = json.loads(res[-1].read_text())
        txt = res[-1].with_suffix(".txt").read_text() if res[-1].with_suffix(".txt").exists() else ""
        m = re.search(r"RESULT: (.*)", txt)
        n, lu = r["native"], r["lua"]
        verdict = m.group(1) if m else ("detected" if (n["suspected_s"] is not None or lu["suspected_s"] is not None)
                                        else "NOT detected")
        if isinstance(imu, int) and imu > 0:
            verdict += " (IMU unhealthy: not reliable)"
        L.append(f"| {t} | {'/'.join(n['expected']) or '—'} | {n['suspected_s']} / {n['confirmed_s']} | "
                 f"{lu['expected'] or '—'} | {lu['suspected_s']} / {lu['confirmed_s']} | "
                 f"{len(r['false_alarms_baseline'])} | {', '.join(r['other_alarms_after']) or '—'} | "
                 f"{len(r['lua_errors'])} | {imu} | {verdict} |")
    if (sd / "idst.txt").exists():
        L += ["", "## IDS run time on this board (read_idst_log.py)", "", "```", (sd / "idst.txt").read_text().strip(), "```"]
    L += ["", "## Files", ""] + [f"* `{f}`" for f in files + sorted(p.name for p in sd.glob("*-*.json"))]
    (sd / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
