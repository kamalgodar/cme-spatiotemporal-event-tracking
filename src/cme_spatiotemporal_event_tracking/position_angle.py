"""Stage 2 science: astronomical PA and outermost visible radius at each PA.

This follows compute_pa_heights.py's North/East/South/West convention and
tabular outputs. Intersections reuse the tested analytic ray/segment helper
from Stage 1, so tangencies and collinear edges are handled consistently.
"""

import math

import numpy as np
import pandas as pd

from .geometry import polygon_parts
from .helpers.radial_geometry import TOLERANCE, radial_front_distance


STAGE2_DEFAULTS = {
    "pa_step_degrees": 1.0,
    "solar_center_xy": None,
    "solar_radius_pixels": None,
    "save_plots": True,
    "plot_ray_stride": 5,
    "plot_dpi": 300,
}


def validate_stage2_settings(settings):
    """Check sampling, optional physical calibration and plotting settings."""
    step = settings["pa_step_degrees"]
    if type(step) not in (int, float) or not math.isfinite(step) or not 0 < step <= 360:
        raise ValueError("stage2.pa_step_degrees must be finite and in (0, 360]")
    center = settings["solar_center_xy"]
    if center is not None and (not isinstance(center, (list, tuple)) or len(center) != 2
                              or any(type(v) not in (int, float) or not math.isfinite(v) for v in center)):
        raise ValueError("stage2.solar_center_xy must be null or two finite numbers [x, y]")
    radius = settings["solar_radius_pixels"]
    if radius is not None and (type(radius) not in (int, float) or not math.isfinite(radius) or radius <= 0):
        raise ValueError("stage2.solar_radius_pixels must be null or finite and positive")
    if type(settings["save_plots"]) is not bool:
        raise ValueError("stage2.save_plots must be true or false")
    for key in ("plot_ray_stride", "plot_dpi"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError(f"stage2.{key} must be a positive integer")


def compute_position_angle(x, y, sun_center):
    """PA in degrees: North/up=0, East/left=90, South/down=180, West/right=270.

    This assumes north-up/east-left imagery, exactly as the supplied reference.
    There is no WCS/spacecraft-roll transformation. PA at the Sun is undefined.
    """
    dx, dy = x - sun_center[0], y - sun_center[1]
    if dx == 0 and dy == 0:
        return float("nan")
    return float(np.degrees(np.arctan2(-dx, -dy)) % 360)


def compute_pa_heights(polygon, sun_center, image_width, image_height,
                       pa_step=1.0, solar_radius_px=None, fov_margin_pixels=0.0,
                       outer_fov_radius_pixels=None):
    """Return one DataFrame row per PA in np.arange(0, 360, pa_step).

    Reconstructing polygon interiors is essential: a ray can cross a segment
    between its stored vertices. For each ray we find the farthest forward
    exterior intersection across every polygon part. Internal holes cannot be
    farther than their enclosing exterior. No extra Stage-1 apex/leading-edge
    filter or polyline interpolation is applied to the persisted polygons.

    Heights are measured FROM THE SOLAR CENTER, not above the photosphere.
    No-intersection values are NaN (blank in CSV and null in the JSON writer).
    Clipped endpoints remain measured visible foreground, with an FOV flag;
    they are not estimates of a missing physical front.
    """
    validate_stage2_settings({**STAGE2_DEFAULTS, "pa_step_degrees": pa_step,
                              "solar_center_xy": sun_center, "solar_radius_pixels": solar_radius_px})
    if sun_center is None:
        raise ValueError("compute_pa_heights requires an explicit resolved sun_center")
    if any(type(v) is not int or v <= 0 for v in (image_width, image_height)):
        raise ValueError("Image dimensions must be positive integers")
    if (type(fov_margin_pixels) not in (int, float) or not math.isfinite(fov_margin_pixels)
            or fov_margin_pixels < 0):
        raise ValueError("FOV margin must be finite and nonnegative")
    if outer_fov_radius_pixels is not None and (
        type(outer_fov_radius_pixels) not in (int, float) or not math.isfinite(outer_fov_radius_pixels)
        or outer_fov_radius_pixels <= fov_margin_pixels
    ):
        raise ValueError("Outer FOV radius must be finite and greater than the FOV margin")
    if not polygon.is_valid or (not polygon.is_empty and polygon.geom_type not in ("Polygon", "MultiPolygon")):
        raise ValueError("Expected valid Polygon/MultiPolygon foreground geometry")
    center = np.asarray(sun_center, dtype=float)
    rings = [np.asarray(part.exterior.coords, dtype=float) for part in polygon_parts(polygon) if not part.is_empty]
    starts = np.concatenate([ring[:-1] for ring in rings]) if rings else np.empty((0, 2))
    ends = np.concatenate([ring[1:] for ring in rings]) if rings else np.empty((0, 2))
    rows = []
    for pa in np.arange(0.0, 360.0, pa_step):
        angle = np.deg2rad(pa)
        direction = np.array([-np.sin(angle), -np.cos(angle)])
        # Cardinal rays must remain exactly horizontal/vertical despite trig roundoff.
        direction[np.abs(direction) < 1e-15] = 0
        radius = radial_front_distance(center, direction, starts, ends) if rings else None
        row = {"pa_deg": float(pa), "intersects_cme": radius is not None,
               "max_height_px": np.nan, "leading_edge_x": np.nan, "leading_edge_y": np.nan,
               "endpoint_on_fov_boundary": False}
        if radius is not None:
            x, y = center + radius * direction
            margin = fov_margin_pixels + TOLERANCE
            at_boundary = x <= margin or x >= image_width - margin or y <= margin or y >= image_height - margin
            if outer_fov_radius_pixels is not None:
                at_boundary = at_boundary or radius >= outer_fov_radius_pixels - margin
            row.update(max_height_px=float(radius), leading_edge_x=float(x), leading_edge_y=float(y),
                       endpoint_on_fov_boundary=bool(at_boundary))
        if solar_radius_px is not None:
            row["max_height_rsun"] = row["max_height_px"] / solar_radius_px
        rows.append(row)
    return pd.DataFrame(rows)
