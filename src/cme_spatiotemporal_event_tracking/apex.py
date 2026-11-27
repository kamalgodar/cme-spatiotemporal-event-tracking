"""Find a noise-filtered exterior-boundary apex and assess possible FOV clipping.

All lengths and coordinates are in image pixel-edge units. A reported point is
the farthest visible exterior vertex from the solar center, not an extrapolation
of a front beyond the image. Clipping checks are conservative mask heuristics.
"""

import math

import numpy as np
from scipy import ndimage

from .geometry import vectorize_mask


APEX_DEFAULTS = {
    "enabled": True,
    "solar_center_xy": None,
    "min_component_pixels": 5,
    "fov_margin_pixels": 0.0,
    "outer_fov_radius_pixels": None,
    "front_visibility": "auto",
}


def validate_apex_settings(settings):
    """Validate a complete settings mapping for both YAML and direct callers."""
    if type(settings["enabled"]) is not bool:
        raise ValueError("features.apex.enabled must be true or false")
    center = settings["solar_center_xy"]
    if center is not None and (
        not isinstance(center, (list, tuple)) or len(center) != 2
        or any(type(value) not in (int, float) or not math.isfinite(value) for value in center)
    ):
        raise ValueError("features.apex.solar_center_xy must be null or two finite numbers [x, y]")
    minimum = settings["min_component_pixels"]
    if type(minimum) is not int or minimum < 0:
        raise ValueError("features.apex.min_component_pixels must be a nonnegative integer")
    margin = settings["fov_margin_pixels"]
    if type(margin) not in (int, float) or not math.isfinite(margin) or margin < 0:
        raise ValueError("features.apex.fov_margin_pixels must be a finite nonnegative number")
    radius = settings["outer_fov_radius_pixels"]
    if radius is not None and (
        type(radius) not in (int, float) or not math.isfinite(radius) or radius <= margin
    ):
        raise ValueError("features.apex.outer_fov_radius_pixels must be null or finite and greater than fov_margin_pixels")
    if settings["front_visibility"] not in ("auto", "not_visible"):
        raise ValueError("features.apex.front_visibility must be auto or not_visible")


def filter_apex_components(binary, minimum):
    """Discard components smaller than minimum, using four-neighbor connectivity.

    This is an apex-only filter. It does not mutate the input or change the
    polygons/PCA exported elsewhere. To clean every feature's input, use the
    existing global cleanup.min_component_pixels option instead.
    """
    labels, component_count = ndimage.label(binary)
    counts = np.bincount(labels.ravel(), minlength=component_count + 1)
    keep = counts >= minimum
    keep[0] = False  # Never promote the exterior background to foreground.
    filtered = keep[labels]
    statistics = {
        "input_component_count": int(component_count),
        "retained_component_count": int(keep.sum()),
        "excluded_component_count": int(component_count - keep.sum()),
        "input_foreground_pixels": int(binary.sum()),
        "retained_foreground_pixels": int(filtered.sum()),
        "excluded_foreground_pixels": int(binary.sum() - filtered.sum()),
    }
    return filtered, statistics


def assess_fov_contact(vertices, center, width, height, settings):
    """Check every retained exterior, not only the selected maximum-distance point.

    Any retained component at a rectangular image edge may have a missing
    continuation. Optionally check a circular outer FOV centered on the Sun.
    Filtering happens first, so a discarded noise pixel cannot trigger clipping.
    """
    margin = settings["fov_margin_pixels"]
    x, y = vertices[:, 0], vertices[:, 1]
    contacts = {"left": np.any(x <= margin), "right": np.any(x >= width - margin),
                "top": np.any(y <= margin), "bottom": np.any(y >= height - margin)}
    radius = settings["outer_fov_radius_pixels"]
    circular_contact = radius is not None and bool(np.any(np.linalg.norm(vertices - center, axis=1) >= radius - margin))
    sides = [side for side, touched in contacts.items() if touched]
    return {
        "rule": "any_retained_exterior_contacts_fov",
        "image_bounds_xyxy": [0, 0, width, height],
        "margin_pixels": margin,
        "outer_fov_radius_pixels": radius,
        "contact_sides": sides,
        "circular_boundary_contact": circular_contact,
        "possible_clipping": bool(sides or circular_contact),
    }


def compute_apex(binary, settings=None):
    """Return an Apex Feature with a Point, or null geometry and a reason.

    The default Sun location is (width/2, height/2), NOT a pixel-index midpoint.
    Small disconnected components are filtered, then only exterior polygon
    vertices are considered. On a straight segment, squared distance to a fixed
    center is convex, so its maximum occurs at an endpoint: testing polygon
    vertices finds the exact maximum over the entire piecewise-linear exterior.

    Exactly tied vertices use increasing x then y to select a repeatable point;
    we do not average them, which could move the point off the boundary.
    """
    supplied = {} if settings is None else settings
    if not isinstance(supplied, dict) or supplied.keys() - APEX_DEFAULTS.keys():
        raise ValueError("Apex settings must be a mapping containing only recognized keys")
    settings = {**APEX_DEFAULTS, **supplied}
    validate_apex_settings(settings)
    binary = np.asarray(binary)
    if (binary.ndim != 2 or not binary.size or binary.dtype.kind not in "buif"
            or not np.isin(binary, [0, 1]).all()):
        raise ValueError("Apex expects a nonempty 2D boolean or 0/1 mask after thresholding/cleanup")
    height, width = binary.shape
    center = np.array(settings["solar_center_xy"] if settings["solar_center_xy"] is not None
                      else [width / 2, height / 2], dtype=float)
    properties = {
        "Type": "Apex", "method": "maximum_exterior_distance",
        "scope": "cleaned_foreground_after_apex_component_filter",
        "solar_center_xy": center.tolist(),
        "solar_center_source": "image_center" if settings["solar_center_xy"] is None else "configuration",
        "min_component_pixels": settings["min_component_pixels"],
        "front_visibility": settings["front_visibility"],
        "status": "disabled", "distance_pixels": None,
        "candidate_xy": None, "candidate_distance_pixels": None,
        "maximum_distance_tie_count": 0, "tie_break": "smallest_x_then_y",
        "component_filter": None, "fov_check": None,
    }
    feature = {"type": "Feature", "properties": properties, "geometry": None}
    if not settings["enabled"]:
        properties["reason"] = "Disabled in configuration."
        return feature

    retained, statistics = filter_apex_components(binary.astype(bool), settings["min_component_pixels"])
    properties["component_filter"] = statistics
    if not retained.any():
        properties["status"] = "empty_mask" if not binary.any() else "no_supported_components"
        properties["reason"] = "No foreground remains for apex estimation after component filtering."
        return feature

    # Re-vectorize the filtered mask so candidate points and FOV contacts are
    # taken from exactly the same retained components. Holes (rings 1+) do not
    # contribute candidates. Existing exported polygons remain unchanged.
    polygons = vectorize_mask(retained)["features"]
    vertices = np.unique(np.concatenate([
        np.asarray(polygon["geometry"]["coordinates"][0][:-1], dtype=float)
        for polygon in polygons
    ]), axis=0)
    squared_distances = np.sum((vertices - center) ** 2, axis=1)
    tied = np.flatnonzero(squared_distances == squared_distances.max())
    # np.unique sorts rows lexicographically, so tied[0] implements the rule.
    candidate = vertices[tied[0]]
    distance = float(np.sqrt(squared_distances[tied[0]]))
    fov = assess_fov_contact(vertices, center, width, height, settings)
    properties.update(candidate_xy=candidate.tolist(), candidate_distance_pixels=distance,
                      maximum_distance_tie_count=len(tied), fov_check=fov)

    # Keep the visible candidate in diagnostics, but never label it as a valid
    # apex when the front is known missing or may extend outside the FOV.
    if settings["front_visibility"] == "not_visible":
        properties.update(status="front_not_visible", reason="Configuration marks the leading front as not visible.")
    elif fov["possible_clipping"]:
        properties.update(status="possible_fov_clipping",
                          reason="A retained component contacts the configured FOV; a complete leading front cannot be confirmed.")
    else:
        properties.update(status="computed", distance_pixels=distance,
                          reason="Farthest retained exterior point; no configured FOV contact detected.")
        feature["geometry"] = {"type": "Point", "coordinates": candidate.tolist()}
    return feature
