"""Pure table operations for Stage 3: visible radial height versus time.

Stage 2 has already intersected the full foreground polygons with radial rays.
Here we only align those saved measurements in time: no new ray casting,
interpolation, smoothing, or conversion from folder radius to observation time.
"""

import numpy as np
import pandas as pd


STAGE3_DEFAULTS = {
    "height_unit": "pixels",  # Or solar_radii, using Stage-2 calibration only.
    "save_plots": True,
    "plot_dpi": 180,
}


def validate_stage3_settings(settings):
    if settings["height_unit"] not in ("pixels", "solar_radii"):
        raise ValueError("stage3.height_unit must be pixels or solar_radii")
    if type(settings["save_plots"]) is not bool:
        raise ValueError("stage3.save_plots must be true or false")
    if type(settings["plot_dpi"]) is not int or not 40 <= settings["plot_dpi"] <= 1200:
        raise ValueError("stage3.plot_dpi must be an integer in [40, 1200]")


def height_column(settings):
    return "max_height_px" if settings["height_unit"] == "pixels" else "max_height_rsun"


def parse_observation_time(value):
    """Require an explicit timezone; normalize offsets to UTC, never guess it."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("observation_time_utc must be a nonempty ISO-8601 timestamp")
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError("observation_time_utc must include Z or an explicit UTC offset")
    return stamp.tz_convert("UTC")


def select_five_degree_pas(table):
    """Select *existing* samples at 0, 5, 10, ..., 355 degrees.

    A small absolute tolerance accommodates floating-point sampling roundoff;
    it does not bin or round measurements at other angles onto the 5-degree grid.
    """
    pa = table["pa_deg"].to_numpy(dtype=float)
    return table.loc[np.isclose(pa, 5 * np.rint(pa / 5), atol=1e-8, rtol=0)].copy()


def assemble_profiles(observations, tables):
    """Return chronologically sorted observations, all PA rows and 5-degree rows.

    Observations include empty CME tables, so plotting can break a curve where
    a PA was not detected. Each spacecraft/instrument/event has its own clock
    origin and curves. Equal times within one series are ambiguous, not averaged.
    """
    inventory = pd.DataFrame(observations)
    if inventory.empty:
        raise ValueError("No timestamped Stage-2 observations available for Stage 3")
    inventory["observation_time_utc"] = pd.to_datetime(inventory["observation_time_utc"], utc=True)
    if inventory.duplicated(["series_id", "observation_time_utc"]).any():
        raise ValueError("Duplicate observation time within a spacecraft/instrument/event series")
    inventory = inventory.sort_values(["series_id", "observation_time_utc"]).reset_index(drop=True)
    first = inventory.groupby("series_id")["observation_time_utc"].transform("min")
    inventory["elapsed_minutes"] = (inventory["observation_time_utc"] - first).dt.total_seconds() / 60
    # Join by the unique CSV path, not row order or a radius parsed from a name.
    measurements = pd.concat(tables, ignore_index=True)
    all_pas = measurements.merge(inventory, on="source_csv", how="left", validate="many_to_one")
    all_pas = all_pas.sort_values(["series_id", "observation_time_utc", "pa_deg"]).reset_index(drop=True)
    return inventory, all_pas, select_five_degree_pas(all_pas)


def profile_grid(table, observations, series_id, column):
    """Build a time × PA array, leaving missing or FOV-limited heights as NaN.

    FOV-limited values remain in the CSV and are drawn as separate markers.
    Reindexing against *all* observation times prevents a line from jumping
    across an observed non-detection, including an entirely empty CME mask.
    """
    timeline = observations.loc[observations["series_id"] == series_id, "observation_time_utc"]
    selected = table.loc[table["series_id"] == series_id].copy()
    selected.loc[selected["endpoint_on_fov_boundary"], column] = np.nan
    return selected.pivot(index="observation_time_utc", columns="pa_deg", values=column).reindex(timeline)


def height_time_matrix(table, observations, settings):
    """Pivot saved heights into time rows and numerically ordered PA columns.

    Use source_csv as the row key: two instruments/events can have observations
    at the same UTC time without their measurements being merged. Reindexing
    preserves empty observations as blank rows. Unlike the plotting grid, this
    export retains FOV-limited visible radii; flags remain in the long-format CSV.
    """
    context = observations.sort_values(["observation_time_utc", "series_id"])
    values = table.pivot(index="source_csv", columns="pa_deg", values=height_column(settings))
    values = values.reindex(index=context["source_csv"], columns=sorted(values.columns))
    # Eight decimal places match the input PA normalization without collapsing
    # nearby, non-integer angles into identical column labels.
    values.columns = [f"PA {pa:.8f}".rstrip("0").rstrip(".") + "°" for pa in values.columns]
    result = context[["observation_time_utc", "spacecraft", "instrument", "event_id",
                      "elapsed_minutes"]].reset_index(drop=True).copy()
    result["height_unit"] = settings["height_unit"]
    return pd.concat([result, values.reset_index(drop=True)], axis=1)
