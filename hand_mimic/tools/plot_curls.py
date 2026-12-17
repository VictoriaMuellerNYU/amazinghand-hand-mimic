"""U2: record_curls CSV -> curls-over-time figure + scores. No camera.

Run:  hand_mimic/run.sh hand_mimic/tools/plot_curls.py hand_mimic/logs/record_curls_<time>.csv [--out PNG]

4 stacked panels (index, middle, ring, thumb): filtered curl (One-Euro) as a line, raw curl faint,
prompts as bands labelled on top; the band is tinted where THAT finger should be bent. Curls are
clipped to [0, 1] as the robot uses them. Saves logs/figures/curls_over_time.png (300 dpi, 3.4 in
wide) and logs/figures/curls_over_time_scores.md (the same scores record_curls.py printed).
"""
import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from record_curls import FINGERS, PHASE_S, PHASES, SCORE_S, clip, read_csv, score_phases  # noqa: E402

FIG_DIR = os.path.join(HERE, "..", "logs", "figures")
LINE, BENT_BAND, BAND, INK, INK_2, GRID = "#2370cd", "#dce9fb", "#f4f4f4", "#1f1f1f", "#5c5c5c", "#e6e6e6"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out", default=os.path.join(FIG_DIR, "curls_over_time.png"))
    args = ap.parse_args()
    rows = [r for r in read_csv(args.csv) if r["phase"] is not None]
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)

    plt.rcParams.update({"font.size": 7, "axes.edgecolor": INK_2, "axes.labelcolor": INK,
                         "xtick.color": INK_2, "ytick.color": INK_2})
    fig, axes = plt.subplots(len(FINGERS), 1, figsize=(3.4, 4.0), sharex=True, constrained_layout=True)
    t_end = len(PHASES) * PHASE_S
    for ax, f in zip(axes, FINGERS):
        for i, (_, short, bent) in enumerate(PHASES):
            if f in bent:
                ax.axvspan(i * PHASE_S, (i + 1) * PHASE_S, color=BENT_BAND, lw=0, zorder=0)
            elif i % 2:
                ax.axvspan(i * PHASE_S, (i + 1) * PHASE_S, color=BAND, lw=0, zorder=0)
        # break the line where the hand was lost (None -> gap)
        t = [r["t_rec"] for r in rows]
        raw = [clip(r[f"raw_{f}"]) if r[f"raw_{f}"] is not None else float("nan") for r in rows]
        flt = [clip(r[f"filt_{f}"]) if r[f"filt_{f}"] is not None else float("nan") for r in rows]
        ax.plot(t, raw, color=LINE, lw=0.6, alpha=0.3)
        ax.plot(t, flt, color=LINE, lw=1.3)
        ax.set_ylim(-0.08, 1.08)
        ax.set_yticks([0, 1])
        ax.set_ylabel(f, rotation=0, ha="right", va="center", labelpad=4)
        ax.grid(True, axis="y", color=GRID, lw=0.5)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.set_xlim(0, t_end)
    for i, (_, short, _) in enumerate(PHASES):
        axes[0].text((i + 0.5) * PHASE_S, 1.16, short, ha="center", va="bottom", fontsize=6, color=INK)
    axes[-1].set_xlabel("time (s)")
    fig.supylabel("curl (0 = open, 1 = bent)", fontsize=7, color=INK)
    fig.savefig(args.out, dpi=300)

    per_phase, checks, summary = score_phases(read_csv(args.csv))
    rel = os.path.relpath(args.csv, os.path.join(HERE, "..", ".."))
    lines = [f"Source: `{rel}` (filtered curl, One-Euro, clipped to [0, 1]; mean over the last {SCORE_S} s "
             f"of each {PHASE_S} s prompt)", "",
             "| Prompt | " + " | ".join(FINGERS) + " | frames (right hand) |",
             "|---|" + "---|" * len(FINGERS) + "---|"]
    for p in per_phase:
        cells = [("--" if p["means"][f] is None else
                  (f"**{p['means'][f]:.2f}**" if f in p["bent"] else f"{p['means'][f]:.2f}")) for f in FINGERS]
        lines.append(f"| {p['label']} | " + " | ".join(cells) + f" | {p['frames']} ({p['hand_frames']}) |")
    lines += ["", f"Right hand in {summary['hand_frames']}/{summary['frames']} frames · FPS mean "
              f"{summary['fps_mean']:.1f}", ""]
    lines += [f"- [{'x' if ok else ' '}] {name} ({detail})" for name, ok, detail in checks]
    lines += ["", f"Figure: `{os.path.relpath(args.out, os.path.join(HERE, '..', '..'))}`"]
    text = "\n".join(lines)
    print(text)
    md = os.path.splitext(args.out)[0] + "_scores.md"
    with open(md, "w") as fh:
        fh.write(text + "\n")
    print(f"\nsaved {os.path.abspath(args.out)}\n      {os.path.abspath(md)}")


if __name__ == "__main__":
    main()
