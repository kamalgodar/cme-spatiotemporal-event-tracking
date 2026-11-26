# CME mask spatial features: polygons and principal axis

Convert binary CME masks into closed polygon boundaries and a PCA principal
axis using a small, functional Python pipeline. The run recursively processes
the configured `input_dir`, prints input metadata, and mirrors each input's
folders under `output_dir`. Built-in path defaults are `sample_data` and
`outputs`; the checked-in configuration can override them for your dataset.
Case names, solar-radius values, spacecraft names and directory depth are not
hard-coded. Both `cme_lat_10_lon_-30_w_45_r_12` and `cme_irregular` work.

White pixels are CME foreground by default. Black pixels inside white regions
are preserved as holes. Disconnected foreground regions produce separate
polygons. Optional cleaning can remove small foreground specks or fill small
holes when you decide they are noise.

## Install and run

Python 3.11 or later is required. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python main.py --config config.yaml
```

Alternatively, with `uv`:

```bash
uv sync
uv run python main.py --config config.yaml
```

The existing `.python-version` selects Python 3.14 for tools that honor it.
`main.py` is the root entry point. An installed command is also available:
`cme-spatiotemporal-event-tracking --config /absolute/path/to/config.yaml`.
The dependencies are declared in `pyproject.toml`.

To process the supplied examples, set `input_dir: sample_data` and
`output_dir: outputs` in `config.yaml`. Use `input_dir: data` or
`input_dir: data_spacecraft_specific` for the other datasets.
Input and output paths are relative to the
configuration file, so an explicit configuration path works from another
working directory too.

## Input discovery

For example, all of the following are supported:

```text
sample_data/
├── simulator_output_for_spatial_project/
│   └── cme_lat_10_lon_-30_w_45_r_2/
│       └── masked_images/
│           ├── cme_mask_stereoa.png
│           └── cme_mask_stereoa.npy
├── cme_lat_10_lon_-30_w_45_r_12/
│   └── masked_image/
│       ├── cme_mask_stereoa.npy
│       └── cme_mask_stereob.npy
└── cme_irregular/
    └── masked_image/
        └── mask_0002.png
```

A file qualifies if its extension is configured **and** either an ancestor
directory matches `mask_directories` or its filename matches
`filename_patterns`. These matches are case insensitive. This reads arbitrary
filenames inside mask directories while excluding the raw `cme_grayscale_*`
images stored alongside them. Set `filename_patterns: ["*"]` to include every
supported image/NPY file anywhere under the input directory. Add directory names
or filename patterns for other layouts. Unsupported sidecar files, including
Windows `:Zone.Identifier` files, are ignored.

PNG and NPY with the same parent directory and filename stem are considered
alternate representations. The first extension listed in `discovery.extensions`
wins (NPY by default). Skipped alternatives are listed in `run_summary.json`.
Their pixel contents are not compared. Put `.png` first to inspect the PNG
representation instead. If the selected file is corrupt, it is reported as an
error; an alternate representation is not silently substituted.

## Supported pixel representations

- Boolean, integer and floating-point arrays; common masks such as 0/1 and
  0/255; grayscale and color images.
- PNG, TIFF, BMP, JPEG, GIF and WebP via Pillow, and `.npy` via NumPy. JPEG and
  antialiased images may need a threshold because they are not truly binary.
- NPY shapes `(height, width)` or `(height, width, channels)`, with 1, 2, 3 or 4
  channels. Two channels mean grayscale plus alpha; four mean RGBA.
- Palette images are expanded to colors. RGB becomes grayscale using
  `0.299 R + 0.587 G + 0.114 B`. Fully transparent pixels are excluded before
  cleaning; partial alpha values are treated as visible, without compositing.

Empty arrays, NaN/Infinity, complex/object arrays, unsupported shapes and
multi-frame images produce explicit errors. Export stacks/animations into
individual frames first. Channel-first NPY arrays must be converted to HWC;
axis meaning is not inferred, and shapes that happen to fit HWC are treated
as HWC. This tool cannot automatically identify a semantic CME region from
an arbitrary photograph or interpret a multiclass segmentation label map.

## Configuration and noise handling

`config.yaml` includes comments for every option. Missing options use defaults;
unknown keys and invalid values are rejected.

| Setting | Meaning |
| --- | --- |
| `input_dir`, `output_dir` | Recursive source and destination roots |
| `discovery.mask_directories` | Directory names whose supported files are masks |
| `discovery.filename_patterns` | Additional filename glob patterns |
| `discovery.extensions` | Supported extensions in preference order |
| `mask.foreground` | `white` for brighter foreground, `black` for darker foreground |
| `mask.threshold_method` | `auto`, `fixed`, or `nonzero` |
| `mask.threshold_value` | Fixed threshold in original intensity units |
| `cleanup.min_component_pixels` | Remove foreground components **smaller than** this size; 0 disables |
| `cleanup.max_hole_pixels` | Fill enclosed holes **at most** this size; 0 disables |
| `cleanup.fill_all_holes` | Fill every enclosed hole, overriding the size limit |
| `features.principal_axis` | Compute one PCA axis from the entire cleaned mask |
| `features.include_uncomputed` | Include explicit null-geometry `Apex` and `LeadingEdge` entries |
| `features.isotropy_relative_tolerance` | Treat variances as tied when `lambda1 - lambda2 <= tolerance * lambda1` |
| `output.save_masks` | Save thresholded and cleaned PNG/NPY files |
| `output.save_overlay` | Save a colored boundary preview |
| `cadence_minutes` | Acquisition cadence recorded as context in metadata |
| `continue_on_error` | Continue other inputs after a per-file error |

For `auto`, two distinct visible intensities use their midpoint, supporting
both 0/1 and 0/255 masks without manual scaling. More than two values use a
256-bin Otsu threshold. A constant image uses threshold zero: for white
foreground, all-zero is empty and constant-positive is full. For constant
nonbinary images this convention may not match your intent; use a fixed
threshold. `nonzero` uses threshold zero as well. For white foreground a pixel
passes when `intensity > threshold`; for black foreground it passes when
`intensity <= threshold`. Negative nonzero values do not pass the white
`nonzero` rule. Fully transparent images give an empty mask.

For a fixed threshold, use `0.5` for 0/1 data or, for example, `127.5` for
0/255 data. No resizing, intensity rescaling, smoothing or dilation is applied.

The defaults preserve all foreground components and holes. For optional noise
removal, an example is:

```yaml
cleanup:
  min_component_pixels: 5
  max_hole_pixels: 3
  fill_all_holes: false
```

This removes white components with 1–4 pixels, then fills enclosed black holes
with 1–3 pixels. Larger holes remain. Use these thresholds only when their
sizes are appropriate for your resolution: a real gap and segmentation noise
cannot be distinguished from their colors alone. Cleaning may also fill
enclosed transparent gaps if hole filling is enabled.

Foreground uses four-neighbor connectivity: diagonally touching pixels are
separate regions. Hole filling uses eight-neighbor background connectivity,
so a black region connected diagonally to the image exterior is not filled.
When a raster boundary touches itself at a corner, validity repair may split
its geometry into multiple polygons; coverage and area remain checked.

## Output files

For `sample_data/cme_irregular/masked_image/mask_0002.png`, the destination is:

```text
outputs/cme_irregular/masked_image/mask_0002/
├── metadata.json
├── polygons.json
├── thresholded_mask.png
├── thresholded_mask.npy
├── cleaned_mask.png
├── cleaned_mask.npy
└── boundary_overlay.png
```

The root `outputs/run_summary.json` records all successes, alternate files,
errors, unprocessed counts and effective settings. The console and per-mask
metadata report format, original Pillow mode, resolution, decoded array shape,
channels, dtype, decoded bits per channel, file size, intensity range, unique
value count/preview, transparency, threshold, changed-pixel counts, polygon
count, hole count, area and perimeter. Array statistics describe decoded pixels
(palette colors are expanded); decoded bit depth is not the compressed file's
storage bit depth. `mode` is null for NPY inputs.

PNG masks contain 0/255; NPY masks contain uint8 0/1. The overlay draws outer
boundaries in red and holes in cyan over the cleaned mask, with the PCA axis
in blue and its centroid in yellow when the axis is defined. Its dimensions are
`(width + 1, height + 1)` to show the far right/bottom pixel edges.

Repeated runs overwrite generated files at the same paths. They do not purge
old output directories or files from previous configurations/implementations;
use a fresh `output_dir` for a separate experiment. Treat the current
`run_summary.json` as the list of successful outputs for that run. Input files
are never modified. An output directory inside the input root is excluded from
discovery; an output directory equal to or containing the input root is rejected.
Any input error, or discovery of no masks, returns exit code 1; success returns 0.

## Polygon coordinates and holes

Coordinates use the **original image's pixel edges**. The origin is the top-left,
`x` increases rightward and `y` increases downward. Array pixel `[row, column]`
occupies `[column, column+1] × [row, row+1]`. A full width-by-height mask therefore
has area `width * height`, and coordinates may reach `x=width` or `y=height`.
No physical solar-radius calibration is implied.

`polygons.json` is a GeoJSON-shaped FeatureCollection in **image coordinates**,
not geographic GeoJSON in longitude/latitude. Do not import it as WGS84 data.
The existing filename is retained, but its collection now contains mixed
feature types. Every `PolygonFeature` contains a `Polygon` whose `coordinates` is:

```text
[
  [[x1, y1], [x2, y2], ..., [x1, y1]],  # exterior ring
  [[h1, k1], [h2, k2], ..., [h1, k1]],  # first hole, if present
  ...                                   # additional holes
]
```

The first coordinate is repeated at the end of every ring. For example,
`[[2, 3], [3, 3], [3, 4], [2, 4], [2, 3]]` represents one foreground pixel
at row 3, column 2. Holes subtract from the region; an island inside a hole is
another polygon. One exterior ring alone cannot describe all of these cases.
Straight boundary runs may omit redundant collinear points, but no tolerance
simplification changes the raster footprint.

Each polygon reports net area in pixel², perimeter including all hole boundaries
in pixels, bounds `[min_x, min_y, max_x, max_y]`, and an area-weighted centroid.
A centroid can lie outside a concave region or inside a hole. These are raster
footprint measurements; perimeter follows pixel stair steps.

The pipeline uses [Rasterio's shape extraction and rasterization](https://rasterio.readthedocs.io/en/stable/topics/features.html).
It checks every result by rasterizing the polygons back to the processed mask
and comparing every pixel, and by comparing total polygon area to foreground
pixel count. Shapely repairs invalid corner contacts when needed.

Read the boundary coordinates directly:

```python
import json
from pathlib import Path

path = Path("outputs/cme_irregular/masked_image/mask_0002/polygons.json")
collection = json.loads(path.read_text())
for feature in collection["features"]:
    if feature["properties"]["Type"] != "PolygonFeature":
        continue
    exterior = feature["geometry"]["coordinates"][0]
    holes = feature["geometry"]["coordinates"][1:]
    print("Closed exterior:", exterior)
    print("Closed hole rings:", holes)
```

## Principal axis computation

`principal_axis.py` implements the five PCA steps on the **cleaned mask**.
Every foreground pixel has equal weight, holes contribute no samples, and all
disconnected foreground regions participate in one mask-wide calculation.
This is area sampling through pixel centers, not PCA of boundary vertices.
No Sun location is required and no new dependency is needed.

1. Extract foreground coordinates: `p_i = (column_i + 0.5, row_i + 0.5)`.
2. Compute their centroid: `mu = sum(p_i) / N`.
3. Compute population covariance:
   `Sigma = centered.T @ centered / N`, where `centered = points - mu`.
4. Use `numpy.linalg.eigh(Sigma)` and order eigenvalues as
   `lambda1 >= lambda2`. The eigenvector of `lambda1` is the major direction.
5. Project `t_i = (p_i - mu) dot v1` and save the endpoints
   `mu + min(t_i) * v1` and `mu + max(t_i) * v1` as a `LineString`.

NumPy's [`eigh` documentation](https://numpy.org/doc/stable/reference/generated/numpy.linalg.eigh.html)
describes its symmetric-matrix decomposition and ascending eigenvalue order.
The code reverses that order and uses the corresponding major eigenvector.
Covariance divides by **N**, exactly as above, rather than the sample-covariance
normalization `N-1`. The reported covariance is that of point samples at pixel
centers; it does not add within-pixel variance for solid unit squares.

Example direct use after loading and thresholding a mask:

```python
from cme_spatiotemporal_event_tracking.principal_axis import compute_principal_axis

axis = compute_principal_axis(cleaned_mask)  # 2D bool or numeric 0/1 array
print(axis["properties"]["status"])
if axis["geometry"] is not None:
    start_xy, end_xy = axis["geometry"]["coordinates"]
    print(start_xy, end_xy)
```

The function returns ordinary JSON-serializable Python values. Its properties
include the foreground pixel count, centroid, 2x2 covariance matrix (x/y order),
eigenvalues `[major, minor]` in pixel², unit major/minor eigenvectors,
explained-variance fractions, projection minimum/maximum in pixels, axis length
in pixels and orientation in degrees. The PCA centroid equals the area-weighted
centroid of all exported polygons; individual polygon centroids can differ.

Orientation is measured from positive x toward positive image y, clockwise on
the image, in `[0, 180)` degrees: horizontal is 0, downward-right is 45 and
vertical is 90. Eigenvector sign is fixed to positive x, or positive y when
exactly vertical, to make endpoint ordering repeatable. It has **no physical
forward/backward meaning**. PCA does not determine which endpoint is an apex,
which boundary is leading, or the direction of motion.

The line passes through the centroid and spans the extreme **pixel-center
projections**. It is not extended to pixel edges or clipped to the CME polygon.
Its endpoints need not lie on the boundary or on foreground pixels; the line
can cross holes and empty space between components. The image preview can clip
coordinates beyond its canvas; JSON retains the computed coordinates. For a
horizontal run of seven pixel centers, the axis length is six pixels.

Masks without a meaningful unique direction retain an explicit PrincipalAxis
feature with `geometry: null`:

| `status` | Meaning |
| --- | --- |
| `computed` | A unique major axis was computed and stored as a LineString |
| `empty_mask` | No foreground pixels; centroid and covariance are also null |
| `insufficient_foreground` | One foreground pixel; centroid is available but variance is zero |
| `ambiguous_orientation` | Eigenvalues tie within the configured relative tolerance; centroid/covariance/eigenvalues remain available |
| `disabled` | `features.principal_axis` is false |

A square or another isotropic shape has no unique dominant direction; the code
does not draw an arbitrary horizontal or vertical line. These statuses are valid
processing outcomes, not batch errors. Almost equal eigenvalues can also make
orientation sensitive to small mask changes; inspect the reported variances.
Cleanup changes the sample points, so removing components or filling holes can
change covariance, orientation, centroid and endpoints. Set cleanup thresholds
to zero to compute PCA on the original thresholded foreground.

## Mixed FeatureCollection format

Each entry has `"type": "Feature"`. Its application-specific name is stored
in **`properties.Type`**, with the capital `T` used consistently. The geometry
keeps the usual `type` and `coordinates` fields:

| `properties.Type` | Geometry | Scope |
| --- | --- | --- |
| `PolygonFeature` | `Polygon` | One per polygon, retaining holes and existing measurements |
| `PrincipalAxis` | `LineString`, or null if unavailable | One for the complete cleaned mask |
| `Apex` | null (`not_computed`) | Reserved until an extraction rule is defined |
| `LeadingEdge` | null (`not_computed`) | Reserved until an extraction rule is defined |

Apex and LeadingEdge are explicit placeholders, not calculated results. Their
`reason` explains that no extraction method has been specified. Set
`features.include_uncomputed: false` to omit those two placeholders. A future
apex method could provide a `Point`, and a leading-edge method could provide a
line geometry, once their definitions are supplied. Do not infer them from the
arbitrary sign of a PCA eigenvector.

For illustration, a mask consisting of three horizontal foreground pixels at
row 0 and columns 0–2 has this structure (properties shortened for readability):

```json
{
  "type": "FeatureCollection",
  "coordinate_system": "image_pixel_edges",
  "origin": "top-left",
  "x_direction": "right",
  "y_direction": "down",
  "image_width": 3,
  "image_height": 1,
  "features": [
    {
      "type": "Feature",
      "properties": {"Type": "PolygonFeature", "polygon_id": 1},
      "geometry": {
        "type": "Polygon",
        "coordinates": [[[0, 0], [3, 0], [3, 1], [0, 1], [0, 0]]]
      }
    },
    {
      "type": "Feature",
      "properties": {
        "Type": "PrincipalAxis",
        "status": "computed",
        "centroid_xy": [1.5, 0.5],
        "eigenvalues": [0.6666666666666666, 0.0],
        "major_eigenvector_xy": [1.0, 0.0],
        "length_pixels": 2.0,
        "orientation_degrees": 0.0
      },
      "geometry": {"type": "LineString", "coordinates": [[0.5, 0.5], [2.5, 0.5]]}
    },
    {
      "type": "Feature",
      "properties": {"Type": "Apex", "status": "not_computed"},
      "geometry": null
    },
    {
      "type": "Feature",
      "properties": {"Type": "LeadingEdge", "status": "not_computed"},
      "geometry": null
    }
  ]
}
```

Consumers of earlier polygon-only files must now filter by `properties.Type`
or by a non-null `geometry.type`. Polygon counts, area, perimeter, hole counts
and raster round-trip verification still use **only the polygon features**.
Metadata and run summaries additionally report `principal_axis_status`.
The current run updates `polygons.json`; any older `polygons.geojson` file is
not updated and should not be used as the result of this pipeline.

## Code map and validation

| File | Responsibility |
| --- | --- |
| `main.py` | Root entry point |
| `config.yaml` | User-editable processing settings |
| `src/cme_spatiotemporal_event_tracking/cli.py` | Command-line parsing and exit code |
| `src/cme_spatiotemporal_event_tracking/config.py` | Defaults and configuration validation |
| `src/cme_spatiotemporal_event_tracking/mask_io.py` | Recursive discovery, image loading and metadata |
| `src/cme_spatiotemporal_event_tracking/geometry.py` | Thresholding, cleanup and polygon extraction |
| `src/cme_spatiotemporal_event_tracking/principal_axis.py` | Pixel-center PCA, projections and degeneracy handling |
| `src/cme_spatiotemporal_event_tracking/spatial_features.py` | Assemble polygon, principal-axis and future features |
| `src/cme_spatiotemporal_event_tracking/pipeline.py` | Processing loop, reporting and output writing |
| `tests/test_pipeline.py` | Topology, format handling and end-to-end checks |
| `tests/test_principal_axis.py` | Analytical PCA cases, mixed features, configuration and output integration |

The implementation uses ordinary functions and dictionaries. Processing keeps
one image in memory at a time; extremely large, highly fragmented masks may
require substantial memory and produce large polygon files.

Run the tests with the standard-library test runner:

```bash
python -m unittest discover -s tests -v
```

Checks cover holes and islands, single pixels, image borders, empty/full masks,
diagonal connectivity, varied randomized topologies, selective cleaning,
threshold units, palette and alpha handling, invalid arrays, duplicate discovery,
folder mirroring and continued processing after a bad input. PCA checks cover
analytical population covariance, horizontal/vertical/diagonal orientations,
projection endpoints, holes, disconnected regions, cleanup, empty/single-pixel/
isotropic inputs, mixed feature output and polygon-only aggregate measurements.

This project extracts spatial features per frame. The 15-minute cadence is
recorded as metadata only. It does not infer timestamps, associate events across
frames, sort by radial distance, estimate velocities, or convert pixel positions
to solar radii. Those steps require additional observation metadata/calibration.
