"""Headless scientific plots of saved visible radial heights versus UTC time."""

import numpy as np
from matplotlib import colormaps
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from ..height_time import height_column, profile_grid


def plot_height_time(table, observations, destination, settings, five_degrees=False):
    """Plot each spacecraft/instrument/event separately, with a shared PA color scale.

    Curves connect measurements only at the same PA. Missing detections and
    FOV-limited measurements interrupt lines. Clipped visible radii are retained
    as triangle markers, not passed off as recovered CME fronts.
    """
    series_ids = observations["series_id"].drop_duplicates().tolist()
    figure = Figure(figsize=(12, max(4.5, 4.5 * len(series_ids))), layout="constrained")
    FigureCanvasAgg(figure)
    axes = figure.subplots(len(series_ids), 1, squeeze=False).ravel()
    cmap, norm = colormaps["turbo"], Normalize(0, 360)
    column = height_column(settings)
    units = "pixels" if settings["height_unit"] == "pixels" else "solar radii (R☉)"
    for axis, series in zip(axes, series_ids):
        times = observations.loc[observations["series_id"] == series]
        rows = table.loc[table["series_id"] == series]
        grid = profile_grid(table, observations, series, column)
        elapsed = times["elapsed_minutes"].to_numpy()
        for pa in grid.columns:
            axis.plot(elapsed, grid[pa].to_numpy(dtype=float), color=cmap(norm(pa)),
                      linewidth=1, marker="o", markersize=3, alpha=0.85, label=f"PA {pa:g}°")
        clipped = rows.loc[rows["endpoint_on_fov_boundary"]]
        if not clipped.empty:
            axis.scatter(clipped["elapsed_minutes"], clipped[column], c=clipped["pa_deg"],
                         cmap=cmap, norm=norm, marker="^", s=30, edgecolors="black", linewidths=0.4, zorder=5)
        first = times.iloc[0]
        label = f"{first['spacecraft']} / {first['instrument']}"
        if first["event_id"] != "default":
            label += f" / {first['event_id']}"
        axis.set_title(label)
        start = first["observation_time_utc"].isoformat()
        axis.set_xlabel(f"Elapsed time (minutes) from {start}")
        axis.set_ylabel(f"Maximum visible radial height ({units})")
        axis.grid(alpha=0.2)
        axis.set_ylim(bottom=0)
        if len(elapsed) > 1:
            axis.set_xlim(elapsed.min(), elapsed.max())
        if rows.empty:
            axis.text(0.5, 0.5, "No intersecting samples at these PAs", ha="center", transform=axis.transAxes)
        # Dense all-PA plots use the colorbar; small 5-degree subsets get labels too.
        handles, labels = axis.get_legend_handles_labels() if five_degrees and len(grid.columns) <= 16 else ([], [])
        if not clipped.empty:
            handles.append(Line2D([], [], color="black", marker="^", linestyle="none"))
            labels.append("FOV-limited visible radius (front may be farther)")
        if handles:
            axis.legend(handles, labels, fontsize=8, ncols=3 if len(handles) > 1 else 1, loc="best")
    title = "Height–time profiles: " + ("PAs at multiples of 5°" if five_degrees else "all intersecting sampled PAs")
    figure.suptitle(title)
    bar = figure.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=list(axes), pad=0.02, fraction=0.025)
    bar.set_label("Position angle (degrees): N=0, E=90, S=180, W=270")
    figure.savefig(destination, dpi=settings["plot_dpi"])
    figure.clear()
