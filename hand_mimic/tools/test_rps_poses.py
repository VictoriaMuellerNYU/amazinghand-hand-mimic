"""RPS checkpoint 1 hardware test: the hand MOVES. Speed 3 throughout.

Run (from the project folder):
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py            # the 3 poses, all 6 transitions
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --ctrlc    # Ctrl+C during a pose change
  hand_mimic/run.sh hand_mimic/tools/test_rps_poses.py --fake     # no hardware (fake servos)

Sequence: paper -> rock -> scissors -> paper -> scissors -> rock -> paper
(covers all 6 transitions between the 3 poses). After every move it waits until the servos
settle, then reads back all 8 servos:
  - err = read-back minus target for every servo (pass: |err| <= 5 deg)
  - settle time at speed 3 (command -> all servos within 5 deg)
  - settle reason "stopped moving" with a large error = a finger is blocked (e.g. a collision)
After each pose you look at the hand: Enter = looks right, or type what is wrong (kept in the log).
Every reading goes to hand_mimic/logs/test_rps_poses_<time>.csv.
"""
import argparse
import csv
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import FINGERS, OPEN, SAFE_SPEED, SERVO_IDS  # noqa: E402
from hand_driver import HandDriver  # noqa: E402
from rps_poses import POSES, show  # noqa: E402

TOL = 5.0
SEQUENCE = ["paper", "rock", "scissors", "paper", "scissors", "rock", "paper"]
LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")


def fmt(v):
    return f"{v:6.1f}" if v is not None else "     -"


def run_pose(hand, prev, pose, writer, results, ask):
    t0 = time.perf_counter()
    show(hand, pose, SAFE_SPEED)
    t_cmd = (time.perf_counter() - t0) * 1000
    _, dt, why = hand.wait_settled(tol=TOL, timeout=4.0)
    time.sleep(0.3)                            # come to rest, then read again
    angles = hand.read_angles()
    errs = hand.errors(angles)
    max_err = max(abs(e) for e in errs.values())
    per_finger = {f: max(abs(errs[s]) for s in ids if s in errs) for f, ids in FINGERS.items()}
    name = f"{prev or 'start'} -> {pose}"
    print(f"\n== {name}   settled in {dt:.2f} s ({why}), write {t_cmd:.1f} ms")
    print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
    print("target " + " ".join(fmt(hand.targets[s]) for s in SERVO_IDS))
    print("  read " + " ".join(fmt(angles[s]) for s in SERVO_IDS))
    print("   err " + " ".join(fmt(errs.get(s)) for s in SERVO_IDS))
    print("   max |err| per finger: " + ", ".join(f"{f} {v:.1f}" for f, v in per_finger.items())
          + f"   -> {'PASS' if max_err <= TOL else 'FAIL'}")
    note = ask(f"   Look at the hand ({pose.upper()}). Enter = looks right, or type what is wrong: ").strip()
    ok = max_err <= TOL and note == ""
    results.append((name, max_err, per_finger, dt, why, note, ok))
    for s in SERVO_IDS:
        writer.writerow([time.time(), name, pose, s, hand.targets[s], angles[s], errs.get(s),
                         f"{dt:.3f}", why, note])


def sequence(hand, writer, ask):
    results = []
    prev = None
    for pose in SEQUENCE:
        run_pose(hand, prev, pose, writer, results, ask)
        prev = pose
    print("\n================ SUMMARY (speed 3) ================")
    print(f"{'transition':<22} {'max|err|':>8} {'thumb':>6} {'ring':>6} {'settle s':>8}  result")
    for name, me, pf, dt, why, note, ok in results:
        print(f"{name:<22} {me:8.1f} {pf['thumb']:6.1f} {pf['ring']:6.1f} {dt:8.2f}  "
              f"{'PASS' if ok else 'FAIL'} ({why}){'  note: ' + note if note else ''}")
    worst = max(r[1] for r in results)
    print(f"\nmax read-back error over all poses: {worst:.1f} deg (limit {TOL})")
    blocked = [r[0] for r in results if r[4] == "stopped moving" and r[1] > TOL]
    print("blocked finger (stopped moving outside tolerance): " + (", ".join(blocked) if blocked else "none"))
    notes = [f"{r[0]}: {r[5]}" for r in results if r[5]]
    print("your notes: " + ("; ".join(notes) if notes else "none (every pose looked right)"))
    print("RESULT:", "OK" if all(r[6] for r in results) else "FAIL")


def ctrlc_test(hand, writer):
    show(hand, "paper")
    hand.wait_settled()
    time.sleep(0.5)
    print("\n>>> Changing poses at speed 3 (rock / scissors / paper, ~0.6 s each). "
          "PRESS Ctrl+C NOW, while the fingers are moving. <<<")
    time.sleep(1.0)
    t0 = time.perf_counter()
    last, pose = None, None
    try:
        while time.perf_counter() - t0 < 15:
            for pose in ("rock", "scissors", "paper"):
                show(hand, pose)
                t_pose = time.perf_counter()
                while time.perf_counter() - t_pose < 0.6:
                    last = hand.read_angles()
                    writer.writerow([time.time(), "ctrlc", pose, 0, None, last[1], None, "", "", ""])
                    time.sleep(0.02)
        print("No Ctrl+C within 15 s; opening normally.")
    except KeyboardInterrupt:
        print(f"\nCtrl+C at {time.perf_counter() - t0:.2f} s, while moving to {pose.upper()}. Angles then:")
        print("   id " + " ".join(f"{s:>6}" for s in SERVO_IDS))
        print("  read " + " ".join(fmt(last[s]) if last else "     -" for s in SERVO_IDS))
        raise  # HandDriver.__exit__ runs safe_stop (open at speed 3, torque off)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctrlc", action="store_true", help="Ctrl+C safe-stop test during pose changes")
    ap.add_argument("--fake", action="store_true", help="no hardware: fake servos, no questions")
    ap.add_argument("--port")
    args = ap.parse_args()

    os.makedirs(LOG_DIR, exist_ok=True)
    tag = ("fake_" if args.fake else "") + ("ctrlc_" if args.ctrlc else "")
    path = os.path.abspath(os.path.join(LOG_DIR, f"test_rps_poses_{tag}{time.strftime('%Y%m%d_%H%M%S')}.csv"))
    if args.fake:
        from test_clamp import FakeController
        hand = HandDriver(controller=FakeController(), input_fn=lambda m: "")
        ask = lambda m: ""  # noqa: E731
    else:
        hand = HandDriver(port=args.port)
        ask = input
    print(f"port {hand.port}, speed {SAFE_SPEED}, log {path}")
    print("poses (curl): " + "; ".join(f"{p} {c}" for p, c in POSES.items()))
    with open(path, "w", newline="") as fcsv:
        w = csv.writer(fcsv)
        w.writerow(["t", "step", "pose", "servo", "target_deg", "read_deg", "err_deg",
                    "settle_s", "settle_reason", "note"])
        with hand:
            if args.ctrlc:
                ctrlc_test(hand, w)
            else:
                sequence(hand, w, ask)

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
    print("  read " + " ".join(fmt(angles[s]) for s in SERVO_IDS))
    print("torque " + " ".join(f"{t!s:>6}" for t in torque) + "   (0 = off)")
    open_err = max(abs(angles[s] - (OPEN[0] if s % 2 else OPEN[1])) for s in SERVO_IDS
                   if angles[s] is not None)
    print(f"max distance from open pose: {open_err:.1f} deg")


if __name__ == "__main__":
    main()
