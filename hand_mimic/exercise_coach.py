"""Coach a set of open, curl, and reopen repetitions with the webcam."""

import argparse
from contextlib import ExitStack

from hand_config import FINGERS

OPEN_MAX = 0.30
CURL_MIN = 0.70
HOLD_SECONDS = 0.40
MAX_FRAME_GAP = 0.25
DEMO_CURL = 0.80
WINDOW = "AmazingHand | Exercise Coach"


class ExerciseSet:
    def __init__(self, repetitions):
        self.goal = repetitions
        self.reset()

    def reset(self):
        self.completed = 0
        self.phase = "open"
        self.hold_start = self.last_frame = None
        self.last_range = None

    def update(self, curls, timestamp):
        if self.phase == "done":
            return
        if self.last_frame is not None and timestamp - self.last_frame > MAX_FRAME_GAP:
            self.hold_start = None
        self.last_frame = timestamp

        values = [curls.get(finger) for finger in FINGERS] if curls else []
        if not values or any(value is None for value in values):
            self.hold_start = None
            return
        target_met = min(values) >= CURL_MIN if self.phase == "curl" else max(values) <= OPEN_MAX
        if not target_met:
            self.hold_start = None
            return
        if self.hold_start is None:
            self.hold_start = timestamp
        if timestamp - self.hold_start < HOLD_SECONDS:
            return
        self.hold_start = None

        if self.phase == "open":
            self.open_values = values
            self.phase = "curl"
        elif self.phase == "curl":
            self.closed_values = values
            self.phase = "reopen"
        else:
            self.last_range = [closed - min(start, end) for start, closed, end in
                               zip(self.open_values, self.closed_values, values)]
            self.completed += 1
            # The verified reopening also serves as the next repetition's starting pose.
            self.open_values = values
            self.phase = "done" if self.completed == self.goal else "curl"


def run(args):
    import cv2
    from hand_driver import HandDriver
    from tracker import Calibration, CurlFilter, HandTracker, clip01, draw, draw_curls, finger_distances

    calibration = Calibration()
    if not calibration.ready_robot():
        print("Calibrate with tracker.py first. Record an open hand with O and a fist with F.")
        return 1

    exercise = ExerciseSet(args.reps)
    smoothing = CurlFilter("euro")
    instructions = {
        "open": "Open your right hand and hold.",
        "curl": "Curl your right fingers and hold.",
        "reopen": "Open your right hand again and hold.",
        "done": "Set complete. Press Space to repeat.",
    }

    with ExitStack() as cleanup:
        tracker = HandTracker(camera=args.camera)
        cleanup.callback(cv2.destroyAllWindows)
        cleanup.callback(tracker.close)
        driver = cleanup.enter_context(HandDriver(port=args.port)) if args.live else None
        if driver is not None:
            driver.open_hand()
            driver.wait_settled()

        robot_curled = False
        last_seen = None
        while True:
            result = tracker.read()
            if result is None:
                raise RuntimeError("Camera returned no frame")
            now = result.t_capture
            curls = None
            if result.right is not None:
                if last_seen is None or now - last_seen > MAX_FRAME_GAP:
                    smoothing.reset()
                height, width = result.frame.shape[:2]
                distances = finger_distances(result.right, width, height)
                raw = calibration.robot_curls(distances, clip=False)
                curls = clip01(smoothing(raw, now))
                last_seen = now
            else:
                last_seen = None
            exercise.update(curls, now)

            show_curl = exercise.phase == "curl"
            if driver is not None and show_curl != robot_curled:
                if show_curl:
                    driver.set_curls(dict.fromkeys(FINGERS, DEMO_CURL))
                else:
                    driver.open_hand()
                robot_curled = show_curl

            lines = [f"Exercise Coach | Reps {exercise.completed}/{exercise.goal}",
                     instructions[exercise.phase], "Q / Esc to quit"]
            if exercise.last_range is not None:
                summary = "  ".join(f"{f} {v:.2f}" for f, v in zip(FINGERS, exercise.last_range))
                lines.append(f"Last rep curl change: {summary}")
            image = draw_curls(draw(result, lines), curls, "Curl (0 = open, 1 = fist)")
            cv2.imshow(WINDOW, image)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord(" ") and exercise.phase == "done":
                exercise.reset()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reps", default=5, type=int, help="repetitions per set (default: 5)")
    parser.add_argument("--camera", default=0, type=int, help="webcam index (default: 0)")
    parser.add_argument("--live", action="store_true", help="demonstrate cues on the robot hand")
    parser.add_argument("--port", help="robot serial port, e.g. COM4")
    args = parser.parse_args()
    if args.reps < 1:
        parser.error("--reps must be at least 1")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
