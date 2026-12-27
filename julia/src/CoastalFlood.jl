"""
Coastal flood simulation, set up for Portugal and configurable for elsewhere.

Connected flooding on DGT high-resolution DEMs, with a present-day baseline
water mask so that the headline figure is *newly inundated land* rather than
"every pixel below the water level", which includes the sea itself.

Arrays here are indexed (x, y) = (longitude, latitude). The Python package
`coastal_flood` implements the same functions on (latitude, longitude) arrays.
Both read the DEM through the same GDAL call, so they see the same pixels.

[`run_config`](@ref) runs a scenario file; [`run_simulation_on_vrt`](@ref) and
[`process_tiles`](@ref) are the functions behind it.
"""
module CoastalFlood

using ArchGDAL
using ArchGDAL: GDAL
using Base64: base64encode
using ColorTypes: N0f8, RGBA
using Dates: now
using PNGFiles
using Printf: @printf, @sprintf
using Statistics: mean
using TOML

export CLASSES, DAMAGE_CLASSES, PRICE_FACTOR, PRICE_YEAR
export assess_buildings, building_class, damage_fraction, max_damage_eur_m2
export assess_sections, save_section_table
export assess_access, save_access_gpkg, save_section_access_table, save_site_table
export save_impact_map, save_report
export read_buildings, save_buildings_gpkg, save_class_table
export CLASS_BASELINE, CLASS_DRY, CLASS_NEW, DEPTH_BAND_EDGES_M, DEPTH_BAND_LABELS
export Config, LevelPoint, Tile, TileBorders
export compute_thresholds, connected_flood, critical_level, critical_level_on_vrt
export CRITICAL_LEVEL_MAX_M, process_critical_tiles, save_critical_geotiff
export create_index_map, create_tiles, crop_to_core, depth_band, depth_statistics
export load_config
export PORTUGAL, Region, load_region
export merge_tiles_to_vrt, pixel_dimensions_m, plot_results, print_summary
export process_tiles, read_dem_window, run_config, run_simulation_on_vrt
export save_depth_geotiff, save_flood_geotiff, save_html_map, static_depth
export summarize_mask, tile_borders

include("region.jl")
include("dem.jl")
include("levels.jl")
include("flood.jl")
include("borders.jl")
include("simulation.jl")
include("depth.jl")
include("output.jl")
include("tiling.jl")
include("critical.jl")
include("exposure.jl")
include("sections.jl")
include("access.jl")
include("impact.jl")
include("report.jl")
include("config.jl")
include("run.jl")

"""
    plot_results(mask, geotransform; title="Flood extent")

Plot the flood classes as a Makie figure. Load a Makie backend first, for
example `using GLMakie`.
"""
function plot_results end

end
