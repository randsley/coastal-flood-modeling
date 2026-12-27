"""Run a scenario file from start to finish."""

from pathlib import Path

from .access import (
    assess_access,
    print_access_summary,
    save_access_gpkg,
    save_section_access_table,
    save_site_table,
)
from .config import load_config
from .critical import (
    check_window,
    critical_level_on_vrt,
    process_critical_tiles,
    save_critical_geotiff,
)
from .exposure import (
    assess_buildings,
    print_exposure_summary,
    save_buildings_gpkg,
    save_class_table,
)
from .impact import save_impact_map
from .output import save_depth_geotiff, save_flood_geotiff, save_html_map
from .report import save_report
from .sections import assess_sections, print_section_summary, save_section_table
from .simulation import compute_thresholds, run_simulation_on_vrt
from .tiling import create_index_map, create_tiles, merge_tiles_to_vrt, process_tiles


def run_config(path, output=None):
    """
    Run a scenario file and write its outputs.

    A single region gives flood.tif, depth.tif and flood.html. With a [tiles]
    table, each tile gives tile_NNN.tif, tile_NNN_depth.tif and tile_NNN.html,
    plus tile_index.html and the mosaics merged.vrt and merged_depth.vrt. The
    depth files are left out when the file sets depth = false. With an
    [exposure] table, buildings.gpkg and buildings_by_class.csv follow, and the
    returned dict gains an "exposure" summary; if the table names a census
    layer, sections.csv too, and a "sections" summary. An [access] table adds
    access.gpkg, sites.csv and, with a census, sections_access.csv, and an
    "access" summary. Unless the file sets html_maps = false, impact_map.html
    shows all of it, and report.html sums it up on a page in each language of
    the region.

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
    if config.critical_level and config.tile_size is None:
        check_window(config.dem, config.bounds, config.downsample)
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
        sources=config.sources,
        level_points=config.level_points,
        baseline_points=config.baseline_points,
        region=config.region,
    )
    # The scenario's level, that of its reference point if it has points.
    level_zh = config.tide_zh + config.surge + config.slr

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
        if config.critical_level:
            level, nodata_mask, transform, crs = critical_level_on_vrt(
                config.dem, config.bounds, config.downsample,
                config.level_points, level_zh)
            save_critical_geotiff(level, nodata_mask, transform, crs,
                                  output / "critical_level.tif",
                                  config.critical_level_max, config.region)
        _exposure(config, output / "depth.tif", output / "flood.tif", output, metadata)
        return metadata

    tiles = create_tiles(config.bounds, config.tile_size, overlap=config.overlap)
    create_index_map(tiles, output / "tile_index.html")
    results, totals = process_tiles(
        config.dem, tiles, *levels, output_dir=output,
        save_individual_maps=config.html_maps,
        depth=config.depth, **options)
    if totals["tiles_failed"]:
        raise RuntimeError(f"{totals['tiles_failed']} of {len(tiles)} tiles "
                           "failed; the totals are incomplete")
    merge_tiles_to_vrt([output / f"tile_{tile.index:03d}.tif" for tile in tiles],
                       output / "merged.vrt")
    if config.critical_level:
        critical = process_critical_tiles(
            config.dem, tiles, output, config.downsample, config.critical_level_max,
            level_points=config.level_points, level_zh=level_zh, region=config.region)
        merge_tiles_to_vrt(critical["files"], output / "merged_critical.vrt")
    if config.depth:
        merge_tiles_to_vrt(
            [output / f"tile_{tile.index:03d}_depth.tif" for tile in tiles],
            output / "merged_depth.vrt")
    _exposure(config, output / "merged_depth.vrt", output / "merged.vrt", output,
              totals)
    return totals


def _exposure(config, depth_path, mask_path, output, result):
    """Assess the buildings of an [exposure] table against the depth raster."""
    if config.buildings is None:
        return
    import rasterio

    records, summary = assess_buildings(depth_path, config.buildings,
                                        config.buildings_layer,
                                        include_dry=(config.census is not None
                                                     or config.network is not None),
                                        landuse_path=config.landuse,
                                        landuse_layer=config.landuse_layer,
                                        region=config.region)
    affected = [r for r in records if r["flooded_pixels"] > 0]
    with rasterio.open(depth_path) as src:
        crs = src.crs.to_wkt()
    save_buildings_gpkg(affected, crs, output / "buildings.gpkg", config.region)
    save_class_table(summary, output / "buildings_by_class.csv")
    print_exposure_summary(summary)
    result["exposure"] = summary
    sections = totals = access = None
    if config.census is not None:
        sections, totals = assess_sections(records, depth_path, config.census,
                                           config.census_layer, config.region)
        save_section_table(sections, output / "sections.csv", config.region)
        print_section_summary(totals)
        result["sections"] = totals
    if config.network is not None:
        access = assess_access(
            records, depth_path, config.network, config.sites, sections,
            emergency_depth=config.emergency_depth, car_depth=config.car_depth,
            detour_m=config.detour)
        save_access_gpkg(access, records, crs, output / "access.gpkg")
        save_site_table(access["sites"], output / "sites.csv")
        if sections is not None:
            save_section_access_table(access["sections"],
                                      output / "sections_access.csv")
        print_access_summary(access["summary"])
        result["access"] = access["summary"]
    if config.html_maps:
        save_impact_map(records, depth_path, summary,
                        {"tide_zh": config.tide_zh, "surge": config.surge,
                         "slr": config.slr, "level_zh": config.level_zh,
                         "sources": config.sources,
                         "level_points": list(config.level_points or [])},
                        output / "impact_map.html", sections=totals, access=access,
                        mask_path=mask_path, region=config.region)
        levels = compute_thresholds(
            config.tide_zh, config.surge, config.slr, config.datum_offset,
            config.baseline_tide_zh, config.baseline_surge, config.baseline_slr)
        levels.update(level_zh=config.level_zh, sources=config.sources,
                      level_points=list(config.level_points or []),
                      baseline_points=list(config.baseline_points or []))
        save_report(result, levels, records, depth_path, output / "report.html",
                    mask_path=mask_path, sections=sections, access=access,
                    region=config.region)
