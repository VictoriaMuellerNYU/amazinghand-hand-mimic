"""Checkpoint 6 unit test for camera_hand.Mimic (no camera, no robot: fake driver).

Run:  hand_mimic/run.sh hand_mimic/tools/test_mimic_logic.py
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from camera_hand import LOST_AFTER_S, Mimic, curls_to_targets  # noqa: E402
from hand_driver import HandDriver  # noqa: E402
from test_clamp import FakeController  # noqa: E402

FINGERS = ["index", "middle", "ring", "thumb"]
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


class FakeDriver:
    def __init__(self):
        self.calls = []

    def set_pose(self, pose, speed):
        self.calls.append((dict(pose), speed))


def same(curl):
    return {f: curl for f in FINGERS}


def main():
    # 1. table
    for c, exp in ((0, (-35, 35)), (0.5, (27.5, -27.5)), (1, (90, -90))):
        t = curls_to_targets({"index": c})["index"]
        check(f"curl {c} -> {exp}", all(math.isclose(a, b) for a, b in zip(t, exp)), f"(got {t})")

    # 2. any input stays inside [-90, 90] (curls are clipped before mapping; raw can be < 0 or > 1)
    rnd = random.Random(3)
    m = Mimic(None, "euro")
    worst = 0.0
    for i in range(5000):
        raw = {f: rnd.uniform(-2, 3) for f in FINGERS}
        m.step(raw, i / 28)
        worst = max(worst, max(abs(a) for t in m.targets.values() for a in t))
    check("5000 random raw curls in [-2, 3]: every target within [-90, 90]", worst <= 90.0,
          f"(max |angle| {worst:.2f})")

    # 3. first frame sends all fingers; dead band
    d = FakeDriver()
    m = Mimic(d, "none", deadband=2.0)
    m.step(same(0.0), 0.0)
    check("first frame sends all 4 fingers at speed 3", len(d.calls) == 1 and len(d.calls[0][0]) == 4
          and d.calls[0][1] == 3)
    m.step(same(0.01), 1 / 28)          # 1.25 deg change -> not sent
    check("change of 1.25 deg (< 2) is not sent", len(d.calls) == 1)
    m.step({**same(0.0), "index": 0.02}, 2 / 28)   # 2.5 deg on index only
    check("change of 2.5 deg on index sends only index", len(d.calls) == 2 and list(d.calls[1][0]) == ["index"],
          f"(sent {list(d.calls[-1][0])})")

    # 4. hand lost -> nothing sent (hold), state text, filter restarts on return
    d = FakeDriver()
    m = Mimic(d, "euro")
    t = 0.0
    for _ in range(20):
        m.step(same(0.8), t)
        t += 1 / 28
    n = len(d.calls)
    states = []
    for _ in range(40):                 # ~1.4 s without a hand
        states.append(m.step(None, t))
        t += 1 / 28
    check("hand lost 1.4 s: no commands sent (robot holds)", len(d.calls) == n)
    check("state says HAND LOST after 0.5 s", "HAND LOST" in states[-1] and "HAND LOST" not in states[5],
          f"(after 0.18 s: '{states[5]}')")
    m.step(same(0.0), t)                # hand back, open
    check("hand back after > 0.5 s: filter restarted, first value not smoothed",
          math.isclose(m.curls["index"], 0.0), f"(curl {m.curls['index']:.3f})")
    check(f"lost threshold is {LOST_AFTER_S} s", LOST_AFTER_S == 0.5)

    # 5. through the REAL driver (fake servos): clamping and goal = MiddlePos + angle
    fc = FakeController()
    drv = HandDriver(controller=fc, input_fn=lambda m: None, print_fn=lambda *a: None)
    m = Mimic(drv, "none")
    m.step({"index": 1.7, "middle": 0.5, "ring": -0.4, "thumb": 1.0}, 0.0)
    got = {f: (drv.targets[a], drv.targets[b]) for f, (a, b) in
           zip(FINGERS, ((1, 2), (3, 4), (5, 6), (7, 8)))}
    exp = {"index": (90, -90), "middle": (27.5, -27.5), "ring": (-35, 35), "thumb": (90, -90)}
    check("real driver: curls 1.7 / 0.5 / -0.4 / 1.0 -> 90 / 27.5 / -35 / 90", got == exp, f"(got {got})")

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
