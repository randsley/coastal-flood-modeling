"""Run a scenario file from start to finish."""

from pathlib import Path

from .config import load_config
from .output import save_depth_geotiff, save_flood_geotiff, save_html_map
from .simulation import run_simulation_on_vrt
from .tiling import create_index_map, create_tiles, merge_tiles_to_vrt, process_tiles


def run_config(path, output=None):
    """
    Run a scenario file and write its outputs.

    A single region gives flood.tif, depth.tif and flood.html. With a [tiles]
    table, each tile gives tile_NNN.tif, tile_NNN_depth.tif and tile_NNN.html,
    plus tile_index.html and the mosaics merged.vrt and merged_depth.vrt. The
    depth files are left out when the file sets depth = false.

    Parameters
    ----------
    path : str or Path
        TOML scenario file; see `load_config`.
    output : str or Path, optional
        Output directory, overriding the one in the file.

    Returns
    -------
    dict
        The metadata of a single region, or the totals of a tiled run.
    """
    config = load_config(path)
    output = config.output if output is None else Path(output)
    if not config.dem.is_file():
        raise FileNotFoundError(
            f"DEM not found: {config.dem}. Build it with `coastal-flood build-vrt`.")
    output.mkdir(parents=True, exist_ok=True)

    levels = (config.tide_zh, config.surge, config.slr)
    options = dict(
        datum_offset=config.datum_offset,
        baseline_tide_zh=config.baseline_tide_zh,
        baseline_surge=config.baseline_surge,
        baseline_slr=config.baseline_slr,
        water_mask_path=config.water_mask,
        water_polygon_is_land=config.water_mask_is_land,
        downsample=config.downsample,
    )

    if config.tile_size is None:
        result = run_simulation_on_vrt(
            config.dem, *levels, config.bounds, return_depth=config.depth,
            **options)
        if config.depth:
            mask, depth, transform, metadata = result
        else:
            (mask, transform, metadata), depth = result, None
        save_flood_geotiff(mask, transform, metadata, output / "flood.tif")
        if depth is not None:
            save_depth_geotiff(depth, transform, metadata, output / "depth.tif")
        if config.html_maps:
            save_html_map(mask, metadata, output / "flood.html", depth=depth)
        return metadata

    tiles = create_tiles(config.bounds, config.tile_size, overlap=config.overlap)
    create_index_map(tiles, output / "tile_index.html")
    results, totals = process_tiles(
        config.dem, tiles, *levels, output_dir=output,
        save_individual_maps=config.html_maps,
        global_seed_downsample=config.global_seed_downsample,
        depth=config.depth, **options)
    if totals["tiles_failed"]:
        raise RuntimeError(f"{totals['tiles_failed']} of {len(tiles)} tiles "
                           "failed; the totals are incomplete")
    merge_tiles_to_vrt([output / f"tile_{tile.index:03d}.tif" for tile in tiles],
                       output / "merged.vrt")
    if config.depth:
        merge_tiles_to_vrt(
            [output / f"tile_{tile.index:03d}_depth.tif" for tile in tiles],
            output / "merged_depth.vrt")
    return totals
