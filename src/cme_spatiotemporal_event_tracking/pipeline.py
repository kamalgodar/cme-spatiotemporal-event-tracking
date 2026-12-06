"""Connect the small processing functions and write inspectable results."""

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .geometry import clean_mask, threshold_mask
from .mask_io import discover_masks, read_mask
from .helpers.pa_processing import process_polygon_file
from .helpers.height_time_io import discover_height_tables, read_height_observation, spacecraft_output_folders
from .helpers.height_time_processing import write_spacecraft_profiles
from .helpers.velocity_io import MATRIX_NAME, discover_velocity_matrices
from .helpers.velocity_processing import process_velocity_matrix
from .height_time import assemble_profiles
from .spatial_features import extract_spatial_features


def write_json(path, data):
    """Write portable JSON; NaN/Infinity would indicate an upstream error."""
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def save_overlay(path, binary, collection):
    """Draw a diagnostic mask overlay; JSON retains exact edge coordinates.

    The extra row/column lets boundaries at x=width or y=height remain visible.
    This overlay is a visual aid, not an additional scientific mask product.
    """
    height, width = binary.shape
    canvas = Image.new("RGB", (width + 1, height + 1), "black")
    canvas.paste(Image.fromarray(binary.astype(np.uint8) * 255).convert("RGB"), (0, 0))
    draw = ImageDraw.Draw(canvas)
    # Draw the apex last so the front line cannot hide its point marker.
    ordered = sorted(collection["features"], key=lambda f: f["properties"]["Type"] == "Apex")
    for feature in ordered:
        geometry = feature["geometry"]
        if geometry is None:
            continue
        if geometry["type"] == "Polygon":
            for index, ring in enumerate(geometry["coordinates"]):
                draw.line([tuple(point) for point in ring], fill="red" if index == 0 else "cyan", width=1)
        elif feature["properties"]["Type"] == "PrincipalAxis" and geometry["type"] == "LineString":
            draw.line([tuple(point) for point in geometry["coordinates"]], fill=(50, 130, 255), width=1)
            x, y = feature["properties"]["centroid_xy"]
            draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill="yellow")
        elif feature["properties"]["Type"] == "Apex" and geometry["type"] == "Point":
            x, y = geometry["coordinates"]
            draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(0, 200, 80))
        elif feature["properties"]["Type"] == "LeadingEdge" and geometry["type"] in ("LineString", "MultiLineString"):
            lines = [geometry["coordinates"]] if geometry["type"] == "LineString" else geometry["coordinates"]
            for line in lines:
                draw.line([tuple(point) for point in line], fill=(255, 165, 0), width=1)
    canvas.save(path)


def process_mask(path, config):
    """Process one file, mirroring its parent folders below the output directory."""
    gray, visible, metadata = read_mask(path)
    binary, threshold = threshold_mask(gray, visible, config["mask"])
    cleaned = clean_mask(binary, config["cleanup"])
    collection = extract_spatial_features(cleaned, config["features"])
    relative = path.relative_to(config["input_dir"])
    destination = config["output_dir"] / relative.parent / path.stem
    destination.mkdir(parents=True, exist_ok=True)
    # Only PolygonFeature entries contribute to area, perimeter and hole totals.
    # In particular, an axis line must not be counted as another CME polygon.
    features = [f for f in collection["features"] if f["properties"]["Type"] == "PolygonFeature"]
    axis = next(f for f in collection["features"] if f["properties"]["Type"] == "PrincipalAxis")
    apex = next(f for f in collection["features"] if f["properties"]["Type"] == "Apex")
    leading_edge = next(f for f in collection["features"] if f["properties"]["Type"] == "LeadingEdge")
    metadata.update(
        relative_source=str(relative), coordinate_system="image_pixel_edges",
        threshold=threshold, cleanup=config["cleanup"], cadence_minutes=config["cadence_minutes"],
        foreground_pixels_before=int(binary.sum()), foreground_pixels_after=int(cleaned.sum()),
        removed_pixels=int((binary & ~cleaned).sum()), filled_pixels=int((~binary & cleaned).sum()),
        foreground_fraction=float(cleaned.mean()),
        polygon_count=len(features), hole_count=sum(f["properties"]["hole_count"] for f in features),
        total_area_pixels_squared=sum(f["properties"]["area_pixels_squared"] for f in features),
        total_perimeter_pixels=sum(f["properties"]["perimeter_pixels"] for f in features),
        raster_round_trip_matches=True,
        principal_axis_status=axis["properties"]["status"],
        apex_status=apex["properties"]["status"],
        leading_edge_status=leading_edge["properties"]["status"],
    )
    # Retain the existing filename for downstream users, now with mixed feature
    # geometries. Consumers must filter by properties.Type or geometry.type.
    write_json(destination / "polygons.json", collection)
    write_json(destination / "metadata.json", metadata)
    if config["output"]["save_masks"]:
        for name, mask in [("thresholded_mask", binary), ("cleaned_mask", cleaned)]:
            Image.fromarray(mask.astype(np.uint8) * 255).save(destination / f"{name}.png")
            np.save(destination / f"{name}.npy", mask.astype(np.uint8), allow_pickle=False)
    if config["output"]["save_overlay"]:
        save_overlay(destination / "boundary_overlay.png", cleaned, collection)
    print(f"\n{relative}")
    print(f"  Format: {metadata['format']}; mode: {metadata['mode']}; "
          f"resolution (width x height): {metadata['width']} x {metadata['height']}")
    print(f"  Shape: {metadata['shape']}; channels: {metadata['channels']}; "
          f"dtype: {metadata['dtype']}; decoded bits/channel: {metadata['decoded_bits_per_channel']}")
    print(f"  File size: {metadata['file_size_bytes']} bytes; intensity range: "
          f"{metadata['min_value']} to {metadata['max_value']}; "
          f"unique values ({metadata['unique_value_count']}): {metadata['unique_values_preview']}")
    print(f"  Transparent pixels: {metadata['transparent_pixel_count']}; threshold: {threshold}")
    print(f"  Foreground pixels: {metadata['foreground_pixels_before']} -> {metadata['foreground_pixels_after']}; "
          f"removed: {metadata['removed_pixels']}; filled: {metadata['filled_pixels']}")
    print(f"  Polygons: {metadata['polygon_count']}; holes: {metadata['hole_count']}; "
          f"area: {metadata['total_area_pixels_squared']} px²; "
          f"perimeter (including holes): {metadata['total_perimeter_pixels']} px")
    print(f"  Principal axis: {axis['properties']['status']}")
    if axis["geometry"] is not None:
        print(f"    Orientation: {axis['properties']['orientation_degrees']:.3f} degrees; "
              f"length: {axis['properties']['length_pixels']:.3f} px; "
              f"endpoints: {axis['geometry']['coordinates']}")
    print(f"  Apex: {apex['properties']['status']}")
    if apex["geometry"] is not None:
        print(f"    Point: {apex['geometry']['coordinates']}; "
              f"solar-center distance: {apex['properties']['distance_pixels']:.3f} px")
    else:
        print(f"    {apex['properties']['reason']}")
    print(f"  Leading edge: {leading_edge['properties']['status']}")
    if leading_edge["geometry"] is not None:
        print(f"    Segments: {leading_edge['properties']['segment_count']}; "
              f"points: {leading_edge['properties']['point_count']}; "
              f"length: {leading_edge['properties']['length_pixels']:.3f} px")
    else:
        print(f"    {leading_edge['properties']['reason']}")
    print(f"  Output: {destination}")
    return {"source": str(relative), "output_dir": str(destination),
            "polygon_count": metadata["polygon_count"], "hole_count": metadata["hole_count"],
            "foreground_pixels": metadata["foreground_pixels_after"],
            "principal_axis_status": axis["properties"]["status"],
            "apex_status": apex["properties"]["status"],
            "leading_edge_status": leading_edge["properties"]["status"]}


def run_pipeline(config):
    """Stage 1: process masks and keep a summary of successes, skips and errors."""
    paths, skipped = discover_masks(config)
    summary = {"input_dir": str(config["input_dir"]), "output_dir": str(config["output_dir"]),
               "discovered_mask_count": len(paths), "processed": [], "skipped_duplicates": skipped,
               "errors": [], "settings": {k: v for k, v in config.items() if k not in ("input_dir", "output_dir")}}
    config["output_dir"].mkdir(parents=True, exist_ok=True)
    print(f"Found {len(paths)} mask(s); skipped {len(skipped)} alternate representation(s).")
    for path in paths:
        try:
            summary["processed"].append(process_mask(path, config))
        except Exception as error:
            # Batch processing should not lose valid cases because one file is
            # corrupt. Errors stay visible in the terminal and summary, and the
            # CLI returns a failure exit code even when it continues processing.
            summary["errors"].append({"source": str(path.relative_to(config["input_dir"])),
                                      "error": f"{type(error).__name__}: {error}"})
            print(f"ERROR {path}: {error}")
            if not config["continue_on_error"]:
                break
    if not paths:
        summary["errors"].append({"source": None, "error": "No matching masks found; check discovery settings"})
    summary["unprocessed_count"] = len(paths) - len(summary["processed"]) - sum(e["source"] is not None for e in summary["errors"])
    write_json(config["output_dir"] / "run_summary.json", summary)
    print(f"\nCompleted: {len(summary['processed'])}; errors: {len(summary['errors'])}. "
          f"Summary: {config['output_dir'] / 'run_summary.json'}")
    return summary


def run_stage_two(config, polygon_paths=None):
    """Read saved polygons recursively, or only Stage-1 successes from this run.

    Explicit paths prevent an all-stages run from accidentally using stale
    polygons for a mask that failed in Stage 1. A standalone Stage 2 intentionally
    processes all polygons.json files already under output_dir.
    """
    root = config["output_dir"]
    if not root.is_dir():
        raise ValueError(f"Stage-1 output directory does not exist: {root}")
    paths = sorted(root.rglob("polygons.json")) if polygon_paths is None else sorted(map(Path, polygon_paths))
    summary = {"stage": 2, "output_dir": str(root), "settings": config["stage2"],
               "discovered_polygon_file_count": len(paths), "processed": [], "errors": []}
    for path in paths:
        try:
            summary["processed"].append(process_polygon_file(path, config))
        except Exception as error:
            summary["errors"].append({"source": str(path), "error": f"{type(error).__name__}: {error}"})
            print(f"Stage 2 ERROR {path}: {error}")
            if not config["continue_on_error"]:
                break
    if not paths:
        summary["errors"].append({"source": None, "error": "No Stage-1 polygons.json files found"})
    summary["unprocessed_count"] = len(paths) - len(summary["processed"]) - sum(e["source"] is not None for e in summary["errors"])
    write_json(root / "stage2_run_summary.json", summary)
    print(f"Stage 2 completed: {len(summary['processed'])}; errors: {len(summary['errors'])}. "
          f"Summary: {root / 'stage2_run_summary.json'}")
    return summary

def run_stage_three(config, csv_paths=None):
    """Aggregate saved Stage-2 measurements using original observation metadata.

    All-stages runs pass only current Stage-2 successes. Standalone Stage 3
    uses the latest Stage-2 summary, falling back to recursive CSV discovery.
    Keep inputs scoped to one event or supply identification.event_id.
    Invalid/missing timestamps are errors, never inferred from radius or cadence.
    """
    root = config["output_dir"]
    if not root.is_dir():
        raise ValueError(f"Stage-2 output directory does not exist: {root}")
    if csv_paths is None:
        paths, discovery_source = discover_height_tables(root)
    else:
        paths, discovery_source = sorted(map(Path, csv_paths)), "current_stage2_successes"
    summary = {"stage": 3, "input_dir": str(config["input_dir"]), "output_dir": str(root),
               "settings": config["stage3"], "discovered_csv_count": len(paths), "discovery_source": discovery_source,
               "processed": [], "errors": [], "outputs": [], "spacecraft_results": []}
    observations, tables, seen = [], [], set()
    for path in paths:
        try:
            observation, table = read_height_observation(path, config)
            key = (observation["series_id"], observation["observation_time_utc"])
            if key in seen:
                raise ValueError("Duplicate observation time in this spacecraft/instrument/event; separate events with event_id")
            seen.add(key)
            observations.append(observation)
            tables.append(table)
            summary["processed"].append(observation)
        except Exception as error:
            summary["errors"].append({"source": str(path), "error": f"{type(error).__name__}: {error}"})
            print(f"Stage 3 ERROR {path}: {error}")
            if not config["continue_on_error"]:
                break
    if not paths:
        summary["errors"].append({"source": None, "error": "No Stage-2 pa_heights_cme.csv files found"})
    if observations:
        try:
            inventory, all_pas, five_pas = assemble_profiles(observations, tables)
            summary["series_count"] = int(inventory["series_id"].nunique())
            summary["all_pa_sample_count"] = len(all_pas)
            summary["five_degree_sample_count"] = len(five_pas)
            summary["fov_limited_sample_count"] = int(all_pas["endpoint_on_fov_boundary"].sum())
            folders = spacecraft_output_folders(inventory)
            for spacecraft, folder in folders.items():
                try:
                    # Filtering all three tables together prevents another
                    # spacecraft's samples or empty observations leaking in.
                    result = write_spacecraft_profiles(
                        root, folder, inventory.loc[inventory["spacecraft"] == spacecraft],
                        all_pas.loc[all_pas["spacecraft"] == spacecraft],
                        five_pas.loc[five_pas["spacecraft"] == spacecraft], config["stage3"])
                    summary["spacecraft_results"].append(result)
                    summary["outputs"].extend(result["outputs"])
                    print(f"Stage 3 {spacecraft}: {result['observation_count']} observations -> {root / folder}")
                except Exception as error:
                    summary["errors"].append({"source": None, "spacecraft": spacecraft,
                                              "error": f"{type(error).__name__}: {error}"})
                    print(f"Stage 3 ERROR {spacecraft}: {error}")
                    if not config["continue_on_error"]:
                        break
        except Exception as error:
            summary["errors"].append({"source": None, "error": f"{type(error).__name__}: {error}"})
            print(f"Stage 3 ERROR: {error}")
    summary["unprocessed_count"] = len(paths) - len(observations) - sum(e["source"] is not None for e in summary["errors"])
    summary["status"] = "complete" if not summary["errors"] else "partial" if summary["outputs"] else "failed"
    write_json(root / "stage3_run_summary.json", summary)
    print(f"Stage 3 {summary['status']}: {len(observations)} observations; {len(summary['errors'])} errors. "
          f"Summary: {root / 'stage3_run_summary.json'}")
    return summary


def run_stage_four(config, matrix_paths=None):
    """Compute independent spacecraft PA velocities from persisted Stage 3."""
    root = config["output_dir"]
    if not root.is_dir():
        raise ValueError(f"Stage-3 output directory does not exist: {root}")
    paths = discover_velocity_matrices(root) if matrix_paths is None else sorted(map(Path, matrix_paths))
    summary = {"stage": 4, "settings": config["stage4"], "discovered_matrix_count": len(paths),
               "processed": [], "errors": [], "outputs": []}
    for path in paths:
        try:
            result = process_velocity_matrix(path, config)
            summary["processed"].append(result)
            summary["outputs"].extend(result["outputs"])
            print(f"Stage 4 {result['spacecraft']}: {result['valid_pa_count']} valid PA fits -> {path.parent}")
        except Exception as error:
            summary["errors"].append({"source": str(path), "error": f"{type(error).__name__}: {error}"})
            print(f"Stage 4 ERROR {path}: {error}")
            if not config["continue_on_error"]:
                break
    if not paths:
        summary["errors"].append({"source": None, "error": f"No Stage-3 {MATRIX_NAME} files found"})
    summary["unprocessed_count"] = len(paths) - len(summary["processed"]) - sum(item["source"] is not None for item in summary["errors"])
    write_json(root / "stage4_run_summary.json", summary)
    return summary


def run_stages(config):
    """Dispatch one stage or all four in order from the root entry point."""
    stage = config["pipeline"]["stage"]
    result = {"stage1": None, "stage2": None, "stage3": None, "stage4": None, "errors": []}
    if stage in ("all", "1"):
        result["stage1"] = run_pipeline(config)
        result["errors"].extend(result["stage1"]["errors"])
        if result["errors"] and not config["continue_on_error"]:
            return result
    if stage in ("all", "2"):
        paths = None if stage == "2" else [Path(item["output_dir"]) / "polygons.json"
                                            for item in result["stage1"]["processed"]]
        result["stage2"] = run_stage_two(config, paths)
        result["errors"].extend(result["stage2"]["errors"])
        if result["errors"] and not config["continue_on_error"]:
            return result
    if stage in ("all", "3"):
        paths = None if stage == "3" else [Path(item["output_dir"]) / "pa_heights_cme.csv"
                                            for item in result["stage2"]["processed"]]
        result["stage3"] = run_stage_three(config, paths)
        result["errors"].extend(result["stage3"]["errors"])
        if result["errors"] and not config["continue_on_error"]:
            return result
    if stage in ("all", "4"):
        paths = None if stage == "4" else [config["output_dir"] / name
                    for name in result["stage3"]["outputs"] if Path(name).name == MATRIX_NAME]
        result["stage4"] = run_stage_four(config, paths)
        result["errors"].extend(result["stage4"]["errors"])
    return result
