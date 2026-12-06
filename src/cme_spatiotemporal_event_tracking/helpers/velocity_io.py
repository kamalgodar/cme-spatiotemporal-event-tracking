"""Load Stage-3 matrices and align quality flags without recomputing heights."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..height_time import parse_observation_time


MATRIX_NAME = "height_time_matrix_all_pas.csv"
GROUP_COLUMNS = ["spacecraft", "instrument", "event_id"]


def discover_velocity_matrices(root):
    """Prefer the last Stage-3 manifest to exclude stale spacecraft products."""
    manifest = root / "stage3_run_summary.json"
    if manifest.exists():
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        paths = [root / name for name in saved["outputs"] if Path(name).name == MATRIX_NAME]
        if any(not path.resolve().is_relative_to(root.resolve()) for path in paths):
            raise ValueError("Stage-3 output paths must stay inside output_dir")
        return sorted(set(paths))
    return sorted(root.glob(f"*/{MATRIX_NAME}"))


def read_velocity_inputs(path, settings):
    """Return validated matrix, aligned FOV flags and sorted PA columns.

    The wide matrix is the only height source. Its long-format companion supplies
    flags, keyed by spacecraft/instrument/event/UTC/PA. Check its heights match
    the matrix so stale quality flags cannot silently remove the wrong samples.
    Missing quality data is an error when exclusion is enabled; a user can
    explicitly disable exclusion for a matrix-only dataset.
    """
    table = pd.read_csv(path, dtype={key: str for key in GROUP_COLUMNS})
    required = {*GROUP_COLUMNS, "observation_time_utc", "height_unit"}
    if missing := required - set(table.columns):
        raise ValueError(f"Missing matrix columns: {sorted(missing)}")
    if table.empty or table[GROUP_COLUMNS].isna().any().any():
        raise ValueError("Matrix must contain observations with spacecraft/instrument/event identifiers")
    if table["spacecraft"].nunique() != 1:
        raise ValueError("Each velocity matrix must contain exactly one spacecraft")
    if not table["height_unit"].isin(["pixels", "solar_radii"]).all():
        raise ValueError("Matrix height_unit must be pixels or solar_radii")
    table["observation_time_utc"] = pd.to_datetime(table["observation_time_utc"].map(parse_observation_time), utc=True)
    keys = [*GROUP_COLUMNS, "observation_time_utc"]
    if table.duplicated(keys).any():
        raise ValueError("Duplicate timestamp within a spacecraft/instrument/event matrix series")
    if (table.groupby(GROUP_COLUMNS)["height_unit"].nunique() != 1).any():
        raise ValueError("Height units cannot change within a velocity series")
    columns = []
    for name in table.columns:
        if not name.startswith("PA "):
            continue
        if not name.endswith("°"):
            raise ValueError(f"Malformed PA column: {name}")
        pa = float(name[3:-1])
        if not np.isfinite(pa) or not 0 <= pa < 360:
            raise ValueError("Matrix PA columns must be in [0, 360)")
        table[name] = pd.to_numeric(table[name], errors="raise").astype(float)
        if np.isinf(table[name]).any() or (table[name] < 0).any():
            raise ValueError(f"{name} must contain nonnegative finite heights or blank cells")
        columns.append((name, pa))
    if len({pa for _, pa in columns}) != len(columns):
        raise ValueError("Duplicate PA column angles")
    columns.sort(key=lambda item: item[1])
    flags = pd.DataFrame(False, index=table.index, columns=[name for name, _ in columns])
    if not settings["exclude_fov_limited"] or not columns:
        return table, flags, columns
    quality_path = Path(path).with_name("height_time_all_pas.csv")
    quality = pd.read_csv(quality_path, dtype={key: str for key in GROUP_COLUMNS})
    quality["observation_time_utc"] = pd.to_datetime(quality["observation_time_utc"].map(parse_observation_time), utc=True)
    quality["pa_deg"] = pd.to_numeric(quality["pa_deg"], errors="raise")
    quality["endpoint_on_fov_boundary"] = quality["endpoint_on_fov_boundary"].astype(str).str.lower().map({"true": True, "false": False})
    if quality["endpoint_on_fov_boundary"].isna().any() or quality.duplicated([*keys, "pa_deg"]).any():
        raise ValueError("Quality table has invalid FOV flags or duplicate sample keys")
    lookup = quality.set_index([*keys, "pa_deg"])
    for index, row in table.iterrows():
        height_column = "max_height_px" if row["height_unit"] == "pixels" else "max_height_rsun"
        for name, pa in columns:
            if pd.isna(row[name]):
                continue
            key = tuple(row[key] for key in keys) + (pa,)
            if key not in lookup.index:
                raise ValueError(f"Missing FOV quality record for {row['observation_time_utc']}, PA {pa}")
            sample = lookup.loc[key]
            if not np.isclose(float(sample[height_column]), row[name], rtol=1e-10, atol=1e-10):
                raise ValueError("Height matrix and quality table disagree; regenerate Stage 3")
            flags.at[index, name] = bool(sample["endpoint_on_fov_boundary"])
    return table, flags, columns
