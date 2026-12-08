"""Checkpoint 2 unit tests for hand_driver.py. NO HARDWARE: uses a fake controller.

Run:  hand_mimic/run.sh hand_mimic/tools/test_clamp.py
Exit code 0 = all tests pass.
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import MIDDLE_POS  # noqa: E402
from hand_driver import HandDriver, curl_to_angles  # noqa: E402


class FakeController:
    """Records writes; servos 'move' instantly to their goal while torque is on."""

    def __init__(self, start_rel=None):
        start_rel = start_rel or {s: 0.0 for s in range(1, 9)}
        self.pos = {s: np.deg2rad(MIDDLE_POS[s - 1] + start_rel[s]) for s in range(1, 9)}
        self.goal, self.speed, self.torque = {}, {}, {s: 0 for s in range(1, 9)}
        self.log = []

    def read_present_position(self, sid):
        return [self.pos[sid]]

    def write_goal_speed(self, sid, v):
        self.speed[sid] = v
        self.log.append(("speed", sid, v))

    def write_goal_position(self, sid, rad):
        self.goal[sid] = rad
        self.log.append(("goal", sid, rad))
        if self.torque[sid]:
            self.pos[sid] = rad

    def write_torque_enable(self, sid, v):
        self.torque[sid] = v
        self.log.append(("torque", sid, v))
        if v and sid in self.goal:
            self.pos[sid] = self.goal[sid]


class FakeClock:
    """Simulated time in seconds; MovingFakeController advances it on every read."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += max(0.0, dt)


class MovingFakeController(FakeController):
    """FakeController whose servos TAKE TIME to move (for motion_log tests and dry runs).

    After a goal is written the servo waits `dead_s`, then moves towards the goal at
    `deg_per_s_per_speed` x speed (constant rate, no overshoot). With a FakeClock every read costs
    `read_s` of simulated time, like the ~0.5 ms of a real read. Without one it uses real time.
    Not a model of the real servo's acceleration; good enough to make plots move.
    """

    def __init__(self, start_rel=None, clock=None, read_s=0.0005, dead_s=0.045,
                 deg_per_s_per_speed=60.0):
        super().__init__(start_rel)
        import time
        self.clock = clock or time.perf_counter
        self.fake_clock = clock if isinstance(clock, FakeClock) else None
        self.read_s, self.dead_s, self.rate = read_s, dead_s, deg_per_s_per_speed
        self.goal_t = {}
        self.last_t = self.clock()
        self.reads = []          # servo ids in read order (tests check which servos were read)

    def _advance(self):
        now = self.clock()
        dt = now - self.last_t
        self.last_t = now
        for sid, g in self.goal.items():
            if not self.torque[sid] or now - self.goal_t[sid] < self.dead_s:
                continue
            step = np.deg2rad(self.rate * float(self.speed.get(sid, 1))) * dt
            d = g - self.pos[sid]
            self.pos[sid] = g if abs(d) <= step else self.pos[sid] + np.sign(d) * step

    def read_present_position(self, sid):
        if self.fake_clock is not None:
            self.fake_clock.t += self.read_s
        elif self.read_s:
            import time
            time.sleep(self.read_s)      # real clock: a read takes time, like the bus
        self._advance()
        self.reads.append(sid)
        return [self.pos[sid]]

    def write_goal_position(self, sid, rad):
        self._advance()
        self.goal[sid] = rad
        self.goal_t[sid] = self.clock()
        self.log.append(("goal", sid, rad))

    def write_torque_enable(self, sid, v):
        self._advance()
        self.torque[sid] = v
        self.log.append(("torque", sid, v))

    def read_present_temperature(self, sid):
        return [20.0]


def goal_rel(fc, sid):
    return float(np.rad2deg(fc.goal[sid])) - MIDDLE_POS[sid - 1]


def make(start=None):
    fc = FakeController(start)
    prompts = []
    d = HandDriver(controller=fc, input_fn=lambda msg: prompts.append(msg), print_fn=lambda *a: None)
    return fc, d, prompts


results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")


def main():
    # 1. theta = 120 is clamped to 90 (and -120 to -90)
    fc, d, _ = make()
    d.set_finger("index", 120, -120)
    a1, a2 = goal_rel(fc, 1), goal_rel(fc, 2)
    check("theta 120 -> 90", math.isclose(a1, 90, abs_tol=1e-6) and math.isclose(a2, -90, abs_tol=1e-6),
          f"(sent {a1:.2f}, {a2:.2f}; raw goal deg {np.rad2deg(fc.goal[1]):.2f} = MiddlePos -4 + 90)")

    # 2. curl table
    for curl, exp in [(0, (-35, 35)), (0.5, (27.5, -27.5)), (1, (90, -90)), (1.5, (90, -90)), (-0.3, (-35, 35))]:
        t = curl_to_angles(curl)
        check(f"curl {curl} -> {exp}", np.allclose(t, exp), f"(got {t[0]:.2f}, {t[1]:.2f})")

    # 3. set_curl sends the right absolute goal for every finger (MiddlePos added)
    fc, d, _ = make()
    d.set_curls({"index": 0.5, "middle": 0.5, "ring": 0.5, "thumb": 0.5})
    ok = all(math.isclose(np.rad2deg(fc.goal[s]), MIDDLE_POS[s - 1] + (27.5 if s % 2 else -27.5), abs_tol=1e-6)
             for s in range(1, 9))
    check("curl 0.5: goal = MiddlePos + (27.5, -27.5) on all 8", ok)

    # 4. speed clamp: 0 (= full speed on SCS) -> 1, 10 -> 7, 3 stays 3
    for s_in, s_exp in [(0, 1), (10, 7), (3, 3)]:
        fc, d, _ = make()
        d.set_finger("ring", 0, 0, speed=s_in)
        check(f"speed {s_in} -> {s_exp}", fc.speed[5] == s_exp and fc.speed[6] == s_exp, f"(sent {fc.speed[5]})")

    # 5. NaN is refused, nothing written
    fc, d, _ = make()
    try:
        d.set_finger("index", float("nan"), 0)
        check("NaN refused", False)
    except ValueError:
        check("NaN refused", not any(e[0] == "goal" for e in fc.log))

    # 6. first move asks once, second move does not
    fc, d, prompts = make()
    d.open_hand()
    d.open_hand()
    check("first move waits for Enter exactly once", len(prompts) == 1, f"(prompts: {len(prompts)})")

    # 7. torque on without a jump: before torque-on, each goal = current position
    start = {1: 20.0, 2: -20.0, 3: 0, 4: 0, 5: 0, 6: 0, 7: 90.0, 8: -90.0}
    fc, d, _ = make(start)
    d.set_finger("index", -35, 35)
    first_torque = next(i for i, e in enumerate(fc.log) if e[0] == "torque")
    pre = {e[1]: e[2] for e in fc.log[:first_torque] if e[0] == "goal"}
    ok = all(math.isclose(pre[s], np.deg2rad(MIDDLE_POS[s - 1] + start[s])) for s in range(1, 9))
    check("torque enabled only after goal = present position (no jump)", ok)
    check("thumb not commanded by an index-only move", math.isclose(goal_rel(fc, 7), 90.0, abs_tol=1e-6),
          f"(thumb goal {goal_rel(fc, 7):.1f})")

    # 8. exception inside 'with' -> hand opened at speed 3, then torque off
    fc, d, _ = make()
    try:
        with d:
            d.set_curls({"index": 1, "middle": 1, "ring": 1, "thumb": 1})
            raise RuntimeError("simulated error")
    except RuntimeError:
        pass
    opened = all(math.isclose(goal_rel(fc, s), -35 if s % 2 else 35, abs_tol=1e-6) for s in range(1, 9))
    torque_off = all(v == 0 for v in fc.torque.values())
    last_speeds = {e[1]: e[2] for e in fc.log if e[0] == "speed"}
    check("error -> open hand (-35/35) at speed 3, then torque off",
          opened and torque_off and all(v == 3 for v in last_speeds.values()))

    # 9. Ctrl+C inside 'with' -> safe stop, exception swallowed (no traceback)
    fc, d, _ = make()
    swallowed = True
    try:
        with d:
            d.set_curl("index", 1)
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        swallowed = False
    check("Ctrl+C -> safe stop, exits quietly", swallowed and all(v == 0 for v in fc.torque.values()))

    # 10. after a stop the driver refuses to move
    try:
        d.set_curl("index", 0)
        check("no moves after safe_stop", False)
    except RuntimeError:
        check("no moves after safe_stop", True)

    n_ok = sum(results)
    print(f"\n{n_ok}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
