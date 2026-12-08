"""Checkpoint 3 diagnostic: where does the frame time go with a hand in view?

Run:  hand_mimic/run.sh hand_mimic/tools/diag_fps.py
Hold your RIGHT hand in view the whole time (~40 s). Press SPACE to start.
Each setting runs 7 s (first 1 s ignored) and reports, per frame (ms):
  read = waiting for the camera, prep = flip + colour, detect = MediaPipe,
  show = drawing + imshow + waitKey, and the resulting FPS.
"""
import os
import statistics
import sys
import time

import cv2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import HandTracker, draw  # noqa: E402

CONFIGS = [  # name, num_hands, (w, h) or None = camera default, threaded
    ("A old: 2 hands, 1280x720", 2, (1280, 720), False),
    ("B 1 hand, 1280x720", 1, (1280, 720), False),
    ("C 2 hands, 640x480", 2, (640, 480), False),
    ("D 2 hands, 1280x720, threaded", 2, (1280, 720), True),
    ("E 2 hands, 640x480, threaded", 2, (640, 480), True),
]


def run_config(name, num_hands, size, threaded, seconds=7.0, warmup=1.0):
    w, h = size
    tr = HandTracker(num_hands=num_hands, width=w, height=h, threaded=threaded)
    rows = []
    t_start = time.perf_counter()
    try:
        while time.perf_counter() - t_start < seconds:
            r = tr.read()
            if r is None:
                raise RuntimeError("camera returned no frame")
            t0 = time.perf_counter()
            img = draw(r, [name])
            cv2.imshow("diag_fps", img)
            k = cv2.waitKey(1) & 0xFF
            show_ms = (time.perf_counter() - t0) * 1000
            if k in (ord("q"), 27):
                raise KeyboardInterrupt
            if time.perf_counter() - t_start >= warmup:
                rows.append((time.perf_counter(), r.read_ms, r.prep_ms, r.detect_ms, show_ms,
                             r.right is not None, img.shape[1], img.shape[0],
                             any(hh.label == "Left" for hh in r.hands), not r.hands))
    finally:
        tr.close()
    ts = [x[0] for x in rows]
    fps = (len(ts) - 1) / (ts[-1] - ts[0])
    m = lambda i: statistics.mean(x[i] for x in rows)  # noqa: E731
    right = 100.0 * sum(x[5] for x in rows) / len(rows)
    left = 100.0 * sum(x[8] for x in rows) / len(rows)
    none = 100.0 * sum(x[9] for x in rows) / len(rows)
    return dict(name=name, size=f"{rows[0][6]}x{rows[0][7]}", fps=fps, read=m(1), prep=m(2),
                detect=m(3), show=m(4), right=right, left=left, none=none)


def main():
    # wait for SPACE with a live preview
    tr = HandTracker()
    while True:
        r = tr.read()
        cv2.imshow("diag_fps", draw(r, ["Hold your RIGHT hand in view for ~40 s", "press SPACE to start"]))
        k = cv2.waitKey(1) & 0xFF
        if k == ord(" "):
            break
        if k in (ord("q"), 27):
            tr.close()
            return
    tr.close()

    results = []
    try:
        for cfg in CONFIGS:
            print("running", cfg[0], flush=True)
            results.append(run_config(*cfg))
    except KeyboardInterrupt:
        print("stopped")
    finally:
        cv2.destroyAllWindows()

    print(f"\n{'setting':<32} {'image':>9} {'FPS':>5} {'read':>6} {'prep':>5} {'detect':>6} {'show':>5} {'right%':>6} {'Left%':>6} {'none%':>6}")
    for s in results:
        print(f"{s['name']:<32} {s['size']:>9} {s['fps']:5.1f} {s['read']:6.1f} {s['prep']:5.1f} "
              f"{s['detect']:6.1f} {s['show']:5.1f} {s['right']:6.1f} {s['left']:6.1f} {s['none']:6.1f}")
    print("(all times in ms per frame)")


if __name__ == "__main__":
    main()
