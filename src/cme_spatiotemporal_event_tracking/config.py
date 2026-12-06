"""Read and validate configuration before processing any data."""

from pathlib import Path
import math

import yaml

from .apex import APEX_DEFAULTS, validate_apex_settings
from .leading_edge import LEADING_EDGE_DEFAULTS, validate_leading_edge_settings
from .position_angle import STAGE2_DEFAULTS, validate_stage2_settings
from .height_time import STAGE3_DEFAULTS, validate_stage3_settings
from .velocity import STAGE4_DEFAULTS, validate_stage4_settings
from .animations import ANIMATION_DEFAULTS, validate_animation_settings

DEFAULTS = {
    "pipeline": {"stage": "all"},
    "stage2": STAGE2_DEFAULTS,
    "stage3": STAGE3_DEFAULTS,
    "stage4": STAGE4_DEFAULTS,
    "animations": ANIMATION_DEFAULTS,
    "input_dir": "sample_data",
    "output_dir": "outputs",
    "discovery": {
        "mask_directories": ["masked_image", "masked_images"],
        "filename_patterns": ["*mask*"],
        "extensions": [".npy", ".png", ".tif", ".tiff", ".bmp", ".jpg", ".jpeg", ".gif", ".webp"],
    },
    "mask": {"foreground": "white", "threshold_method": "auto", "threshold_value": 0.5},
    "cleanup": {"min_component_pixels": 0, "max_hole_pixels": 0, "fill_all_holes": False},
    "features": {"principal_axis": True, "include_uncomputed": True, "isotropy_relative_tolerance": 1e-9,
                 "apex": APEX_DEFAULTS, "leading_edge": LEADING_EDGE_DEFAULTS},
    "output": {"save_masks": True, "save_overlay": True},
    "cadence_minutes": 15,
    "continue_on_error": True,
}


def merge_settings(defaults, supplied, prefix=""):
    """Merge known keys only, catching typos instead of silently ignoring them."""
    if not isinstance(supplied, dict):
        raise ValueError(f"{prefix or 'config'} must be a mapping")
    unknown = supplied.keys() - defaults.keys()
    if unknown:
        raise ValueError(f"Unknown configuration keys in {prefix or 'config'}: {sorted(unknown)}")
    result = {}
    for key, default in defaults.items():
        value = supplied.get(key, default)
        result[key] = merge_settings(default, value, prefix + key + ".") if isinstance(default, dict) else value
    return result


def load_config(path, stage=None):
    """Return ordinary dictionaries with validated values and absolute paths."""
    path = Path(path).resolve()
    with path.open(encoding="utf-8") as stream:
        supplied = yaml.safe_load(stream)
    config = merge_settings(DEFAULTS, {} if supplied is None else supplied)
    selected_stage = config["pipeline"]["stage"] if stage is None else stage
    if type(selected_stage) not in (str, int) or str(selected_stage) not in ("all", "1", "2", "3", "4"):
        raise ValueError("pipeline.stage must be all, 1, 2, 3 or 4")
    config["pipeline"]["stage"] = str(selected_stage)
    validate_stage2_settings(config["stage2"])
    validate_stage3_settings(config["stage3"])
    validate_stage4_settings(config["stage4"])
    validate_animation_settings(config["animations"])
    for key in ("input_dir", "output_dir"):
        if not isinstance(config[key], str) or not config[key].strip():
            raise ValueError(f"{key} must be a nonempty path string")
        config[key] = (path.parent / config[key]).resolve()
    if config["pipeline"]["stage"] not in ("2", "4") and not config["input_dir"].is_dir():
        raise ValueError(f"Input directory does not exist: {config['input_dir']}")
    # An output ancestor could overwrite input paths. An output subdirectory is
    # allowed, but discovery explicitly excludes it on every run.
    if config["pipeline"]["stage"] not in ("2", "4") and config["input_dir"].is_relative_to(config["output_dir"]):
        raise ValueError("output_dir must not equal or contain input_dir")
    for key, values in config["discovery"].items():
        if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            raise ValueError(f"discovery.{key} must be a list of nonempty strings")
    extensions = config["discovery"]["extensions"]
    if not extensions or any(not ext.startswith(".") for ext in extensions):
        raise ValueError("discovery.extensions must contain extensions starting with '.'")
    if len({ext.lower() for ext in extensions}) != len(extensions):
        raise ValueError("discovery.extensions must not contain duplicates")
    if config["mask"]["foreground"] not in ("white", "black"):
        raise ValueError("mask.foreground must be white or black")
    if config["mask"]["threshold_method"] not in ("auto", "nonzero", "fixed"):
        raise ValueError("mask.threshold_method must be auto, nonzero or fixed")
    for key, value in [("threshold_value", config["mask"]["threshold_value"]),
                       ("cadence_minutes", config["cadence_minutes"])]:
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
    if config["cadence_minutes"] <= 0:
        raise ValueError("cadence_minutes must be positive")
    validate_apex_settings(config["features"]["apex"])
    validate_leading_edge_settings(config["features"]["leading_edge"])
    tolerance = config["features"]["isotropy_relative_tolerance"]
    if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or not 0 <= tolerance < 1:
        raise ValueError("features.isotropy_relative_tolerance must be finite and in [0, 1)")
    for key in ("min_component_pixels", "max_hole_pixels"):
        if type(config["cleanup"][key]) is not int or config["cleanup"][key] < 0:
            raise ValueError(f"cleanup.{key} must be a nonnegative integer")
    for key, value in [("fill_all_holes", config["cleanup"]["fill_all_holes"]),
                       ("features.principal_axis", config["features"]["principal_axis"]),
                       ("features.include_uncomputed", config["features"]["include_uncomputed"]),
                       *config["output"].items(), ("continue_on_error", config["continue_on_error"])]:
        if type(value) is not bool:
            raise ValueError(f"{key} must be true or false")
    return config
