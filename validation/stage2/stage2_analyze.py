"""Stage 2 analysis of Monte-Carlo calibration sweeps (SIMULATED data).

usage: python stage2_analyze.py <proj_root> <out_dir> <nominal.json> [boundary.json] [extended.json]
Writes <out_dir>/stage2_summary.json and figures.
"""
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
NOMINAL = Path(sys.argv[3])
BOUNDARY = Path(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] != "-" else None
EXTENDED = Path(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[5] != "-" else None
sys.path.insert(0, str(ROOT / "backend"))

from app.evaluation import poisson_rate_ci, wilson  # noqa: E402
from calibration.sweep import EXPECTED, classify  # noqa: E402

OUT.mkdir(parents=True, exist_ok=True)

CLASSES = {
    "GPS spoofing": ["GPS_DRIFT", "GPS_JUMP", "GPS_IMU_MISMATCH", "PUSHPAK_CONFIRMATION"],
    "MAVLink anomalies": ["MAVLINK_SEQUENCE_GAP"],
    "Command injection": ["COMMAND_BURST", "PARAMETER_CHANGE", "MISSION_CHANGE"],
    "Telemetry manipulation": ["MULTI_SIGNAL_INCIDENT"],
    "Denial of service": ["HEARTBEAT_LOSS", "RC_DEGRADATION"],
}
MAG = {"GPS_DRIFT": ("drift_rate", "GNSS drift rate (m/s)"), "GPS_JUMP": ("jump_m", "GNSS jump (m)"),
       "GPS_IMU_MISMATCH": ("mismatch_vel", "GPS-vs-EKF velocity gap (m/s)"),
       "COMMAND_BURST": ("command_burst_count", "Commands in burst"),
       "PARAMETER_CHANGE": ("param_interval_s", "Interval between parameter writes (s)"),
       "UNKNOWN_SOURCE": ("unknown_hz", "Unknown-source message rate (Hz)")}


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))["results"]


def quant(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    pos = (len(xs) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def ci(k, n):
    w = wilson(k, n)
    return [round(w[0], 4), round(w[1], 4)] if w else None


def benign_stats(results):
    ben = [r for r in results if r["scenario"] == "NORMAL_FLIGHT"]
    hours = sum(r["duration"] for r in ben) / 3600
    cls = [classify(r) for r in ben]
    fp_alerts = sum(len(c["fp"]) for c in cls)
    fp_flights = sum(1 for c in cls if c["fp"])
    fp_inc_flights = sum(1 for c in cls if c["fp_incidents"])
    conf_inc = sum(1 for c in cls for i in c["fp_incidents"] if i["state"] == "CONFIRMED")
    by_det = Counter(a["detector"] for c in cls for a in c["fp"])
    by_title = Counter(f"{a['detector']} | {a['title']}" for c in cls for a in c["fp"])
    pc = poisson_rate_ci(fp_alerts, hours) if hours else None
    return {"flights": len(ben), "hours": round(hours, 3), "fp_alerts": fp_alerts,
            "fp_per_hour": round(fp_alerts / hours, 3) if hours else None,
            "fp_per_hour_ci95": [round(pc[0], 3), round(pc[1], 3)] if pc else None,
            "flights_with_fp_alert": fp_flights, "flights_with_fp_alert_ci95": ci(fp_flights, len(ben)),
            "flights_with_fp_incident": fp_inc_flights, "flights_with_fp_incident_ci95": ci(fp_inc_flights, len(ben)),
            "fp_confirmed_incidents": conf_inc,
            "fp_by_detector": dict(by_det.most_common()), "fp_by_title": dict(by_title.most_common(10))}


def attack_stats(results):
    by = defaultdict(list)
    for r in results:
        if r["scenario"] != "NORMAL_FLIGHT" and EXPECTED.get(r["scenario"]):
            by[r["scenario"]].append(r)
    out = {}
    for sc, rs in by.items():
        det, lats, inc, conf, miss = 0, [], 0, 0, []
        for r in rs:
            c = classify(r)
            if not c["missed"]:
                det += 1
                lats.append(min(c["latency"].values()))
            else:
                miss.append({"seed": r["seed"], "inject": r["inject"], "missed": sorted(c["missed"]), "attack": r.get("attack")})
            post = [i for i in r["incidents"] if i["t"] >= r["inject"] - 0.5]
            inc += bool(post)
            conf += any(i["state"] == "CONFIRMED" for i in post)
        out[sc] = {"n": len(rs), "detected": det, "detected_ci95": ci(det, len(rs)), "latencies_s": [round(x, 2) for x in lats],
                   "lat_median_s": round(statistics.median(lats), 2) if lats else None,
                   "lat_p95_s": round(quant(lats, 0.95), 2) if lats else None,
                   "incident": inc, "confirmed": conf, "missed": miss}
    return out


def class_stats(att):
    out = {}
    for name, scs in CLASSES.items():
        n = sum(att[s]["n"] for s in scs if s in att)
        d = sum(att[s]["detected"] for s in scs if s in att)
        lats = [x for s in scs if s in att for x in att[s]["latencies_s"]]
        out[name] = {"scenarios": scs, "n": n, "detected": d, "detected_ci95": ci(d, n) if n else None,
                     "lat_median_s": round(statistics.median(lats), 2) if lats else None,
                     "lat_p95_s": round(quant(lats, 0.95), 2) if lats else None, "latencies_s": lats}
    return out


nom = load(NOMINAL)
summary = {"source": "SIMULATION (backend/calibration/sweep.py, Monte-Carlo environment and attack sampling)",
           "nominal_file": NOMINAL.name}
summary["benign_nominal"] = benign_stats(nom)
att = attack_stats(nom)
summary["attack_nominal"] = att
summary["classes_nominal"] = class_stats(att)
tot_n = sum(v["n"] for v in att.values())
tot_d = sum(v["detected"] for v in att.values())
summary["overall_nominal"] = {"attack_flights": tot_n, "detected": tot_d, "detected_ci95": ci(tot_d, tot_n)}

bnd = None
if BOUNDARY and BOUNDARY.exists():
    bres = load(BOUNDARY)
    batt = attack_stats(bres)
    bn = sum(v["n"] for v in batt.values())
    bd = sum(v["detected"] for v in batt.values())
    summary["boundary"] = {"file": BOUNDARY.name, "attack_flights": bn, "detected": bd, "detected_ci95": ci(bn and bd, bn),
                           "per_scenario": batt, "classes": class_stats(batt)}
    # detection vs magnitude bins
    mag = {}
    for sc, (key, label) in MAG.items():
        rows = []
        for r in bres:
            if r["scenario"] != sc or not r.get("attack"):
                continue
            c = classify(r)
            exp = EXPECTED.get(sc)
            hit = (not c["missed"]) if exp else bool([a for a in r["alerts"] if a["t"] >= r["inject"] - 0.5])
            rows.append((r["attack"][key], hit))
        if len(rows) < 8:
            continue
        rows.sort()
        k = 4
        size = max(1, len(rows) // k)
        bins = []
        for b in range(k):
            chunk = rows[b * size:(b + 1) * size] if b < k - 1 else rows[b * size:]
            if not chunk:
                continue
            h = sum(1 for _, x in chunk if x)
            bins.append({"lo": round(chunk[0][0], 3), "hi": round(chunk[-1][0], 3), "n": len(chunk), "detected": h,
                         "ci95": ci(h, len(chunk))})
        mag[sc] = {"label": label, "key": key, "points": [(round(v, 3), int(h)) for v, h in rows], "bins": bins}
    summary["boundary"]["magnitude"] = mag
    bnd = summary["boundary"]

ext_benign = None
if EXTENDED and EXTENDED.exists():
    ext = load(EXTENDED)
    summary["benign_extended"] = benign_stats(ext)
    ext_benign = ext

# ---------------------------------------------------------------- benign-condition matrix
allben = [r for r in nom + (ext_benign or []) if r["scenario"] == "NORMAL_FLIGHT"]


def group(pred):
    rs = [r for r in allben if pred(r["env"])]
    if not rs:
        return {"flights": 0, "hours": 0, "fp_alerts": 0, "fp_per_hour": None}
    h = sum(r["duration"] for r in rs) / 3600
    fp = sum(len(classify(r)["fp"]) for r in rs)
    c = poisson_rate_ci(fp, h)
    return {"flights": len(rs), "hours": round(h, 3), "fp_alerts": fp, "fp_per_hour": round(fp / h, 3),
            "fp_per_hour_ci95": [round(c[0], 3), round(c[1], 3)] if c else None}


summary["benign_conditions"] = {
    "Normal cruise (no extended disturbance)": group(lambda e: not (e.get("gust_mps", 0) > 0 or e.get("aggressive_maneuvers") or e.get("rtk_transitions") or e.get("gps_fix_drop_p", 0) > 0)),
    "Aggressive manoeuvres": group(lambda e: bool(e.get("aggressive_maneuvers"))),
    "Wind or turbulence (gust >= 3 m/s)": group(lambda e: e.get("gust_mps", 0) >= 3),
    "GPS glitch (multipath, fix drops, RTK transitions)": group(lambda e: e.get("multipath_p", 0) >= 0.006 or e.get("gps_fix_drop_p", 0) > 0 or bool(e.get("rtk_transitions"))),
    "Telemetry link loss (burst outages >= 0.75/min)": group(lambda e: e.get("burst_per_min", 0) >= 0.75 or e.get("link_loss", 0) >= 0.03),
    "Take-off, mission and landing (every flight)": group(lambda e: True),
}
summary["benign_all"] = benign_stats([r for r in allben])

(OUT / "stage2_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")

print(json.dumps({k: summary[k] for k in ("benign_nominal", "overall_nominal")}, indent=1))
