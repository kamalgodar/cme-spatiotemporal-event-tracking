"""Extract the Sun-centered radial envelope of existing CME polygons.

Each ray selects its farthest exterior intersection. Hole boundaries cannot be
farther than the enclosing exterior and therefore need not be cast separately.
The original polygon geometries (including holes) constrain connections between
samples. A configurable small join tolerance accommodates raster stair steps;
it never changes ray intersections. No rasterization or new segmentation occurs.
"""

import math

import numpy as np
from shapely.geometry import LineString, Point, shape

from .apex import APEX_DEFAULTS, assess_fov_contact, validate_apex_settings
from .geometry import polygon_parts


LEADING_EDGE_DEFAULTS = {
    "enabled": True,
    "angular_step_degrees": 1.0,
    "min_polygon_area_pixels": 5.0,
    "join_tolerance_pixels": 1.0,
    "max_point_gap_pixels": None,
}
TOLERANCE = 1e-8  # Numerical geometry tolerance in pixel units, not smoothing.


def validate_leading_edge_settings(settings):
    """Reject misspecified sampling/filtering options before batch processing."""
    if type(settings["enabled"]) is not bool:
        raise ValueError("features.leading_edge.enabled must be true or false")
    step = settings["angular_step_degrees"]
    if type(step) not in (int, float) or not math.isfinite(step) or not 0.1 <= step <= 90:
        raise ValueError("features.leading_edge.angular_step_degrees must be between 0.1 and 90")
    area = settings["min_polygon_area_pixels"]
    if type(area) not in (int, float) or not math.isfinite(area) or area < 0:
        raise ValueError("features.leading_edge.min_polygon_area_pixels must be finite and nonnegative")
    tolerance = settings["join_tolerance_pixels"]
    if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("features.leading_edge.join_tolerance_pixels must be finite and nonnegative")
    gap = settings["max_point_gap_pixels"]
    if gap is not None and (type(gap) not in (int, float) or not math.isfinite(gap) or gap <= 0):
        raise ValueError("features.leading_edge.max_point_gap_pixels must be null or finite and positive")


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


def connect_front_samples(angles, radii, center, polygons, max_gap, join_tolerance):
    """Build continuous angular runs, handling the 0/360 seam and missing rays.

    Never connect across an unsuccessful ray, an optional excessive point gap,
    or between different polygons. Within one polygon, a chord must lie in its
    foreground expanded by join_tolerance pixels. Default one-pixel tolerance
    avoids fragmentation at raster staircase corners; zero is strict. Large
    background gaps still split runs. Ray samples themselves are never moved.
    """
    count = len(angles)
    points = [None if radius is None else center + radius * np.array([np.cos(angle), np.sin(angle)])
              for angle, radius in zip(angles, radii)]
    exact = [polygon.buffer(TOLERANCE) for polygon in polygons]
    coverage = [polygon.buffer(join_tolerance + TOLERANCE) for polygon in polygons]
    owners = [set() if point is None else {i for i, polygon in enumerate(exact) if polygon.covers(Point(point))}
              for point in points]
    linked = np.zeros(count, dtype=bool)
    for index, start in enumerate(points):
        end = points[(index + 1) % count]
        if start is None or end is None:
            continue
        distance = float(np.linalg.norm(end - start))
        if max_gap is not None and distance > max_gap:
            continue
        common_owners = owners[index] & owners[(index + 1) % count]
        linked[index] = bool(common_owners) and (
            distance <= TOLERANCE or any(coverage[i].covers(LineString([start, end])) for i in common_owners))

    closed = bool(linked.all())
    # Start immediately after a break so one front crossing the angular seam
    # is emitted as one run, not artificially split into two LineStrings.
    first = 0 if closed else (int(np.flatnonzero(~linked)[0]) + 1) % count
    runs, current = [], []
    for offset in range(count):
        index = (first + offset) % count
        if points[index] is not None:
            if not current or np.linalg.norm(points[index] - points[current[-1]]) > TOLERANCE:
                current.append(index)
        if not linked[index] and current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    if closed and runs:
        runs[0].append(runs[0][0])

    lines, polar = [], []
    discarded = 0
    for indices in runs:
        if len(indices) < 2:
            discarded += len(indices)
            continue
        lines.append([points[index].tolist() for index in indices])
        # Increasing unwrapped angles can exceed 360 for a seam-crossing run.
        unwrapped, turns, previous = [], 0, None
        for index in indices:
            angle = float(np.degrees(angles[index]))
            if previous is not None and angle < previous:
                turns += 360
            unwrapped.append(angle + turns)
            previous = angle
        polar.append({"angles_degrees": unwrapped, "radii_pixels": [radii[index] for index in indices]})
    return lines, polar, closed, discarded


def compute_leading_edge(collection, settings=None, observation_settings=None):
    """Return a LeadingEdge Feature using PolygonFeature entries already computed.

    observation_settings uses the existing features.apex solar-center, FOV and
    front-visibility settings so the two radial features share one observation
    convention. The apex enabled flag and component filter do not control this
    function. Leading-edge filtering uses polygon net area independently.

    Output is a LineString for one continuous run, MultiLineString for separated
    runs, or null geometry with a status for unavailable/disabled fronts.
    """
    supplied = {} if settings is None else settings
    if not isinstance(supplied, dict) or supplied.keys() - LEADING_EDGE_DEFAULTS.keys():
        raise ValueError("Leading-edge settings must be a mapping containing only recognized keys")
    settings = {**LEADING_EDGE_DEFAULTS, **supplied}
    validate_leading_edge_settings(settings)
    observation = {**APEX_DEFAULTS, **({} if observation_settings is None else observation_settings)}
    validate_apex_settings(observation)
    if collection.get("type") != "FeatureCollection":
        raise ValueError("Leading-edge input must be a FeatureCollection")
    width, height = collection["image_width"], collection["image_height"]
    if any(type(value) is not int or value <= 0 for value in (width, height)):
        raise ValueError("FeatureCollection image_width and image_height must be positive integers")
    center = np.array(observation["solar_center_xy"] if observation["solar_center_xy"] is not None
                      else [width / 2, height / 2], dtype=float)
    properties = {
        "Type": "LeadingEdge", "method": "radial_ray_casting",
        "scope": "existing_polygons_after_leading_edge_area_filter",
        "status": "disabled", "solar_center_xy": center.tolist(),
        "solar_center_source": "image_center" if observation["solar_center_xy"] is None else "configuration",
        "angular_step_degrees": settings["angular_step_degrees"],
        "sampling": "regular_angles_plus_exterior_vertex_angles",
        "min_polygon_area_pixels": settings["min_polygon_area_pixels"],
        "join_tolerance_pixels": settings["join_tolerance_pixels"],
        "max_point_gap_pixels": settings["max_point_gap_pixels"],
        "front_visibility": observation["front_visibility"],
        "retained_polygon_count": 0, "excluded_polygon_count": 0,
        "ray_count": 0, "intersecting_ray_count": 0, "segment_count": 0,
        "point_count": 0, "discarded_isolated_sample_count": 0,
        "closed": False, "length_pixels": None, "segments_polar": [], "fov_check": None,
    }
    feature = {"type": "Feature", "properties": properties, "geometry": None}
    if not settings["enabled"]:
        properties["reason"] = "Disabled in configuration."
        return feature

    polygons, original_count = [], 0
    for entry in collection["features"]:
        geometry = entry.get("geometry")
        if geometry is None or geometry["type"] not in ("Polygon", "MultiPolygon"):
            continue
        candidate = shape(geometry)
        if not candidate.is_valid:
            raise ValueError("Leading-edge input contains an invalid polygon")
        for polygon in polygon_parts(candidate):
            if polygon.is_empty:
                continue
            original_count += 1
            if polygon.area >= settings["min_polygon_area_pixels"]:
                polygons.append(polygon)
    properties.update(retained_polygon_count=len(polygons), excluded_polygon_count=original_count - len(polygons))
    if not polygons:
        properties.update(status="empty_mask" if original_count == 0 else "no_supported_polygons",
                          reason="No polygon remains for leading-edge estimation after area filtering.")
        return feature

    rings = [np.asarray(polygon.exterior.coords, dtype=float) for polygon in polygons]
    starts = np.concatenate([ring[:-1] for ring in rings])
    ends = np.concatenate([ring[1:] for ring in rings])
    fov = assess_fov_contact(starts, center, width, height, observation)
    properties["fov_check"] = fov
    if observation["front_visibility"] == "not_visible":
        properties.update(status="front_not_visible", reason="Configuration marks the leading front as not visible.")
        return feature
    if fov["possible_clipping"]:
        properties.update(status="possible_fov_clipping",
                          reason="A retained polygon contacts the configured FOV; the complete leading edge cannot be confirmed.")
        return feature

    # Convert exterior vertices to Sun-centered polar directions. Include these
    # angles alongside the regular grid to retain corners and thin angular spans.
    offsets = starts - center
    offsets = offsets[np.linalg.norm(offsets, axis=1) > TOLERANCE]
    vertex_angles = np.mod(np.arctan2(offsets[:, 1], offsets[:, 0]), 2 * np.pi)
    regular_angles = np.deg2rad(np.arange(0.0, 360.0, settings["angular_step_degrees"]))
    angles = np.unique(np.concatenate([regular_angles, vertex_angles]))
    radii = [radial_front_distance(center, np.array([np.cos(angle), np.sin(angle)]), starts, ends)
             for angle in angles]
    lines, polar, closed, discarded = connect_front_samples(
        angles, radii, center, polygons, settings["max_point_gap_pixels"], settings["join_tolerance_pixels"])
    properties.update(ray_count=len(angles), intersecting_ray_count=sum(radius is not None for radius in radii),
                      segment_count=len(lines), point_count=sum(len(line) for line in lines),
                      discarded_isolated_sample_count=discarded, segments_polar=polar, closed=closed)
    if not lines:
        properties.update(status="insufficient_samples",
                          reason="No continuous run of at least two distinct front samples remains.")
        return feature
    feature["geometry"] = {"type": "LineString", "coordinates": lines[0]} if len(lines) == 1 else {
        "type": "MultiLineString", "coordinates": lines}
    properties.update(status="computed", length_pixels=sum(LineString(line).length for line in lines),
                      reason="Farthest intersections connected within each polygon using the configured join tolerance.")
    return feature
