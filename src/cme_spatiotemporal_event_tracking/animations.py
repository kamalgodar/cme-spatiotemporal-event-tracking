"""Independent, functional animation workflow; no pipeline stages are rerun."""

import argparse
import json
import math
from pathlib import Path
import sys

import pandas as pd
import yaml

from .helpers.animation_io import discover_animation_polygons, frame_record, read_animation_frame
from .helpers.height_time_io import spacecraft_output_folders
from .height_time import parse_observation_time


ANIMATION_DEFAULTS = {"formats": ["gif"], "fps": 2, "dpi": 100, "figure_size_inches": [7, 7]}


def validate_animation_settings(settings):
    formats = settings["formats"]
    if not isinstance(formats, list) or not formats or any(value not in ("gif", "mp4") for value in formats) or len(set(formats)) != len(formats):
        raise ValueError("animations.formats must be a nonempty list of unique gif/mp4 formats")
    fps = settings["fps"]
    if type(fps) not in (int, float) or not math.isfinite(fps) or not 0.1 <= fps <= 30:
        raise ValueError("animations.fps must be in [0.1, 30]")
    if type(settings["dpi"]) is not int or not 40 <= settings["dpi"] <= 300:
        raise ValueError("animations.dpi must be an integer in [40, 300]")
    size = settings["figure_size_inches"]
    if not isinstance(size, list) or len(size) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) or not 2 <= v <= 20 for v in size):
        raise ValueError("animations.figure_size_inches must contain two sizes in [2, 20]")


def order_frames(frames):
    """Sort by actual UTC, rejecting duplicate times or changing image grids."""
    frames = sorted(frames, key=lambda frame: parse_observation_time(frame["observation_time_utc"]))
    times = [parse_observation_time(frame["observation_time_utc"]) for frame in frames]
    if len(set(times)) != len(times):
        raise ValueError("Duplicate observation time within an animation series")
    if len({(frame["width"], frame["height"]) for frame in frames}) != 1:
        raise ValueError("Image dimensions change within this series; co-register masks and geometry before animating")
    return frames


def run_animations(config):
    """Generate an overlay and leading-edge animation for each spacecraft series."""
    from .helpers.animation_plotting import save_tracking_animation

    root = config["output_dir"]
    if not root.is_dir():
        raise ValueError(f"Saved output directory does not exist: {root}")
    paths, discovery_source = discover_animation_polygons(config)
    summary = {"settings": config["animations"], "discovery_source": discovery_source,
               "discovered_polygon_count": len(paths), "processed": [], "outputs": [], "errors": []}
    frames = []
    for path in paths:
        try:
            frames.append(read_animation_frame(path, config))
        except Exception as error:
            summary["errors"].append({"source": str(path), "error": f"{type(error).__name__}: {error}"})
            print(f"Animation ERROR {path}: {error}")
            if not config["continue_on_error"]:
                break
    if not paths:
        summary["errors"].append({"source": None, "error": "No polygons.json observations found"})
    if frames:
        try:
            folders = spacecraft_output_folders(pd.DataFrame([frame_record(frame) for frame in frames]))
            for spacecraft, folder in folders.items():
                craft_frames = [frame for frame in frames if frame["spacecraft"] == spacecraft]
                series_ids = sorted({frame["series_id"] for frame in craft_frames})
                for number, series_id in enumerate(series_ids, 1):
                    try:
                        selected = order_frames([frame for frame in craft_frames if frame["series_id"] == series_id])
                        suffix = "" if len(series_ids) == 1 else f"_series_{number:02d}"
                        destination = root / folder
                        destination.mkdir(parents=True, exist_ok=True)
                        outputs = []
                        for mode, stem in [("overlay", "cme_tracking_overlay"), ("leading_edge", "cme_tracking_leading_edge")]:
                            for extension in config["animations"]["formats"]:
                                path = destination / f"{stem}{suffix}.{extension}"
                                save_tracking_animation(selected, path, mode, config["animations"])
                                outputs.append(str(path.relative_to(root)))
                                summary["outputs"].append(outputs[-1])
                                print(f"Animation: {path} ({len(selected)} frames)", flush=True)
                        manifest = destination / f"animation_frames{suffix}.json"
                        details = {"spacecraft": spacecraft, "instrument": selected[0]["instrument"],
                                   "event_id": selected[0]["event_id"], "frame_count": len(selected),
                                   "fps": config["animations"]["fps"], "playback": "one observation per frame; fixed presentation FPS",
                                   "outputs": outputs, "frames": [frame_record(frame) for frame in selected]}
                        manifest.write_text(json.dumps(details, indent=2, allow_nan=False) + "\n", encoding="utf-8")
                        summary["outputs"].append(str(manifest.relative_to(root)))
                        summary["processed"].append({key: value for key, value in details.items() if key != "frames"})
                    except Exception as error:
                        summary["errors"].append({"source": series_id, "error": f"{type(error).__name__}: {error}"})
                        print(f"Animation ERROR {series_id}: {error}")
                        if not config["continue_on_error"]:
                            raise
        except Exception as error:
            # Keep the summary inspectable even for invalid grouping/dimensions.
            if not summary["errors"] or summary["errors"][-1]["error"] != f"{type(error).__name__}: {error}":
                summary["errors"].append({"source": None, "error": f"{type(error).__name__}: {error}"})
    summary["loaded_frame_count"] = len(frames)
    summary["status"] = "complete" if not summary["errors"] else "partial" if summary["outputs"] else "failed"
    (root / "animation_run_summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return summary


def main(argv=None):
    # Local import avoids a cycle: config imports the defaults above, while this
    # independent CLI uses the same validated config file as the main pipeline.
    from .config import load_config
    parser = argparse.ArgumentParser(description="Animate saved CME features and original masks independently of Stages 1–4.")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[2] / "config.yaml")
    args = parser.parse_args(argv)
    try:
        # Require the input masks even if config.yaml selects a disk-only stage.
        config = load_config(args.config, stage="1")
        summary = run_animations(config)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 1 if summary["errors"] else 0
