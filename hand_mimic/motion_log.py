"""Record finger motion after a command and measure the move (TASK_PRELIM_UPDATE U0).

record_move() sends one command through HandDriver.set_curl (clamping, speed limit, first-move
confirmation and safe stop all stay in hand_driver.py), then reads back only that finger's 2 servos
in a tight loop (no sleep, ~1 ms per sample) until the finger has settled or duration_s is over.

metrics() turns the samples into numbers. No plotting here.
"""
import time

import numpy as np

from hand_config import FINGERS
from hand_driver import curl_to_angles

TOL = 5.0              # deg: "reached" / "settled" band, as in every earlier checkpoint
STILL_DEG = 0.5        # deg: range of theta1 and theta2 below which the finger counts as still
STILL_S = 0.10         # s: still this long inside TOL -> settled, stop recording
STUCK_S = 0.30         # s: still this long OUTSIDE TOL after moving -> stopped short, stop recording
MOVED_DEG = 2.0        # deg: dead time = command -> first sample moved more than this
# peak speed = largest slope over this window. One read-back step is 0.293 deg, so 10 ms gave only
# multiples of 29.3 deg/s and +-1-step noise inflated it (speed 3: 293 @10 ms, 239 @20, 233 @30, 211 @50;
# logs/speed_test_index_20261208_105502.csv). 30 ms: 9.8 deg/s resolution, stable vs 20 ms.
SPEED_WINDOW_MS = 30.0
FINAL_MS = 50.0        # final error = mean of the last FINAL_MS of samples minus target


def record_move(hand, finger, target_curl, speed, duration_s=4.0, clock=time.perf_counter):
    """Command `finger` to `target_curl` at `speed`; return [(t_ms since command, theta1, theta2)].

    t = 0 is taken just before the command is written. Samples where a servo did not answer are
    skipped. Stops when the finger is within TOL of the target and still for STILL_S, when it has
    stopped moving short of the target for STUCK_S, or after duration_s.
    """
    ids = FINGERS[finger]
    tgt = curl_to_angles(target_curl)
    t0 = clock()
    hand.set_curl(finger, target_curl, speed)
    samples = []
    moved = False
    lo = 0               # index of the oldest sample inside the stillness window
    while True:
        a = hand.read_servos(ids)
        t = clock() - t0
        if a[ids[0]] is None or a[ids[1]] is None:
            if t > duration_s:
                break
            continue
        s = (t * 1000.0, a[ids[0]], a[ids[1]])
        samples.append(s)
        if t > duration_s:
            break
        first = samples[0]
        if not moved and max(abs(s[1] - first[1]), abs(s[2] - first[2])) > MOVED_DEG:
            moved = True
        inside = max(abs(s[1] - tgt[0]), abs(s[2] - tgt[1])) <= TOL
        if not (inside or moved):
            continue
        window_ms = (STILL_S if inside else STUCK_S) * 1000.0
        if s[0] < window_ms:
            continue
        # oldest sample still inside the window (the window can only move forward)
        while lo + 1 < len(samples) and samples[lo + 1][0] <= s[0] - window_ms:
            lo += 1
        if samples[lo][0] > s[0] - window_ms:   # window not fully covered yet
            continue
        if _still(samples[lo:]):
            break
    return samples


def _still(recent):
    t1 = [x[1] for x in recent]
    t2 = [x[2] for x in recent]
    return max(t1) - min(t1) < STILL_DEG and max(t2) - min(t2) < STILL_DEG


def record_group_move(hand, mover, fingers, target_curl, speed, duration_s=4.0, clock=time.perf_counter):
    """Send one group command and sample the selected fingers on a shared time axis."""
    ids = tuple(sid for finger in fingers for sid in FINGERS[finger])
    targets = dict(zip(ids, curl_to_angles(target_curl) * len(fingers)))
    samples = {finger: [] for finger in fingers}
    reference = None
    still_since = None
    moved = False
    t0 = clock()
    mover.set_curls(dict.fromkeys(fingers, target_curl), speed, t=t0)
    while True:
        mover.update(clock())
        angles = hand.read_servos(ids)
        elapsed = clock() - t0
        for finger in fingers:
            first, second = FINGERS[finger]
            if angles[first] is not None and angles[second] is not None:
                samples[finger].append((elapsed * 1000, angles[first], angles[second]))
        if elapsed >= duration_s:
            break
        if mover.busy or any(angles[sid] is None for sid in ids):
            reference = None
            continue
        if reference is None or max(abs(angles[sid] - reference[sid]) for sid in ids) >= STILL_DEG:
            moved = moved or reference is not None
            reference, still_since = angles, elapsed
        within = all(abs(angles[sid] - targets[sid]) <= TOL for sid in ids)
        if within and elapsed - still_since >= STILL_S:
            break
        if moved and not within and elapsed - still_since >= STUCK_S:
            break
    return samples


def metrics(samples, start, target, target2=None):
    """Numbers for one move of theta1 from `start` to `target` (deg).

    Returns dict (times in ms, None if never reached):
      dead_ms      command -> theta1 moved > MOVED_DEG from its first sample
      t10_ms, t90_ms, move_ms   10 % / 90 % of the way start -> target, and the difference
      settle_ms    from then on theta1 stays within TOL of target
      peak_dps     largest |slope| of theta1 over SPEED_WINDOW_MS (deg/s)
      final_err    |mean theta1 of the last FINAL_MS - target|
      final_err2   same for theta2 (only if target2 given)
    """
    if len(samples) < 2:
        raise ValueError("need at least 2 samples")
    t = np.array([s[0] for s in samples], float)
    th = np.array([s[1] for s in samples], float)
    travel = target - start
    if travel == 0:
        raise ValueError("start == target")
    prog = (th - start) / travel

    def first_t(mask):
        idx = np.flatnonzero(mask)
        return float(t[idx[0]]) if idx.size else None

    t10 = first_t(prog >= 0.1)
    t90 = first_t(prog >= 0.9)
    dead = first_t(np.abs(th - th[0]) > MOVED_DEG)
    outside = np.flatnonzero(np.abs(th - target) > TOL)
    if outside.size == 0:
        settle = float(t[0])
    elif outside[-1] + 1 < len(t):
        settle = float(t[outside[-1] + 1])
    else:
        settle = None

    # peak speed: resample on a 1 ms grid, slope over SPEED_WINDOW_MS
    grid = np.arange(t[0], t[-1] + 1e-9, 1.0)
    peak = 0.0
    w = int(round(SPEED_WINDOW_MS))
    if grid.size > w:
        g = np.interp(grid, t, th)
        peak = float(np.max(np.abs(g[w:] - g[:-w])) / (w / 1000.0))

    tail = t >= t[-1] - FINAL_MS
    out = {
        "dead_ms": dead, "t10_ms": t10, "t90_ms": t90,
        "move_ms": (t90 - t10) if (t10 is not None and t90 is not None) else None,
        "settle_ms": settle, "peak_dps": peak,
        "final_err": float(abs(th[tail].mean() - target)),
    }
    if target2 is not None:
        th2 = np.array([s[2] for s in samples], float)
        out["final_err2"] = float(abs(th2[tail].mean() - target2))
    return out
