"""Palm-plane motion estimates for the exercise coach."""

import math

import numpy as np


def index_spread(world):
    """Estimate index spread toward the thumb relative to the middle finger."""
    points = np.asarray(world, dtype=float)
    if points.shape != (21, 3) or not np.isfinite(points).all():
        return None

    # Palm-relative projection follows the approach in Alex-Changes' lateral tracker.
    forward = points[9] - points[0]
    length = np.linalg.norm(forward)
    if length < 1e-6:
        return None
    forward /= length
    sideways = points[5] - points[17]
    sideways -= np.dot(sideways, forward) * forward
    length = np.linalg.norm(sideways)
    if length < 1e-6:
        return None
    sideways /= length

    angles = []
    for base, joint in ((5, 6), (9, 10)):
        segment = points[joint] - points[base]
        along = np.dot(segment, forward)
        across = np.dot(segment, sideways)
        if along <= max(1e-6, 0.5 * np.linalg.norm(segment)):
            return None
        angles.append(math.degrees(math.atan2(across, along)))
    return angles[0] - angles[1]
