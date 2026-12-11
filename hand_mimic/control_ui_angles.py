"""AmazingHand control UI with selectable per-finger curl angles."""

import argparse
import csv
from datetime import datetime
from pathlib import Path
import shutil
import signal
import sys
import time

from control_ui import BTN, BTN_HOVER, ControlUI, LOG_DIR, POSE_CURLS, RAMP, TOL, plt
from matplotlib.widgets import Button, CheckButtons, TextBox

from hand_config import CLOSED, FINGERS, OPEN, SAFE_SPEED, SERVO_IDS
from hand_driver import HandDriver, curl_to_angles
from motion_log import record_group_move
from rps_poses import PoseMover

ANGLE_MIN, ANGLE_MAX = OPEN[0], CLOSED[0]
TEST_FINGERS = ("index", "middle")
TEST_ANGLES = (0, 30, 60)


def angle_to_curl(angle):
    return (angle - ANGLE_MIN) / (ANGLE_MAX - ANGLE_MIN)


class AngleControlUI(ControlUI):
    speeds = (1, 2, 3, 4)
    speed_colors = dict(zip(speeds, RAMP.values()))

    def _build(self):
        super()._build()
        self.buttons["save"].label.set_text("Save PNG + CSV…")
        button = Button(self.fig.add_axes([0.02, 0.046, 0.20, 0.046]), "Go (Enter)",
                        color=BTN, hovercolor=BTN_HOVER)
        button.on_clicked(lambda _event: self.apply_move())
        self.buttons["go"] = button
        self.buttons["compare"].ax.set_position([0.02, 0.222, 0.20, 0.038])
        test = Button(self.fig.add_axes([0.02, 0.175, 0.20, 0.038]), "Index / middle angle test",
                      color=BTN, hovercolor=BTN_HOVER)
        test.on_clicked(lambda _event: self.start_angle_test())
        self.buttons["angle_test"] = test

    def start_angle_test(self):
        if self.busy or self.compare:
            return
        self.angle_test_run = getattr(self, "angle_test_run", 0) + 1
        self.angle_test_rows = {}
        self.compare = {"angle_test": True, "steps": [
            (finger, angle, speed) for finger in TEST_FINGERS
            for angle in TEST_ANGLES for speed in self.speeds
        ]}
        self._set_enabled(False)
        self.say("Angle test: 24 trials, one finger at a time.")

    def _compare_step(self):
        if not self.compare.get("angle_test"):
            return super()._compare_step()
        steps = self.compare["steps"]
        if not steps:
            self._finish_angle_test("Angle test complete. Click Save PNG + CSV to export.")
            return

        finger, angle, speed = steps.pop(0)
        baseline = record_group_move(self.hand, self.mover, tuple(FINGERS), 0.0, SAFE_SPEED,
                                     clock=self.clock)
        if any(not samples or max(abs(a - b) for a, b in zip(samples[-1][1:], OPEN)) > TOL
               for samples in baseline.values()):
            self._finish_angle_test("Angle test stopped: the whole hand did not reach the open baseline.")
            return

        self.pose_name = f"{finger} {angle}° (angle test, speed {speed})"
        self.on_finger(finger)
        curl = angle_to_curl(angle)
        samples = record_group_move(self.hand, self.mover, (finger,), curl, speed, clock=self.clock)[finger]
        self.angle_test_rows[finger, angle, speed] = samples
        target = curl_to_angles(curl)
        errors = [max(abs(a - b) for a, b in zip(sample[1:], target)) for sample in samples]
        settle_ms = None
        for sample, error in zip(reversed(samples), reversed(errors)):
            if error > TOL:
                break
            settle_ms = sample[0]
        # Require sustained read-back within tolerance, including the final sample.
        if settle_ms is not None and samples[-1][0] - settle_ms < 100:
            settle_ms = None
        self._append_angle_data(finger, angle, speed, target, samples, settle_ms, errors)
        self.say(f"Angle test {24 - len(steps)}/24: {self.pose_name}")

    def _finish_angle_test(self, message):
        self.mover.set_curls(POSE_CURLS["open"], SAFE_SPEED)
        self.pose_name = "open"
        self.compare = None
        self._set_enabled(True)
        self.say(message)

    def _append_angle_data(self, finger, angle, speed, target, samples, settle_ms, errors):
        tables = (
            ("_angle_samples", ["run", "finger", "angle_deg", "speed", "t_ms", "theta1_deg",
                                "theta2_deg", "target1_deg", "target2_deg"],
             [(t, a, b, *target) for t, a, b in samples]),
            ("_angle_summary", ["run", "finger", "angle_deg", "speed", "settle_ms", "final_max_error_deg",
                                "status", "samples"],
             [(settle_ms, errors[-1] if errors else None,
               "settled" if settle_ms is not None else ("unsettled" if samples else "no readings"), len(samples))]),
        )
        for suffix, header, rows in tables:
            path = Path(self.log_base + suffix + ".csv")
            with path.open("a", newline="") as stream:
                writer = csv.writer(stream)
                if stream.tell() == 0:
                    writer.writerow(header)
                writer.writerows((self.angle_test_run, finger, angle, speed, *row) for row in rows)

    def save_angle_plot(self, path):
        fig, axes = plt.subplots(2, 3, figsize=(12, 6), sharey=True, layout="constrained")
        try:
            fig.suptitle(f"Index and middle angle test · run {self.angle_test_run}")
            for finger, row in zip(TEST_FINGERS, axes):
                for angle, ax in zip(TEST_ANGLES, row):
                    ax.axhline(angle, color="black", linestyle="--", linewidth=0.8)
                    ax.axhspan(angle - TOL, angle + TOL, color="black", alpha=0.08)
                    ax.set(title=f"{finger.capitalize()} · {angle}°", xlabel="Time since command (ms)",
                           ylabel="Read-back (°)")
                    for speed in self.speeds:
                        samples = self.angle_test_rows.get((finger, angle, speed), ())
                        if samples:
                            t, a, b = zip(*samples)
                            ax.plot(t, a, color=self.speed_colors[speed], label=f"Speed {speed}")
                            ax.plot(t, [-value for value in b], color=self.speed_colors[speed], linestyle=":")
                    if len(ax.lines) > 1:
                        ax.legend(fontsize=7)
            fig.supxlabel("Solid: servo 1 · dotted: servo 2 with sign flipped · dashed: target")
            fig.savefig(path, dpi=150)
        finally:
            plt.close(fig)

    def on_save(self):
        from tkinter import TclError, filedialog

        desktop = Path.home() / "Desktop"
        default = desktop / "robotic_hand.md"
        if not default.is_dir():
            default = desktop if desktop.is_dir() else Path.home()
        options = {"title": "Choose a folder for the PNG and CSV files", "mustexist": True,
                   "initialdir": str(getattr(self, "export_folder", default))}
        window = getattr(self.fig.canvas.manager, "window", None)
        if hasattr(window, "tk"):
            options["parent"] = window
        try:
            choice = filedialog.askdirectory(**options)
            if not choice:
                return
            folder = Path(choice)
            image_path = self.export_files(folder)
        except (OSError, TclError) as error:
            self.say(f"Save failed: {error}")
            return
        self.export_folder = folder
        self.say(f"Saved PNG and CSV files in {folder}")
        return image_path

    def export_files(self, folder):
        name = f"{Path(self.log_base).name}_export_{datetime.now():%H%M%S_%f}"
        image_path = folder / f"{name}.png"
        self.save_figure(image_path)
        for stream, suffix in ((self.f_ticks, ""), (self.f_cmd, "_commands"), (self.f_cmp, "_compare")):
            if stream is not None:
                stream.flush()
                shutil.copyfile(stream.name, folder / f"{name}{suffix}.csv")
        for suffix in ("_angle_samples", "_angle_summary"):
            source = Path(self.log_base + suffix + ".csv")
            if source.is_file():
                shutil.copyfile(source, folder / f"{name}{suffix}.csv")
        if getattr(self, "angle_test_rows", None):
            self.save_angle_plot(folder / f"{name}_angle_test.png")
        return image_path

    def _build_speed(self, fig):
        self.speed_box = TextBox(fig.add_axes([0.02, 0.295, 0.07, 0.040]), "", initial=str(self.speed))
        self.active_speed = fig.text(0.105, 0.315, f"Active: {self.speed}", va="center", fontsize=9)
        fig.text(0.02, 0.271, "Speeds allowed: 1, 2, 3, and 4", fontsize=8)

    def read_speed(self):
        text = self.speed_box.text.strip()
        if text not in {str(speed) for speed in self.speeds}:
            self.say("Enter a speed of 1, 2, 3, or 4.")
            return
        return int(text)

    def _build_finger_controls(self, fig, button):
        fig.text(0.02, 0.62, "Fingers and curl angle", fontsize=10, weight="bold")
        self.finger_checks = CheckButtons(fig.add_axes([0.02, 0.475, 0.20, 0.135]),
                                          [finger.capitalize() for finger in FINGERS],
                                          [True, False, False, False])
        self.finger_checks.on_clicked(self.on_finger_check)
        self.angle_box = TextBox(fig.add_axes([0.02, 0.412, 0.12, 0.046]), "", initial=f"{ANGLE_MIN:g}")
        fig.text(0.02, 0.386, "−35° open  /  90° closed", fontsize=8)

    def comparison_fingers(self):
        return tuple(finger for finger, checked in zip(FINGERS, self.finger_checks.get_status()) if checked)

    def on_finger_check(self, label):
        selected = self.comparison_fingers()
        finger = label.lower()
        if finger in selected:
            self.on_finger(finger)
        elif selected and self.finger not in selected:
            self.on_finger(selected[0])

    def apply_move(self):
        if self.busy or self.compare:
            return
        speed = self.read_speed()
        if speed is None:
            return
        self.move_to_angle(self.comparison_fingers(), self.angle_box.text, speed)

    def move_to_angle(self, fingers, text, speed):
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
        self.speed = speed
        self.active_speed.set_text(f"Active: {speed}")
        if self._start(label, curls):
            self.pose_name = label
            if len(fingers) == 1 and self.finger != fingers[0]:
                self.on_finger(fingers[0])
            self.say(f"{label} at speed {self.speed} ...")

    def _on_key(self, event):
        if event.key in ("enter", "return"):
            self.apply_move()
        else:
            super()._on_key(event)

    def on_pose(self, name):
        if self.busy or self.compare:
            return
        speed = self.read_speed()
        if speed is None:
            return
        self.speed = speed
        self.active_speed.set_text(f"Active: {speed}")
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
    parser.add_argument("--angle-test", action="store_true", help="start the 24-trial sweep on launch")
    parser.add_argument("--export-dir", type=Path, help="export the completed sweep to this existing folder")
    args = parser.parse_args()
    if args.export_dir and (not args.angle_test or not args.headless or not args.export_dir.is_dir()):
        parser.error("--export-dir requires an existing folder, --angle-test and --headless")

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
            print(f"Port {hand.port}. Press Q or Esc, or close the window, to release torque.")
            if args.angle_test:
                ui.start_angle_test()
            if args.headless:
                while ui.compare and not ui.stop_requested:
                    ui.tick()
                if args.export_dir:
                    ui.export_files(args.export_dir)
            else:
                ui.timer.start()
                plt.show()
        finally:
            ui.timer.stop()
            ui.close_logs()
            plt.close(ui.fig)
        print(ui.summary())
        print(f"Logs: {base}.csv (+ _commands.csv, _compare.csv)")
        if args.angle_test and len(ui.angle_test_rows) != len(TEST_FINGERS) * len(TEST_ANGLES) * len(ui.speeds):
            return 1


if __name__ == "__main__":
    sys.exit(main())
