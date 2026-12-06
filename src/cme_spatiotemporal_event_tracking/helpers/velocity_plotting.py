"""Headless per-spacecraft velocity bars and observed height/linear-fit plots."""

import numpy as np
from matplotlib import colormaps
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize
from matplotlib.figure import Figure


def plot_velocities(series, destination, dpi):
    """Render one bar per valid PA and the five requested velocity statistics."""
    heights = [max(3, 0.18 * result["summary"]["valid_pa_count"]) for result in series]
    figure = Figure(figsize=(13, sum(heights) + 1), layout="constrained")
    FigureCanvasAgg(figure)
    grid = figure.add_gridspec(len(series), 2, width_ratios=[3, 1.3], height_ratios=heights)
    for index, result in enumerate(series):
        axis, stats = figure.add_subplot(grid[index, 0]), figure.add_subplot(grid[index, 1])
        valid = [fit for fit in result["position_angles"] if fit["status"] == "computed"]
        summary = result["summary"]
        if valid:
            values = [fit["velocity"] for fit in valid]
            colors = ["#16a34a" if fit["velocity"] == summary["maximum_velocity"] else "#508cc9" for fit in valid]
            bars = axis.barh(np.arange(len(valid)), values, color=colors)
            labels = [f"{fit['pa_deg']:g}°" + (" (central)" if fit["pa_deg"] == summary["central_pa_degrees"] else "") for fit in valid]
            axis.set_yticks(np.arange(len(valid)), labels, fontsize=8)
            axis.invert_yaxis()
            axis.bar_label(bars, fmt="%.4g", padding=3, fontsize=7)
            axis.margins(x=0.2)
            axis.axvline(0, color="gray", linewidth=0.6)
        else:
            axis.text(0.5, 0.5, "No PA has enough eligible observations", ha="center", transform=axis.transAxes)
        axis.set_xlabel(f"Fitted projected radial velocity ({result['velocity_unit']})")
        axis.set_title(f"{result['spacecraft']} / {result['instrument']} / {result['event_id']}")
        stats.axis("off")
        lines = ["Velocity summary", f"Units: {result['velocity_unit']}", ""]
        for label, key in [("Central PA velocity", "central_pa_velocity"), ("Maximum", "maximum_velocity"),
                           ("Median", "median_velocity"), ("Mean", "mean_velocity"), ("Minimum", "minimum_velocity")]:
            value = summary[key]
            lines.append(f"{label}: " + ("unavailable" if value is None else f"{value:.6g}"))
        if summary["central_pa_degrees"] is not None:
            lines.append(f"Central PA: {summary['central_pa_degrees']:g}°")
        lines.extend(["", f"Valid PAs: {len(valid)}", "Green: maximum velocity", "", "Each PA has its own fit window."])
        stats.text(0, 0.95, "\n".join(lines), va="top", fontsize=11, transform=stats.transAxes)
    figure.suptitle("Projected CME velocity at each position angle")
    figure.savefig(destination, dpi=dpi)
    figure.clear()


def plot_velocity_fits(series, matrix, flags, pa_columns, settings, destination):
    """Show eligible measured heights and fitted trends; gaps are not filled."""
    figure = Figure(figsize=(12, 4.5 * len(series)), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots(len(series), 1, squeeze=False).ravel()
    cmap, norm = colormaps["turbo"], Normalize(0, 360)
    by_pa = {pa: name for name, pa in pa_columns}
    for axis, result in zip(axes, series):
        selected = matrix.loc[(matrix["instrument"] == result["instrument"]) & (matrix["event_id"] == result["event_id"])].sort_values("observation_time_utc")
        times = (selected["observation_time_utc"] - selected["observation_time_utc"].iloc[0]).dt.total_seconds().to_numpy() / 60
        for fit in result["position_angles"]:
            if fit["status"] != "computed":
                continue
            pa = fit["pa_deg"]
            column = by_pa[pa]
            h = selected[column].to_numpy(dtype=float)
            eligible = np.isfinite(h)
            if settings["exclude_fov_limited"]:
                eligible &= ~flags.loc[selected.index, column].to_numpy(dtype=bool)
            axis.scatter(times[eligible], h[eligible], color=cmap(norm(pa)), s=10)
            ends = np.array([fit["fit_start_minutes"], fit["fit_end_minutes"]])
            axis.plot(ends, fit["intercept_height_units"] + fit["slope_height_units_per_minute"] * ends,
                      color=cmap(norm(pa)), linewidth=1, label=f"PA {pa:g}°")
        if result["summary"]["valid_pa_count"] == 0:
            axis.text(0.5, 0.5, "No valid velocity fits", ha="center", transform=axis.transAxes)
        elif result["summary"]["valid_pa_count"] <= 16:
            axis.legend(ncols=4, fontsize=8)
        axis.set_title(f"{result['spacecraft']} / {result['instrument']} / {result['event_id']}")
        axis.set_xlabel(f"Elapsed minutes from {result['time_origin_utc']}")
        axis.set_ylabel(f"Visible radial height ({result['height_unit']})")
        axis.grid(alpha=0.2)
    figure.suptitle("Height–time measurements (dots) and linear velocity fits (lines)")
    figure.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=list(axes), fraction=0.025).set_label("Position angle (degrees)")
    figure.savefig(destination, dpi=settings["plot_dpi"])
    figure.clear()
