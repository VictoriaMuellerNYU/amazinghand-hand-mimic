"""Checkpoint 5 camera test: compare curl filters on the SAME raw frames (no robot).

Run:  hand_mimic/run.sh hand_mimic/tools/test_smoothing.py      (needs calibration.json)

Phases (SPACE -> 3 s countdown -> record):
  still  5 s  open hand held still (elbow resting): jitter SD per finger for none / avg / euro
  fast  10 s  quick fist <-> open, about 2 per second: each filter must still reach < 0.1 and > 0.9,
              and lag = how much later the filtered curl crosses 0.5 than the raw curl
All three filters run in parallel on the same unclipped raw curls (clipped after filtering).
Per-frame CSV in hand_mimic/logs/.
"""
import csv
import os
import statistics
import sys
import time

import cv2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import (FILTERS, ROBOT_FINGERS, Calibration, CurlFilter, HandTracker, clip01,  # noqa: E402
                     draw, draw_curls, finger_distances)
from test_filters import crossings  # noqa: E402

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")
DEG_PER_CURL = 125.0  # robot: bend = -35 + 125 * curl
PHASES = [
    ("still", "OPEN hand, hold it STILL (rest your elbow), palm to camera", 5),
    ("fast", "Quick FIST <-> OPEN, about 2 per second, palm to camera", 10),
]


def live(tr, lines, calib, until=None):
    while True:
        r = tr.read()
        if r is None:
            raise RuntimeError("camera returned no frame")
        curls = None
        if r.right is not None:
            h, w = r.frame.shape[:2]
            curls = calib.robot_curls(finger_distances(r.right, w, h))
        if until is not None:
            if until - time.perf_counter() <= 0:
                return True
            shown = [*lines, f"starting in {until - time.perf_counter():.0f} s"]
        else:
            shown = [*lines, "press SPACE to start, q to quit"]
        cv2.imshow("test_smoothing", draw_curls(draw(r, shown), curls))
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("q"), 27):
            return False
        if until is None and k == ord(" "):
            return True


def record(tr, phase, seconds, calib, writer):
    filters = {k: CurlFilter(k) for k in FILTERS}
    data = {k: [] for k in FILTERS}   # filter -> list of (t, {finger: unclipped value})
    n = 0
    t_end = time.perf_counter() + seconds
    while time.perf_counter() < t_end:
        r = tr.read()
        if r is None:
            raise RuntimeError("camera returned no frame")
        n += 1
        shown = None
        if r.right is not None:
            h, w = r.frame.shape[:2]
            raw = calib.robot_curls(finger_distances(r.right, w, h), clip=False)
            row = {"phase": phase, "t": round(r.t_capture, 4)}
            for k, f in filters.items():
                v = f(raw, r.t_capture)
                data[k].append((r.t_capture, v))
                for fi in ROBOT_FINGERS:
                    row[f"{k}_{fi}"] = round(v[fi], 4)
            writer.writerow(row)
            shown = clip01(data["euro"][-1][1])
        img = draw_curls(draw(r, [f"RECORDING '{phase}'  {t_end - time.perf_counter():4.1f} s"]), shown,
                         "curl (euro)")
        cv2.imshow("test_smoothing", img)
        if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
            raise KeyboardInterrupt
    return data, n


def main():
    calib = Calibration()
    if not calib.ready_robot():
        print("ERROR: calibration.json missing or incomplete; run tools/test_curl.py first")
        return 1
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.abspath(os.path.join(LOG_DIR, f"test_smoothing_{time.strftime('%Y%m%d_%H%M%S')}.csv"))
    tr = HandTracker()
    print(f"log {path}")
    res = {}
    try:
        with open(path, "w", newline="") as fcsv:
            w = csv.DictWriter(fcsv, fieldnames=["phase", "t"] + [f"{k}_{f}" for k in FILTERS
                                                                   for f in ROBOT_FINGERS])
            w.writeheader()
            for i, (phase, text, secs) in enumerate(PHASES, 1):
                lines = [f"{i}/{len(PHASES)}: {text}"]
                if not live(tr, lines, calib):
                    raise KeyboardInterrupt
                live(tr, lines, calib, until=time.perf_counter() + 3)
                res[phase] = record(tr, phase, secs, calib, w)
    except KeyboardInterrupt:
        print("stopped by user")
    finally:
        tr.close()
        cv2.destroyAllWindows()

    oks = []
    if "still" in res:
        data, n = res["still"]
        skip = 10  # first frames: filters start up
        print(f"\nSTILL: jitter SD per finger (curl units; robot degrees = x {DEG_PER_CURL:.0f}), "
              f"{len(data['none'])}/{n} frames with the right hand")
        print(f"{'filter':<6} " + " ".join(f"{f:>15}" for f in ROBOT_FINGERS) + f" {'mean SD':>9}")
        sds = {}
        for k in FILTERS:
            sds[k] = {f: statistics.pstdev(v[f] for _, v in data[k][skip:]) for f in ROBOT_FINGERS}
            print(f"{k:<6} " + " ".join(f"{sds[k][f]:.4f} ({sds[k][f] * DEG_PER_CURL:4.2f} deg)"
                                         for f in ROBOT_FINGERS)
                  + f" {statistics.mean(sds[k].values()):9.4f}")
    if "fast" in res:
        data, n = res["fast"]
        print(f"\nFAST fist <-> open: {len(data['none'])}/{n} frames with the right hand")
        print(f"{'filter':<6} {'finger':<7} {'min':>5} {'max':>5} {'reach':>6} {'lag ms':>7} {'lag max':>8} "
              f"{'n':>3}")
        for k in FILTERS:
            for f in ROBOT_FINGERS:
                t = [x[0] for x in data[k]]
                y = [x[1][f] for x in data[k]]
                yc = [min(1.0, max(0.0, v)) for v in y]
                ok = min(yc) < 0.1 and max(yc) > 0.9
                lag_txt = ""
                if k != "none":
                    rc = crossings(t, [x[1][f] for x in data["none"]])
                    fc = crossings(t, y)
                    lags = []
                    for tc, up in rc:
                        later = [tf for tf, u in fc if u == up and tc - 0.02 <= tf <= tc + 0.3]
                        if later:
                            lags.append(later[0] - tc)
                    if lags:
                        lag_txt = f"{1000 * statistics.mean(lags):7.1f} {1000 * max(lags):8.1f} {len(lags):>3}"
                oks.append(ok)
                print(f"{k:<6} {f:<7} {min(yc):5.2f} {max(yc):5.2f} {'PASS' if ok else 'FAIL':>6} {lag_txt}")
    done = len(res) == len(PHASES)
    print("\nRESULT:", "OK" if done and all(oks) else "FAIL" if done else "INCOMPLETE",
          "(reach < 0.1 and > 0.9 for every filter and finger)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
