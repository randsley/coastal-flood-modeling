"""
Coastal flood simulation, set up for Portugal and configurable for elsewhere.

Connected flooding on high-resolution DEMs, with a present-day baseline
water mask so that the headline figure is *newly inundated land* rather than
"every pixel below the water level", which includes the sea itself.

The Julia package CoastalFlood.jl implements the same functions; arrays here
are indexed (row, col) = (latitude, longitude), there (longitude, latitude).
"""

from .access import (
    assess_access,
    save_access_gpkg,
    save_section_access_table,
    save_site_table,
)
from .borders import TileBorders, tile_borders
from .config import Config, load_config
from .dem import crop_to_core, pixel_dimensions_m, read_dem_window
from .depth import (
    DEPTH_BAND_EDGES_M,
    DEPTH_BAND_LABELS,
    depth_band_index,
    depth_statistics,
    static_depth,
)
from .exposure import (
    CLASSES,
    DAMAGE_CLASSES,
    PRICE_FACTOR,
    PRICE_YEAR,
    assess_buildings,
    building_class,
    damage_fraction,
    max_damage_eur_m2,
    read_buildings,
    save_buildings_gpkg,
    save_class_table,
)
from .flood import connected_flood, critical_level
from .impact import save_impact_map
from .network import build_network
from .output import save_depth_geotiff, save_flood_geotiff, save_html_map
from .region import PORTUGAL, Region, load_region
from .report import save_report
from .run import run_config
from .sections import assess_sections, save_section_table
from .simulation import (
    CLASS_BASELINE,
    CLASS_DRY,
    CLASS_NEW,
    compute_thresholds,
    print_summary,
    run_simulation_on_vrt,
    summarize_mask,
)
from .tiling import (
    Tile,
    create_index_map,
    create_tiles,
    merge_tiles_to_vrt,
    process_tiles,
)

__all__ = [
    "CLASSES", "DAMAGE_CLASSES", "PRICE_FACTOR", "PRICE_YEAR", "assess_buildings",
    "building_class", "damage_fraction", "max_damage_eur_m2", "read_buildings",
    "save_buildings_gpkg", "save_class_table", "assess_sections",
    "save_section_table", "assess_access", "build_network", "save_access_gpkg",
    "save_section_access_table", "save_site_table", "save_impact_map", "save_report",
    "CLASS_BASELINE", "CLASS_DRY", "CLASS_NEW", "Config", "DEPTH_BAND_EDGES_M",
    "DEPTH_BAND_LABELS", "depth_band_index", "depth_statistics",
    "save_depth_geotiff", "static_depth", "tile_borders",
    "Tile", "TileBorders", "compute_thresholds", "connected_flood", "critical_level",
    "create_index_map", "create_tiles", "crop_to_core", "load_config",
    "merge_tiles_to_vrt", "pixel_dimensions_m", "print_summary",
    "process_tiles", "read_dem_window", "run_config", "run_simulation_on_vrt",
    "save_flood_geotiff", "save_html_map", "summarize_mask",
    "PORTUGAL", "Region", "load_region",
]
