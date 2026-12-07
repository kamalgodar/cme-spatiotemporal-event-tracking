"""Organize an ordered folder of real binary masks with synthetic metadata.

Example (run with the project's Python environment):
    python scripts/generate_synthetic_metadata_real.py \
        --input-dir masks --output-dir prepared_masks \
        --start-time 2024-05-01T12:00:00Z

Output:
    prepared_masks/stereoa/<mask filename without extension>/<original mask>
    prepared_masks/stereoa/<mask filename without extension>/metadata.json

Only files directly inside input-dir are selected. Natural filename ordering is
the default: mask_1, mask_2, mask_10. Filesystem order and modification times are
never used. Each file is one observation; duplicate stems (e.g. mask_1.png and
mask_1.npy) are rejected rather than silently counted as separate observations.

The default date is an explicitly synthetic placeholder, matching the reference
script. Supply --start-time for your actual sequence. Mask files are copied
byte-for-byte, not moved or rewritten. Unknown observing geometry, original-image
dimensions and preprocessing history are left null; no physical calibration can
be inferred from a binary mask alone. is_synthetic describes the generated
metadata/timeline, not a claim that the supplied mask was simulated.
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import sys

import numpy as np
from PIL import Image


IMAGE_EXTENSIONS = {".png", ".tif", ".tiff", ".bmp", ".jpg", ".jpeg", ".gif", ".webp", ".npy"}
DEFAULT_START_TIME = "2024-05-01T00:00:00Z"


def parse_start_time(value):
    """Accept ISO-8601 with an explicit timezone and normalize it to UTC."""
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("--start-time must include Z or an explicit timezone offset")
    return stamp.astimezone(timezone.utc)


def filename_key(path, order):
    """Keep ordering deterministic; compare digit runs numerically by default."""
    name = path.name.casefold()
    if order == "lexicographic":
        return name, path.name
    return tuple(int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)), path.name


def discover_masks(input_dir, order):
    """Collect a single flat sequence and prevent observation folder collisions."""
    files = sorted((p for p in input_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS),
                   key=lambda path: filename_key(path, order))
    if not files:
        raise ValueError(f"No supported mask files directly inside {input_dir}")
    stems = {}
    for path in files:
        key = path.stem.casefold()
        if key in stems:
            raise ValueError(f"Duplicate observation name: {stems[key].name} and {path.name}; keep one representation per mask")
        stems[key] = path
    return files


def inspect_binary_mask(path, foreground="white"):
    """Describe actual pixels without thresholding or rewriting the source.

    Accept scalar masks, or RGB/RGBA masks whose RGB channels are identical.
    Palette images are decoded before inspection. Two intensity levels are
    accepted; constant arrays must use conventional binary values 0, 1 or 255.
    Transparencies and multi-frame inputs are rejected because assigning their
    foreground interpretation would require additional assumptions.
    """
    if path.suffix.lower() == ".npy":
        mask = np.load(path, allow_pickle=False)
    else:
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError(f"Expected one mask per file, not a multi-frame image: {path}")
            if image.mode == "P" or "transparency" in image.info:
                image = image.convert("RGBA")
            mask = np.asarray(image)
    if mask.dtype.kind not in "buif" or not mask.size or not np.isfinite(mask).all():
        raise ValueError(f"Mask must contain finite real numeric values: {path}")
    original_shape, original_dtype = list(mask.shape), str(mask.dtype)
    if mask.ndim == 3:
        if mask.shape[2] in (2, 4):
            alpha = mask[..., -1]
            opaque = np.iinfo(mask.dtype).max if mask.dtype.kind in "ui" else 1
            if not np.all(alpha == opaque):
                raise ValueError(f"Transparent masks require explicit preprocessing: {path}")
            mask = mask[..., :-1]
        if mask.shape[2] == 3:
            if not (np.array_equal(mask[..., 0], mask[..., 1]) and np.array_equal(mask[..., 0], mask[..., 2])):
                raise ValueError(f"Expected binary grayscale channels, not a colored overlay: {path}")
            mask = mask[..., 0]
        elif mask.shape[2] == 1:
            mask = mask[..., 0]
    if mask.ndim != 2:
        raise ValueError(f"Expected a 2D binary mask, got {original_shape}: {path}")
    values = np.unique(mask)
    if len(values) > 2:
        raise ValueError(f"Expected a binary mask, found {len(values)} intensities: {path}")
    if len(values) == 1:
        value = float(values[0])
        if value not in (0, 1, 255):
            raise ValueError(f"Ambiguous constant mask value {value}; expected 0, 1 or 255: {path}")
        # Conventional constant-black empty mask or constant-white full mask.
        # For all-zero inputs, choose the nominal high level from the dtype.
        low = 0.0
        high = value if value else (255.0 if mask.dtype == np.uint8 else 1.0)
    else:
        low, high = map(float, values)
    foreground_value, background_value = (high, low) if foreground == "white" else (low, high)
    count = int(np.count_nonzero(mask == foreground_value))
    return {
        "mask_shape": list(mask.shape), "original_image_shape": None,
        "stored_array_shape": original_shape, "dtype": original_dtype,
        "foreground_value": foreground_value, "background_value": background_value,
        "foreground_polarity": foreground, "foreground_pixel_count": count,
        "cme_detected": count > 0,
    }


def build_metadata(path, mask_info, spacecraft, instrument, index, timestamp, cadence, order, start):
    """Follow the reference schema while marking unavailable facts as unknown."""
    folder, label = {"stereoa": ("stereoa", "STEREO-A"), "stereob": ("stereob", "STEREO-B")}[spacecraft]
    return {
        "schema_version": "1.0", "is_synthetic": True,
        "metadata_generation": {
            "description": "Synthetic observation metadata for supplied binary masks; source pixels are unchanged",
            "observation_time_source": "assigned_from_start_time_and_filename_order",
            "start_time_utc": start, "cadence_minutes": cadence, "filename_order": order,
            "sequence_index": index, "source_filename": path.name,
            "default_start_time_used": start == DEFAULT_START_TIME,
        },
        "identification": {
            "mask_id": f"mask_{folder}_{index:06d}", "mask_path": path.name,
            "observation_id": f"obs_{folder}_{index:06d}", "spacecraft": label,
            "instrument": instrument, "observation_time_utc": timestamp,
            "source_fits_path": None, "data_level": None, "data_product": "binary_segmentation_mask",
        },
        "mask_metadata": mask_info,
        "running_difference": {
            "applied": None, "reference_observation_id": None, "reference_fits_path": None,
            "reference_time_utc": None, "difference_interval_seconds": None,
            "difference_method": None, "contributing_observation_ids": [],
            "preprocessing_config_id": None, "difference_image_path": None,
        },
        "imaging_geometry": {
            "observer_longitude_deg": None, "observer_latitude_deg": None, "observer_distance_m": None,
            "observer_coordinate_frame": None, "observer_position_time": None,
            "observer_position_source": None, "ephemeris_source": None, "ephemeris_version": None,
            "camera_roll_deg": None, "camera_fov_x_deg": None, "camera_fov_y_deg": None,
            "camera_sensor_shape": None, "solar_center_xy": None, "solar_radius_arcsec": None,
            "occulter_geometry": {"enabled": None, "shape": None, "radius_rsun": None, "center_xy": None},
        },
    }


def prepare_observations(input_dir, output_dir, start_time=DEFAULT_START_TIME,
                         cadence_minutes=15, spacecraft="stereoa", instrument=None,
                         order="natural", foreground="white"):
    """Validate the complete sequence first, then copy it into new observations."""
    input_dir, output_dir = Path(input_dir).resolve(), Path(output_dir).resolve()
    if not input_dir.is_dir():
        raise ValueError(f"Input directory does not exist: {input_dir}")
    if input_dir.is_relative_to(output_dir) or output_dir.is_relative_to(input_dir):
        raise ValueError("Input and output directories must be separate, non-nested folders")
    if type(cadence_minutes) is not int or cadence_minutes <= 0:
        raise ValueError("cadence_minutes must be a positive integer")
    if spacecraft not in ("stereoa", "stereob") or order not in ("natural", "lexicographic") or foreground not in ("white", "black"):
        raise ValueError("Invalid spacecraft, filename order or foreground polarity")
    if instrument is not None and (not isinstance(instrument, str) or not instrument.strip()):
        raise ValueError("instrument must be a nonempty name when provided")
    start = parse_start_time(start_time)
    start_string = start.isoformat().replace("+00:00", "Z")
    pending = []
    for index, path in enumerate(discover_masks(input_dir, order), 1):
        destination = output_dir / spacecraft / path.stem
        if destination.exists():
            raise FileExistsError(f"Observation already exists; choose a fresh output folder: {destination}")
        info = inspect_binary_mask(path, foreground)
        timestamp = (start + timedelta(minutes=(index - 1) * cadence_minutes)).isoformat().replace("+00:00", "Z")
        metadata = build_metadata(path, info, spacecraft, instrument, index, timestamp,
                                  cadence_minutes, order, start_string)
        contents = json.dumps(metadata, indent=4, allow_nan=False) + "\n"
        pending.append((path, destination, contents, timestamp))
    # Preflight is complete. Never replace an existing observation or modify the
    # original directory; copy2 preserves file contents and modification times.
    for path, destination, contents, timestamp in pending:
        destination.mkdir(parents=True, exist_ok=False)
        shutil.copy2(path, destination / path.name)
        (destination / "metadata.json").write_text(contents, encoding="utf-8")
        print(f"{timestamp}  {path.name} -> {destination}")
    return {"observation_count": len(pending), "spacecraft": spacecraft,
            "output_dir": str(output_dir), "start_time_utc": start_string,
            "end_time_utc": pending[-1][3], "cadence_minutes": cadence_minutes}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Copy ordered binary masks into spacecraft/observation folders with synthetic metadata.json.")
    parser.add_argument("--input-dir", type=Path, required=True, help="Folder containing one mask file per observation")
    parser.add_argument("--output-dir", type=Path, required=True, help="Separate destination folder")
    parser.add_argument("--start-time", default=DEFAULT_START_TIME, help=f"First ISO-8601 timestamp with timezone; synthetic default: {DEFAULT_START_TIME}")
    parser.add_argument("--cadence-minutes", type=int, default=15)
    parser.add_argument("--spacecraft", choices=("stereoa", "stereob"), default="stereoa")
    parser.add_argument("--instrument", default=None, help="For example COR2, only when known; otherwise null")
    parser.add_argument("--order", choices=("natural", "lexicographic"), default="natural")
    parser.add_argument("--foreground", choices=("white", "black"), default="white")
    args = parser.parse_args(argv)
    try:
        result = prepare_observations(args.input_dir, args.output_dir, args.start_time,
                                      args.cadence_minutes, args.spacecraft, args.instrument,
                                      args.order, args.foreground)
    except (OSError, ValueError, OverflowError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"Created {result['observation_count']} observations; cadence {result['cadence_minutes']} minutes.")
    if args.start_time == DEFAULT_START_TIME:
        print(f"Timeline uses the synthetic placeholder start {DEFAULT_START_TIME}; supply --start-time for your observation date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
