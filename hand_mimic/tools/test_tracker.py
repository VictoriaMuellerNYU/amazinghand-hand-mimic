"""Checkpoint 3 camera test (no robot). Needs the webcam, so the user runs it.

Run:  hand_mimic/run.sh hand_mimic/tools/test_tracker.py [--no-mirror] [--no-swap] [--seconds 10]

Three phases, each: instruction on screen -> press SPACE -> 3 s countdown -> 10 s recording.
  1. RIGHT hand only   pass: right hand found in >= 90 % of frames, mean FPS >= 20
  2. LEFT hand only    pass: right hand "found" in <= 5 % of frames (left ignored),
                             and a Left label in >= 50 % (proves the hand was seen)
  3. NO hand           pass: state "no hand" in >= 95 % of frames, no crash
Per-frame CSV: hand_mimic/logs/test_tracker_<time>.csv
"""
import argparse
import csv
import os
import statistics
import sys
import time

import cv2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import HandTracker, draw  # noqa: E402

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")
PHASES = [
    ("right", "Show ONLY your RIGHT hand, palm to camera, move it a bit"),
    ("left", "Show ONLY your LEFT hand, palm to camera, move it a bit"),
    ("none", "NO hand in view (hands down / out of the picture)"),
]


def wait_key(tr, lines, until=None):
    """Show live video with text. until=None: wait for SPACE; else run until that time.
    Returns False if the user pressed q/Esc."""
    while True:
        r = tr.read()
        if r is None:
            raise RuntimeError("camera returned no frame")
        if until is not None:
            left = until - time.perf_counter()
            if left <= 0:
                return True
            shown = [*lines, f"starting in {left:.0f} s"]
        else:
            shown = [*lines, "press SPACE to start, q to quit"]
        cv2.imshow("test_tracker", draw(r, shown))
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("q"), 27):
            return False
        if until is None and k == ord(" "):
            return True


def record(tr, phase, seconds, writer):
    rows = []
    t_end = time.perf_counter() + seconds
    while time.perf_counter() < t_end:
        r = tr.read()
        if r is None:
            raise RuntimeError("camera returned no frame")
        labels = [h.label for h in r.hands]
        row = dict(phase=phase, t=r.t_done, right=r.right is not None, n_hands=len(r.hands),
                   n_left=labels.count("Left"), n_right_label=labels.count("Right"),
                   right_score=round(r.right.score, 3) if r.right else "",
                   read_ms=round(r.read_ms, 2), detect_ms=round(r.detect_ms, 2), state=r.state)
        rows.append(row)
        writer.writerow(row)
        left = t_end - time.perf_counter()
        cv2.imshow("test_tracker", draw(r, [f"RECORDING '{phase}'  {left:4.1f} s"]))
        if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
            raise KeyboardInterrupt
    return rows


def summarize(phase, rows):
    n = len(rows)
    ts = [r["t"] for r in rows]
    fps = (n - 1) / (ts[-1] - ts[0]) if n > 1 else 0.0
    gaps = [(b - a) * 1000 for a, b in zip(ts, ts[1:])]
    pct = lambda k: 100.0 * sum(1 for r in rows if k(r)) / n  # noqa: E731
    s = dict(
        phase=phase, frames=n, fps=fps,
        gap_sd=statistics.pstdev(gaps) if gaps else 0, gap_max=max(gaps) if gaps else 0,
        read_ms=statistics.mean(r["read_ms"] for r in rows),
        detect_ms=statistics.mean(r["detect_ms"] for r in rows),
        right=pct(lambda r: r["right"]), left=pct(lambda r: r["n_left"] > 0),
        none=pct(lambda r: r["n_hands"] == 0),
    )
    if phase == "right":
        s["ok"] = s["right"] >= 90 and fps >= 20
    elif phase == "left":
        s["ok"] = s["right"] <= 5 and s["left"] >= 50
    else:
        s["ok"] = s["none"] >= 95
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mirror", action="store_true")
    ap.add_argument("--no-swap", action="store_true", help="don't swap MediaPipe's labels")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--camera", type=int, default=0)
    args = ap.parse_args()

    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.abspath(os.path.join(LOG_DIR, f"test_tracker_{time.strftime('%Y%m%d_%H%M%S')}.csv"))
    tr = HandTracker(camera=args.camera, mirror=not args.no_mirror, swap_labels=not args.no_swap)
    mode = f"mirror={'off' if args.no_mirror else 'on'}, swap_labels={'off' if args.no_swap else 'on'}"
    print(f"{mode}; log {path}")
    summaries = []
    try:
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["phase", "t", "right", "n_hands", "n_left", "n_right_label",
                                              "right_score", "read_ms", "detect_ms", "state"])
            w.writeheader()
            for i, (phase, text) in enumerate(PHASES, 1):
                lines = [f"Phase {i}/3: {text}"]
                if not wait_key(tr, lines):
                    raise KeyboardInterrupt
                wait_key(tr, lines, until=time.perf_counter() + 3)
                summaries.append(summarize(phase, record(tr, phase, args.seconds, w)))
    except KeyboardInterrupt:
        print("stopped by user")
    finally:
        tr.close()
        cv2.destroyAllWindows()

    print(f"\n================ SUMMARY ({mode}) ================")
    print(f"{'phase':<6} {'frames':>6} {'FPS':>5} {'gap sd':>7} {'gap max':>7} {'read ms':>7} {'detect ms':>9} "
          f"{'right %':>7} {'Left %':>6} {'none %':>6}  result")
    for s in summaries:
        print(f"{s['phase']:<6} {s['frames']:>6} {s['fps']:5.1f} {s['gap_sd']:7.1f} {s['gap_max']:7.1f} "
              f"{s['read_ms']:7.1f} {s['detect_ms']:9.1f} {s['right']:7.1f} {s['left']:6.1f} {s['none']:6.1f}"
              f"  {'PASS' if s['ok'] else 'FAIL'}")
    print("(read ms = waiting for the camera; detect ms = MediaPipe; gap = time between frames in ms)")
    done = len(summaries) == len(PHASES)
    print("RESULT:", "OK" if done and all(s["ok"] for s in summaries) else "FAIL" if done else "INCOMPLETE")


if __name__ == "__main__":
    main()
