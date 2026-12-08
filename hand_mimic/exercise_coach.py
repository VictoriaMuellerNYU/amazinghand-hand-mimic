"""Coach a set of guided hand exercises with the webcam."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
from statistics import median

from hand_config import FINGERS, OPEN

HOLD_SECONDS = 0.40
MAX_FRAME_GAP = 0.25
DEMO_CURL = 0.55
DEMO_INDEX_SHIFT = 6.0
WINDOW = "AmazingHand | Exercise Coach"


@dataclass(frozen=True)
class Exercise:
    name: str
    neutral_cue: str
    cue: str
    return_cue: str
    target: float
    return_band: float
    lateral: bool = False


EXERCISES = {
    "full": Exercise("Hand open and close", "Relax your hand open", "Make a loose fist",
                     "Open your hand again", 0.30, 0.12),
    "index": Exercise("Index spread and return", "Keep fingers together", "Move index toward thumb",
                      "Bring index back", 5.0, 3.0, lateral=True),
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
        self.baseline = self.last_range = self.held_excursion = None
        self.samples = []

    def movement(self, signal):
        if signal is None or self.baseline is None:
            return None
        return signal - self.baseline

    def update(self, signal, timestamp):
        if self.phase == "done":
            return
        if self.last_frame is not None and timestamp - self.last_frame > MAX_FRAME_GAP:
            self.hold_start = None
            self.samples.clear()
        self.last_frame = timestamp
        if signal is None:
            self.hold_start = None
            self.samples.clear()
            return
        delta = self.movement(signal)
        target_met = True
        if self.phase == "move":
            target_met = delta >= self.exercise.target
        elif self.phase == "return":
            target_met = abs(delta) <= self.exercise.return_band
        if not target_met:
            self.hold_start = None
            self.samples.clear()
            return
        if self.hold_start is None:
            self.hold_start = timestamp
        if self.phase == "open":
            self.samples.append(signal)
            if max(self.samples) - min(self.samples) > self.exercise.return_band:
                self.samples[:] = [signal]
                self.hold_start = timestamp
        elif self.phase == "move":
            self.samples.append(delta)
        if timestamp - self.hold_start < HOLD_SECONDS:
            return
        self.hold_start = None

        if self.phase == "open":
            self.baseline = median(self.samples)
            self.samples.clear()
            self.phase = "move"
        elif self.phase == "move":
            self.held_excursion = median(self.samples)
            self.samples.clear()
            self.phase = "return"
        else:
            self.last_range = self.held_excursion
            self.completed += 1
            self.phase = "done" if self.completed == self.goal else "move"


def run(args):
    import cv2
    from exercise_motion import index_spread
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

        robot_demonstrating = False
        last_seen = None
        while True:
            result = tracker.read()
            if result is None:
                raise RuntimeError("Camera returned no frame")
            now = result.t_capture
            curls = None
            signal = None
            if result.right is not None:
                if last_seen is None or now - last_seen > MAX_FRAME_GAP:
                    smoothing.reset()
                height, width = result.frame.shape[:2]
                distances = finger_distances(result.right, width, height)
                raw = calibration.robot_curls(distances, clip=False)
                curls = clip01(smoothing(raw, now))
                if exercise.exercise.lateral:
                    if curls.get("index") is not None and curls["index"] <= 0.45:
                        signal = index_spread(result.right.world)
                else:
                    fingers = [curls.get(finger) for finger in ("index", "middle", "ring")]
                    if all(value is not None for value in fingers):
                        combined = median(fingers)
                        if exercise.phase != "open" or combined <= 0.55:
                            signal = combined
                last_seen = now
            else:
                last_seen = None
            exercise.update(signal, now)

            demonstrate = exercise.phase == "move"
            if driver is not None and demonstrate != robot_demonstrating:
                if demonstrate and exercise.exercise.lateral:
                    driver.set_finger("index", *(angle + DEMO_INDEX_SHIFT for angle in OPEN))
                elif demonstrate:
                    driver.set_curls(dict.fromkeys(FINGERS, DEMO_CURL))
                else:
                    driver.open_hand()
                robot_demonstrating = demonstrate

            progress = (now - exercise.hold_start) / HOLD_SECONDS if exercise.hold_start is not None else 0.0
            image = screen.draw(draw(result, show_status=False), exercise, curls, signal, progress)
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
