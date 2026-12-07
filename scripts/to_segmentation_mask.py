
import numpy as np
from PIL import Image
from pathlib import Path

INPUT_DIR = Path("runs/cor2a_20101212/arrays")
OUTPUT_DIR = Path("segmentation_png")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def save_mask(mask, output_path):
    """Save a 2D binary segmentation mask as PNG."""
    mask = np.asarray(mask)

    if mask.ndim != 2:
        raise ValueError(f"Expected 2D mask, got {mask.shape}")

    # Convert mask to binary: background=0, foreground=255
    binary_mask = (mask > 0).astype(np.uint8) * 255

    Image.fromarray(binary_mask).save(output_path)


def export_masks(array, output_dir):
    """Export a single 2D mask or a stack of 2D masks."""
    output_dir.mkdir(parents=True, exist_ok=True)

    if array.ndim == 2:
        save_mask(array, output_dir / "mask.png")

    elif array.ndim == 3:
        for i, mask in enumerate(array):
            save_mask(mask, output_dir / f"mask_{i:04d}.png")

    else:
        print(f"Skipping unsupported shape: {array.shape}")


def main():
    for file in INPUT_DIR.iterdir():
        if file.suffix not in (".npy", ".npz"):
            continue

        print(f"Processing: {file.name}")
        data = np.load(file, allow_pickle=False)
        file_output = OUTPUT_DIR / file.stem

        if isinstance(data, np.lib.npyio.NpzFile):
            with data:
                for key in data.files:
                    array = data[key]
                    export_masks(array, file_output / key)
        else:
            export_masks(data, file_output)

    print(f"PNG files saved in: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
