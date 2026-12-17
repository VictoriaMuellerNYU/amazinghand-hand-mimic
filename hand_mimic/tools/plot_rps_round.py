"""Plot live rock-paper-scissors rounds: camera finger curls (my hand) and robot read-back on one time axis.

    hand_mimic/run.sh hand_mimic/tools/plot_rps_round.py logs/rps_game_<time> 6 9

Reads <prefix>_frames.csv and <prefix>_rounds.csv. For each round number: top panel = my curls
(index, middle, ring, thumb) from MediaPipe; bottom panel = the robot's finger flexion from the
servo read-back, converted to the same 0..1 scale with curl = (theta1 + 35) / 125 (the inverse of
the command mapping). Time 0 = SHOOT. Vertical lines: my throw locked, robot pose reached.
Saves logs/figures/rps_rounds_<time>.png (300 dpi).
"""
import csv
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

FINGERS = ["index", "middle", "ring", "thumb"]
THETA1_COL = {"index": "servo1", "middle": "servo3", "ring": "servo5", "thumb": "servo7"}
COLORS = {"index": "#257de0", "middle": "#f47230", "ring": "#00b894", "thumb": "#f2a600"}  # categorical slots 1-4
T_BEFORE, T_AFTER = 2.6, 1.4


def read(path):
    with open(path) as fh:
        return list(csv.DictReader(fh))


def num(s):
    return float(s) if s not in ("", None) else None


def main():
    prefix = sys.argv[1]
    want = [int(a) for a in sys.argv[2:]]
    frames = read(prefix + "_frames.csv")
    rounds = {int(r["n"]): r for r in read(prefix + "_rounds.csv")}

    plt.rcParams.update({"font.size": 7, "axes.titlesize": 7.5, "axes.labelsize": 7,
                         "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5})
    fig, axes = plt.subplots(2, len(want), figsize=(3.4 * len(want), 3.3), sharex=True, sharey=True,
                             squeeze=False)
    for col, n in enumerate(want):
        r = rounds[n]
        t0 = float(r["t_shoot"])
        win = [f for f in frames if t0 - T_BEFORE <= float(f["t"]) <= t0 + T_AFTER]
        top, bot = axes[0][col], axes[1][col]
        for fin in FINGERS:
            pts = [(float(f["t"]) - t0, num(f[fin])) for f in win if num(f[fin]) is not None]
            top.plot([p[0] for p in pts], [p[1] for p in pts], color=COLORS[fin], lw=1.4, label=fin)
            rb = [(float(f["t_read"]) - t0, (num(f[THETA1_COL[fin]]) + 35) / 125)
                  for f in win if f["t_read"] and num(f[THETA1_COL[fin]]) is not None]
            bot.plot([p[0] for p in rb], [p[1] for p in rb], color=COLORS[fin], lw=1.4, label=fin)
        marks = [(0.0, "SHOOT", "-")]
        if r["lock_ms"]:
            marks.append((float(r["lock_ms"]) / 1000, "user's throw locked", "--"))
        if r["robot_reached_ms"]:
            marks.append((float(r["robot_reached_ms"]) / 1000, "robot reached", ":"))
        for ax in (top, bot):
            for x, label, ls in marks:
                ax.axvline(x, color="#555555", lw=0.8, ls=ls, label=label if ax is bot else None)
            ax.grid(True, color="#e6e6e6", lw=0.5)
            ax.set_ylim(-0.08, 1.12)
            for s in ("top", "right"):
                ax.spines[s].set_visible(False)
        top.set_title(f"Round {n}: user {r['user']}, robot {r['robot']} ({r['mode']})", loc="left")
        bot.set_xlabel("time relative to SHOOT (s)")
        if col == 0:
            top.set_ylabel("user finger curl\n(camera, 0 = open)")
            bot.set_ylabel("robot finger flexion\n(servo read-back, 0 = open)")
    axes[0][-1].legend(loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False, title="finger")
    h, l = axes[1][-1].get_legend_handles_labels()
    axes[1][-1].legend(h[len(FINGERS):], l[len(FINGERS):], loc="center left", bbox_to_anchor=(1.0, 0.5),
                       frameon=False, title="event")
    axes[0][0].set_xlim(-T_BEFORE, T_AFTER)
    fig.tight_layout()
    stamp = os.path.basename(prefix).replace("rps_game_", "")
    out = os.path.join(os.path.dirname(os.path.abspath(prefix)), "figures", f"rps_rounds_{stamp}.png")
    fig.savefig(out, dpi=300)
    print("saved", out)


if __name__ == "__main__":
    main()
