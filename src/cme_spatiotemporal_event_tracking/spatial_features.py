"""Assemble independently computed spatial features in one FeatureCollection."""

from .geometry import vectorize_mask
from .principal_axis import compute_principal_axis
from .apex import compute_apex
from .leading_edge import compute_leading_edge


def uncomputed_feature(name, reason, status="not_computed"):
    """Represent an unavailable feature explicitly without invented coordinates."""
    return {"type": "Feature", "properties": {"Type": name, "status": status, "reason": reason},
            "geometry": None}


def extract_spatial_features(binary, settings):
    """Keep every polygon and append mask-wide features as sibling entries.

    Feature.type remains 'Feature'; properties.Type carries the application
    label. geometry.type describes the actual shape (Polygon or LineString).
    Future feature algorithms can be implemented in their own modules and
    called here without changing mask loading or polygon computation.
    """
    collection = vectorize_mask(binary)
    if settings["principal_axis"]:
        axis = compute_principal_axis(binary, settings["isotropy_relative_tolerance"])
    else:
        axis = uncomputed_feature("PrincipalAxis", "Disabled in configuration.", status="disabled")
    collection["features"].append(axis)
    collection["features"].append(compute_apex(binary, settings.get("apex")))
    # Reuse PolygonFeature geometries; the ray caster ignores other feature types.
    # The legacy include_uncomputed setting no longer controls any placeholder.
    collection["features"].append(compute_leading_edge(
        collection, settings.get("leading_edge"), settings.get("apex")))
    return collection
