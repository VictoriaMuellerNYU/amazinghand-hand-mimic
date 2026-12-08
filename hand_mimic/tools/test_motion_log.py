"""U0 unit tests for motion_log.py. NO HARDWARE: synthetic samples and MovingFakeController.

Run:  hand_mimic/run.sh hand_mimic/tools/test_motion_log.py
Exit code 0 = all tests pass.
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import MIDDLE_POS  # noqa: E402
from hand_driver import HandDriver  # noqa: E402
from motion_log import STUCK_S, metrics, record_move  # noqa: E402
from test_clamp import FakeClock, MovingFakeController  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")


def ramp(start, end, t_start=50.0, t_len=500.0, total=800.0, end_offset=0.0):
    """1 ms samples: hold `start`, linear ramp to `end` over t_len ms, hold. theta2 = -theta1."""
    out = []
    for t in np.arange(0.0, total + 0.5, 1.0):
        f = min(1.0, max(0.0, (t - t_start) / t_len))
        th = start + (end - start) * f + (end_offset if f >= 1.0 else 0.0)
        out.append((float(t), th, -th))
    return out


def make(clock, open_start=True, **kw):
    start = {s: (-35.0 if s % 2 else 35.0) for s in range(1, 9)} if open_start else None
    fc = MovingFakeController(start, clock=clock, **kw)
    prompts = []
    d = HandDriver(controller=fc, input_fn=lambda m: prompts.append(m), print_fn=lambda *a: None)
    return fc, d, prompts


def goal_rel(fc, sid):
    return float(np.rad2deg(fc.goal[sid])) - MIDDLE_POS[sid - 1]


def main():
    # ---- 1. metrics on a synthetic ramp: -35 -> 90 in 500 ms starting at 50 ms (250 deg/s)
    m = metrics(ramp(-35, 90), -35, 90, target2=-90)
    check("ramp close: t10 = 100 ms", math.isclose(m["t10_ms"], 100, abs_tol=1), f"(got {m['t10_ms']})")
    check("ramp close: t90 = 500 ms", math.isclose(m["t90_ms"], 500, abs_tol=1), f"(got {m['t90_ms']})")
    check("ramp close: move 10->90 = 400 ms", math.isclose(m["move_ms"], 400, abs_tol=2), f"(got {m['move_ms']})")
    check("ramp close: dead time = 59 ms (first sample > 2 deg)", math.isclose(m["dead_ms"], 59, abs_tol=1),
          f"(got {m['dead_ms']})")
    check("ramp close: settle within 5 deg = 530 ms", math.isclose(m["settle_ms"], 530, abs_tol=1),
          f"(got {m['settle_ms']})")
    check("ramp close: peak speed = 250 deg/s", math.isclose(m["peak_dps"], 250, rel_tol=0.01),
          f"(got {m['peak_dps']:.1f})")
    check("ramp close: final error 0 (theta1 and theta2)", m["final_err"] < 1e-9 and m["final_err2"] < 1e-9)

    # opening the other way gives the same times
    m = metrics(ramp(90, -35), 90, -35)
    check("ramp open: same move time 400 ms", math.isclose(m["move_ms"], 400, abs_tol=2), f"(got {m['move_ms']})")

    # a finger that stops 2.8 deg short (like servo 1 at closed): final error 2.8, still settles
    m = metrics(ramp(-35, 90, end_offset=-2.8), -35, 90)
    check("ramp ending 2.8 deg short: final error 2.8", math.isclose(m["final_err"], 2.8, abs_tol=1e-6),
          f"(got {m['final_err']:.2f})")
    check("ramp ending 2.8 deg short: settle time found", m["settle_ms"] is not None)

    # never reaching 90 %: t90 and move_ms are None, not a made-up number
    m = metrics(ramp(-35, 40), -35, 90)
    check("stops at 60 %: t90 / move / settle are None",
          m["t90_ms"] is None and m["move_ms"] is None and m["settle_ms"] is None)

    # ---- 2. record_move on the moving fake (simulated clock, 0.5 ms per read)
    clk = FakeClock()
    fc, d, prompts = make(clk)
    d.open_hand()                         # first move (asks Enter), hand already open
    n_goals = len([e for e in fc.log if e[0] == "goal"])
    fc.reads.clear()
    samples = record_move(d, "index", 1.0, 3, duration_s=4.0, clock=clk)
    new_goals = [e for e in fc.log if e[0] == "goal"][n_goals:]
    check("Enter asked exactly once (first move)", len(prompts) == 1)
    check("index move writes goals only to servos 1, 2", sorted({e[1] for e in new_goals}) == [1, 2],
          f"(servos written: {sorted({e[1] for e in new_goals})})")
    check("index move reads only servos 1, 2", set(fc.reads) == {1, 2}, f"(read: {sorted(set(fc.reads))})")
    dts = np.diff([s[0] for s in samples])
    check("sample interval ~1 ms (2 reads x 0.5 ms)", math.isclose(float(np.median(dts)), 1.0, abs_tol=0.01),
          f"(median {np.median(dts):.3f} ms, {len(samples)} samples)")
    last = samples[-1]
    check("reaches closed (90, -90)", abs(last[1] - 90) < 0.1 and abs(last[2] + 90) < 0.1,
          f"(last {last[1]:.2f}, {last[2]:.2f})")
    check("stops when settled, long before duration", last[0] < 1000, f"(stopped at {last[0]:.0f} ms)")
    # fake: 60 deg/s per speed unit -> 180 deg/s at speed 3, 125 deg -> 10..90 % = 100 deg -> 556 ms
    m = metrics(samples, samples[0][1], 90, -90)
    check("fake speed 3: move 10->90 = 556 ms", math.isclose(m["move_ms"], 100 / 180 * 1000, abs_tol=3),
          f"(got {m['move_ms']:.1f})")
    # dead time = fake's 45 ms wait + 2 deg at 180 deg/s (11 ms) = 56 ms
    check("fake speed 3: dead time (moved > 2 deg) ~56 ms", 55 <= m["dead_ms"] <= 58, f"(got {m['dead_ms']:.1f})")

    # faster speed -> shorter move
    times = {}
    for sp in (1, 3, 5, 7):
        clk = FakeClock()
        fc, d, _ = make(clk)
        d.open_hand()
        s = record_move(d, "middle", 1.0, sp, duration_s=5.0, clock=clk)
        times[sp] = metrics(s, s[0][1], 90)["move_ms"]
    check("fake: move time decreases 1 > 3 > 5 > 7",
          times[1] > times[3] > times[5] > times[7], "(" + ", ".join(f"{k}: {v:.0f}" for k, v in times.items()) + " ms)")

    # ---- 3. clamping still in the driver: curl 1.5 -> (90, -90)
    clk = FakeClock()
    fc, d, _ = make(clk)
    d.open_hand()
    record_move(d, "ring", 1.5, 3, duration_s=3.0, clock=clk)
    check("curl 1.5 clamped to (90, -90)", math.isclose(goal_rel(fc, 5), 90, abs_tol=1e-6)
          and math.isclose(goal_rel(fc, 6), -90, abs_tol=1e-6), f"(sent {goal_rel(fc, 5):.1f}, {goal_rel(fc, 6):.1f})")

    # ---- 4. blocked finger: stops STUCK_S after it stops moving, not at duration_s
    class Blocked(MovingFakeController):
        def _advance(self):
            super()._advance()
            lim = np.deg2rad(MIDDLE_POS[0] + 60.0)
            self.pos[1] = min(self.pos[1], lim)

    clk = FakeClock()
    fc = Blocked({s: (-35.0 if s % 2 else 35.0) for s in range(1, 9)}, clock=clk)
    d = HandDriver(controller=fc, input_fn=lambda m: "", print_fn=lambda *a: None)
    d.open_hand()
    s = record_move(d, "index", 1.0, 7, duration_s=4.0, clock=clk)
    m = metrics(s, s[0][1], 90)
    check("blocked at 60 deg: stops early (not after 4 s)", s[-1][0] < 1500, f"(stopped at {s[-1][0]:.0f} ms)")
    check("blocked at 60 deg: final error 30, settle None", math.isclose(m["final_err"], 30, abs_tol=0.5)
          and m["settle_ms"] is None, f"(final error {m['final_err']:.1f})")
    check("STUCK_S is longer than the dead time", STUCK_S > 0.1)

    # ---- 5. a servo that does not answer: sample skipped, no crash
    class Flaky(MovingFakeController):
        n = 0
        on = False               # fail only during record_move, not during the driver's torque-on

        def read_present_position(self, sid):
            Flaky.n += 1
            if self.on and Flaky.n % 7 == 0:
                raise RuntimeError("Parsing error")
            return super().read_present_position(sid)

    clk = FakeClock()
    fc = Flaky({s: (-35.0 if s % 2 else 35.0) for s in range(1, 9)}, clock=clk)
    d = HandDriver(controller=fc, input_fn=lambda m: "", print_fn=lambda *a: None)
    d.open_hand()
    fc.on = True
    s = record_move(d, "thumb", 1.0, 3, duration_s=3.0, clock=clk)
    check("missing reads skipped, move still recorded", len(s) > 100 and abs(s[-1][1] - 90) < 0.1,
          f"({len(s)} samples, last {s[-1][1]:.1f})")

    n_ok = sum(results)
    print(f"\n{n_ok}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
