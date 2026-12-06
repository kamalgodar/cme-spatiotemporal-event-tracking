"""Read persisted Stage-1 geometry and write Stage-2 tabular/JSON artifacts."""

import json
from pathlib import Path

import numpy as np
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union

from ..apex import APEX_DEFAULTS, validate_apex_settings


def reject_nonfinite_json(value):
    raise ValueError(f"Non-finite JSON constant is not allowed: {value}")


def load_polygons(json_path):
    """Return unioned foreground, image dimensions and the original collection.

    Polygon vertices define complete filled regions with holes. Unioning avoids
    double-counting overlaps and preserves islands/disconnected parts. Point
    and line features never contribute foreground. Older unlabeled polygon
    features are accepted; explicitly different application labels are ignored.
    """
    with Path(json_path).open(encoding="utf-8") as stream:
        collection = json.load(stream, parse_constant=reject_nonfinite_json)
    if not isinstance(collection, dict) or collection.get("type") != "FeatureCollection":
        raise ValueError("Stage 2 requires a FeatureCollection")
    width, height = collection.get("image_width"), collection.get("image_height")
    if any(type(value) is not int or value <= 0 for value in (width, height)):
        raise ValueError("polygons.json must contain positive integer image_width/image_height")
    coordinate_system = collection.get("coordinate_system", "image_pixel_edges")
    if isinstance(coordinate_system, dict):
        coordinate_system = coordinate_system.get("name")
    if coordinate_system != "image_pixel_edges":
        raise ValueError("Stage 2 expects image_pixel_edges coordinates, not geographic coordinates")
    for key, expected in [("origin", "top-left"), ("x_direction", "right"), ("y_direction", "down")]:
        if key in collection and collection[key] != expected:
            raise ValueError(f"Stage 2 requires {key}={expected}")
    if not isinstance(collection.get("features"), list):
        raise ValueError("FeatureCollection.features must be a list")
    polygons = []
    for feature in collection["features"]:
        geometry = feature.get("geometry")
        if geometry is None or geometry.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        if (feature.get("properties") or {}).get("Type", "PolygonFeature") != "PolygonFeature":
            continue
        polygon = shape(geometry)
        if not polygon.is_valid:
            raise ValueError("Invalid polygon geometry in Stage-1 output")
        if not polygon.is_empty:
            bounds = polygon.bounds
            if not np.isfinite(bounds).all():
                raise ValueError("Polygon bounds must be finite")
            if bounds[0] < -1e-8 or bounds[1] < -1e-8 or bounds[2] > width + 1e-8 or bounds[3] > height + 1e-8:
                raise ValueError("Polygon coordinates exceed the recorded image dimensions")
            polygons.append(polygon)
    return unary_union(polygons) if polygons else Polygon(), width, height, collection


def resolve_observation(collection, center_override):
    """Use explicit Stage-2 center, then persisted radial-feature center, then image center.

    Current Stage-1 configuration is intentionally not used: Stage 2 operates on
    saved artifacts, which may have been produced under a different configuration.
    """
    centers, fovs, statuses = [], [], {}
    for feature in collection["features"]:
        properties = feature.get("properties") or {}
        name = properties.get("Type")
        if name not in ("Apex", "LeadingEdge"):
            continue
        if properties.get("solar_center_xy") is not None:
            center = properties["solar_center_xy"]
            validate_apex_settings({**APEX_DEFAULTS, "solar_center_xy": center})
            centers.append(center)
        if properties.get("fov_check") is not None:
            fovs.append(properties["fov_check"])
        statuses[name] = properties.get("status")
    if center_override is not None:
        center, source = center_override, "stage2_configuration"
    elif centers:
        if any(not np.allclose(value, centers[0], rtol=0, atol=1e-8) for value in centers[1:]):
            raise ValueError("Saved solar centers disagree; specify stage2.solar_center_xy explicitly")
        center, source = centers[0], "saved_stage1_features"
    else:
        center, source = [collection["image_width"] / 2, collection["image_height"] / 2], "image_center"
    margin, radius = 0.0, None
    if fovs:
        margin = fovs[0].get("margin_pixels", 0.0)
        radius = fovs[0].get("outer_fov_radius_pixels")
        if any(f.get("margin_pixels", 0.0) != margin or f.get("outer_fov_radius_pixels") != radius for f in fovs[1:]):
            raise ValueError("Saved radial features disagree about the FOV configuration")
    validate_apex_settings({**APEX_DEFAULTS, "solar_center_xy": center, "fov_margin_pixels": margin,
                            "outer_fov_radius_pixels": radius})
    return {"solar_center_xy": list(center), "solar_center_source": source,
            "fov_margin_pixels": margin, "outer_fov_radius_pixels": radius,
            "stage1_front_statuses": statuses}


def dataframe_records(results):
    """Convert NaN to JSON null while preserving real Boolean/numeric values."""
    return results.astype(object).where(results.notna(), None).to_dict(orient="records")


def write_pa_tables(destination, results, metadata):
    """Write all PAs, only intersecting PAs, and strict JSON with provenance."""
    destination = Path(destination)
    results.to_csv(destination / "pa_heights_all.csv", index=False, na_rep="")
    results.loc[results["intersects_cme"]].to_csv(destination / "pa_heights_cme.csv", index=False, na_rep="")
    (destination / "pa_heights.json").write_text(
        json.dumps({**metadata, "samples": dataframe_records(results)}, indent=2, allow_nan=False) + "\n",
        encoding="utf-8")
