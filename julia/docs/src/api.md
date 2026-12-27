# API

```@meta
CurrentModule = CoastalFlood
```

```@docs
CoastalFlood
```

## Scenario files

```@docs
run_config
load_config
Config
LevelPoint
```

## Region files

```@docs
Region
load_region
PORTUGAL
```

## Flood extent

```@docs
run_simulation_on_vrt
compute_thresholds
connected_flood
flood_sources
exterior_nodata_mask
summarize_mask
print_summary
CLASS_DRY
CLASS_NEW
CLASS_BASELINE
```

## Terrain

```@docs
read_dem_window
DemWindow
crop_to_core
pixel_dimensions_m
```

## Depth

```@docs
static_depth
depth_band
depth_statistics
DEPTH_BAND_EDGES_M
DEPTH_BAND_LABELS
```

## Critical level

```@docs
critical_level
critical_level_on_vrt
process_critical_tiles
save_critical_geotiff
CRITICAL_LEVEL_MAX_M
```

## Large regions, in tiles

```@docs
Tile
TileBorders
create_tiles
tile_borders
process_tiles
merge_tiles_to_vrt
create_index_map
```

## Buildings and damage

```@docs
assess_buildings
read_buildings
building_class
damage_fraction
max_damage_eur_m2
CLASSES
DAMAGE_CLASSES
PRICE_YEAR
PRICE_FACTOR
```

## Residents

```@docs
assess_sections
```

## Road access

```@docs
assess_access
```

## Outputs

```@docs
save_flood_geotiff
save_depth_geotiff
save_html_map
save_impact_map
save_report
save_buildings_gpkg
save_class_table
save_section_table
save_access_gpkg
save_section_access_table
save_site_table
plot_results
```
