"""Exercise coach display using the rock-paper-scissors palette and cards."""

import cv2
import numpy as np

import rps_ui as ui
from hand_config import FINGERS


class ExerciseScreen:
    def __init__(self, port):
        self.base = np.full((ui.H, ui.W, 3), ui.BG, np.uint8)
        ui.TXT.draw(self.base, "HAND EXERCISE COACH", (24, 44), 32, ui.TEXT, "bold", "lm")
        mode = f"ROBOT LIVE  |  {port}" if port else "CAMERA ONLY"
        ui.pill(self.base, mode, (ui.W - 24, 44), 18, ui.BG, ui.ROBOT if port else ui.AMBER, anchor="r")
        for y, height in ((96, 200), (308, 246), (566, 142)):
            ui.rrect(self.base, ui.SIDE_X, y, ui.SIDE_W, height, 16, ui.PANEL, border=ui.EDGE)
        self.label(self.base, "FINGER CURL", 326, ui.YOU)
        self.label(self.base, "MOVEMENT FROM START", 584, ui.YOU)

    @staticmethod
    def label(image, text, y, color=ui.TEXT, size=17):
        ui.TXT.draw(image, text, (ui.SIDE_X + 20, y), size, color)

    def draw(self, frame, exercise, curls, signal, hold_progress):
        image = self.base.copy()
        x, y, width, height = ui.CAM
        ui.rrect(image, x, y, width, height, 16, ui.PANEL, border=ui.EDGE)
        frame_height, frame_width = frame.shape[:2]
        scale = min((width - 2) / frame_width, (height - 2) / frame_height)
        scaled = cv2.resize(frame, (round(frame_width * scale), round(frame_height * scale)))
        top = y + (height - scaled.shape[0]) // 2
        left = x + (width - scaled.shape[1]) // 2
        image[top:top + scaled.shape[0], left:left + scaled.shape[1]] = scaled

        phase = exercise.phase
        self.label(image, exercise.exercise.name.upper(), 114, ui.YOU)
        movement = exercise.exercise
        instruction = {"open": movement.neutral_cue, "move": movement.cue,
                       "return": movement.return_cue, "done": "Set complete"}[phase]
        self.label(image, instruction, 146, ui.TEXT, 25)
        status = ("Space to repeat" if phase == "done" else
                  "Show your right hand" if curls is None else
                  "Relax and straighten your fingers" if signal is None else "Move gently, then hold")
        self.label(image, status, 189, ui.AMBER if signal is None and phase != "done" else ui.TEXT)
        self.label(image, f"{exercise.completed} / {exercise.goal} reps", 231, ui.TEXT, 27)
        self.label(image, "E change exercise   /   Q or Esc quit", 272, ui.MUTED, 14)
        ui.ring(image, (ui.SIDE_X + ui.SIDE_W - 42, 236), 18, hold_progress, ui.YOU, th=4)

        for index, finger in enumerate(FINGERS):
            row = 365 + index * 37
            self.label(image, finger.capitalize(), row)
            value = curls.get(finger) if curls else None
            bar_x = ui.SIDE_X + 112
            ui.rrect(image, bar_x, row + 6, 176, 12, 6, ui.DIM)
            if value:
                ui.rrect(image, bar_x, row + 6, round(176 * value), 12, 6, ui.YOU)
            ui.TXT.draw(image, "--" if value is None else f"{value:.2f}",
                        (ui.SIDE_X + ui.SIDE_W - 20, row), 17, ui.TEXT, anchor="rt")
        self.label(image, "0 open   /   1 fist", 522, ui.MUTED, 15)

        lateral = movement.lateral
        self.label(image, "Webcam estimate (deg)" if lateral else "Calibrated curl change", 611, ui.MUTED, 15)
        for label, value, y in (("Now", exercise.movement(signal), 640),
                                ("Last rep hold", exercise.last_range, 674)):
            self.label(image, label, y, size=16)
            reading = "--" if value is None else f"{value:.1f}" if lateral else f"{value:.2f}"
            ui.TXT.draw(image, reading, (ui.SIDE_X + ui.SIDE_W - 20, y), 17, ui.TEXT, anchor="rt")
        return image
