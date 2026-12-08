"""Render the rps_game.py screen in every game state WITHOUT camera or robot (fake clock, fake hand),
and time how long one frame takes to draw.

  hand_mimic/run.sh hand_mimic/tools/preview_rps_ui.py [--out DIR]
"""
import argparse
import math
import os
import sys
import time
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import rps_ui  # noqa: E402
from rps_logic import FairStrategy, RiggedStrategy, Round, Settings  # noqa: E402
from rps_poses import ActionPlayer, VirtualHand  # noqa: E402
from tracker import HandResult  # noqa: E402


def fake_frame():
    """A dim 640 x 480 'room' so the overlays can be judged against something."""
    y, x = np.mgrid[0:480, 0:640].astype(np.float32)
    g = 40 + 30 * (y / 480) + 10 * np.sin(x / 90)
    img = np.dstack([g * 1.1, g, g * 0.9]).astype(np.uint8)
    img[300:480, 0:640] = (img[300:480, 0:640] * 0.7).astype(np.uint8)     # 'desk'
    return img


def fake_hand(open_=1.0):
    """21 landmarks of a right hand, palm to the camera, fingers spread (open_=1) or closed (0)."""
    pts = [(0.5, 0.78, 0)]
    for k, ang in enumerate((-55, -18, -4, 10, 24)):                     # thumb, index .. pinky
        a = math.radians(ang)
        base = (0.5 + 0.09 * math.sin(a), 0.62 - 0.05 * math.cos(a)) if k else (0.45, 0.7)
        ln = (0.06 if k == 0 else 0.07) * (0.35 + 0.65 * open_)
        for j in range(4):
            d = ln * (j + 1) if k else ln * (j + 1)
            pts.append((base[0] + d * math.sin(a), base[1] - d * math.cos(a), 0))
    return HandResult(landmarks=pts, world=pts, label="Right", score=0.98)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "..", "logs", "ui_preview"))
    a = ap.parse_args()
    import cv2
    os.makedirs(a.out, exist_ok=True)
    frame = fake_frame()
    args = SimpleNamespace(dry_run=True, words=False)
    shots = []

    def scenario(strategy, throws, name_prefix):
        s = Settings()
        game = Round(strategy, s)
        hand = VirtualHand()
        player = ActionPlayer(hand, beat=s.beat)
        screen = rps_ui.Screen(s.first_to)
        t, dt = 0.0, 1 / 28
        state_shots = {}

        def step(gesture, n=1, start=False):
            nonlocal t
            for _ in range(n):
                for act in game.update(t, gesture, start=start):
                    player.handle(act, t)
                player.update(t)
                t += dt

        def snap(label, gesture, curls, right=True):
            r = fake_hand(1.0 if gesture == "paper" else 0.2) if right else None
            img = screen.draw(frame.copy(), r, [r] if r else [], game, t, gesture, curls, hand, args,
                              fps=27.9, detect_ms=11.4, robot_label="virtual")
            state_shots[label] = img

        step(None, 3)
        snap("1_idle", None, None, right=False)
        step("paper", 3)
        snap("2_ready", "paper", {"index": 0.05, "middle": 0.1, "ring": 0.08, "thumb": 0.2})
        step("rock", 14)
        snap("3_hold_fist", "rock", {"index": 0.95, "middle": 0.92, "ring": 0.97, "thumb": 0.8})
        for i, user in enumerate(throws):
            while game.state != "COUNTDOWN":
                step("paper" if game.state == "READY" and not game.armed else "rock")
            t0 = game.current.t_countdown
            while t < t0 + s.beat * 1.4:
                step("rock")
            if i == 0:
                snap("4_countdown_2", "rock", {"index": 0.95, "middle": 0.92, "ring": 0.97, "thumb": 0.8})
            while t < game.current.t_shoot + 0.05:
                step("rock")
            if i == 0:
                snap("5_shoot", "rock", {"index": 0.95, "middle": 0.92, "ring": 0.97, "thumb": 0.8})
            while game.state == "THROW_WINDOW":
                step(user)
            step(user, 3)
            if i == 0:
                snap("6_result", user, {"index": 0.05, "middle": 0.05, "ring": 0.95, "thumb": 0.8})
            while game.state == "RESULT":
                step("paper")
            if game.state == "MATCH_OVER":
                step("rock", 5)
                snap("7_match_over", "rock", {"index": 0.95, "middle": 0.92, "ring": 0.97, "thumb": 0.8})
                break
        for k, img in state_shots.items():
            p = os.path.join(a.out, f"{name_prefix}_{k}.png")
            cv2.imwrite(p, img)
            shots.append(p)
        return screen, game, hand

    screen, game, hand = scenario(FairStrategy(), ["scissors", "paper", "rock", "scissors", "paper", "rock",
                                                   "scissors", "paper", "rock"] * 3, "fair")
    scenario(RiggedStrategy(), ["scissors"] * 5, "rigged")

    # draw time (cached text), the camera loop pays this every frame
    r = fake_hand()
    n, t0 = 200, time.perf_counter()
    for _ in range(n):
        screen.draw(frame, r, [r], game, 0.0, "paper", {"index": 0.1, "middle": 0.1, "ring": 0.1, "thumb": 0.1},
                    hand, args, 27.9, 11.4)
    ms = (time.perf_counter() - t0) / n * 1000
    print(f"draw time: {ms:.2f} ms / frame  (font: {'Pillow' if rps_ui.TXT.pil else 'Hershey'})")
    for p in shots:
        print(os.path.abspath(p))


if __name__ == "__main__":
    main()
