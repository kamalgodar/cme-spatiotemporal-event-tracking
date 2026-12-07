"""Generate observation metadata for the paired synthetic masks in data/.

Run from the repository root with:
    .venv/bin/python scripts/generate_synthetic_metadata.py

Folders are ordered numerically by radial_distance_rsun, treating increasing
radius as a synthetic time sequence. Both spacecraft share each timestamp.
The default first time is 2024-05-01T00:00:00Z; cadence is 15 minutes.
IDs use the one-based sequence index and spacecraft, unique within this dataset.
mask_path is relative to the observation folder (the metadata's parent.parent),
following the supplied schema. It names the PNG, whose foreground value is 255;
the companion NPY uses 1 instead. Shapes and detection come from the images.

Geometry is dummy data, not measured ephemerides: STEREO-A uses the supplied
example, and STEREO-B is assumed to have longitude -70 degrees with otherwise
identical settings. The assumed 512x512 camera sensor is distinct from the
256x256 exported image. HGS and COR2 are synthetic labels, not verified observing
conditions. Solar centers use zero-based pixel-center coordinates, unlike the
pixel-edge coordinates used by the spatial-feature pipeline. No running
difference or FITS processing was performed. Unavailable fields remain null.
"""

import argparse
import yaml
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import numpy as np
from PIL import Image

def load_config(config_path):
    """Load configuration and resolve directory paths."""

    config_path = Path(config_path).resolve()

    if not config_path.is_file():
        raise FileNotFoundError(
            f"Configuration file not found: {config_path}"
        )

    with config_path.open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    if not isinstance(config, dict) or "input_dir" not in config:
        raise ValueError("Missing 'input_dir' in config.yaml")

    input_dir = (config_path.parent / config["input_dir"]).resolve()

    if not input_dir.is_dir():
        raise FileNotFoundError(
            f"Input directory not found: {input_dir}"
        )

    return input_dir

def load_observations(spacecraft_dir):
    """Load and sort observations by radial distance."""

    if not spacecraft_dir.is_dir():
        raise FileNotFoundError(
            f"Spacecraft directory not found: {spacecraft_dir}"
        )

    observations = []

    for folder in spacecraft_dir.iterdir():

        if not folder.is_dir():
            continue

        params_path = folder / "cme_cone_params.json"

        if not params_path.is_file():
            continue

        params = json.loads(
            params_path.read_text(encoding="utf-8")
        )

        observations.append(
            (params["radial_distance_rsun"], folder, params)
        )

    if not observations:
        raise ValueError(
            f"No observation folders found in {spacecraft_dir}"
        )

    events = {
        (
            p["lat_deg"],
            p["lon_deg"],
            p["angular_width_deg"]
        )
        for _, _, p in observations
    }

    radii = [r for r, _, _ in observations]

    if len(events) != 1 or len(set(radii)) != len(radii):
        raise ValueError(
            f"Expected one CME sequence with distinct radial "
            f"distances in {spacecraft_dir}"
        )

    return sorted(observations, key=lambda item: item[0])

def build_metadata(folder, spacecraft, index, timestamp, longitude):
    mask_path = Path('masked_image') / f'cme_mask_{spacecraft}.png'
    with Image.open(folder / mask_path) as image:
        mask = np.asarray(image)
    if mask.ndim != 2 or not np.isin(mask, [0, 255]).all():
        raise ValueError(f'Expected a 2D binary 0/255 PNG: {folder / mask_path}')
    with Image.open(folder / f'cme_grayscale_{spacecraft}.png') as image:
        original_shape = [image.height, image.width]
    center = [(mask.shape[1] - 1) / 2, (mask.shape[0] - 1) / 2]
    return {
        'schema_version': '1.0',
        'is_synthetic': True,
        'identification': {
            'mask_id': f'mask_{spacecraft}_{index:06d}',
            'mask_path': mask_path.as_posix(),
            'observation_id': f'obs_{spacecraft}_{index:06d}',
            'spacecraft': {'stereoa': 'STEREO-A', 'stereob': 'STEREO-B'}[spacecraft],
            'instrument': 'COR2',
            'observation_time_utc': timestamp,
            'source_fits_path': None,
            'data_level': None,
            'data_product': 'synthetic',
        },
        'mask_metadata': {
            'mask_shape': list(mask.shape),
            'original_image_shape': original_shape,
            'foreground_value': 255,
            'background_value': 0,
            'cme_detected': bool(np.any(mask)),
        },
        'running_difference': {
            'applied': False,
            'reference_observation_id': None,
            'reference_fits_path': None,
            'reference_time_utc': None,
            'difference_interval_seconds': None,
            'difference_method': None,
            'contributing_observation_ids': [],
            'preprocessing_config_id': None,
            'difference_image_path': None,
        },
        'imaging_geometry': {
            'observer_longitude_deg': longitude,
            'observer_latitude_deg': 0.0,
            'observer_distance_m': 55656000000.0,
            'observer_coordinate_frame': 'HGS',
            'observer_position_time': timestamp,
            'observer_position_source': 'synthetic_assumption',
            'ephemeris_source': None,
            'ephemeris_version': None,
            'camera_roll_deg': 0.0,
            'camera_fov_x_deg': 20.0,
            'camera_fov_y_deg': 20.0,
            'camera_sensor_shape': [512, 512],
            'solar_center_xy': center,
            'solar_radius_arcsec': None,
            'occulter_geometry': {
                'enabled': True,
                'shape': 'circle',
                'radius_rsun': 1.4,
                'center_xy': center,
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "config.yaml"
    )

    parser.add_argument(
        "--start-time",
        default="2024-05-01T00:00:00Z"
    )

    parser.add_argument(
        "--cadence-minutes",
        type=int,
        default=15
    )

    parser.add_argument(
        "--stereob-longitude-deg",
        type=float,
        default=-70.0
    )

    args = parser.parse_args()

    # Load input directory from config.yaml
    input_dir = load_config(args.config)

    print(f"Input directory: {input_dir}")

    # Prepare observation timestamps
    start = datetime.fromisoformat(
        args.start_time.replace("Z", "+00:00")
    )

    if start.utcoffset() is None:
        parser.error("--start-time must include a timezone")

    start = start.astimezone(timezone.utc)

    if args.cadence_minutes <= 0:
        parser.error("--cadence-minutes must be positive")

    if not -180 <= args.stereob_longitude_deg <= 180:
        parser.error(
            "--stereob-longitude-deg must be between -180 and 180"
        )

    # Spacecraft configuration
    spacecraft_config = {
        "stereoa": 70.0,
        "stereob": args.stereob_longitude_deg
    }

    # Load observations independently for each spacecraft
    spacecraft_observations = {}

    for spacecraft in spacecraft_config:

        spacecraft_dir = input_dir / spacecraft

        observations = load_observations(spacecraft_dir)

        spacecraft_observations[spacecraft] = observations

        print(
            f"{spacecraft.upper()}: "
            f"{len(observations)} observations found."
        )

    # Validate matching CME parameters across spacecraft
    params_a = [
        (
            r,
            p["lat_deg"],
            p["lon_deg"],
            p["angular_width_deg"]
        )
        for r, _, p in spacecraft_observations["stereoa"]
    ]

    params_b = [
        (
            r,
            p["lat_deg"],
            p["lon_deg"],
            p["angular_width_deg"]
        )
        for r, _, p in spacecraft_observations["stereob"]
    ]

    if params_a != params_b:
        parser.error(
            "STEREO-A and STEREO-B observations do not "
            "contain matching CME parameters."
        )

    pending = []

    # Generate metadata for each spacecraft
    for spacecraft, longitude in spacecraft_config.items():

        observations = spacecraft_observations[spacecraft]

        for index, (_, folder, _) in enumerate(
            observations, start=1
        ):

            time = start + timedelta(
                minutes=(index - 1) * args.cadence_minutes
            )

            timestamp = time.isoformat().replace("+00:00", "Z")

            metadata = build_metadata(
                folder,
                spacecraft,
                index,
                timestamp,
                longitude
            )

            target = (
                folder
                / "masked_image"
                / f"metadata_{spacecraft}.json"
            )

            contents = json.dumps(
                metadata,
                indent=4,
                allow_nan=False
            ) + "\n"

            pending.append((target, contents))

    # Write metadata after validating all observations
    for target, contents in pending:
        target.write_text(contents, encoding="utf-8")

    num_observations = len(
        spacecraft_observations["stereoa"]
    )

    end_time = start + timedelta(
        minutes=(num_observations - 1) * args.cadence_minutes
    )

    print("\nMetadata generation completed.")
    print(f"Total metadata files: {len(pending)}")
    print(f"Observations per spacecraft: {num_observations}")
    print(f"Start time: {start.isoformat()}")
    print(f"End time: {end_time.isoformat()}")
    print(f"Cadence: {args.cadence_minutes} minutes")


if __name__ == "__main__":
    main()