"""Put the hand in its travel pose and leave it there with torque OFF.

Travel pose: index, middle, ring straight (curl 0), thumb folded in (curl 1). Speed 3.

Unlike every other script, the end does NOT open the hand: once the pose is reached the
torque goes off directly, so the fingers stay where they are for transport.
If anything goes wrong before that (error, Ctrl+C), the normal safe stop runs (open, torque off).

Run (from the project folder):
  hand_mimic/run.sh hand_mimic/tools/travel_pose.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hand_config import SAFE_SPEED  # noqa: E402
from hand_driver import HandDriver  # noqa: E402

TRAVEL = {"index": 0.0, "middle": 0.0, "ring": 0.0, "thumb": 1.0}


def main():
    with HandDriver() as hand:
        hand.set_curls(TRAVEL, SAFE_SPEED)
        angles, dt, why = hand.wait_settled(tol=5.0, timeout=4.0)
        errs = hand.errors(angles)
        print(f"travel pose reached ({why}, {dt:.2f} s); "
              f"max error {max(abs(e) for e in errs.values()):.1f} deg")
        hand.torque_off()
        hand._stopped = True   # skip the opening safe stop: keep the travel pose
        print("torque off; hand left in travel pose")


if __name__ == "__main__":
    main()
