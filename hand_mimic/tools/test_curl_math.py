"""Checkpoint 4 unit test for the curl math (no camera, synthetic hands).

Run:  hand_mimic/run.sh hand_mimic/tools/test_curl_math.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tracker import Calibration, HandResult, finger_distances  # noqa: E402

W, H = 640, 480


def hand(bend, scale=1.0, shift=(0.0, 0.0)):
    """Synthetic flat hand: 21 points, each finger's tip pulled toward its base by 'bend' (0..1).
    scale/shift move the whole hand in the image (= closer/farther, elsewhere)."""
    base = {0: (0.5, 0.8), 1: (0.42, 0.75), 2: (0.38, 0.68), 3: (0.35, 0.6), 4: (0.33, 0.52)}
    for f, x in zip(range(4), (0.42, 0.48, 0.54, 0.6)):
        for j in range(4):
            base[5 + 4 * f + j] = (x, 0.6 - 0.07 * j)
    pts = dict(base)
    for b, tip in ((5, 8), (9, 12), (13, 16), (2, 4)):
        bx, by = base[b]
        for i in range(b + 1, tip + 1):
            px, py = base[i]
            pts[i] = (bx + (px - bx) * (1 - bend), by + (py - by) * (1 - bend))
    cx, cy = 0.5, 0.6
    img = [((x - cx) * scale + cx + shift[0], (y - cy) * scale + cy + shift[1], 0.0) for x, y in
           (pts[i] for i in range(21))]
    world = [((x - cx) * 0.18, (y - cy) * 0.18, 0.0) for x, y in (pts[i] for i in range(21))]  # metres
    return HandResult(img, world, "Right", 0.99)


results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


def main():
    path = os.path.join(tempfile.mkdtemp(), "calibration.json")
    cal = Calibration(path)
    check("empty calibration -> not ready, curl None", not cal.ready() and cal.curls(
        finger_distances(hand(0), W, H))["index"] is None)
    cal.record("open", [finger_distances(hand(0.0), W, H)] * 5)
    cal.record("fist", [finger_distances(hand(0.8), W, H)] * 5)
    check("ready after open + fist", cal.ready("world") and cal.ready("img"))

    for m in ("world", "img"):
        c0 = cal.curls(finger_distances(hand(0.0), W, H), m)
        c1 = cal.curls(finger_distances(hand(0.8), W, H), m)
        ch = cal.curls(finger_distances(hand(0.4), W, H), m)
        check(f"{m}: open -> 0", all(abs(c0[k]) < 1e-9 for k in ("index", "middle", "ring", "thumb")),
              f"(index {c0['index']:.3f})")
        check(f"{m}: fist -> 1", all(abs(c1[k] - 1) < 1e-9 for k in ("index", "middle", "ring", "thumb")),
              f"(index {c1['index']:.3f})")
        check(f"{m}: half bend -> 0.5", abs(ch["index"] - 0.5) < 1e-6, f"(index {ch['index']:.3f})")
        over = cal.curls(finger_distances(hand(1.0), W, H), m)
        raw = cal.curls(finger_distances(hand(1.0), W, H), m, clip=False)
        check(f"{m}: beyond fist clipped to 1", over["index"] == 1.0 and raw["index"] > 1,
              f"(raw {raw['index']:.2f})")

    # image method must not care about the hand's size in the image (= distance to camera)
    far = cal.curls(finger_distances(hand(0.0, scale=0.5, shift=(0.1, -0.05)), W, H), "img")
    check("img: half-size hand (farther away) still reads open", abs(far["index"]) < 1e-9,
          f"(index {far['index']:.3f})")

    cal2 = Calibration(path)
    check("saved to json and reloaded", cal2.ready() and abs(cal2.data["world"]["index"]["open"] -
                                                            cal.data["world"]["index"]["open"]) < 1e-12)
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
