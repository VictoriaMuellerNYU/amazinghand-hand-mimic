"""Checkpoint 4 camera test: finger curl + calibration (no robot). The user runs it.

Run:  hand_mimic/run.sh hand_mimic/tools/test_curl.py [--skip-calib]   (--skip-calib = keep calibration.json)

Guided phases (instruction on screen -> SPACE -> 3 s countdown -> record):
  calib_open, calib_fist  (1.5 s each, saved to hand_mimic/calibration.json; skipped with --skip-calib)
  open   all curls < 0.1          fist    all curls > 0.9
  index / middle / ring / thumb   that finger > 0.7, the others < 0.2
  far    step back ~50 cm, open hand: |curl - open-phase curl| < 0.1
  still  open hand held still 5 s: raw jitter SD per finger (the "before" number for checkpoint 5)
Scored for the chosen 'mixed' combination (tracker.CURL_SOURCE: img for index/middle/ring,
world thumb_alt for the thumb) and, for comparison, the 4 pure combinations. Per-frame CSV in hand_mimic/logs/.
"""
import argparse
import csv
import os
import statistics
import sys
import time

import cv2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import (CURL_SOURCE, METHODS, SEGMENTS, Calibration, HandTracker, draw,  # noqa: E402
                     draw_curls, finger_distances)

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")
CALIB = [
    ("calib_open", "CALIBRATE: OPEN hand, fingers straight, palm to camera", 1.5),
    ("calib_fist", "CALIBRATE: FIST, thumb folded over the fingers, palm side to camera", 1.5),
]
PHASES = [
    ("open", "OPEN hand, fingers straight, palm to camera", 3),
    ("fist", "FIST (thumb folded over the fingers)", 3),
    ("index", "Bend ONLY the INDEX finger fully, others straight", 3),
    ("middle", "Bend ONLY the MIDDLE finger fully, others straight", 3),
    ("ring", "Bend ONLY the RING finger fully, others straight", 3),
    ("thumb", "Fold ONLY the THUMB into the palm, others straight", 3),
    ("far", "Step back ~50 cm, OPEN hand, palm to camera", 3),
    ("still", "OPEN hand, hold it STILL (rest your elbow)", 5),
]


def live(tr, lines, calib, until=None):
    """Live view; until=None waits for SPACE. Returns False on q/Esc."""
    while True:
        r = tr.read()
        if r is None:
            raise RuntimeError("camera returned no frame")
        curls = None
        if r.right is not None and calib.ready_robot():
            h, w = r.frame.shape[:2]
            curls = calib.robot_curls(finger_distances(r.right, w, h))
        if until is not None:
            left = until - time.perf_counter()
            if left <= 0:
                return True
            shown = [*lines, f"starting in {left:.0f} s"]
        else:
            shown = [*lines, "press SPACE to start, q to quit"]
        cv2.imshow("test_curl", draw_curls(draw(r, shown), curls))
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("q"), 27):
            return False
        if until is None and k == ord(" "):
            return True


def record(tr, phase, seconds, calib, writer):
    samples, n_frames = [], 0
    t_end = time.perf_counter() + seconds
    while time.perf_counter() < t_end:
        r = tr.read()
        if r is None:
            raise RuntimeError("camera returned no frame")
        n_frames += 1
        curls = None
        row = {"phase": phase, "t": round(r.t_done, 4), "right": r.right is not None}
        if r.right is not None:
            h, w = r.frame.shape[:2]
            d = finger_distances(r.right, w, h)
            samples.append(d)
            for m in METHODS:
                raw = calib.curls(d, m, clip=False) if calib.ready(m) else {}
                for k in SEGMENTS:
                    row[f"{m}_d_{k}"] = round(d[m][k], 5)
                    row[f"{m}_c_{k}"] = round(raw[k], 4) if raw.get(k) is not None else ""
            if calib.ready_robot():
                curls = calib.robot_curls(d)
        writer.writerow(row)
        img = draw_curls(draw(r, [f"RECORDING '{phase}'  {t_end - time.perf_counter():4.1f} s"]), curls)
        cv2.imshow("test_curl", img)
        if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
            raise KeyboardInterrupt
    return samples, n_frames


COMBOS = {  # name -> {robot finger: (method, segment)}; the first one is the one that counts
    "mixed (chosen)": CURL_SOURCE,
    **{f"{m} + {tk}": {**{f: (m, f) for f in ("index", "middle", "ring")}, "thumb": (m, tk)}
       for m in METHODS for tk in ("thumb", "thumb_alt")},
}
FINGERS = ["index", "middle", "ring", "thumb"]


def stats(samples, calib, source):
    """{robot finger: (mean clipped curl, SD of raw curl)} for one combination"""
    clipped = [calib.robot_curls(s, source) for s in samples]
    raw = [calib.robot_curls(s, source, clip=False) for s in samples]
    return {f: (statistics.mean(c[f] for c in clipped), statistics.pstdev(r[f] for r in raw))
            for f in FINGERS}


def judge(phase, st, open_st):
    """pass/fail for one phase of one combination. Returns (ok, text with the deciding numbers)."""
    mean = {f: st[f][0] for f in FINGERS}
    if phase == "open":
        worst = max(mean, key=mean.get)
        return mean[worst] < 0.1, f"max {mean[worst]:.2f} ({worst})"
    if phase == "fist":
        worst = min(mean, key=mean.get)
        return mean[worst] > 0.9, f"min {mean[worst]:.2f} ({worst})"
    if phase in FINGERS:
        others = {f: v for f, v in mean.items() if f != phase}
        worst = max(others, key=others.get)
        return mean[phase] > 0.7 and others[worst] < 0.2, \
            f"{phase} {mean[phase]:.2f}, worst other {worst} {others[worst]:.2f}"
    if phase == "far":
        diffs = {f: abs(mean[f] - open_st[f][0]) for f in FINGERS}
        worst = max(diffs, key=diffs.get)
        return diffs[worst] < 0.1, f"max change {diffs[worst]:.2f} ({worst})"
    if phase == "still":
        return True, "SD " + " ".join(f"{f} {st[f][1]:.3f}" for f in FINGERS)
    return True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-calib", action="store_true", help="use the existing calibration.json")
    ap.add_argument("--camera", type=int, default=0)
    args = ap.parse_args()

    calib = Calibration()
    if args.skip_calib and not all(calib.ready(m) for m in METHODS):
        print("ERROR: --skip-calib but calibration.json is missing or incomplete")
        return 1
    phases = ([] if args.skip_calib else CALIB) + PHASES

    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.abspath(os.path.join(LOG_DIR, f"test_curl_{time.strftime('%Y%m%d_%H%M%S')}.csv"))
    fields = ["phase", "t", "right"] + [f"{m}_{x}_{k}" for m in METHODS for x in "dc" for k in SEGMENTS]
    tr = HandTracker(camera=args.camera)
    print(f"log {path}")
    results = {}  # phase -> (samples, n_frames)
    try:
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for i, (phase, text, secs) in enumerate(phases, 1):
                lines = [f"{i}/{len(phases)}: {text}"]
                if not live(tr, lines, calib):
                    raise KeyboardInterrupt
                live(tr, lines, calib, until=time.perf_counter() + 3)
                samples, n = record(tr, phase, secs, calib, w)
                if phase.startswith("calib_"):
                    if len(samples) < 10:
                        print(f"ERROR: {phase}: only {len(samples)} frames with the right hand; not saved")
                        return 1
                    calib.record(phase[len("calib_"):], samples)
                    print(f"{phase}: saved from {len(samples)} frames")
                else:
                    results[phase] = (samples, n)
    except KeyboardInterrupt:
        print("stopped by user")
    finally:
        tr.close()
        cv2.destroyAllWindows()

    if not all(calib.ready(m) for m in METHODS):
        print("no complete calibration; nothing to evaluate")
        return 1

    print("\nCalibration distances (open -> fist):")
    for m in METHODS:
        unit = "m" if m == "world" else "x palm"
        print(f"  {m:<5} " + "  ".join(
            f"{k} {calib.data[m][k]['open']:.3f}->{calib.data[m][k]['fist']:.3f}" for k in SEGMENTS) + f"  ({unit})")

    print("\nMean curl per phase, each method and segment (0 = open, 1 = fist):")
    print(f"{'phase':<7} {'method':<6} {'frames':>9} " + " ".join(f"{k:>9}" for k in SEGMENTS))
    for phase, (samples, n) in results.items():
        if not samples:
            print(f"{phase:<7} no right-hand frames ({n} frames)")
            continue
        for m in METHODS:
            means = {k: statistics.mean(calib.curls(x, m)[k] for x in samples) for k in SEGMENTS}
            print(f"{phase:<7} {m:<6} {len(samples):>4}/{n:<4} " + " ".join(f"{means[k]:9.2f}" for k in SEGMENTS))

    print("\nPASS/FAIL per test and combination:")
    all_ok = {}
    for combo, source in COMBOS.items():
        print(f"--- {combo}: " + ", ".join(f"{f}={m}/{k}" for f, (m, k) in source.items()))
        oks = []
        open_st = stats(results["open"][0], calib, source) if results.get("open", ([],))[0] else None
        for phase, (samples, n) in results.items():
            if not samples or (phase == "far" and open_st is None):
                print(f"  {phase:<7} FAIL (no right-hand frames)")
                oks.append(False)
                continue
            ok, txt = judge(phase, stats(samples, calib, source), open_st)
            if len(samples) / n < 0.8:
                ok, txt = False, txt + f" (right hand only in {len(samples) / n:.0%} of frames)"
            oks.append(ok)
            print(f"  {phase:<7} {'PASS' if ok else 'FAIL'}  {txt}")
        all_ok[combo] = all(oks) and len(results) == len(PHASES)
    print("\nRESULT per combination: " + ", ".join(f"{c}: {'OK' if v else 'FAIL'}" for c, v in all_ok.items()))
    print("RESULT (chosen = mixed):", "OK" if all_ok["mixed (chosen)"] else "FAIL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
