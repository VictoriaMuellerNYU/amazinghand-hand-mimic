"""Robot poses for rock paper scissors. Every move goes through HandDriver.set_curls
(clamping, speed limit, first-move confirmation, safe stop all stay in hand_driver.py).

Poses (curl 0 = open, 1 = closed; TASK_RPS.md):
    rock     index 1, middle 1, ring 1, thumb 1
    paper    index 0, middle 0, ring 0, thumb 0
    scissors index 0, middle 0, ring 1, thumb 1   (thumb folded over the ring finger)

pump() is one half of a countdown squeeze: it loosens the fist to curl 1 - amplitude and
returns at once (no sleep, so the camera loop keeps running). The caller brings the hand back
with show(driver, "rock") a moment later. Amplitude, speed and timing are chosen in checkpoint 2.
"""
from hand_config import SAFE_SPEED

ROBOT_FINGERS = ("index", "middle", "ring", "thumb")
POSES = {
    "rock": {"index": 1.0, "middle": 1.0, "ring": 1.0, "thumb": 1.0},
    "paper": {"index": 0.0, "middle": 0.0, "ring": 0.0, "thumb": 0.0},
    "scissors": {"index": 0.0, "middle": 0.0, "ring": 1.0, "thumb": 1.0},
}


def show(driver, pose, speed=SAFE_SPEED):
    """Move to rock / paper / scissors. Returns the {servo id: angle} the driver sent."""
    if pose not in POSES:
        raise ValueError(f"unknown pose {pose!r}; expected one of {list(POSES)}")
    return driver.set_curls(POSES[pose], speed)


def pump_curls(amplitude):
    """The loosened fist of a pump: every finger at curl 1 - amplitude (amplitude 0..1)."""
    amplitude = float(amplitude)
    if not 0.0 <= amplitude <= 1.0:
        raise ValueError(f"pump amplitude must be in [0, 1], got {amplitude}")
    return {f: 1.0 - amplitude for f in ROBOT_FINGERS}


def pump(driver, amplitude, speed=SAFE_SPEED):
    """First half of a squeeze: loosen the fist. Call show(driver, "rock") to close it again."""
    return driver.set_curls(pump_curls(amplitude), speed)
