"""Headless Stage-2 figures matching the reference script's two diagnostics."""

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.path import Path as PlotPath
from matplotlib.patches import PathPatch
from shapely.geometry.polygon import orient

from ..geometry import polygon_parts


def draw_foreground(ax, polygon):
    """Draw compound paths so holes are transparent and islands remain visible.

    Painting holes as black patches can hide a separate island drawn earlier.
    Opposite ring winding lets Matplotlib represent the actual polygon region.
    """
    for part in polygon_parts(polygon):
        if part.is_empty:
            continue
        part = orient(part, sign=1.0)
        vertices, codes = [], []
        for ring in [part.exterior, *part.interiors]:
            coordinates = list(ring.coords)
            vertices.extend(coordinates)
            codes.extend([PlotPath.MOVETO] + [PlotPath.LINETO] * (len(coordinates) - 2) + [PlotPath.CLOSEPOLY])
        ax.add_patch(PathPatch(PlotPath(vertices, codes), facecolor="white", edgecolor="none"))


def plot_results(polygon, results, sun_center, width, height, destination,
                 ray_stride=5, dpi=300, solar_radius_px=None, visibility_note=""):
    """Save a polygon/ray/endpoint image and PA-height profile without plt.show()."""
    valid = results.loc[results["intersects_cme"]]
    limited = valid.loc[valid["endpoint_on_fov_boundary"]]
    cx, cy = sun_center
    fig = Figure(figsize=(8, 8))
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    ax.set_facecolor("black")
    draw_foreground(ax, polygon)
    for number, (_, row) in enumerate(valid.iloc[::ray_stride].iterrows()):
        ax.plot([cx, row["leading_edge_x"]], [cy, row["leading_edge_y"]],
                color="cyan", linewidth=0.8, alpha=0.7,
                label="Sampled radial rays" if number == 0 else None)
    ax.scatter(valid["leading_edge_x"], valid["leading_edge_y"], color="red", s=10,
               label="Outermost visible points", zorder=5)
    if not limited.empty:
        ax.scatter(limited["leading_edge_x"], limited["leading_edge_y"], color="orange", marker="x",
                   s=25, label="FOV-limited endpoints", zorder=6)
    ax.scatter(cx, cy, color="yellow", s=60, label="Sun center", zorder=7)
    ax.set(xlim=(0, width), ylim=(height, 0), xlabel="X (pixel-edge coordinates)", ylabel="Y (pixel-edge coordinates)")
    ax.set_aspect("equal")
    ax.set_title("CME visible radial extent at sampled PAs\nNorth=0°, East/left=90°, South=180°, West/right=270°", fontsize=10)
    ax.legend(loc="best", fontsize=8)
    if valid.empty:
        ax.text(0.5, 0.08, "No sampled rays intersect foreground", color="white", ha="center", transform=ax.transAxes)
    if visibility_note:
        fig.text(0.5, 0.015, visibility_note, ha="center", fontsize=8)
    fig.tight_layout(rect=(0, 0.035, 1, 1))
    fig.savefig(destination / "pa_radial_rays.png", dpi=dpi)
    fig.clear()

    fig = Figure(figsize=(12, 5))
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    # Keep NaN rows in the line input to break the profile over missing PAs.
    # Never fill missing directions with zero or join across the 0/360 seam.
    ax.plot(results["pa_deg"], results["max_height_px"], color="blue", linewidth=1.5,
            label="Visible maximum radius")
    ax.scatter(valid["pa_deg"], valid["max_height_px"], color="red", s=8)
    if not limited.empty:
        ax.scatter(limited["pa_deg"], limited["max_height_px"], color="orange", marker="x", s=24,
                   label="FOV-limited endpoints", zorder=5)
    ax.set(xlim=(0, 360), xlabel="Position angle (degrees)", ylabel="Maximum visible distance from Sun center (pixels)",
           title="CME position-angle / radial-height profile")
    ax.set_xticks(np.arange(0, 361, 30))
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    if valid.empty:
        ax.text(0.5, 0.5, "No sampled rays intersect foreground", ha="center", transform=ax.transAxes)
    if solar_radius_px is not None:
        secondary = ax.secondary_yaxis("right", functions=(lambda r: r / solar_radius_px, lambda r: r * solar_radius_px))
        secondary.set_ylabel("Distance from Sun center (solar radii)")
    if visibility_note:
        fig.text(0.5, 0.015, visibility_note, ha="center", fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(destination / "pa_height_profile.png", dpi=dpi)
    fig.clear()
