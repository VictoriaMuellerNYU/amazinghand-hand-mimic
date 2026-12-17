"""Block diagram of the system for the report: RPS, mimic and control-interface paths into one servo driver.

    hand_mimic/run.sh hand_mimic/tools/plot_pipeline.py           # with the control interface
    hand_mimic/run.sh hand_mimic/tools/plot_pipeline.py --no-ui   # without it, deliverables renumbered
Saves logs/figures/pipeline.png or pipeline_no_ui.png (300 dpi).
"""
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

INK, MUTED, EDGE = "#000000", "#333333", "#000000"
FILL = {"D3": "white", "D4": "white", "D2": "white", "D1": "white"}
plt.rcParams.update({"font.family": "serif", "font.serif": ["Times New Roman", "Times"], "mathtext.fontset": "stix"})

# (x, y, width, title, detail, deliverable tag)
W, H = 1.76, 0.50
BOXES = [
    (0.00, 0.62, "Webcam", "640 × 480, 28 FPS", "D3"),
    (2.06, 0.62, "MediaPipe", "21 hand landmarks", "D3"),
    (4.12, 0.62, "Finger curls", "0 = open, 1 = fist,\nOne-Euro filter", "D3"),
    (6.18, 0.62, "RPS game", "reads user's throw,\nchooses robot throw", "D4"),
    (6.18, 0.00, "Mimic", "curl → θ1, θ2\n(two servos per finger)", "D3"),
    (6.18, -0.62, "Control UI", "poses, one finger,\nspeed 1–7", "D2"),
    (8.24, 0.00, "Servo driver", "angle, speed limits;\nsafe stop", "D1"),
    (10.30, 0.00, "AmazingHand", "8 servos, 4 fingers,\nangle read-back", "D1"),
]


# --no-ui: no control interface; tracking/mimic become D2 and the RPS game D3
NO_UI_TAGS = {"D3": "D2", "D4": "D3", "D1": "D1"}


def main():
    no_ui = "--no-ui" in sys.argv[1:]
    boxes = [b for b in BOXES if not (no_ui and b[2] == "Control UI")]
    if no_ui:
        boxes = [(x, y, t, d, NO_UI_TAGS[tag]) for x, y, t, d, tag in boxes]
    fig, ax = plt.subplots(figsize=(7.0, 1.08 if no_ui else 1.45))
    ax.set_xlim(-0.05, 12.11)
    ax.set_ylim(-0.04 if no_ui else -0.66, 1.16)
    ax.axis("off")
    centers = {}
    for x, y, title, detail, tag in boxes:
        ax.add_patch(FancyBboxPatch((x, y), W, H, boxstyle="round,pad=0,rounding_size=0.0",
                                    fc=FILL[tag], ec=EDGE, lw=0.6))
        ax.text(x + W / 2 - 0.16, y + H - 0.12, title, ha="center", va="center", fontsize=7.2, weight="bold", color=INK)
        ax.text(x + W / 2, y + 0.17, detail, ha="center", va="center", fontsize=6.0, color=MUTED, linespacing=1.1)
        ax.text(x + W - 0.05, y + H - 0.04, tag, ha="right", va="top", fontsize=5.5, color=MUTED, style="italic")
        centers[title] = (x, y)

    def arrow(a, b, ya=None, yb=None, xa_off=W):
        (xa, ya0), (xb, yb0) = centers[a], centers[b]
        p = FancyArrowPatch((xa + xa_off, (ya if ya is not None else ya0 + H / 2)),
                            (xb, (yb if yb is not None else yb0 + H / 2)),
                            arrowstyle="-|>", mutation_scale=7, lw=0.8, color=INK, shrinkA=1, shrinkB=1)
        ax.add_patch(p)

    arrow("Webcam", "MediaPipe")
    arrow("MediaPipe", "Finger curls")
    arrow("Finger curls", "RPS game")
    arrow("Finger curls", "Mimic", ya=0.62, xa_off=W * 0.75)
    arrow("RPS game", "Servo driver", yb=H * 0.80)
    arrow("Mimic", "Servo driver")
    if not no_ui:
        arrow("Control UI", "Servo driver", yb=H * 0.20)
    arrow("Servo driver", "AmazingHand")
    name = "pipeline_no_ui.png" if no_ui else "pipeline.png"
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs", "figures", name)
    fig.savefig(os.path.abspath(out), dpi=300, bbox_inches="tight", pad_inches=0.02)
    print("saved", os.path.abspath(out))


if __name__ == "__main__":
    main()
