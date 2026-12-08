"""Main program: webcam -> right-hand curls -> One-Euro -> AmazingHand.

Run:
  hand_mimic/run.sh hand_mimic/camera_hand.py --dry-run     # prints the 8 target angles, sends nothing
  hand_mimic/run.sh hand_mimic/camera_hand.py               # moves the robot (speed 3)

Keys in the window: q / Esc = open the hand slowly, then exit. Ctrl+C in the terminal does the same.

Behaviour:
- At start (live): the hand first goes to OPEN; the driver prints the 8 angles and waits for Enter.
- Each camera frame: curl -> bend = -35 + 125 * curl -> (theta1, theta2) = (bend, -bend).
  A finger is only sent if theta1 or theta2 changed by >= --deadband degrees (default 2) since the
  last command for that finger (fewer bus writes; the servo can end up to 2 deg off the exact target).
- Hand lost: nothing is sent, so the robot HOLDS the last pose (decided in checkpoint 6). After
  > 0.5 s the screen says "HAND LOST - holding", and the filter restarts when the hand comes back.
- All servo writes go through hand_driver.HandDriver (clamping to [-90, 90], speed limit, safe stop).
"""
import os

os.environ.setdefault("GLOG_minloglevel", "2")

import argparse  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

import cv2  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hand_config import OPEN, SAFE_SPEED  # noqa: E402
from hand_driver import HandDriver, clamp_angle, curl_to_angles  # noqa: E402
from tracker import (FILTERS, ROBOT_FINGERS, Calibration, CurlFilter, HandTracker, clip01,  # noqa: E402
                     draw, draw_curls, finger_distances)

LOST_AFTER_S = 0.5


def curls_to_targets(curls):
    """{finger: curl} -> {finger: (theta1, theta2)}, clamped exactly like the driver does."""
    out = {}
    for f, c in curls.items():
        t1, t2 = curl_to_angles(c)
        out[f] = (clamp_angle(t1), clamp_angle(t2))
    return out


class Mimic:
    """Turns raw curls into robot commands. driver=None means dry run (nothing sent)."""

    def __init__(self, driver=None, filter_kind="euro", deadband=2.0, speed=SAFE_SPEED):
        self.driver, self.deadband, self.speed = driver, deadband, speed
        self.filter = CurlFilter(filter_kind)
        self.sent = {f: None for f in ROBOT_FINGERS}  # last (theta1, theta2) sent per finger
        self.targets = {}
        self.curls = None
        self.last_seen = None
        self.n_writes = 0          # finger commands sent
        self.write_ms = []         # time of each set_pose call

    def step_frame(self, result, calibration):
        raw = None
        if result.right is not None:
            h, w = result.frame.shape[:2]
            raw = calibration.robot_curls(finger_distances(result.right, w, h), clip=False)
        return self.step(raw, result.t_capture)

    def servo_targets(self):
        return curls_to_targets(self.curls)

    def step(self, raw_curls, t):
        """raw_curls: {finger: unclipped curl} or None if no right hand. Returns state text."""
        if raw_curls is None:
            if self.last_seen is None:
                return "waiting for the right hand"
            if t - self.last_seen > LOST_AFTER_S:
                return "HAND LOST - holding last pose"
            return "hand not seen (holding)"
        if self.last_seen is None or t - self.last_seen > LOST_AFTER_S:
            self.filter.reset()
        self.last_seen = t
        self.curls = clip01(self.filter(raw_curls, t))
        self.targets = self.servo_targets()
        changed = {}
        for f, (t1, t2) in self.targets.items():
            prev = self.sent[f]
            if prev is None or max(abs(t1 - prev[0]), abs(t2 - prev[1])) >= self.deadband:
                changed[f] = (t1, t2)
        if changed:
            if self.driver is not None:
                t0 = time.perf_counter()
                self.driver.set_pose(changed, self.speed)
                self.write_ms.append((time.perf_counter() - t0) * 1000)
            self.sent.update(changed)
            self.n_writes += len(changed)
        return "tracking"


def target_lines(targets, sent):
    out = []
    for f in ROBOT_FINGERS:
        if f in targets:
            t1, t2 = targets[f]
            s = sent.get(f)
            s_txt = f"  sent {s[0]:6.1f} {s[1]:6.1f}" if s else ""
            out.append(f"{f:<6} {t1:6.1f} {t2:6.1f}{s_txt}")
    return out


def main(mimic_type=Mimic, *, dry_run_default=False):
    ap = argparse.ArgumentParser()
    mode_args = ap.add_mutually_exclusive_group()
    mode_args.add_argument("--dry-run", action="store_true", default=dry_run_default,
                           help="print target angles without sending servo commands")
    if dry_run_default:
        mode_args.add_argument("--live", action="store_false", dest="dry_run",
                               help="enable servo commands after the first-move prompt")
    ap.add_argument("--filter", choices=FILTERS, default="euro")
    ap.add_argument("--deadband", type=float, default=2.0, help="min angle change (deg) to resend a finger")
    ap.add_argument("--camera", type=int, default=0, help="webcam index")
    ap.add_argument("--port")
    args = ap.parse_args()

    calib = Calibration()
    if not calib.ready_robot():
        print("ERROR: calibration.json missing or incomplete; calibrate with tracker.py (o / f) first")
        return 1

    driver = None if args.dry_run else HandDriver(port=args.port)
    mode = "DRY RUN (nothing sent)" if args.dry_run else f"ROBOT on {driver.port}, speed {SAFE_SPEED}"
    print(mode)
    tr = HandTracker(camera=args.camera)
    frames, t_start = 0, None
    mimic = None
    try:
        if driver is not None:
            driver.__enter__()   # Ctrl+C / errors -> safe stop (open slowly, torque off)
            print("First move: open hand.")
            driver.open_hand()  # prints the 8 angles and waits for Enter
            driver.wait_settled()
            mimic = mimic_type(driver, args.filter, args.deadband)
            mimic.sent = {f: OPEN for f in ROBOT_FINGERS}   # the hand is now open
        else:
            mimic = mimic_type(None, args.filter, args.deadband)
        print("running: q / Esc in the window (or Ctrl+C here) to stop")
        t_start = time.perf_counter()
        while True:
            r = tr.read()
            if r is None:
                raise RuntimeError("camera returned no frame")
            frames += 1
            state = mimic.step_frame(r, calib)
            if args.dry_run and r.right is not None and mimic.targets:
                print(" | ".join(f"{f} {t1:6.1f} {t2:6.1f}" for f, (t1, t2) in mimic.targets.items()))
            lines = [("DRY RUN" if args.dry_run else "ROBOT") + f": {state}", *target_lines(mimic.targets, mimic.sent)]
            img = draw_curls(draw(r, lines), mimic.curls, f"curl ({args.filter})")
            cv2.imshow("camera_hand (q = open hand + quit)", img)
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                print("q pressed")
                break
    except KeyboardInterrupt:
        print("\nCtrl+C")
    except Exception as e:
        print(f"\n!! error: {type(e).__name__}: {e}")
        raise
    finally:
        tr.close()
        cv2.destroyAllWindows()
        if driver is not None:
            driver.safe_stop()   # open slowly, torque off (also runs on errors)
            driver.__exit__(None, None, None)
        if t_start and frames > 1 and mimic is not None:
            dur = time.perf_counter() - t_start
            print(f"\n{frames} frames in {dur:.1f} s = {frames / dur:.1f} FPS (loop, {mode})")
            print(f"finger commands sent: {mimic.n_writes} ({mimic.n_writes / dur:.1f}/s)")
            if mimic.write_ms:
                print(f"set_pose time: mean {statistics.mean(mimic.write_ms):.2f} ms, "
                      f"max {max(mimic.write_ms):.2f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
