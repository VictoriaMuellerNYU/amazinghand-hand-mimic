"""Checkpoint 1: read the present position of all 8 servos. READ ONLY.

Writes nothing to the servos (no goal position, no speed, no torque change), so the
hand cannot move.

Run:  conda run --no-capture-output -n amazinghand python hand_mimic/tools/read_positions.py [--port P] [--repeat N]
Exit code 0 = 8/8 servos answered, 1 = some or all did not, 2 = port could not be opened.
"""
import argparse
import os
import sys
import time

import numpy as np
from rustypot import Scs0009PyController

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import BAUDRATE, FINGERS, MIDDLE_POS, SERVO_IDS, find_port  # noqa: E402

TIMEOUT_S = 0.1  # per request; 8 dead servos -> about 1 s in total, never a hang


def scalar(v):
    """rustypot may return a float or a 1-element list; accept both."""
    if isinstance(v, (list, tuple, np.ndarray)):
        return float(v[0])
    return float(v)


def read_one(c, sid, reader):
    t0 = time.perf_counter()
    try:
        v = scalar(reader(c, sid))
        return v, None, time.perf_counter() - t0
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", help="serial port (default: auto-detect)")
    ap.add_argument("--repeat", type=int, default=1, help="number of read rounds")
    args = ap.parse_args()

    try:
        port = args.port or find_port()
    except RuntimeError as e:
        print("ERROR:", e)
        return 2
    try:
        c = Scs0009PyController(serial_port=port, baudrate=BAUDRATE, timeout=TIMEOUT_S)
    except Exception as e:
        print(f"ERROR: cannot open {port}: {type(e).__name__}: {e}")
        return 2
    print(f"port {port} @ {BAUDRATE} baud, timeout {TIMEOUT_S} s (read only, nothing written)")

    has_voltage = hasattr(c, "read_present_voltage")
    answered = 0
    for r in range(args.repeat):
        if args.repeat > 1:
            print(f"\n--- round {r + 1}/{args.repeat}")
        print(f"{'finger':<7} {'id':>2} {'raw deg':>8} {'rel deg':>8} {'volt':>5} {'ms':>6}  status")
        answered = 0
        t_round = time.perf_counter()
        for finger, ids in FINGERS.items():
            for sid in ids:
                pos, err, dt = read_one(c, sid, lambda c, i: c.read_present_position(i))
                volt = None
                if pos is not None and has_voltage:
                    v, _, _ = read_one(c, sid, lambda c, i: c.read_present_voltage(i))
                    volt = None if v is None else v / 10.0  # register unit is 0.1 V
                if pos is None:
                    print(f"{finger:<7} {sid:>2} {'-':>8} {'-':>8} {'-':>5} {dt*1000:6.1f}  NO ANSWER ({err})")
                    continue
                answered += 1
                raw = float(np.rad2deg(pos))
                rel = raw - MIDDLE_POS[sid - 1]
                vs = f"{volt:5.1f}" if volt is not None else "    ?"
                print(f"{finger:<7} {sid:>2} {raw:8.1f} {rel:8.1f} {vs} {dt*1000:6.1f}  ok")
        print(f"round time {(time.perf_counter() - t_round)*1000:.0f} ms")

    print(f"\n{answered}/{len(SERVO_IDS)} servos answered")
    if answered == 0:
        print("RESULT: FAIL - no servo answered. Is the 5 V supply plugged into the driver "
              "and the servo cable fully in? (USB alone does not power the servos)")
        return 1
    if answered < len(SERVO_IDS):
        print("RESULT: FAIL - some servos did not answer (check the cable / IDs)")
        return 1
    print("RESULT: OK (rel deg = reading minus MiddlePos; an open hand reads about -35 / +35)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
