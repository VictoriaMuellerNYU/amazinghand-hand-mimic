"""Checkpoint 2 hardware test: the hand MOVES. Speed 3 throughout.

Run (from the project folder):
  conda run --no-capture-output -n amazinghand python hand_mimic/tools/test_driver.py            # pose sequence
  conda run --no-capture-output -n amazinghand python hand_mimic/tools/test_driver.py --ctrlc    # Ctrl+C test

Sequence: open -> half (curl 0.5) -> closed -> open, then each finger alone: close, open.
After every move it waits until the servos settle and reads back all 8 servos:
  - err = read-back minus target, for every commanded servo (pass: |err| <= 5 deg)
  - for single-finger moves: how far the OTHER fingers moved (pass: < 2 deg)
Every reading goes to hand_mimic/logs/test_driver_<time>.csv.
At the end the hand opens slowly and torque goes off (and the torque register is read back).
"""
import argparse
import csv
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import CLOSED, FINGERS, OPEN, SERVO_IDS  # noqa: E402
from hand_driver import HandDriver  # noqa: E402

TOL = 5.0
OTHERS_TOL = 2.0
LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")


def fmt(v):
    return f"{v:6.1f}" if v is not None else "     -"


def run_step(hand, name, pose, writer, results, moved_fingers=None):
    before = hand.read_angles()
    hand.set_pose(pose)
    angles, dt, why = hand.wait_settled(tol=TOL, timeout=4.0)
    time.sleep(0.3)  # let it come to rest, then read again
    angles = hand.read_angles()
    errs = hand.errors(angles)
    cmd_ids = [sid for f in pose for sid in FINGERS[f]]
    max_err = max(abs(errs[s]) for s in cmd_ids if s in errs)
    others = [s for s in SERVO_IDS if s not in cmd_ids]
    max_other = max((abs(angles[s] - before[s]) for s in others
                     if angles[s] is not None and before[s] is not None), default=0.0)
    ok = max_err <= TOL and (moved_fingers is None or max_other < OTHERS_TOL)
    results.append((name, max_err, max_other if moved_fingers else None, ok, dt, why))

    print(f"\n== {name}   settled in {dt:.2f} s ({why})")
    print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
    print("target " + " ".join(fmt(hand.targets[s]) for s in SERVO_IDS))
    print("  read " + " ".join(fmt(angles[s]) for s in SERVO_IDS))
    print("   err " + " ".join(fmt(errs.get(s)) for s in SERVO_IDS))
    line = f"   max |err| commanded = {max_err:.1f} deg"
    if moved_fingers:
        line += f" | other fingers moved max {max_other:.1f} deg"
    print(line + ("   PASS" if ok else "   FAIL"))
    for s in SERVO_IDS:
        writer.writerow([time.time(), name, s, hand.targets[s], angles[s], errs.get(s),
                         s in cmd_ids, f"{dt:.3f}", why])


def sequence(hand, writer):
    results = []
    all_f = list(FINGERS)
    run_step(hand, "open", {f: OPEN for f in all_f}, writer, results)
    run_step(hand, "half (curl 0.5)", {f: (27.5, -27.5) for f in all_f}, writer, results)
    run_step(hand, "closed", {f: CLOSED for f in all_f}, writer, results)
    run_step(hand, "open", {f: OPEN for f in all_f}, writer, results)
    for f in all_f:
        run_step(hand, f"{f} close alone", {f: CLOSED}, writer, results, moved_fingers=[f])
        run_step(hand, f"{f} open alone", {f: OPEN}, writer, results, moved_fingers=[f])

    print("\n================ SUMMARY ================")
    print(f"{'step':<20} {'max|err|':>8} {'others':>7} {'settle s':>8}  result")
    for name, me, mo, ok, dt, why in results:
        mo_s = f"{mo:7.1f}" if mo is not None else "      -"
        print(f"{name:<20} {me:8.1f} {mo_s} {dt:8.2f}  {'PASS' if ok else 'FAIL'} ({why})")
    worst = max(r[1] for r in results)
    worst_other = max((r[2] for r in results if r[2] is not None), default=0)
    print(f"\nmax read-back error over all steps: {worst:.1f} deg (limit {TOL})")
    print(f"max movement of non-commanded fingers: {worst_other:.1f} deg (limit {OTHERS_TOL})")
    print("RESULT:", "OK" if all(r[3] for r in results) else "FAIL")


def ctrlc_test(hand, writer):
    hand.open_hand()
    hand.wait_settled()
    time.sleep(0.5)
    print("\n>>> Closing the hand at speed 3. PRESS Ctrl+C NOW, while the fingers are moving. <<<")
    time.sleep(1.0)
    hand.set_pose({f: CLOSED for f in FINGERS})
    t0 = time.perf_counter()
    last = None
    try:
        while time.perf_counter() - t0 < 10:
            last = hand.read_angles()
            writer.writerow([time.time(), "ctrlc closing", 0, None, last[1], None, True, "", ""])
            time.sleep(0.02)
        print("No Ctrl+C within 10 s; opening normally.")
    except KeyboardInterrupt:
        t = time.perf_counter() - t0
        print(f"\nCtrl+C at {t:.2f} s into the close. Angles at that moment (target closed = 90/-90):")
        print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
        print("  read " + " ".join(fmt(last[s]) if last else "     -" for s in SERVO_IDS))
        raise  # HandDriver.__exit__ runs safe_stop


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctrlc", action="store_true", help="run the Ctrl+C safe-stop test")
    ap.add_argument("--port")
    args = ap.parse_args()

    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.abspath(os.path.join(
        LOG_DIR, f"test_driver_{'ctrlc_' if args.ctrlc else ''}{time.strftime('%Y%m%d_%H%M%S')}.csv"))
    hand = HandDriver(port=args.port)
    print(f"port {hand.port}, log {path}")
    with open(path, "w", newline="") as fcsv:
        w = csv.writer(fcsv)
        w.writerow(["t", "step", "servo", "target_deg", "read_deg", "err_deg", "commanded",
                    "settle_s", "settle_reason"])
        with hand:
            if args.ctrlc:
                ctrlc_test(hand, w)
            else:
                sequence(hand, w)

    # after safe_stop: confirm the hand is open and torque is really off
    angles = hand.read_angles()
    torque = []
    for s in SERVO_IDS:
        try:
            v = hand.c.read_torque_enable(s)
            torque.append(int(v[0] if isinstance(v, (list, tuple)) else v))
        except Exception:
            torque.append(None)
    print("\nafter safe stop:")
    print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
    print("  read " + " ".join(fmt(angles[s]) for s in SERVO_IDS))
    print("torque " + " ".join(f"{t!s:>6}" for t in torque) + "   (0 = off)")
    open_err = max(abs(angles[s] - (OPEN[0] if s % 2 else OPEN[1])) for s in SERVO_IDS
                   if angles[s] is not None)
    print(f"max distance from open pose: {open_err:.1f} deg")


if __name__ == "__main__":
    main()
