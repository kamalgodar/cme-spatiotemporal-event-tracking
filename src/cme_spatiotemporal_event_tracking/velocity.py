"""Stage 4: independent linear height–time fits at fixed position angles.

These are projected radial pattern velocities averaged over each PA's available
time window, not instantaneous velocities or deprojected plasma velocities.
Ordinary least squares fits h(t) = intercept + slope*t using actual UTC intervals.
"""

import math
import numpy as np


STAGE4_DEFAULTS = {
    "min_samples": 3,
    "exclude_fov_limited": True,
    "central_pa_degrees": None,
    "kilometers_per_height_unit": None,
    "save_plots": True,
    "plot_dpi": 180,
}


def validate_stage4_settings(settings):
    if type(settings["min_samples"]) is not int or settings["min_samples"] < 2:
        raise ValueError("stage4.min_samples must be an integer >= 2")
    for name in ("exclude_fov_limited", "save_plots"):
        if type(settings[name]) is not bool:
            raise ValueError(f"stage4.{name} must be true or false")
    if type(settings["plot_dpi"]) is not int or not 40 <= settings["plot_dpi"] <= 1200:
        raise ValueError("stage4.plot_dpi must be an integer in [40, 1200]")
    for name in ("central_pa_degrees", "kilometers_per_height_unit"):
        value = settings[name]
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(f"stage4.{name} must be null or a finite number")
    if settings["central_pa_degrees"] is not None and not 0 <= settings["central_pa_degrees"] < 360:
        raise ValueError("stage4.central_pa_degrees must be in [0, 360)")
    if settings["kilometers_per_height_unit"] is not None and settings["kilometers_per_height_unit"] <= 0:
        raise ValueError("stage4.kilometers_per_height_unit must be positive")


def fit_velocity(minutes, heights, min_samples=3):
    """Fit one PA without filling gaps, enforcing monotonicity, or removing outliers.

    The caller supplies only eligible samples. Centering time improves numerical
    stability. The returned intercept is at t=0 of the supplied time coordinate.
    R² is undefined for constant heights; uncertainty is undefined for two points.
    """
    t, h = np.asarray(minutes, dtype=float), np.asarray(heights, dtype=float)
    if t.shape != h.shape or t.ndim != 1 or not np.isfinite(t).all() or not np.isfinite(h).all():
        raise ValueError("Fit inputs must be equally sized finite one-dimensional arrays")
    if len(t) < min_samples:
        return {"status": "insufficient_samples", "sample_count": len(t)}
    if len(np.unique(t)) != len(t):
        raise ValueError("Duplicate timestamps within one PA fit")
    dt, dh = t - t.mean(), h - h.mean()
    denominator = float(dt @ dt)
    slope = float(dt @ dh / denominator)
    intercept = float(h.mean() - slope * t.mean())
    residual_sum = float(np.sum((dh - slope * dt) ** 2))
    total_sum = float(dh @ dh)
    return {
        "status": "computed", "sample_count": len(t),
        "slope_height_units_per_minute": slope, "intercept_height_units": intercept,
        "r_squared": None if total_sum == 0 else float(1 - residual_sum / total_sum),
        "slope_standard_error": None if len(t) <= 2 else math.sqrt(residual_sum / (len(t) - 2) / denominator),
        "fit_start_minutes": float(t.min()), "fit_end_minutes": float(t.max()),
        "duration_minutes": float(t.max() - t.min()),
    }


def summarize_velocities(fits, central_pa=None):
    """Unweighted statistics across computed PA slopes, separately per series.

    The automatic center is the midpoint of the shortest circular arc containing
    the valid fitted PAs. Broad/halo spans >=180° have no unique nose direction;
    report null unless the user supplies a central angle. Pick the nearest valid
    PA to the target, breaking equal-distance ties by the smaller numeric PA.
    """
    valid = sorted((item for item in fits if item["status"] == "computed"), key=lambda item: item["pa_deg"])
    summary = {"valid_pa_count": len(valid), "central_pa_target_degrees": central_pa,
               "central_pa_degrees": None, "central_pa_velocity": None,
               "minimum_velocity": None, "maximum_velocity": None,
               "median_velocity": None, "mean_velocity": None,
               "minimum_velocity_pa_degrees": [], "maximum_velocity_pa_degrees": []}
    if not valid:
        summary["central_pa_status"] = "no_valid_fits"
        return summary
    angles = np.array([item["pa_deg"] for item in valid])
    values = np.array([item["velocity"] for item in valid])
    for name, function in [("minimum", np.min), ("maximum", np.max), ("median", np.median), ("mean", np.mean)]:
        summary[name + "_velocity"] = float(function(values))
    for name in ("minimum", "maximum"):
        summary[name + "_velocity_pa_degrees"] = angles[values == summary[name + "_velocity"]].tolist()
    if central_pa is None:
        gaps = np.diff(np.r_[angles, angles[0] + 360])
        gap_index = int(np.argmax(gaps))
        arc_width = float(360 - gaps[gap_index])
        summary["valid_pa_arc_width_degrees"] = arc_width
        if arc_width >= 180 - 1e-8:
            summary["central_pa_status"] = "ambiguous_broad_or_halo_span"
            return summary
        start = angles[(gap_index + 1) % len(angles)]
        central_pa = float((start + arc_width / 2) % 360)
    distances = np.abs((angles - central_pa + 180) % 360 - 180)
    nearest = int(np.flatnonzero(np.isclose(distances, distances.min(), atol=1e-8, rtol=0))[0])
    summary.update(central_pa_status="computed", central_pa_target_degrees=central_pa,
                   central_pa_degrees=float(angles[nearest]), central_pa_velocity=float(values[nearest]))
    return summary


def compute_velocity_series(observations, flags, pa_columns, settings):
    """Compute one spacecraft/instrument/event series using matrix heights only."""
    observations = observations.sort_values("observation_time_utc")
    flags = flags.reindex(observations.index)
    times = observations["observation_time_utc"]
    minutes = (times - times.iloc[0]).dt.total_seconds().to_numpy() / 60
    height_unit = observations["height_unit"].iloc[0]
    scale = settings["kilometers_per_height_unit"]
    factor = 1.0 if scale is None else scale / 60
    velocity_unit = ("pixels/minute" if height_unit == "pixels" else "solar_radii/minute") if scale is None else "km/s"
    fits = []
    for column, pa in pa_columns:
        h = observations[column].to_numpy(dtype=float)
        finite = np.isfinite(h)
        clipped = flags[column].to_numpy(dtype=bool)
        eligible = finite & ~clipped if settings["exclude_fov_limited"] else finite
        fit = fit_velocity(minutes[eligible], h[eligible], settings["min_samples"])
        fit.update(pa_deg=pa, available_sample_count=int(finite.sum()),
                   excluded_fov_sample_count=int((finite & clipped).sum()) if settings["exclude_fov_limited"] else 0,
                   velocity=None, velocity_standard_error=None)
        if fit["status"] == "computed":
            fit["velocity"] = fit["slope_height_units_per_minute"] * factor
            error = fit["slope_standard_error"]
            fit["velocity_standard_error"] = None if error is None else error * factor
            fit["fit_start_utc"] = times.loc[eligible].iloc[0].isoformat()
            fit["fit_end_utc"] = times.loc[eligible].iloc[-1].isoformat()
        fits.append(fit)
    first = observations.iloc[0]
    return {"spacecraft": first["spacecraft"], "instrument": first["instrument"], "event_id": first["event_id"],
            "height_unit": height_unit, "velocity_unit": velocity_unit,
            "time_origin_utc": times.iloc[0].isoformat(), "observation_count": len(observations),
            "summary": summarize_velocities(fits, settings["central_pa_degrees"]), "position_angles": fits}
