# CME Spatiotemporal Event Tracking and Kinematic Analysis

A Python-based framework for extracting spatial features, analyzing temporal evolution, and estimating projected radial velocities of Coronal Mass Ejections (CMEs) from binary segmentation masks.

## Overview

Coronal Mass Ejections are large eruptions of plasma and magnetic fields from the Sun. Coronagraph observations capture two-dimensional projections of these three-dimensional structures. The same CME can appear differently when observed from different spacecraft.

This project transforms binary CME segmentation masks into vector polygon representations and extracts spatial, morphological, and temporal information. It measures the radial height of a CME at multiple position angles across consecutive observations and uses height–time profiles to estimate its projected radial velocity.

The framework provides an intermediate step between automated 2D CME segmentation and future multi-spacecraft 3D CME reconstruction.

## Code Setup

### 1. Clone the repository
```bash
git clone https://github.com/kamalgodar/cme-spatiotemporal-event-tracking.git
cd cme-spatiotemporal-event-tracking
```

### 2. Install uv
If `uv` is not already installed, install it using the following command on Linux or macOS:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Verify the installation:
```bash
uv --version
```

### 3. Create the virtual environment and install dependencies

Run the following command from the repository root:
```bash
uv sync
```

This creates the `.venv` virtual environment if needed and installs the project dependencies.

### 4. Activate the Python environment
```bash
source .venv/bin/activate
```

### 5. Configure input and output directories

Update the project configuration file before running the scripts:

- **Input directory:** Set the path to the CME input data, including binary masks and associated metadata as required by the workflow.
- **Output directory:** Set the path where the generated results and visualizations should be saved.

The input and output paths are managed through the configuration file rather than command-line arguments.

### 6. Generate synthetic metadata
```bash
python scripts/generate_synthetic_metadata.py
```
You can skip this step if your data_sample already has metadata.json file in it.
This generates the synthetic metadata in the same folder that is mentioned in the config file's input data directory.

### 7. Run the main processing pipeline
```bash
python main.py
```
This runs the main CME processing workflow for spatial feature extraction, temporal analysis, and projected velocity estimation.

### 8. Generate animations
After running the main pipeline, generate animations to visualize CME propagation and tracking over time:
```bash
python generate_animations.py
```


## Project Objectives

- Organize CME masks and their observation information using mask-centric metadata.
- Convert raster-based masks into vector polygon geometries.
- Extract spatial and morphological features from segmented CME regions.
- Generate height–time profiles at multiple position angles to analyze CME propagation.
- Estimate projected radial velocities while accounting for field-of-view (FOV) limitations.
- Compare spatial and kinematic measurements from different spacecraft viewing directions.

## Processing Workflow

```mermaid
flowchart TD
    A[Synthetic CME masks: STEREO-A and STEREO-B] --> C[Input binary masks]
    B[Real CME masks: STEREO-A COR2] --> C
    C --> D[Raster-to-vector polygon conversion]
    C --> M[Mask-centric metadata preparation]
    D --> E[Spatial feature extraction and FOV checks]
    M --> E
    M --> F[Position angle and radial height measurements]
    E --> F
    F --> G[Height-time matrix generation]
    G --> H[Filter missing and FOV-limited measurements]
    H --> I[Linear regression at each position angle]
    I --> J[Projected velocity estimates and statistics]
    E --> K[Results and visualizations]
    G --> K
    J --> K
```

## Dataset

The project uses two sources of binary CME masks.

### Synthetic CME masks

A 3D cone-based CME simulator generates projected images from virtual STEREO-A and STEREO-B viewing positions. The images are converted into binary masks with a resolution of 256 × 256 pixels.

The proof-of-concept experiment uses the following simulation parameters:

| Parameter | Value |
| --- | --- |
| Latitude | 10° |
| Longitude | −30° |
| Angular width | 45° |
| Radial distance | 1–30 solar radii |
| Observation cadence | 15 minutes |
| Mask resolution | 256 × 256 pixels |

### Real CME masks

Real masks are obtained from STEREO-A COR2 coronagraph observations recorded on December 10, 2010. The source FITS images are preprocessed and converted into running-difference images before being passed to a CME segmentation model.

The current analysis framework uses the resulting masks as input; training a new segmentation model is not its main focus. Real masks are used to demonstrate spatial feature extraction on irregular CME regions.

## Key Features

### Mask-centric metadata

Each binary mask is associated with a JSON metadata record containing:

- **Identification and observation:** Mask ID, observation ID, spacecraft, instrument, file path, and UTC timestamp.
- **Mask information:** Image dimensions, foreground/background values, and CME detection status.
- **Running-difference information:** Reference observation, time interval, and preprocessing information, when applicable.
- **Imaging geometry:** Spacecraft position in Heliographic Stonyhurst (HGS) coordinates, camera orientation, field of view, projected solar center, and occulter geometry.

The proof-of-concept metadata is generated synthetically. The structure is designed to support calibrated spacecraft metadata in future experiments.

### Polygon conversion and spatial feature extraction

Binary masks are converted into vector polygon geometries, preserving exterior boundaries and interior holes. The following features are extracted:

| Feature | Description |
| --- | --- |
| Polygon boundary | Vector representation of the segmented region |
| Bounding box | Minimum and maximum image coordinates |
| Area | Foreground region area in square pixels |
| Perimeter | Total length of exterior and interior boundaries |
| Centroid | Geometric center of the segmented region |
| Hole count | Number of interior holes |
| Principal axis | Dominant geometric orientation estimated using PCA |
| Leading edge | Outermost radial boundary obtained through ray casting |
| Apex | Farthest visible exterior boundary point from the solar center |

Small disconnected components are filtered during leading-edge and apex extraction. FOV checks identify potentially clipped fronts. The principal axis describes geometric orientation, not necessarily the direction of physical propagation.

### Position angle and radial height analysis

Position angles (PAs) are sampled at 1° intervals from 0° to 359°. Each radial ray starts at the projected solar center and intersects the CME polygon.

The farthest intersection along each ray determines the radial height at that position angle:

$$
h(\theta,t)=\max_{(x,y)\in I_{\theta,t}}\sqrt{(x-c_x)^2+(y-c_y)^2}
$$

Here, $I_{\theta,t}$ is the set of ray–polygon intersection points and $(c_x,c_y)$ is the solar center. Position angles without an intersection are recorded as missing measurements.

### Height–time profile generation

Radial heights from consecutive observations are organized into a height–time matrix:

- Rows represent observation timestamps.
- Columns represent position angles.
- Entries represent maximum radial heights in pixels.
- Missing intersections are represented by `NaN`.

The resulting profiles describe the outward movement of the visible CME front at different position angles.

### Projected velocity estimation

Ordinary Least Squares (OLS) linear regression is applied independently to each valid height–time profile:

$$
h_{\theta}(t)=h_{0,\theta}+v_{\theta}t
$$

The fitted slope, $v_{\theta}$, represents the average projected radial velocity in pixels per minute. Missing and FOV-limited measurements are excluded. By default, at least three valid observations are required for fitting.

The analysis reports individual PA velocities, minimum, maximum, mean, median, central PA velocity when available, coefficient of determination ($R^2$), and slope standard error. Conversion to physical units is possible when suitable spatial calibration is available.

## Results

Spatial feature extraction was demonstrated using both synthetic and real CME masks. Temporal and kinematic analysis was performed on a single synthetic event from two viewing directions.

| Measurement | STEREO-A | STEREO-B |
| --- | ---: | ---: |
| Valid PA velocity estimates | 52 | 78 |
| Maximum velocity (pixels/min) | 0.5866 | 0.5252 |
| PA of maximum velocity | 79° | 287° |
| Central PA | 79° | 285° |
| Central PA velocity (pixels/min) | 0.5866 | 0.5220 |
| Mean velocity (pixels/min) | 0.4811 | 0.4360 |
| Median velocity (pixels/min) | 0.5440 | 0.4806 |

The experiments show that:

- Spatial features can be extracted from regular and irregular segmented regions.
- Different spacecraft viewing directions produce different projected shapes, angular extents, radial heights, and velocities for the same CME.
- Central position angles tend to have higher projected velocities than the outer edges in the simulated event.
- FOV clipping can limit reliable height and velocity measurements.

These are projected measurements, not the actual 3D propagation velocities. The results demonstrate feasibility rather than quantitatively validated tracking accuracy.

## Data Outputs

| Output | Representation |
| --- | --- |
| Binary masks | Raster images |
| Observation and imaging metadata | JSON |
| Polygon geometries and extracted features | GeoJSON-style JSON |
| Position angle and radial height measurements | CSV |
| Height–time profiles | Tabular data and plots |
| Projected velocities and regression statistics | Numerical results and plots |
| Spatial feature overlays | Visualizations |

## Technologies Used

- **Python** — data processing and analysis
- **NumPy** — numerical calculations, PCA, and linear regression
- **SciPy** — connected-component analysis and noise filtering
- **Shapely** — polygon geometry, spatial features, and ray intersections
- **Pandas** — tabular data processing and CSV exports
- **Matplotlib** — spatial and temporal visualization
- **JSON / GeoJSON** — metadata and vector geometry representation

## Getting Started

The core analysis requires Python and the scientific Python libraries listed above. A basic environment can be prepared with:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install numpy scipy shapely pandas matplotlib
```

On Windows PowerShell, activate the environment using `.venv\Scripts\Activate.ps1` instead.

These are the core dependencies described by the project methodology, not a complete or pinned dependency list. Install any additional dependencies required by the simulator, mask preparation, or repository configuration.

To use the analysis workflow:

1. Prepare binary CME masks and corresponding metadata records.
2. Convert the masks into vector polygon geometries.
3. Extract spatial features and identify possible FOV clipping.
4. Compute radial heights at individual position angles for each observation.
5. Organize measurements by timestamp and spacecraft into height–time profiles.
6. Fit valid profiles to estimate projected velocities and generate visualizations.

## Current Limitations

- Temporal and kinematic evaluation is limited to a single synthetic CME event.
- Feature quality depends on the accuracy of the input segmentation masks.
- Measurements are affected by projection effects and instrument FOV limitations.
- Linear regression estimates average velocity and does not explicitly model acceleration.
- The current workflow assumes that the input observation sequence belongs to a known CME event.
- Quantitative validation against reference measurements and existing CME catalogs is still required.

## Future Work

- **Multi-PA height–time analysis:** Analyze radial height differences across consecutive timestamps and neighboring position angles to identify coherent outward-moving structures and estimate changes in velocity.
- **Event-based CME separation:** Combine height–time profiles, polygon overlap, angular extent, centroid, leading edge, and apex information to distinguish multiple events and maintain persistent event identities. Retain instance-specific radial measurements when events overlap.
- **Cross-spacecraft event association:** Match observations of the same physical CME using temporal information, propagation trends, and spacecraft viewing geometry.
- **Event-centric storage and retrieval:** Extend the mask-centric metadata structure into an HDF5-based organization for event histories and temporally aligned multi-view observations.
- **3D CME reconstruction:** Integrate matched masks and calibrated imaging geometry with a geometric reconstruction model to estimate heliographic longitude, latitude, angular width, and radial distance over time.
- **Large-scale validation:** Evaluate spatial features, tracking, and velocity measurements on a larger collection of synthetic and real events.

Event separation, automated cross-spacecraft association, HDF5 storage, and 3D reconstruction are planned extensions rather than completed components of the current framework.
