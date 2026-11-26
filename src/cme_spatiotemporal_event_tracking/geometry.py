"""Threshold masks, optionally clean noise, and vectorize exact pixel footprints."""

import numpy as np
from rasterio.features import rasterize, shapes
from scipy import ndimage
from shapely import make_valid
from shapely.geometry import mapping, shape
from shapely.geometry.polygon import orient


def threshold_mask(gray, visible, settings):
    """Apply a global threshold in input units; transparent pixels stay background."""
    values = gray[visible]
    method = settings["threshold_method"]
    threshold = None
    if not values.size:
        return np.zeros(gray.shape, dtype=bool), {"method": method, "value": None}
    unique = np.unique(values)
    if method == "fixed":
        threshold = settings["threshold_value"]
    elif method == "nonzero":
        threshold = 0.0
    elif unique.size == 1:
        # Constant 0 is background for white masks; a constant positive value is
        # foreground. This also handles empty and full binary images explicitly.
        threshold = 0.0
    elif unique.size == 2:
        threshold = float(unique[0] / 2 + unique[1] / 2)
    else:
        # Otsu maximizes between-class variance. Work on a normalized histogram
        # to support floats and high-bit-depth images without uint8 truncation.
        low, high = float(unique[0]), float(unique[-1])
        scaled = (values - low) / (high - low)
        hist, edges = np.histogram(scaled, bins=256, range=(0, 1))
        centers = (edges[:-1] + edges[1:]) / 2
        probability = hist / hist.sum()
        weight = np.cumsum(probability)
        moment = np.cumsum(probability * centers)
        denominator = weight * (1 - weight)
        variance = np.full(256, -1.0)
        valid = denominator > 0
        variance[valid] = (moment[-1] * weight[valid] - moment[valid]) ** 2 / denominator[valid]
        threshold = low + float(edges[int(np.argmax(variance)) + 1]) * (high - low)
    binary = gray > threshold
    if settings["foreground"] == "black":
        binary = ~binary
    return binary & visible, {"method": method, "value": threshold, "foreground": settings["foreground"]}


def clean_mask(binary, settings):
    """Remove small white components first, then fill selected enclosed black holes.

    Four-neighbor foreground connectivity keeps diagonal pixels as distinct
    regions. Complementary eight-neighbor background connectivity prevents a
    diagonal opening to the exterior from being mistaken for an enclosed hole.
    """
    cleaned = binary.copy()
    minimum = settings["min_component_pixels"]
    if minimum > 0:
        labels, _ = ndimage.label(cleaned)  # Default: four neighbors in 2D.
        counts = np.bincount(labels.ravel())
        keep = counts >= minimum
        keep[0] = False
        cleaned = keep[labels]
    if settings["fill_all_holes"] or settings["max_hole_pixels"] > 0:
        background = np.ones((3, 3), dtype=bool)
        holes = ndimage.binary_fill_holes(cleaned, structure=background) & ~cleaned
        if settings["fill_all_holes"]:
            cleaned |= holes
        else:
            labels, _ = ndimage.label(holes, structure=background)
            counts = np.bincount(labels.ravel())
            fill = counts <= settings["max_hole_pixels"]
            fill[0] = False
            cleaned |= fill[labels]
    return cleaned


def polygon_parts(geometry):
    """Yield polygonal parts if a touching boundary required validity repair."""
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from polygon_parts(part)


def vectorize_mask(binary):
    """Return closed polygon rings in (x=column, y=row) pixel-edge coordinates.

    A pixel at [row, col] occupies [col,col+1] x [row,row+1]. Consequently
    polygon area equals the foreground pixel count, even for one-pixel regions.
    The geometry is never smoothed or simplified across a pixel corner.
    """
    features = []
    for geometry, _ in shapes(binary.astype(np.uint8), mask=binary, connectivity=4):
        polygon = shape(geometry)
        if not polygon.is_valid:
            polygon = make_valid(polygon)
        for part in polygon_parts(polygon):
            part = orient(part, sign=1.0)
            features.append({
                "type": "Feature",
                "properties": {"Type": "PolygonFeature", "polygon_id": len(features) + 1,
                               "area_pixels_squared": part.area,
                               "perimeter_pixels": part.length, "hole_count": len(part.interiors),
                               "bounds_xyxy": list(part.bounds),
                               "centroid_xy": [part.centroid.x, part.centroid.y]},
                "geometry": mapping(part),
            })
    # This inexpensive round trip checks that holes, border pixels and validity
    # repairs have not changed the mask represented by the saved vectors.
    restored = np.zeros(binary.shape, dtype=np.uint8)
    if features:
        restored = rasterize([(feature["geometry"], 1) for feature in features],
                             out_shape=binary.shape, fill=0, dtype="uint8")
    if not np.array_equal(restored.astype(bool), binary):
        raise ValueError("Polygon rasterization did not reproduce the processed mask")
    area = sum(feature["properties"]["area_pixels_squared"] for feature in features)
    if not np.isclose(area, int(binary.sum()), rtol=0, atol=1e-8):
        raise ValueError("Polygon area does not match the foreground pixel count")
    return {"type": "FeatureCollection", "coordinate_system": "image_pixel_edges",
            "origin": "top-left", "x_direction": "right", "y_direction": "down",
            "image_width": binary.shape[1], "image_height": binary.shape[0], "features": features}
