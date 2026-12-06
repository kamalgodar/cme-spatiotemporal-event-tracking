"""Write the independent Stage-3 products for a single spacecraft."""

from .height_time_io import write_height_time_tables


def write_spacecraft_profiles(root, folder, inventory, all_pas, five_pas, settings):
    """Save aggregates beside observation directories, never inside a mask case.

    Inputs are already restricted to one spacecraft by the pipeline. Instruments
    and events retain separate series within that spacecraft's plots and tables.
    """
    destination = root / folder
    destination.mkdir(parents=True, exist_ok=True)
    outputs = write_height_time_tables(destination, inventory, all_pas, five_pas, settings)
    if settings["save_plots"]:
        from .height_time_plotting import plot_height_time
        for name, table, five in [("height_time_all_pas.png", all_pas, False),
                                  ("height_time_5deg_pas.png", five_pas, True)]:
            plot_height_time(table, inventory, destination / name, settings, five_degrees=five)
            outputs.append(name)
    return {
        "spacecraft": inventory.iloc[0]["spacecraft"], "output_folder": folder,
        "observation_count": len(inventory), "series_count": int(inventory["series_id"].nunique()),
        "all_pa_sample_count": len(all_pas), "five_degree_sample_count": len(five_pas),
        "fov_limited_sample_count": int(all_pas["endpoint_on_fov_boundary"].sum()),
        "height_unit": settings["height_unit"],
        "outputs": [str((destination / name).relative_to(root)) for name in outputs],
    }
