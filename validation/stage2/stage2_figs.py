"""Draw Stage 2 result figures from stage2_summary.json (system Python with matplotlib)."""
import json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
OUT = Path(sys.argv[1])
summary = json.loads((OUT / "stage2_summary.json").read_text(encoding="utf-8"))
bnd = summary.get("boundary")
tot_n = summary["overall_nominal"]["attack_flights"]
tot_d = summary["overall_nominal"]["detected"]
# ---------------------------------------------------------------- figures
INK = "#1c2430"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": "#7b8594", "axes.labelcolor": INK,
                     "xtick.color": INK, "ytick.color": INK})

# confusion matrix + per-class detection
ben = summary["benign_nominal"]
fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.2, 3.1), gridspec_kw={"width_ratios": [1, 1.5]})
tn = ben["flights"] - ben["flights_with_fp_alert"]
fp = ben["flights_with_fp_alert"]
fn = tot_n - tot_d
mat = [[tn, fp], [fn, tot_d]]
a1.imshow([[1, 0], [0, 1]], cmap="Blues", vmin=0, vmax=2.2)
for i in range(2):
    for j in range(2):
        a1.text(j, i, mat[i][j], ha="center", va="center", fontsize=12, color=INK, fontweight="bold")
a1.set_xticks([0, 1], ["no alert", "alert"])
a1.set_yticks([0, 1], ["benign\nflight", "attack\nflight"])
a1.set_xlabel("IDS output (alert at flight level)")
a1.set_title("Flight-level confusion matrix", fontsize=8.5)
names = list(summary["classes_nominal"].keys())
vals = [summary["classes_nominal"][n_] for n_ in names]
y = range(len(names))
rates = [100 * v["detected"] / v["n"] if v["n"] else 0 for v in vals]
lo = [100 * (v["detected"] / v["n"] - v["detected_ci95"][0]) if v["n"] else 0 for v in vals]
hi = [100 * (v["detected_ci95"][1] - v["detected"] / v["n"]) if v["n"] else 0 for v in vals]
a2.barh(list(y), rates, xerr=[lo, hi], color="#3b6ea5", ecolor=INK, capsize=2, height=0.55)
a2.set_yticks(list(y), [f"{n_} (n={v['n']})" for n_, v in zip(names, vals)])
a2.invert_yaxis()
a2.set_xlim(0, 105)
a2.set_xlabel("Detected attack flights (%), 95% Wilson interval")
a2.set_title("Per-class detection (simulated)", fontsize=8.5)
for yy, r_, v in zip(y, rates, vals):
    a2.text(min(r_ + 2, 80), yy, f"{v['detected']}/{v['n']}", va="center", fontsize=7, color="white" if r_ > 50 else INK)
fig.tight_layout()
fig.savefig(OUT / "fig_results.png", dpi=220, facecolor="white")
plt.close(fig)

# latency per scenario (nominal-strength attacks)
att = summary["attack_nominal"]
order = ["GPS_JUMP", "GPS_IMU_MISMATCH", "GPS_DRIFT", "PUSHPAK_CONFIRMATION", "MAVLINK_SEQUENCE_GAP", "COMMAND_BURST",
         "PARAMETER_CHANGE", "MISSION_CHANGE", "MULTI_SIGNAL_INCIDENT", "HEARTBEAT_LOSS", "RC_DEGRADATION"]
order = [o for o in order if o in att]
fig, ax = plt.subplots(figsize=(7.2, 3.6))
data = [att[o]["latencies_s"] for o in order]
bp = ax.boxplot(data, vert=False, tick_labels=[f"{o} (n={att[o]['n']})" for o in order], widths=0.55, showfliers=True,
                boxprops={"color": "#3b6ea5"}, medianprops={"color": "#b04545", "lw": 1.4}, flierprops={"markersize": 2.5},
                whiskerprops={"color": "#3b6ea5"}, capprops={"color": "#3b6ea5"})
ax.invert_yaxis()
ax.set_xlabel("Time from injection to first expected-detector alert (s)")
ax.set_title("Detection latency per attack scenario (simulated, 20 flights each)", fontsize=8.5)
ax.axvline(5, color="#7b8594", ls="--", lw=0.8)
ax.text(5.15, len(order) - 0.35, "5 s target (GPS, command)", fontsize=6.5, color="#7b8594")
fig.tight_layout()
fig.savefig(OUT / "fig_latency.png", dpi=220, facecolor="white")
plt.close(fig)
