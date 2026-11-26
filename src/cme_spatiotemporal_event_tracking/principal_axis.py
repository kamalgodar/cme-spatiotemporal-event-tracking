"""Compute a CME's principal axis from equally weighted foreground pixel centers.

This module needs only NumPy. It has no dependence on the Sun's position,
polygon boundary sampling, or file I/O. All coordinates use x=column+0.5 and
y=row+0.5, consistent with polygons expressed in Rasterio pixel-edge units.
"""

import numpy as np


def compute_principal_axis(binary, isotropy_relative_tolerance=1e-9):
    """Return a PrincipalAxis feature for the entire cleaned foreground mask.

    A valid axis is a LineString between the minimum and maximum projections
    of pixel centers onto the major eigenvector through their centroid. This
    line is not clipped to the polygon, and its endpoints need not be pixels
    or lie on the polygon boundary. Disconnected regions share one global PCA.

    Empty, single-pixel, and isotropic masks have no unique dominant direction;
    return geometry=None with an explicit status instead of inventing a line.
    """
    binary = np.asarray(binary)
    if binary.ndim != 2 or binary.dtype.kind not in "buif" or not np.isin(binary, [0, 1]).all():
        raise ValueError("PCA expects a 2D boolean or 0/1 mask after thresholding/cleanup")
    if (isinstance(isotropy_relative_tolerance, bool)
            or not np.isfinite(isotropy_relative_tolerance)
            or not 0 <= isotropy_relative_tolerance < 1):
        raise ValueError("isotropy_relative_tolerance must be finite and in [0, 1)")

    # Step 1: np.nonzero returns (rows, columns); reverse that order for (x, y).
    # Adding 0.5 samples the center of each unit-square foreground pixel.
    rows, columns = np.nonzero(binary)
    points = np.column_stack((columns, rows)).astype(np.float64) + 0.5
    count = len(points)
    properties = {
        "Type": "PrincipalAxis", "method": "PCA", "scope": "all_cleaned_foreground",
        "sample_coordinates": "pixel_centers", "foreground_pixel_count": count,
        "covariance_normalization": "1/N",
        "isotropy_relative_tolerance": float(isotropy_relative_tolerance),
        "status": "empty_mask", "centroid_xy": None, "covariance_matrix": None,
        "eigenvalues": None, "major_eigenvector_xy": None, "minor_eigenvector_xy": None,
        "explained_variance_ratio": None, "projection_range_pixels": None,
        "length_pixels": None, "orientation_degrees": None,
    }
    feature = {"type": "Feature", "properties": properties, "geometry": None}
    if count == 0:
        properties["reason"] = "No foreground pixel centers are available."
        return feature

    # Steps 2 and 3: population covariance (divide by N, not N-1). In
    # particular, do not use np.cov's default sample-covariance normalization.
    centroid = points.mean(axis=0)
    centered = points - centroid
    covariance = centered.T @ centered / count
    properties.update(centroid_xy=centroid.tolist(), covariance_matrix=covariance.tolist())

    # Step 4: eigh is for real symmetric matrices. It returns ascending
    # eigenvalues, so reverse them to store [major variance, minor variance].
    eigenvalues, eigenvectors = np.linalg.eigh(covariance)
    eigenvalues = np.maximum(eigenvalues[::-1], 0.0)  # Remove negative roundoff.
    properties["eigenvalues"] = eigenvalues.tolist()
    if count == 1:
        properties.update(status="insufficient_foreground", reason="One pixel has zero spatial variance.")
        return feature
    total_variance = float(eigenvalues.sum())
    properties["explained_variance_ratio"] = (eigenvalues / total_variance).tolist()
    if eigenvalues[0] - eigenvalues[1] <= isotropy_relative_tolerance * eigenvalues[0]:
        properties.update(status="ambiguous_orientation",
                          reason="The two variances are equal within tolerance; no unique major axis exists.")
        return feature

    major = eigenvectors[:, -1].copy()
    # Eigenvectors v and -v describe the same axis. Choose a repeatable sign:
    # positive x, or positive y for an exactly vertical vector. This choice
    # specifies endpoint ordering only; it does not indicate CME motion.
    if major[0] < 0 or (major[0] == 0 and major[1] < 0):
        major *= -1
    minor = np.array([-major[1], major[0]])

    # Step 5: project every centered foreground pixel, then map the extreme
    # scalar projections back onto the line through the centroid.
    projections = centered @ major
    minimum, maximum = float(projections.min()), float(projections.max())
    start = centroid + minimum * major
    end = centroid + maximum * major
    properties.update(
        status="computed", major_eigenvector_xy=major.tolist(), minor_eigenvector_xy=minor.tolist(),
        projection_range_pixels=[minimum, maximum], length_pixels=maximum - minimum,
        # Image y points downward, so angles increase clockwise on the image.
        # Modulo 180 expresses an undirected orientation, not a travel bearing.
        orientation_degrees=float(np.degrees(np.arctan2(major[1], major[0])) % 180),
    )
    feature["geometry"] = {"type": "LineString", "coordinates": [start.tolist(), end.tolist()]}
    return feature
