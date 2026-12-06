"""Shared exact ray/segment intersections for leading edges and PA heights.

The functions operate on polygon exterior segments, not a list of foreground
pixels. All coordinates and distances use image pixel-edge units.
"""

import numpy as np

TOLERANCE = 1e-8  # Pixel-unit numerical tolerance; does not smooth a boundary.


def cross_2d(a, b):
    """2D cross product, with NumPy broadcasting over collections of segments."""
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def radial_front_distance(center, direction, starts, ends):
    """Solve S + r*d = A + u*(B-A) for every exterior segment, then maximize r.

    r >= 0 restricts the infinite line to a forward ray; 0 <= u <= 1 restricts
    intersections to the polygon edges. Parallel collinear edges are handled
    separately by considering their farthest forward endpoint. Rays tangent
    to a vertex are allowed. A contact only at the Sun (r=0) is not a front.
    """
    edges = ends - starts
    offsets = starts - center
    denominator = cross_2d(direction, edges)
    # Scale the parallel test by edge length: the cross product has length units.
    parallel = np.abs(denominator) <= 1e-12 * np.maximum(1.0, np.linalg.norm(edges, axis=1))
    nonparallel = ~parallel
    distances = np.full(len(starts), -np.inf)
    r = cross_2d(offsets[nonparallel], edges[nonparallel]) / denominator[nonparallel]
    u = cross_2d(offsets[nonparallel], direction) / denominator[nonparallel]
    accepted = (r >= -TOLERANCE) & (u >= -1e-10) & (u <= 1 + 1e-10)
    distances[np.flatnonzero(nonparallel)[accepted]] = r[accepted]
    collinear = parallel & (np.abs(cross_2d(offsets, direction)) <= TOLERANCE)
    if collinear.any():
        distances[collinear] = np.maximum(offsets[collinear] @ direction,
                                          (ends[collinear] - center) @ direction)
    maximum = float(distances.max())
    return maximum if maximum > TOLERANCE else None


