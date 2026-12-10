"""AmazingHand control UI with selectable per-finger curl angles."""

import argparse
from pathlib import Path
import signal
import sys
import time

from control_ui import BTN, BTN_HOVER, ControlUI, LOG_DIR, POSE_CURLS, RAMP, TOL, plt
from matplotlib.widgets import Button, CheckButtons, TextBox

from hand_config import CLOSED, FINGERS, OPEN, SAFE_SPEED, SERVO_IDS
from hand_driver import HandDriver
from rps_poses import PoseMover

ANGLE_MIN, ANGLE_MAX = OPEN[0], CLOSED[0]


def angle_to_curl(angle):
    return (angle - ANGLE_MIN) / (ANGLE_MAX - ANGLE_MIN)


class AngleControlUI(ControlUI):
    speeds = (1, 2, 3, 4)
    speed_colors = dict(zip(speeds, RAMP.values()))

    def _go_button(self, key, rect, action):
        button = Button(self.fig.add_axes(rect), "Go", color=BTN, hovercolor=BTN_HOVER)
        button.on_clicked(lambda _event: action())
        self.buttons[key] = button

    def _build_speed(self, fig):
        self.speed_box = TextBox(fig.add_axes([0.02, 0.295, 0.07, 0.040]), "", initial=str(self.speed))
        self._go_button("speed-go", [0.098, 0.295, 0.050, 0.040], self.apply_speed)
        self.active_speed = fig.text(0.155, 0.315, f"Active: {self.speed}", va="center", fontsize=9)
        fig.text(0.02, 0.271, "Speeds allowed: 1, 2, 3, and 4", fontsize=8)

    def apply_speed(self):
        if self.busy or self.compare:
            return
        text = self.speed_box.text.strip()
        if text not in {str(speed) for speed in self.speeds}:
            self.say("Enter a speed of 1, 2, 3, or 4.")
            return
        self.speed = int(text)
        self.active_speed.set_text(f"Active: {self.speed}")
        self.say(f"Speed {self.speed} selected.")

    def _build_finger_controls(self, fig, button):
        fig.text(0.02, 0.62, "Fingers and curl angle", fontsize=10, weight="bold")
        self.finger_checks = CheckButtons(fig.add_axes([0.02, 0.475, 0.20, 0.135]),
                                          [finger.capitalize() for finger in FINGERS],
                                          [True, False, False, False])
        self.finger_checks.on_clicked(self.on_finger_check)
        self.angle_box = TextBox(fig.add_axes([0.02, 0.412, 0.12, 0.046]), "", initial=f"{ANGLE_MIN:g}")
        self._go_button("angle-go", [0.15, 0.412, 0.07, 0.046], self.apply_angle)
        fig.text(0.02, 0.386, "−35° open  /  90° closed", fontsize=8)

    def on_finger_check(self, label):
        selected = tuple(finger for finger, checked in zip(FINGERS, self.finger_checks.get_status()) if checked)
        finger = label.lower()
        if finger in selected:
            self.on_finger(finger)
        elif selected and self.finger not in selected:
            self.on_finger(selected[0])

    def apply_angle(self):
        fingers = tuple(finger for finger, selected in zip(FINGERS, self.finger_checks.get_status()) if selected)
        self.move_to_angle(fingers, self.angle_box.text)

    def move_to_angle(self, fingers, text):
        if self.busy or self.compare:
            return
        if not fingers:
            self.say("Select at least one finger.")
            return
        try:
            angle = float(text.strip())
        except ValueError:
            self.say(f"Enter an angle from {ANGLE_MIN:g}° to {ANGLE_MAX:g}°.")
            return
        if not ANGLE_MIN <= angle <= ANGLE_MAX:
            self.say(f"Enter an angle from {ANGLE_MIN:g}° to {ANGLE_MAX:g}°.")
            return
        name = "whole hand" if len(fingers) == len(FINGERS) else ", ".join(fingers)
        label = f"{name} {angle:g}°"
        curls = dict.fromkeys(fingers, angle_to_curl(angle))
        if self._start(label, curls):
            self.pose_name = label
            if len(fingers) == 1 and self.finger != fingers[0]:
                self.on_finger(fingers[0])
            self.say(f"{label} at speed {self.speed} ...")

    def on_pose(self, name):
        if name != "half" or self.speed <= SAFE_SPEED or self.half_ok:
            return super().on_pose(name)

        # Preserve the original first-use check while making a click start the pose.
        selected_speed = self.speed
        self.speed = SAFE_SPEED
        try:
            started = self._start(name, POSE_CURLS[name])
        finally:
            self.speed = selected_speed
        if started:
            self.say(f"First Half move at speed {SAFE_SPEED}. Once it reaches the target, Half can use speed {selected_speed}.")
            self.pose_name = name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="robot serial port, e.g. COM4")
    parser.add_argument("--dry-run", action="store_true", help="run with simulated servos")
    parser.add_argument("--headless", action="store_true", help="initialize without an interactive window")
    args = parser.parse_args()

    log_dir = Path(LOG_DIR)
    log_dir.mkdir(exist_ok=True)
    mode = "dry_" if args.dry_run else ""
    base = log_dir / f"control_ui_angles_{mode}{time.strftime('%Y%m%d_%H%M%S')}"
    if args.dry_run:
        sys.path.insert(0, str(Path(__file__).with_name("tools")))
        from test_clamp import MovingFakeController
        start = {sid: OPEN[(sid - 1) % 2] for sid in SERVO_IDS}
        hand = HandDriver(controller=MovingFakeController(start), input_fn=lambda _: "")
    else:
        hand = HandDriver(port=args.port)

    with hand:
        hand.open_hand(SAFE_SPEED)
        hand.wait_settled(tol=TOL, timeout=4.0)
        mover = PoseMover(hand)
        mover.curls.update(POSE_CURLS["open"])
        ui = AngleControlUI(hand, mover, str(base))
        try:
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: setattr(ui, "stop_requested", True))
            ui.timer.start()
            print(f"Port {hand.port}. Press Q or Esc, or close the window, to release torque.")
            if not args.headless:
                plt.show()
        finally:
            ui.timer.stop()
            ui.close_logs()
            plt.close(ui.fig)
        print(ui.summary())
        print(f"Logs: {base}.csv (+ _commands.csv, _compare.csv)")


if __name__ == "__main__":
    main()
