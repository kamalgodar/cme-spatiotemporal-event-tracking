"""Match original masks, timestamp metadata and saved geometry for animation."""

import json
from pathlib import Path

import numpy as np

from ..geometry import threshold_mask
from ..mask_io import read_mask
from .height_time_io import resolve_mask_metadata
from .pa_io import load_polygons


def discover_animation_polygons(config):
    """Use the last Stage-1 success list, or discover exported polygon files.

    Reconstruct paths from relative input sources so copied output trees remain
    usable and stale observations are not selected by an all-output-directory scan.
    """
    root = config["output_dir"]
    manifest = root / "run_summary.json"
    if manifest.exists():
        summary = json.loads(manifest.read_text(encoding="utf-8"))
        paths = []
        for item in summary["processed"]:
            source = Path(item["source"])
            path = root / source.parent / source.stem / "polygons.json"
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("Stage-1 summary path must stay inside output_dir")
            paths.append(path)
        return sorted(set(paths)), "run_summary.json"
    return sorted(root.rglob("polygons.json")), "recursive_discovery"


def read_animation_frame(path, config):
    """Read original input pixels and exact saved features, without recalculation.

    Masks are thresholded using the saved Stage-1 threshold when available.
    Cleanup is deliberately not repeated: the requested background is the input
    binary mask; the saved polygons describe the Stage-1 cleaned mask. Geometry
    can differ where that stage removed noise or filled holes.
    """
    observation = resolve_mask_metadata(path, config["input_dir"], config["output_dir"])
    observation["source_polygons"] = observation.pop("source_csv")
    source = config["input_dir"] / observation["relative_source"]
    if not source.is_file() and not source.suffix:
        # Exported geometry without Stage-1 metadata: select the same ordered
        # representation preference as mask discovery, rather than guessing PNG.
        candidates = {p.suffix.lower(): p for p in source.parent.glob(source.name + ".*") if p.is_file()}
        source = next((candidates[ext.lower()] for ext in config["discovery"]["extensions"]
                       if ext.lower() in candidates), source)
        observation["relative_source"] = str(source.relative_to(config["input_dir"]))
    if not source.resolve().is_relative_to(config["input_dir"].resolve()):
        raise ValueError("Mask path must stay inside input_dir")
    gray, visible, _ = read_mask(source)
    saved_path = path.with_name("metadata.json")
    saved = json.loads(saved_path.read_text(encoding="utf-8")) if saved_path.exists() else {}
    threshold = saved.get("threshold", {})
    settings = dict(config["mask"])
    if threshold.get("value") is not None:
        settings.update(threshold_method="fixed", threshold_value=threshold["value"],
                        foreground=threshold.get("foreground", settings["foreground"]))
    binary, used_threshold = threshold_mask(gray, visible, settings)
    # Reuse Stage-2 validation of dimensions, coordinate conventions and polygons.
    _, width, height, collection = load_polygons(path)
    if binary.shape != (height, width):
        raise ValueError(f"Input mask shape {binary.shape} differs from saved geometry {(height, width)}")
    # Validate line/point coordinates as well; no geometry is synthesized when a
    # feature is null (for example, a clipped leading edge or ambiguous PCA axis).
    for feature in collection["features"]:
        geometry = feature.get("geometry")
        if geometry is None:
            continue
        kind = geometry["type"]
        expected = {"PrincipalAxis": ("LineString",), "LeadingEdge": ("LineString", "MultiLineString"),
                    "Apex": ("Point",), "PolygonFeature": ("Polygon", "MultiPolygon")}
        label = feature.get("properties", {}).get("Type")
        if label in expected and kind not in expected[label]:
            raise ValueError(f"Unexpected {kind} geometry for {label}")
        coordinates = geometry["coordinates"]
        if kind in ("LineString", "Point"):
            arrays = [np.asarray(coordinates, dtype=float)]
        elif kind == "MultiLineString":
            arrays = [np.asarray(line, dtype=float) for line in coordinates]
        else:
            arrays = []  # Polygon/MultiPolygon validated by load_polygons.
        for array in arrays:
            if array.size == 0 or array.shape[-1] != 2 or not np.isfinite(array).all():
                raise ValueError(f"Invalid {kind} coordinates in {path}")
        for name in ("centroid_xy", "solar_center_xy"):
            value = feature.get("properties", {}).get(name)
            if value is not None and (np.asarray(value).shape != (2,) or not np.isfinite(value).all()):
                raise ValueError(f"Invalid {name} in {path}")
    return {**observation, "width": width, "height": height, "mask": binary,
            "collection": collection, "threshold": used_threshold}


def frame_record(frame):
    """Compact provenance for the playback manifest, without embedding images."""
    statuses = {feature["properties"].get("Type"): feature["properties"].get("status")
                for feature in frame["collection"]["features"] if feature["properties"].get("Type") != "PolygonFeature"}
    return {key: frame[key] for key in ("spacecraft", "instrument", "event_id", "observation_time_utc",
                                       "relative_source", "source_metadata", "source_polygons")} | {"feature_statuses": statuses}
