"""Repeat a growing sequence of rock, paper, and scissors gestures."""

import argparse
from contextlib import ExitStack
import random
import time

from rps_logic import GESTURES, UNCLEAR, classify

CUE_SECONDS = 1.5
HOLD_SECONDS = 0.35
STEP_TIMEOUT = 8.0
WINDOW = "AmazingHand | Simon Says"


class SimonGame:
    def __init__(self, choose=random.choice):
        self.choose = choose
        self.sequence = []
        self.score = 0
        self.best = 0
        self.phase = "ready"
        self.cue = None
        self.message = "Press Space to start"

    def start_round(self, now):
        if self.phase not in ("ready", "passed", "lost"):
            return
        if self.phase == "lost":
            self.score = 0
            self.sequence.clear()
        previous = self.sequence[-1] if self.sequence else None
        self.sequence.append(self.choose([pose for pose in GESTURES if pose != previous]))
        self.phase = "watch"
        self.index = 0
        self.cue = self.sequence[0]
        self.deadline = now + CUE_SECONDS

    def tick(self, now, gesture):
        if self.phase == "watch" and now >= self.deadline:
            self.index += 1
            if self.index < len(self.sequence):
                self.cue = self.sequence[self.index]
                self.deadline = now + CUE_SECONDS
            else:
                self.cue = None
                self.index = 0
                self.phase = "release"
                self.deadline = now + STEP_TIMEOUT
        elif self.phase in ("release", "copy"):
            if now >= self.deadline:
                self.phase = "lost"
                self.message = "Time ran out. Press Space to play again."
            elif self.phase == "release" and gesture == UNCLEAR:
                self.phase = "copy"
                self.candidate = UNCLEAR
                self.since = now
                self.deadline = now + STEP_TIMEOUT
            elif self.phase == "copy":
                self.record(now, gesture)

    def record(self, now, gesture):
        if gesture != self.candidate:
            self.candidate, self.since = gesture, now
        if gesture == UNCLEAR or now - self.since < HOLD_SECONDS:
            return
        expected = self.sequence[self.index]
        if gesture != expected:
            self.phase = "lost"
            self.message = f"Expected {expected}, saw {gesture}. Space to try again."
            return
        self.index += 1
        if self.index == len(self.sequence):
            self.score += 1
            self.best = max(self.best, self.score)
            self.phase = "passed"
            self.message = "Correct! Press Space for the next round."
        else:
            self.deadline = now + STEP_TIMEOUT
            # Keep the accepted gesture latched until the player changes it.
            self.since = float("inf")

    def instructions(self):
        if self.phase == "watch":
            return f"Watch {self.index + 1}/{len(self.sequence)}  |  {self.cue.upper()}"
        if self.phase == "release":
            return "Your turn. Lower your hand briefly to begin."
        if self.phase == "copy":
            return f"Copy gesture {self.index + 1}/{len(self.sequence)} and hold it briefly."
        return self.message


def run(args):
    import cv2
    from hand_driver import HandDriver
    from rps_poses import show
    from tracker import Calibration, CurlFilter, HandTracker, clip01, draw, finger_distances

    calibration = Calibration()
    if not calibration.ready_robot():
        print("Calibrate with tracker.py first. Record an open hand with O and a fist with F.")
        return 1

    game = SimonGame()
    smoothing = CurlFilter("euro")
    mode = "Screen only" if not args.live else "Live robot"
    last_cue = None
    with ExitStack() as cleanup:
        tracker = HandTracker(camera=args.camera)
        cleanup.callback(cv2.destroyAllWindows)
        cleanup.callback(tracker.close)
        driver = cleanup.enter_context(HandDriver(port=args.port)) if args.live else None
        if driver is not None:
            driver.open_hand()  # Existing first-move prompt and slow open pose.
            driver.wait_settled()

        while True:
            frame = tracker.read()
            if frame is None:
                raise RuntimeError("Camera returned no frame")
            gesture = UNCLEAR
            if frame.right is None:
                smoothing.reset()
            else:
                height, width = frame.frame.shape[:2]
                distances = finger_distances(frame.right, width, height)
                curls = calibration.robot_curls(distances, clip=False)
                gesture = classify(clip01(smoothing(curls, frame.t_capture)))

            game.tick(time.monotonic(), gesture)
            if game.cue != last_cue:
                if driver is not None:
                    if game.cue is None:
                        driver.open_hand()
                    else:
                        show(driver, game.cue)
                last_cue = game.cue

            lines = [f"Simon Says | {mode} | Score {game.score} | Best {game.best}", game.instructions()]
            if game.phase == "copy":
                lines.append(f"Detected: {gesture}")
            lines.append("Q / Esc to quit")
            cv2.imshow(WINDOW, draw(frame, lines))
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord(" "):
                game.start_round(time.monotonic())
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="show cues on the physical hand")
    parser.add_argument("--port", help="robot serial port, e.g. COM4")
    parser.add_argument("--camera", type=int, default=0, help="webcam index (default: 0)")
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
