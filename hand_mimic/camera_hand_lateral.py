"""Mimic finger curl and sideways tilt using palm-relative 3D landmarks."""

import math
import statistics

import numpy as np

from camera_hand import LOST_AFTER_S, Mimic, main
from hand_config import ANGLE_MAX, ANGLE_MIN
from tracker import CurlFilter

PROXIMAL_SEGMENTS = {"index": (5, 6), "middle": (9, 10), "ring": (13, 14), "thumb": (2, 3)}
NEUTRAL_FRAMES = 15
LATERAL_GAIN = 2.0
MAX_LATERAL_DEGREES = 20.0


def lateral_angles(world):
    """Return projected finger angles, positive toward the thumb side of the palm."""
    points = np.asarray(world, dtype=float)
    if points.shape != (21, 3) or not np.isfinite(points).all():
        return {}
    forward = points[9] - points[0]
    forward_length = np.linalg.norm(forward)
    if forward_length < 1e-6:
        return {}
    forward /= forward_length
    sideways = points[5] - points[17]
    sideways -= np.dot(sideways, forward) * forward
    sideways_length = np.linalg.norm(sideways)
    if sideways_length < 1e-6:
        return {}
    sideways /= sideways_length

    angles = {}
    for finger, (base, joint) in PROXIMAL_SEGMENTS.items():
        direction = points[joint] - points[base]
        along = np.dot(direction, forward)
        across = np.dot(direction, sideways)
        # A segment pointing out of the palm plane has an unreliable sideways angle.
        if math.hypot(along, across) > max(1e-6, 0.15 * np.linalg.norm(direction)):
            angles[finger] = math.degrees(math.atan2(across, along))
    return angles


class LateralMimic(Mimic):
    def __init__(self, driver, filter_kind, deadband):
        super().__init__(driver, filter_kind, deadband)
        self.lateral_filter = CurlFilter(filter_kind)
        self.neutral_samples = []
        self.neutral = {}
        self.lateral = {}

    def step_frame(self, result, calibration):
        angles = lateral_angles(result.right.world) if result.right is not None else {}
        if not self.neutral:
            if angles.keys() != PROXIMAL_SEGMENTS.keys():
                self.neutral_samples.clear()
            else:
                self.neutral_samples.append(angles)
            if len(self.neutral_samples) < NEUTRAL_FRAMES:
                return "Hold your right hand open and still to set sideways neutral"
            first = self.neutral_samples[0]
            self.neutral = {
                finger: angle + statistics.median(
                    math.remainder(sample[finger] - angle, 360) for sample in self.neutral_samples
                )
                for finger, angle in first.items()
            }

        t = result.t_capture
        if self.last_seen is None or t - self.last_seen > LOST_AFTER_S:
            self.lateral_filter.reset()
        # Use radians for the filter so its inputs have a scale comparable to curl.
        deltas = {
            finger: math.radians(math.remainder(angles[finger] - neutral, 360))
            if finger in angles else 0.0
            for finger, neutral in self.neutral.items()
        }
        self.lateral = self.lateral_filter(deltas, t)
        return super().step_frame(result, calibration)

    def servo_targets(self):
        targets = super().servo_targets()
        for finger, (theta1, theta2) in targets.items():
            # Shift both targets together, preserving their difference (curl).
            # Reduce sideways travel as the finger closes and respect both travel limits.
            limit = MAX_LATERAL_DEGREES * min(1.0, 2.0 * (1.0 - self.curls[finger]))
            lower = max(-limit, ANGLE_MIN - min(theta1, theta2))
            upper = min(limit, ANGLE_MAX - max(theta1, theta2))
            requested_shift = LATERAL_GAIN * math.degrees(self.lateral.get(finger, 0.0))
            shift = max(lower, min(upper, requested_shift))
            targets[finger] = (theta1 + shift, theta2 + shift)
        return targets


if __name__ == "__main__":
    raise SystemExit(main(LateralMimic, dry_run_default=True))
