"""Match saved Stage-2 tables to input metadata and persist aggregate tables."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..height_time import height_column, parse_observation_time


def discover_height_tables(output_dir):
    """Use the latest Stage-2 success list, falling back to recursive discovery.

    A manifest avoids mixing leftover observations from previous experiments.
    source_polygons is relative, so a copied output tree remains portable.
    Exported CSV-only trees without a Stage-2 summary are also supported.
    """
    manifest = output_dir / "stage2_run_summary.json"
    if not manifest.exists():
        return sorted(output_dir.rglob("pa_heights_cme.csv")), "recursive_discovery"
    summary = json.loads(manifest.read_text(encoding="utf-8"))
    paths = []
    for item in summary["processed"]:
        path = (output_dir / item["source_polygons"]).parent / "pa_heights_cme.csv"
        if not path.resolve().is_relative_to(output_dir.resolve()):
            raise ValueError("Stage-2 summary paths must stay inside output_dir")
        paths.append(path)
    return sorted(paths), "stage2_run_summary.json"


def resolve_mask_metadata(csv_path, input_dir, output_dir):
    """Locate the exact mask's metadata beside its original input file.

    Prefer Stage-1 relative_source; the mirrored output layout is a fallback
    for exported Stage-2 cases without metadata.json. Match identification's
    mask_path by stem so equivalent .npy and .png representations share metadata.
    Without mask_path, metadata_stereoa.json matches cme_mask_stereoa only.
    Never select an arbitrary first metadata file when several spacecraft exist.
    """
    saved = csv_path.parent / "metadata.json"
    if saved.exists():
        relative = Path(json.loads(saved.read_text(encoding="utf-8"))["relative_source"])
    else:
        folder = csv_path.parent.relative_to(output_dir)
        relative = folder.parent / folder.name
    source = (input_dir / relative).resolve()
    if not source.is_relative_to(input_dir.resolve()):
        raise ValueError("Saved relative_source must stay inside input_dir")
    matches = []
    for path in sorted(source.parent.glob("metadata*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        identity = data.get("identification", data)
        mask_path = identity.get("mask_path")
        if mask_path:
            matches_mask = Path(mask_path).stem == source.stem
        else:
            suffix = path.stem.removeprefix("metadata_")
            matches_mask = source.stem in (suffix, f"cme_mask_{suffix}", f"mask_{suffix}")
        if matches_mask:
            matches.append((path, identity))
    if len(matches) != 1:
        raise ValueError(f"Expected one matching metadata*.json for {relative}; found {len(matches)} in {source.parent}")
    path, identity = matches[0]
    stamp = parse_observation_time(identity.get("observation_time_utc"))
    spacecraft = identity.get("spacecraft")
    if not isinstance(spacecraft, str) or not spacecraft.strip():
        raise ValueError(f"Metadata must identify spacecraft: {path}")
    instrument = identity.get("instrument") or "unspecified"
    event = identity.get("event_id") or "default"
    if not isinstance(instrument, str) or not isinstance(event, str):
        raise ValueError("instrument and event_id must be strings when provided")
    # JSON encodes a tuple without collisions from separators in arbitrary names.
    series = json.dumps([spacecraft, instrument, event], ensure_ascii=False)
    return {
        "series_id": series, "spacecraft": spacecraft, "instrument": instrument,
        "event_id": event, "observation_time_utc": stamp.isoformat(),
        "relative_source": str(relative), "source_metadata": str(path.relative_to(input_dir)),
        "source_csv": str(csv_path.relative_to(output_dir)),
    }


def read_height_observation(csv_path, config):
    """Read one observation without altering the Stage-2 heights or flags."""
    csv_path = Path(csv_path)
    observation = resolve_mask_metadata(csv_path, config["input_dir"], config["output_dir"])
    table = pd.read_csv(csv_path)
    required = {"pa_deg", "max_height_px", "intersects_cme", "endpoint_on_fov_boundary",
                height_column(config["stage3"])}
    if missing := required - set(table.columns):
        raise ValueError(f"Missing Stage-2 columns: {sorted(missing)}; solar_radii requires calibrated Stage-2 output")
    for name in ("intersects_cme", "endpoint_on_fov_boundary"):
        # Explicit parsing avoids bool('False') == True and rejects unknown flags.
        values = table[name].astype(str).str.lower().map({"true": True, "false": False})
        if values.isna().any():
            raise ValueError(f"{name} must contain only true/false")
        table[name] = values.astype(bool)
    if not table["intersects_cme"].all():
        raise ValueError("pa_heights_cme.csv must contain intersecting rays only")
    for name in ("pa_deg", "max_height_px", "max_height_rsun"):
        if name in table:
            table[name] = pd.to_numeric(table[name], errors="raise").astype(float)
            if not np.isfinite(table[name]).all() or (table[name] < 0).any():
                raise ValueError(f"{name} must contain finite nonnegative values")
    if (table["pa_deg"] >= 360).any():
        raise ValueError("pa_deg must be in [0, 360)")
    # Collapse numerical roundoff only, not distinct sampled PA directions.
    table["pa_deg"] = table["pa_deg"].round(8)
    if table["pa_deg"].duplicated().any():
        raise ValueError("Duplicate PA samples in one observation")
    table["source_csv"] = observation["source_csv"]
    observation["intersecting_pa_count"] = len(table)
    return observation, table


def write_height_time_tables(output_dir, observations, all_pas, five_degree_pas):
    """Write long-format measurements and an inventory retaining empty masks."""
    names = []
    for name, table in [("height_time_observations.csv", observations),
                        ("height_time_all_pas.csv", all_pas),
                        ("height_time_5deg_pas.csv", five_degree_pas)]:
        saved = table.copy()
        saved["observation_time_utc"] = saved["observation_time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        saved.to_csv(output_dir / name, index=False, na_rep="")
        names.append(name)
    return names
