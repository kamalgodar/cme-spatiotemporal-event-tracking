"""Process one saved polygon file into Stage-2 PA tables and diagnostic plots."""

from .pa_io import dataframe_records, load_polygons, resolve_observation, write_pa_tables
from ..position_angle import compute_pa_heights


def process_polygon_file(path, config):
    """Write each mask's Stage-2 artifacts beside its existing polygons.json."""
    polygon, width, height, collection = load_polygons(path)
    settings = config["stage2"]
    observation = resolve_observation(collection, settings["solar_center_xy"])
    results = compute_pa_heights(
        polygon, observation["solar_center_xy"], width, height,
        pa_step=settings["pa_step_degrees"], solar_radius_px=settings["solar_radius_pixels"],
        fov_margin_pixels=observation["fov_margin_pixels"],
        outer_fov_radius_pixels=observation["outer_fov_radius_pixels"],
    )
    valid = results.loc[results["intersects_cme"]]
    maximum = None if valid.empty else dataframe_records(valid.loc[[valid["max_height_px"].idxmax()]])[0]
    statuses = observation["stage1_front_statuses"].values()
    if "front_not_visible" in statuses:
        visibility_note = "Stage 1 marks the front invisible: heights describe visible foreground only."
    elif "possible_fov_clipping" in statuses or results["endpoint_on_fov_boundary"].any():
        visibility_note = "Possible FOV clipping: visible radii do not recover the missing front."
    else:
        visibility_note = "Visible foreground radii; absence of detected clipping does not prove front completeness."
    relative = str(path.relative_to(config["output_dir"]))
    metadata = {
        "stage": 2, "source_polygons": relative, "coordinate_system": "image_pixel_edges",
        "image_width": width, "image_height": height,
        "pa_convention": "north/up=0, east/left=90, south/down=180, west/right=270; degrees",
        "orientation_assumption": "north-up/east-left image; no WCS or spacecraft-roll correction",
        "height_definition": "maximum visible foreground distance from the solar center, not above the solar surface",
        "pa_step_degrees": settings["pa_step_degrees"], "solar_radius_pixels": settings["solar_radius_pixels"],
        **observation,
        "sampled_pa_count": len(results), "intersecting_pa_count": len(valid),
        "fov_limited_pa_count": int(results["endpoint_on_fov_boundary"].sum()),
        "maximum_sample": maximum, "visibility_note": visibility_note,
    }
    if settings["save_plots"]:
        # Lazy import keeps a table-only Stage-2 run independent of plotting.
        from .pa_plotting import plot_results
        plot_results(polygon, results, observation["solar_center_xy"], width, height, path.parent,
                     ray_stride=settings["plot_ray_stride"], dpi=settings["plot_dpi"],
                     solar_radius_px=settings["solar_radius_pixels"], visibility_note=visibility_note)
    write_pa_tables(path.parent, results, metadata)
    print(f"Stage 2: {relative}: {len(valid)}/{len(results)} PAs intersect; "
          f"{metadata['fov_limited_pa_count']} FOV-limited endpoints")
    if maximum is not None:
        print(f"  Maximum sampled visible radius: {maximum['max_height_px']:.3f} px "
              f"at PA {maximum['pa_deg']:.3f}°")
    return {"source_polygons": relative, "output_dir": str(path.parent),
            "sampled_pa_count": len(results), "intersecting_pa_count": len(valid),
            "fov_limited_pa_count": metadata["fov_limited_pa_count"], "maximum_sample": maximum}
