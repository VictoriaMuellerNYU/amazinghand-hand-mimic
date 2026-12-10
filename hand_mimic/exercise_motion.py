"""Palm-plane motion estimates for the exercise coach."""

import math

import numpy as np


def palm_angles(world, segments, min_forward_ratio=0.0):
    """Projected segment angles, positive toward the thumb side of the palm."""
    points = np.asarray(world, dtype=float)
    if points.shape != (21, 3) or not np.isfinite(points).all():
        return {}

    # Palm-relative projection follows the approach in Alex-Changes' lateral tracker.
    forward = points[9] - points[0]
    length = np.linalg.norm(forward)
    if length < 1e-6:
        return {}
    forward /= length
    sideways = points[5] - points[17]
    sideways -= np.dot(sideways, forward) * forward
    length = np.linalg.norm(sideways)
    if length < 1e-6:
        return {}
    sideways /= length

    angles = {}
    for key, (base, joint) in segments.items():
        segment = points[joint] - points[base]
        along = np.dot(segment, forward)
        across = np.dot(segment, sideways)
        length = np.linalg.norm(segment)
        if (math.hypot(along, across) > max(1e-6, 0.35 * length)
                and (not min_forward_ratio or along > min_forward_ratio * length)):
            angles[key] = math.degrees(math.atan2(across, along))
    return angles


def index_spread(world):
    """Estimate index spread toward the thumb relative to the middle finger."""
    angles = palm_angles(world, {"index": (5, 6), "middle": (9, 10)}, min_forward_ratio=0.5)
    if "index" in angles and "middle" in angles:
        return angles["index"] - angles["middle"]
