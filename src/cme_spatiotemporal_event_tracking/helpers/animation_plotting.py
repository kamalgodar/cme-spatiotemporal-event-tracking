"""Matplotlib animation rendering in exact image pixel-edge coordinates."""

import numpy as np
from matplotlib.animation import FuncAnimation, PillowWriter, FFMpegWriter, writers
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D


def draw_lines(axis, geometry, color, width=1.5):
    """Preserve separate MultiLineString segments; never join across a gap."""
    lines = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
    for line in lines:
        points = np.asarray(line)
        axis.plot(points[:, 0], points[:, 1], color=color, linewidth=width)


def draw_frame(axis, frame, mode, index, count):
    """Clear every frame so absent geometry never persists from an earlier time."""
    axis.clear()
    axis.set_facecolor("black")
    width, height = frame["width"], frame["height"]
    features = frame["collection"]["features"]
    if mode == "overlay":
        # A pixel at [row, col] occupies [col,col+1] × [row,row+1]. Default
        # imshow extents would shift the background half a pixel relative to JSON.
        axis.imshow(frame["mask"], cmap="gray", vmin=0, vmax=1, interpolation="nearest",
                    origin="upper", extent=(0, width, height, 0))
        for feature in features:
            geometry = feature.get("geometry")
            if geometry is None or geometry["type"] not in ("Polygon", "MultiPolygon"):
                continue
            polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
            for rings in polygons:
                for i, ring in enumerate(rings):
                    points = np.asarray(ring)
                    axis.plot(points[:, 0], points[:, 1], color="red" if i == 0 else "cyan", linewidth=1)
        centroids = []
        for feature in features:
            properties, geometry = feature.get("properties", {}), feature.get("geometry")
            if properties.get("Type") == "PrincipalAxis":
                if geometry is not None:
                    draw_lines(axis, geometry, "#3282ff")
                if properties.get("centroid_xy") is not None:
                    centroids.append(properties["centroid_xy"])
        # If PCA was disabled, polygon centroids may still have been saved.
        if not centroids:
            centroids = [f["properties"]["centroid_xy"] for f in features
                         if f.get("properties", {}).get("Type") == "PolygonFeature"
                         and f["properties"].get("centroid_xy") is not None]
        for x, y in centroids:
            axis.plot(x, y, "+", color="yellow", markersize=9, markeredgewidth=2)
    leading = [f for f in features if f.get("properties", {}).get("Type") == "LeadingEdge"]
    for feature in leading:
        if feature.get("geometry") is not None:
            draw_lines(axis, feature["geometry"], "orange", width=2)
    if mode == "overlay":
        for feature in features:
            if feature.get("properties", {}).get("Type") == "Apex" and feature.get("geometry") is not None:
                x, y = feature["geometry"]["coordinates"]
                axis.plot(x, y, "o", color="#00c850", markersize=6)
    # Fixed full-frame axes prevent auto-zoom from imitating expansion. Pixel
    # edge x=width/y=height remains on the canvas, with y increasing downwards.
    axis.set_xlim(0, width)
    axis.set_ylim(height, 0)
    axis.set_aspect("equal")
    axis.set_xlabel("x (pixels)")
    axis.set_ylabel("y (pixels)")
    stamp = frame["observation_time_utc"].replace("+00:00", "Z")
    axis.set_title(f"{frame['spacecraft']} / {frame['instrument']} — {stamp}\n"
                   f"{'Mask and saved features' if mode == 'overlay' else 'Saved leading edge only'} | Frame {index + 1}/{count}", fontsize=10)
    available = any(f.get("geometry") is not None for f in leading)
    if not available:
        statuses = ", ".join(sorted({f["properties"].get("status", "unavailable") for f in leading})) or "not provided"
        axis.text(0.02, 0.97, "Leading edge unavailable: " + statuses.replace("_", " "),
                  color="white", va="top", fontsize=8, transform=axis.transAxes,
                  bbox={"facecolor": "black", "alpha": 0.7, "edgecolor": "none"})
    return axis


def save_tracking_animation(frames, destination, mode, settings):
    """Use FuncAnimation and explicit writers without an interactive display.

    One timestamped observation is one animation frame. Fixed FPS is presentation
    speed, not physical cadence. All geometry is read from the saved collection.
    """
    if destination.suffix != ".gif" and not writers.is_available("ffmpeg"):
        raise ValueError("MP4 requires ffmpeg; use animations.formats: [gif] or install ffmpeg")
    figure = Figure(figsize=settings["figure_size_inches"])
    FigureCanvasAgg(figure)
    axis = figure.add_subplot()
    figure.subplots_adjust(left=0.12, right=0.95, bottom=0.15, top=0.87)
    legend = [("orange", "Leading edge", "-")]
    if mode == "overlay":
        legend = [("red", "Polygon", "-"), ("cyan", "Hole", "-"), ("#3282ff", "PCA axis", "-"),
                  ("yellow", "Centroid", "+"), ("orange", "Leading edge", "-"), ("#00c850", "Apex", "o")]
    handles = [Line2D([], [], color=color, label=label, linestyle="-" if marker == "-" else "none",
                      marker=None if marker == "-" else marker) for color, label, marker in legend]
    figure.legend(handles=handles, loc="lower center", ncols=3, fontsize=8, facecolor="#333333", labelcolor="white")
    def update(index):
        draw_frame(axis, frames[index], mode, index, len(frames))
        return []
    animation = FuncAnimation(figure, update, frames=len(frames), interval=1000 / settings["fps"],
                              repeat=True, blit=False, cache_frame_data=False)
    if destination.suffix == ".gif":
        writer = PillowWriter(fps=settings["fps"])
    else:
        writer = FFMpegWriter(fps=settings["fps"], codec="libx264", extra_args=["-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"])
    try:
        animation.save(str(destination), writer=writer, dpi=settings["dpi"])
    finally:
        figure.clear()
