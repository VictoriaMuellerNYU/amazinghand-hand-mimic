"""Coach a set of guided hand exercises with the webcam."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass

from hand_config import FINGERS

OPEN_MAX = 0.30
CURL_MIN = 0.70
HOLD_SECONDS = 0.40
MAX_FRAME_GAP = 0.25
DEMO_CURL = 0.80
WINDOW = "AmazingHand | Exercise Coach"


@dataclass(frozen=True)
class Exercise:
    name: str
    cue: str
    curled: tuple[str, ...]


EXERCISES = {
    "full": Exercise("Full-hand curl", "Curl all fingers", tuple(FINGERS)),
    "index": Exercise("Index curl", "Bend only your index", ("index",)),
    "thumb": Exercise("Thumb curl", "Bend only your thumb", ("thumb",)),
    "scissors": Exercise("Scissors pose", "Show a V with your fingers", ("ring", "thumb")),
}


class ExerciseSet:
    def __init__(self, repetitions, exercise=EXERCISES["full"]):
        self.goal = repetitions
        self.exercise = exercise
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
        curled = self.exercise.curled if self.phase == "curl" else ()
        target_met = all(value >= CURL_MIN if finger in curled else value <= OPEN_MAX
                         for finger, value in zip(FINGERS, values))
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
    from exercise_ui import ExerciseScreen
    from hand_driver import HandDriver
    from tracker import Calibration, CurlFilter, HandTracker, clip01, draw, finger_distances

    calibration = Calibration()
    if not calibration.ready_robot():
        print("Calibrate with tracker.py first. Record an open hand with O and a fist with F.")
        return 1

    exercise_keys = tuple(EXERCISES)
    selection = exercise_keys.index(args.exercise)
    exercise = ExerciseSet(args.reps, EXERCISES[args.exercise])
    smoothing = CurlFilter("euro")
    if not args.live:
        print("Camera only. To move the robot, start with --live --port COM4 (or your robot port).")

    with ExitStack() as cleanup:
        tracker = HandTracker(camera=args.camera)
        cleanup.callback(cv2.destroyAllWindows)
        cleanup.callback(tracker.close)
        driver = cleanup.enter_context(HandDriver(port=args.port)) if args.live else None
        if driver is not None:
            print(f"Robot live on {driver.port}. It demonstrates each exercise cue.")
            driver.open_hand()
            driver.wait_settled()
        screen = ExerciseScreen(driver.port if driver is not None else None)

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
                    driver.set_curls({finger: DEMO_CURL if finger in exercise.exercise.curled else 0.0
                                      for finger in FINGERS})
                else:
                    driver.open_hand()
                robot_curled = show_curl

            progress = (now - exercise.hold_start) / HOLD_SECONDS if exercise.hold_start is not None else 0.0
            image = screen.draw(draw(result, show_status=False), exercise, curls, progress)
            cv2.imshow(WINDOW, image)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord("e"):
                selection = (selection + 1) % len(exercise_keys)
                exercise = ExerciseSet(args.reps, EXERCISES[exercise_keys[selection]])
            elif key == ord(" ") and exercise.phase == "done":
                exercise.reset()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exercise", choices=EXERCISES, default="full", help="starting exercise (default: full)")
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
