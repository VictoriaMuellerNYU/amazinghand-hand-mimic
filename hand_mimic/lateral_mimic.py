"""Measure and map demo-style per-finger sideways movements."""

import math
from statistics import median

from exercise_motion import palm_angles
from hand_config import OPEN
from hand_driver import clamp_angle
from tracker import CurlFilter

SEGMENTS = {"index": (5, 6), "middle": (9, 10), "ring": (13, 14), "thumb": (2, 3)}
NEUTRAL_FRAMES = 12
SIDE_DEADZONE = 2.0
MIDDLE_SIDE_DEADZONE = 0.7
MIDDLE_OPEN_CURL = 0.12
OPEN_CURL_BAND = 0.12
# Positive and negative camera-angle servo endpoints, followed by degrees of
# human movement for full travel. Index uses the demo's Nonono endpoints.
WAG = {
    "index": ((-10, 80), (-80, 10), 15.0),
    "middle": ((-17, 53), (-53, 17), 5.0),
    "ring": ((0, 70), (-90, -4), 15.0),
    "thumb": ((-90, -4), (-4, 90), 17.0),
}


class LateralWag:
    def __init__(self, filter_kind):
        self.filter = CurlFilter(filter_kind)
        self.reset()

    def reset(self):
        self.filter.reset()
        self.neutral = {}
        self.samples = {finger: [] for finger in SEGMENTS}
        self.side = {}

    def lost(self):
        self.filter.reset()
        self.side.clear()
        for samples in self.samples.values():
            samples.clear()

    def update(self, curls, angles, timestamp):
        adjusted, deltas = {}, {}
        for finger, curl in curls.items():
            if curl is None or not math.isfinite(curl):
                continue
            angle = angles.get(finger)
            if finger not in self.neutral:
                samples = self.samples[finger]
                if angle is None or curl > 0.55:
                    samples.clear()
                    continue
                samples.append((angle, curl))
                if len(samples) < NEUTRAL_FRAMES:
                    continue
                reference = samples[0][0]
                baseline = reference + median(math.remainder(a - reference, 360) for a, _ in samples)
                self.neutral[finger] = baseline, median(c for _, c in samples)
                samples.clear()
            baseline, open_curl = self.neutral[finger]
            start = open_curl + OPEN_CURL_BAND * (1.0 - open_curl)
            adjusted[finger] = max(0.0, (curl - start) / (1.0 - start))
            if angle is not None:
                deltas[finger] = math.radians(math.remainder(angle - baseline, 360))

        # A temporarily occluded finger holds its last sideways estimate. A fist
        # still fades that offset out through the curl, and total hand loss resets it.
        self.side.update({finger: math.degrees(delta) for finger, delta in self.filter(deltas, timestamp).items()})
        return adjusted

    def target(self, finger, curl, base):
        angle = self.side.get(finger, 0.0)
        deadzone = MIDDLE_SIDE_DEADZONE if finger == "middle" else SIDE_DEADZONE
        if curl <= 0.03 and abs(angle) <= deadzone:
            return OPEN
        positive, negative, travel = WAG[finger]
        end = positive if angle >= 0 else negative
        fraction = min(1.0, max(0.0, (abs(angle) - deadzone) / (travel - deadzone)))
        # Small curl estimates on a nearly straight middle finger should not
        # halve the sideways command as it follows the webcam landmarks.
        taper_start = MIDDLE_OPEN_CURL if finger == "middle" else 0.0
        fraction *= min(1.0, max(0.0, (0.7 - curl) / (0.7 - taper_start)))
        return tuple(clamp_angle(a + fraction * (b - start)) for a, start, b in zip(base, OPEN, end))
