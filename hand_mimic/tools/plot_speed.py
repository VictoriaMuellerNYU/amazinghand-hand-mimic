"""U0: speed_test CSV -> figure + metrics table. No hardware.

Run:  hand_mimic/run.sh hand_mimic/tools/plot_speed.py hand_mimic/logs/speed_test_index_<time>.csv

Figure: theta1 vs. time since the command, closing (top) and opening (bottom); one colour per speed
(light = slow, dark = fast), mean of the trials as a line, single trials faint, target dashed.
Saved to hand_mimic/logs/figures/speed_<finger>.png (300 dpi, 3.4 in wide = half a page).
Metrics are recomputed from the samples with motion_log.metrics (the same code as during the run)
and written to hand_mimic/logs/figures/speed_<finger>_metrics.md as well as printed.
"""
import argparse
import csv
import os
import re
import statistics
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from motion_log import TOL, metrics  # noqa: E402

FIG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs", "figures")
# ordinal blue ramp (dataviz reference palette, steps 250/400/550/700; validator: all checks pass)
RAMP = ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
INK, INK_2, GRID = "#1f1f1f", "#5c5c5c", "#e6e6e6"


def load(path):
    """{(speed, direction): {trial: [(t_ms, th1, th2)]}}, {(speed, direction): (target1, target2)}"""
    moves = defaultdict(lambda: defaultdict(list))
    targets = {}
    with open(path) as f:
        for r in csv.DictReader(f):
            k = (int(r["speed"]), r["direction"])
            moves[k][int(r["trial"])].append((float(r["t_ms"]), float(r["theta1"]), float(r["theta2"])))
            targets[k] = (float(r["target1"]), float(r["target2"]))
    return moves, targets


def load_crosstalk(path):
    p = path[:-4] + "_moves.csv"
    out = defaultdict(list)
    if os.path.exists(p):
        with open(p) as f:
            for r in csv.DictReader(f):
                if r["others_moved_deg"]:
                    out[int(r["speed"])].append(float(r["others_moved_deg"]))
    return out


def mean_curve(trials, t_end):
    grid = np.arange(0.0, t_end + 0.5, 1.0)
    ys = [np.interp(grid, [s[0] for s in tr], [s[1] for s in tr]) for tr in trials]  # holds last value
    return grid, np.mean(ys, axis=0)


def ms(vals, fmt="{:.0f}"):
    vals = [v for v in vals if v is not None]
    if not vals:
        return "-"
    sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
    return f"{fmt.format(statistics.mean(vals))} ± {fmt.format(sd)}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out", help="PNG path (default logs/figures/speed_<finger>.png)")
    args = ap.parse_args()
    m = re.search(r"speed_test_((?:fake_)?)([a-z]+)_\d", os.path.basename(args.csv))
    finger = (m.group(1) + m.group(2)) if m else "finger"
    os.makedirs(FIG_DIR, exist_ok=True)
    out = args.out or os.path.join(FIG_DIR, f"speed_{finger}.png")

    moves, targets = load(args.csv)
    speeds = sorted({k[0] for k in moves})
    colour = {s: RAMP[i * (len(RAMP) - 1) // max(1, len(speeds) - 1)] if len(speeds) > 1 else RAMP[-1]
              for i, s in enumerate(speeds)}
    if len(speeds) == 4:
        colour = dict(zip(speeds, RAMP))

    # ---------- metrics ----------
    res = defaultdict(list)       # (speed, direction) -> [metrics]
    for k, trials in moves.items():
        for tr in trials.values():
            res[k].append(metrics(tr, tr[0][1], targets[k][0], targets[k][1]))
    xt = load_crosstalk(args.csv)

    # ---------- figure ----------
    plt.rcParams.update({"font.size": 7, "axes.edgecolor": INK_2, "axes.labelcolor": INK,
                         "xtick.color": INK_2, "ytick.color": INK_2, "font.family": "sans-serif"})
    fig, axes = plt.subplots(2, 1, figsize=(3.4, 3.9), sharex=True, constrained_layout=True)
    t_end = max(s[-1][0] for tr in moves.values() for s in tr.values())
    t_end = min(t_end, max(max(r["settle_ms"] or 0 for r in res[k]) for k in res) + 300)
    for ax, direction, title in zip(axes, ("close", "open"), ("Closing (open → closed)", "Opening (closed → open)")):
        for sp in speeds:
            k = (sp, direction)
            if k not in moves:
                continue
            trials = list(moves[k].values())
            for tr in trials:
                ax.plot([s[0] for s in tr], [s[1] for s in tr], color=colour[sp], lw=0.6, alpha=0.3)
            g, y = mean_curve(trials, t_end)
            ax.plot(g, y, color=colour[sp], lw=1.5, label=f"speed {sp}")
            # direct label on the mean curve, staggered in height so neighbours don't collide:
            # fastest speed at 80 % of the move, then 60, 40, 20 %
            tgt, start = targets[k][0], y[0]
            rank = sorted(speeds, reverse=True).index(sp)
            mid = start + (0.8 - 0.2 * rank) * (tgt - start)
            i = int(np.argmax((y - mid) * np.sign(tgt - start) >= 0))
            ax.annotate(str(sp), (g[i], mid), xytext=(3, 0), textcoords="offset points",
                        fontsize=6.5, color=INK, va="center", ha="left")
            ax.axhline(tgt, color=INK_2, lw=0.8, ls=(0, (4, 3)), zorder=0)
        ax.set_title(title, fontsize=7.5, color=INK, loc="left")
        ax.set_ylabel("θ1 read-back (°)")
        ax.set_ylim(-45, 100)
        ax.set_yticks([-35, 0, 45, 90])
        ax.grid(True, color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    axes[0].text(t_end, targets.get((speeds[0], "close"), (90,))[0] + 2, "target", fontsize=6,
                 color=INK_2, ha="right", va="bottom")
    axes[1].set_xlabel("time since command (ms)")
    axes[1].set_xlim(0, t_end)
    axes[0].legend(loc="lower right", fontsize=6.5, frameon=False, handlelength=1.5)
    fig.savefig(out, dpi=300)

    # ---------- table ----------
    lines = [f"Source: `{os.path.relpath(args.csv, os.path.join(os.path.dirname(__file__), '..', '..'))}` "
             f"(metrics via `motion_log.metrics`, theta1; n = trials per cell; mean ± SD)", "",
             "| Speed | n | Close 10→90 % (ms) | Open 10→90 % (ms) | Peak speed close / open (°/s) "
             "| Final error, worst servo (°) | Dead time (ms) | Other fingers moved, max (°) |",
             "|---|---|---|---|---|---|---|---|"]
    for sp in speeds:
        c, o = res.get((sp, "close"), []), res.get((sp, "open"), [])
        fe = [max(r["final_err"], r["final_err2"]) for r in c + o]
        lines.append(
            f"| {sp} | {len(c)} | {ms([r['move_ms'] for r in c])} | {ms([r['move_ms'] for r in o])} | "
            f"{ms([r['peak_dps'] for r in c])} / {ms([r['peak_dps'] for r in o])} | "
            f"{ms(fe, '{:.1f}')} (max {max(fe):.1f}) | {ms([r['dead_ms'] for r in c + o])} | "
            f"{max(xt[sp]):.1f} |" if xt.get(sp) else
            f"| {sp} | {len(c)} | {ms([r['move_ms'] for r in c])} | {ms([r['move_ms'] for r in o])} | "
            f"{ms([r['peak_dps'] for r in c])} / {ms([r['peak_dps'] for r in o])} | "
            f"{ms(fe, '{:.1f}')} (max {max(fe):.1f}) | {ms([r['dead_ms'] for r in c + o])} | - |")

    # ---------- checks (the U0 tests) ----------
    checks = []
    for d in ("close", "open"):
        mt = [statistics.mean([r["move_ms"] for r in res[(sp, d)] if r["move_ms"] is not None] or [float("nan")])
              for sp in speeds]
        mono = all(a > b for a, b in zip(mt, mt[1:]))
        checks.append(f"- {d}: move time decreases with speed: **{'yes' if mono else 'NO'}** "
                      f"({' > '.join(f'{v:.0f}' for v in mt)} ms)")
        sds = [statistics.stdev([r["move_ms"] for r in res[(sp, d)]]) if len(res[(sp, d)]) > 1 else 0.0
               for sp in speeds]
        gaps = [a - b for a, b in zip(mt, mt[1:])]
        if gaps:
            checks.append(f"- {d}: largest SD {max(sds):.0f} ms vs smallest gap between speeds {min(gaps):.0f} ms")
    worst = max(max(r["final_err"], r["final_err2"]) for rs in res.values() for r in rs)
    checks.append(f"- final error ≤ {TOL:.0f}° at every speed: **{'yes' if worst <= TOL else 'NO'}** "
                  f"(worst {worst:.1f}°)")
    if xt:
        mx = max(max(v) for v in xt.values())
        checks.append(f"- other fingers moved < 2°: **{'yes' if mx < 2 else 'NO'}** (max {mx:.1f}°)")
    lines += ["", *checks, "", f"Figure: `{os.path.relpath(out, os.path.join(os.path.dirname(__file__), '..', '..'))}`"]
    text = "\n".join(lines)
    print(text)
    md = out[:-4] + "_metrics.md"
    with open(md, "w") as f:
        f.write(text + "\n")
    print(f"\nsaved {os.path.abspath(out)}\n      {os.path.abspath(md)}")


if __name__ == "__main__":
    main()
