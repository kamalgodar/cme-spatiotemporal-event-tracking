"""Discover inputs, load their pixels, and describe the original representation."""

from fnmatch import fnmatchcase
from pathlib import Path

import numpy as np
from PIL import Image


def discover_masks(config):
    """Select one representation per relative parent/stem, with no case naming rules."""
    root = config["input_dir"]
    settings = config["discovery"]
    extensions = [ext.lower() for ext in settings["extensions"]]
    directories = {name.lower() for name in settings["mask_directories"]}
    groups = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.resolve().is_relative_to(config["output_dir"]):
            continue
        if path.suffix.lower() not in extensions:
            continue
        relative = path.relative_to(root)
        in_mask_directory = any(part.lower() in directories for part in relative.parts[:-1])
        matches_name = any(fnmatchcase(path.name.lower(), pattern.lower())
                           for pattern in settings["filename_patterns"])
        if in_mask_directory or matches_name:
            groups.setdefault(relative.with_suffix(""), []).append(path)
    selected, skipped = [], []
    for paths in groups.values():
        paths.sort(key=lambda p: (extensions.index(p.suffix.lower()), str(p)))
        selected.append(paths[0])
        skipped.extend({"path": str(p.relative_to(root)), "selected": str(paths[0].relative_to(root)),
                        "reason": "alternate representation with the same parent and stem"} for p in paths[1:])
    return selected, skipped


def read_mask(path):
    """Return grayscale intensity, visible pixels, and metadata (never unpickle NPY).

    Raster images are interpreted through Pillow, including palette lookup. NPY
    accepts HxW or HxWxC with 1/2/3/4 channels. Channel-first arrays and volumes
    are intentionally rejected because their axes cannot be inferred reliably.
    """
    path = Path(path)
    metadata = {"source": str(path), "filename": path.name, "extension": path.suffix.lower(),
                "file_size_bytes": path.stat().st_size}
    if path.suffix.lower() == ".npy":
        array = np.load(path, allow_pickle=False)
        metadata.update(format="NPY", mode=None)
    else:
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("Multi-frame images are ambiguous; export each frame as a separate mask")
            metadata.update(format=image.format, mode=image.mode,
                            resolution=list(image.size), bands=list(image.getbands()))
            # Palette indices are not intensities. Preserve transparency while
            # expanding palette, CMYK, and other color encodings to RGB(A).
            if image.mode == "P" or "transparency" in image.info:
                image = image.convert("RGBA")
            elif image.mode not in ("1", "L", "LA", "I", "F", "RGB", "RGBA") and not image.mode.startswith("I;16"):
                image = image.convert("RGB")
            array = np.asarray(image)
    if array.dtype.kind not in "buif":
        raise ValueError(f"Expected real numeric or boolean pixels, got {array.dtype}")
    if array.ndim not in (2, 3) or (array.ndim == 3 and array.shape[2] not in (1, 2, 3, 4)):
        raise ValueError(f"Expected HxW or HxWx(1,2,3,4), got {array.shape}")
    if not array.size or not np.isfinite(array).all():
        raise ValueError("Mask must be nonempty and contain only finite values")
    values = np.unique(array)
    metadata.update(shape=list(array.shape), dtype=str(array.dtype),
                    decoded_bits_per_channel=array.dtype.itemsize * 8,
                    width=int(array.shape[1]), height=int(array.shape[0]),
                    resolution=[int(array.shape[1]), int(array.shape[0])],
                    channels=1 if array.ndim == 2 else int(array.shape[2]),
                    min_value=float(values[0]), max_value=float(values[-1]),
                    unique_value_count=int(values.size),
                    unique_values_preview=values[:20].tolist())
    pixels = array.astype(np.float64)
    visible = np.ones(array.shape[:2], dtype=bool)
    if array.ndim == 2:
        gray = pixels
    else:
        channels = array.shape[2]
        gray = pixels[..., 0] if channels <= 2 else pixels[..., :3] @ np.array([0.299, 0.587, 0.114])
        if channels in (2, 4):
            visible = pixels[..., -1] > 0
    metadata["transparent_pixel_count"] = int((~visible).sum())
    return gray, visible, metadata
