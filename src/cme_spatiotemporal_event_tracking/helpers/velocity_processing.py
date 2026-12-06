"""Process one spacecraft matrix into velocity JSON, CSV and plots."""

import json
import pandas as pd

from ..velocity import compute_velocity_series
from .velocity_io import GROUP_COLUMNS, read_velocity_inputs


def process_velocity_matrix(path, config):
    settings = config["stage4"]
    matrix, flags, columns = read_velocity_inputs(path, settings)
    series = [compute_velocity_series(group, flags, columns, settings)
              for _, group in matrix.groupby(GROUP_COLUMNS, sort=True)]
    result = {
        "stage": 4, "spacecraft": matrix["spacecraft"].iloc[0],
        "source_matrix": str(path.relative_to(config["output_dir"])),
        "method": "ordinary_least_squares_height_vs_utc_minutes",
        "velocity_definition": "projected radial linear-fit slope at fixed PA, averaged over that PA's eligible time window",
        "summary_definition": "unweighted statistics of valid PA velocities within each instrument/event; spacecraft are never pooled",
        "central_pa_definition": "nearest valid fitted PA to configured angle, or midpoint of shortest covering arc; ties use smaller numeric PA; automatic spans >=180 degrees are ambiguous",
        "settings": settings, "series": series,
    }
    destination = path.parent
    outputs = ["velocity_info.json", "velocity_by_pa.csv"]
    (destination / outputs[0]).write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    rows = [{"spacecraft": item["spacecraft"], "instrument": item["instrument"], "event_id": item["event_id"],
             "velocity_unit": item["velocity_unit"], **fit} for item in series for fit in item["position_angles"]]
    pd.DataFrame(rows, columns=None if rows else ["spacecraft", "instrument", "event_id", "pa_deg", "status", "velocity", "velocity_unit"]).to_csv(destination / outputs[1], index=False)
    if settings["save_plots"]:
        from .velocity_plotting import plot_velocities, plot_velocity_fits
        plot_velocities(series, destination / "velocity_by_pa.png", settings["plot_dpi"])
        plot_velocity_fits(series, matrix, flags, columns, settings, destination / "velocity_height_time_fits.png")
        outputs.extend(["velocity_by_pa.png", "velocity_height_time_fits.png"])
    return {"spacecraft": result["spacecraft"], "source_matrix": result["source_matrix"],
            "valid_pa_count": sum(item["summary"]["valid_pa_count"] for item in series),
            "outputs": [str((destination / name).relative_to(config["output_dir"])) for name in outputs]}
