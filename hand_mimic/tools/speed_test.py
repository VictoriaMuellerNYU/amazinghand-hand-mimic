"""U0 hardware test: ONE finger at speeds 1, 3, 5, 7 (the hand MOVES).

Run (from the project folder):
  hand_mimic/run.sh hand_mimic/tools/speed_test.py --speeds 3 --trials 1   # first: watch one speed-3 trial
  hand_mimic/run.sh hand_mimic/tools/speed_test.py                         # full: index, 4 speeds x 3 trials
  hand_mimic/run.sh hand_mimic/tools/speed_test.py --finger middle
  # --fake: no hardware (servos that take time to move, simulated clock, no questions)

Sequence: first move = open hand at speed 3 (the driver prints the 8 angles and waits for Enter).
Then for each speed, `--trials` times: settled open -> CLOSE (logged) -> pause -> OPEN (logged) -> pause.
Only the tested finger is commanded; all 8 servos are read before and after every move (not during
it, so the 2-servo read-back stays fast) to measure how much the OTHER fingers moved.
Before the first speed-7 move it stops: "speed 7 next, watch the finger" + Enter.

Logs (hand_mimic/logs/):
  speed_test_<finger>_<time>.csv          speed, trial, direction, t_ms, theta1, theta2, target1, target2
  speed_test_<finger>_<time>_moves.csv    one row per move: metrics, crosstalk, before/after angles
Then: hand_mimic/run.sh hand_mimic/tools/plot_speed.py <the .csv>
"""
import argparse
import csv
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import FINGERS, SAFE_SPEED, SERVO_IDS  # noqa: E402
from hand_driver import HandDriver, curl_to_angles  # noqa: E402
from motion_log import TOL, metrics, record_move  # noqa: E402
from test_rps_poses import fmt, print_temps  # noqa: E402

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")
DIRECTIONS = (("close", 1.0), ("open", 0.0))


def crosstalk(before, after, finger):
    """Largest change (deg) of any servo NOT belonging to `finger`."""
    own = set(FINGERS[finger])
    vals = [abs(after[s] - before[s]) for s in SERVO_IDS
            if s not in own and after[s] is not None and before[s] is not None]
    return max(vals) if vals else None


def run(hand, finger, speeds, trials, pause, duration, w_samples, w_moves, ask, sleep, clock):
    warned7 = False
    summary = []
    for speed in speeds:
        if speed == 7 and not warned7:
            ask("\n>>> speed 7 next, watch the finger. Press Enter (Ctrl+C = stop, hand opens) ... ")
            warned7 = True
        for trial in range(1, trials + 1):
            hand.wait_settled(tol=TOL, timeout=4.0)          # start from a settled open pose
            for direction, curl in DIRECTIONS:
                before = hand.read_angles()
                tgt = curl_to_angles(curl)
                samples = record_move(hand, finger, curl, speed, duration, clock=clock)
                after = hand.read_angles()
                for t, a1, a2 in samples:
                    w_samples.writerow([speed, trial, direction, f"{t:.2f}", f"{a1:.3f}", f"{a2:.3f}",
                                        tgt[0], tgt[1]])
                m = metrics(samples, samples[0][1], tgt[0], tgt[1])
                xt = crosstalk(before, after, finger)
                dt = [b[0] - a[0] for a, b in zip(samples, samples[1:])]
                per = statistics.median(dt) if dt else None
                w_moves.writerow([speed, trial, direction, len(samples), f"{per:.3f}" if per else "",
                                  *(f"{m[k]:.1f}" if m[k] is not None else "" for k in
                                    ("dead_ms", "t10_ms", "t90_ms", "move_ms", "settle_ms", "peak_dps")),
                                  f"{m['final_err']:.2f}", f"{m['final_err2']:.2f}",
                                  f"{xt:.2f}" if xt is not None else "",
                                  *(f"{before[s]:.2f}" if before[s] is not None else "" for s in SERVO_IDS),
                                  *(f"{after[s]:.2f}" if after[s] is not None else "" for s in SERVO_IDS)])
                summary.append((speed, direction, m, xt))
                print(f"speed {speed} trial {trial} {direction:<5}: "
                      f"10->90 {fmt(m['move_ms'])} ms  settle {fmt(m['settle_ms'])} ms  "
                      f"peak {fmt(m['peak_dps'])} deg/s  final err {m['final_err']:.1f}/{m['final_err2']:.1f} deg  "
                      f"others moved {fmt(xt)} deg  ({len(samples)} samples, {per:.2f} ms each)")
                sleep(pause)
    return summary


def print_summary(summary, speeds):
    print("\nmean ± SD over trials (theta1):")
    print(f"{'speed':>5} {'dir':<6}{'10->90 % (ms)':>16}{'peak (deg/s)':>16}{'final err (deg)':>17}{'others (deg)':>14}")
    for speed in speeds:
        for direction, _ in DIRECTIONS:
            rows = [(m, xt) for s, d, m, xt in summary if s == speed and d == direction]
            if not rows:
                continue

            def ms(key):
                v = [m[key] for m, _ in rows if m[key] is not None]
                if not v:
                    return "-"
                return f"{statistics.mean(v):.0f} ± {statistics.stdev(v) if len(v) > 1 else 0:.0f}"
            fe = max(max(m["final_err"], m["final_err2"]) for m, _ in rows)
            xt = max((x for _, x in rows if x is not None), default=None)
            print(f"{speed:>5} {direction:<6}{ms('move_ms'):>16}{ms('peak_dps'):>16}{fe:>13.1f} max{fmt(xt):>10} max")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--finger", default="index", choices=list(FINGERS))
    ap.add_argument("--speeds", type=int, nargs="+", default=[1, 3, 5, 7], choices=range(1, 8))
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--pause", type=float, default=0.5, help="s between moves")
    ap.add_argument("--duration", type=float, default=4.0, help="max s to record one move")
    ap.add_argument("--fake", action="store_true", help="no hardware: moving fake servos, simulated clock")
    ap.add_argument("--port")
    args = ap.parse_args()

    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = os.path.abspath(os.path.join(LOG_DIR, f"speed_test_{'fake_' if args.fake else ''}{args.finger}_{stamp}"))
    if args.fake:
        from test_clamp import FakeClock, MovingFakeController
        clock = FakeClock()
        start = {s: (-35.0 if s % 2 else 35.0) for s in SERVO_IDS}
        hand = HandDriver(controller=MovingFakeController(start, clock=clock), input_fn=lambda m: "")
        ask, sleep = (lambda m: ""), clock.sleep
    else:
        hand = HandDriver(port=args.port)
        clock, ask, sleep = time.perf_counter, input, time.sleep
    print(f"port {hand.port}, finger {args.finger} (servos {FINGERS[args.finger]}), speeds {args.speeds}, "
          f"{args.trials} trial(s), log {base}.csv")

    with open(base + ".csv", "w", newline="") as f1, open(base + "_moves.csv", "w", newline="") as f2:
        w1, w2 = csv.writer(f1), csv.writer(f2)
        w1.writerow(["speed", "trial", "direction", "t_ms", "theta1", "theta2", "target1", "target2"])
        w2.writerow(["speed", "trial", "direction", "n_samples", "sample_ms", "dead_ms", "t10_ms", "t90_ms",
                     "move_ms", "settle_ms", "peak_dps", "final_err1", "final_err2", "others_moved_deg"]
                    + [f"before{s}" for s in SERVO_IDS] + [f"after{s}" for s in SERVO_IDS])
        with hand:
            hand.open_hand(SAFE_SPEED)                      # first move: driver asks for Enter
            hand.wait_settled(tol=TOL, timeout=4.0)
            sleep(0.3)
            print_temps(hand, "start")
            summary = run(hand, args.finger, args.speeds, args.trials, args.pause, args.duration,
                          w1, w2, ask, sleep, clock)
            print_temps(hand, "end  ")
            print_summary(summary, args.speeds)
            print(f"\nlogs: {base}.csv\n      {base}_moves.csv")

    # after safe_stop: torque really off?
    torque = []
    for s in SERVO_IDS:
        try:
            v = hand.c.read_torque_enable(s)
            torque.append(int(v[0] if isinstance(v, (list, tuple)) else v))
        except Exception:
            torque.append(None)
    print("torque after stop " + " ".join(f"{t!s:>3}" for t in torque) + "   (0 = off)")


if __name__ == "__main__":
    main()
