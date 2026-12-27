# A single simulation run, and its classified result.

"Dry land."
const CLASS_DRY = UInt8(0)
"Newly inundated land: the headline figure."
const CLASS_NEW = UInt8(1)
"Baseline water: sea, estuaries and permanent water bodies."
const CLASS_BASELINE = UInt8(2)


"""
    compute_thresholds(tide_zh, surge, slr; datum_offset=nothing,
                       baseline_tide_zh=nothing, baseline_surge=0.0,
                       baseline_slr=0.0, region=PORTUGAL)

Scenario and baseline water levels and thresholds.

The baseline defaults to today's highest astronomical tide: the same tide, with
no surge and no sea-level rise. `datum_offset`, from chart datum to the terrain's
datum, defaults to the region's.
"""
function compute_thresholds(tide_zh::Real, surge::Real, slr::Real;
                            datum_offset::Union{Nothing,Real}=nothing,
                            baseline_tide_zh=nothing,
                            baseline_surge::Real=0.0,
                            baseline_slr::Real=0.0,
                            region::Region=PORTUGAL)
    datum_offset = region_offset(region, datum_offset)
    baseline_tide = baseline_tide_zh === nothing ? tide_zh : baseline_tide_zh

    total_water_level = tide_zh + surge + slr
    baseline_water_level = baseline_tide + baseline_surge + baseline_slr

    flood_threshold = total_water_level - datum_offset
    baseline_threshold = baseline_water_level - datum_offset

    if flood_threshold < baseline_threshold
        error("Scenario threshold ($(round(flood_threshold, digits=2)) m) is " *
              "below the baseline threshold ($(round(baseline_threshold, digits=2)) m); " *
              "the scenario must be at least as high as present-day water.")
    end

    return (
        tide_zh = tide_zh,
        surge = surge,
        slr = slr,
        datum_offset = datum_offset,
        total_water_level = total_water_level,
        flood_threshold = flood_threshold,
        baseline_tide_zh = baseline_tide,
        baseline_surge = baseline_surge,
        baseline_slr = baseline_slr,
        baseline_water_level = baseline_water_level,
        baseline_threshold = baseline_threshold,
    )
end


"""
    baseline_from_polygon(path, size, geotransform; polygon_is_land=false)

Rasterise a land/water polygon (GeoPackage or shapefile) into a baseline water
mask. Set `polygon_is_land=true` when the polygon delineates land; the baseline
water mask is then its complement.
"""
function baseline_from_polygon(path::String, sz::Tuple{Int,Int},
                               geotransform::Vector{Float64};
                               polygon_is_land::Bool=false)
    isfile(path) || error("Water-mask polygon not found: $path")

    nx, ny = sz
    burned = falses(nx, ny)

    # Target extent, from the grid the simulation is working on.
    xmin = geotransform[1]
    xmax = geotransform[1] + nx * geotransform[2]
    ymax = geotransform[4]
    ymin = geotransform[4] + ny * geotransform[6]

    temp_tif = tempname() * ".tif"

    try
        ArchGDAL.read(path) do source
            ArchGDAL.nlayer(source) > 0 ||
                error("No vector layers found in $path")

            options = ["-burn", "1", "-init", "0", "-ot", "Byte",
                       "-of", "GTiff",
                       "-te", string(min(xmin, xmax)), string(min(ymin, ymax)),
                              string(max(xmin, xmax)), string(max(ymin, ymax)),
                       "-ts", string(nx), string(ny)]

            ArchGDAL.gdalrasterize(source, options; dest=temp_tif) do target
                buffer = Array{UInt8}(undef, nx, ny)
                ArchGDAL.read!(ArchGDAL.getband(target, 1), buffer, 0, 0, nx, ny)
                burned .= buffer .> 0
            end
        end
    finally
        isfile(temp_tif) && rm(temp_tif; force=true)
    end

    # gdal_rasterize writes north-up rows; the simulation grid is north-up too
    # (geotransform[6] < 0), so the orientations already match.
    return polygon_is_land ? .!burned : burned
end


"""
    summarize_mask(mask, geotransform, bounds; nodata_mask=nothing)

Area statistics for a classified flood mask, as a `Dict` with the same keys the
Python implementation uses.
"""
function summarize_mask(mask::AbstractMatrix{UInt8}, geotransform::Vector{Float64},
                        bounds::Tuple; nodata_mask=nothing)
    center_lat = (bounds[2] + bounds[4]) / 2
    width_m, height_m, pixel_area_m2 = pixel_dimensions_m(geotransform, center_lat)

    pixels_new = count(==(CLASS_NEW), mask)
    pixels_baseline = count(==(CLASS_BASELINE), mask)
    pixels_gross = pixels_new + pixels_baseline

    stats = Dict{String,Any}(
        "pixels_total" => length(mask),
        "pixels_new" => pixels_new,
        "pixels_baseline" => pixels_baseline,
        "pixels_gross" => pixels_gross,
        "flooded_area_new_m2" => pixels_new * pixel_area_m2,
        "flooded_area_new_km2" => pixels_new * pixel_area_m2 / 1_000_000,
        "baseline_area_m2" => pixels_baseline * pixel_area_m2,
        "baseline_area_km2" => pixels_baseline * pixel_area_m2 / 1_000_000,
        "flooded_area_gross_m2" => pixels_gross * pixel_area_m2,
        "flooded_area_gross_km2" => pixels_gross * pixel_area_m2 / 1_000_000,
        "pixel_area_m2" => pixel_area_m2,
        "pixel_size_m" => (width_m, height_m),
        "center_latitude" => center_lat,
        "bounds" => bounds,
    )

    if nodata_mask !== nothing
        stats["nodata_pixels"] = count(nodata_mask)
        stats["nodata_fraction"] = mean(nodata_mask)
    end

    return stats
end


"""
    run_simulation_on_vrt(vrt_path, tide_zh, surge, slr, bounds; kwargs...)

Run a coastal flood simulation and separate new inundation from water that is
already there.

Two connected-flooding passes are run over the same DEM:

- the *scenario* pass at `(tide_zh + surge + slr) - datum_offset`;
- the *baseline* pass at `baseline_tide_zh - datum_offset`, which by default is
  today's highest astronomical tide with no surge and no sea-level rise.

Newly inundated land is scenario AND NOT baseline. Without this the sea and the
Ria de Aveiro are inside the DEM's coverage and get counted as "flooded", which
inflates the figure by an order of magnitude.

# Arguments
- `vrt_path::String`: path to the VRT, e.g. `"portugal_coast_wgs84.vrt"`.
- `tide_zh::Real`: tide level relative to Hydrographic Zero (ZH), in metres.
- `surge::Real`: storm surge height in metres.
- `slr::Real`: sea level rise scenario in metres.
- `bounds::Tuple`: `(min_lon, min_lat, max_lon, max_lat)`.

# Keywords
- `region::Region=PORTUGAL`: names the vertical datums and gives the default of
  `datum_offset`; `bounds` must lie in it. See [`load_region`](@ref).
- `datum_offset`: chart datum to the DEM's vertical datum, in metres. The default
  is the region's: for Portugal 2.00 m, Hydrographic Zero to Cascais 1938, as on
  most of its coast.
- `baseline_tide_zh=nothing`: tide level (ZH) defining present-day water;
  defaults to `tide_zh`.
- `baseline_surge=0.0`, `baseline_slr=0.0`: normally no surge, since the baseline
  is a tide, not a storm. `baseline_slr` raises it to today's mean sea level,
  counted from the datum like `slr`.
- `water_mask_path=nothing`: GeoPackage/shapefile to use as the baseline instead
  of the DEM-derived mask. Optional; no polygon is required.
- `water_polygon_is_land::Bool=false`: true if the polygon delineates land.
- `downsample::Integer=1`: integer decimation factor applied when reading.
- `borders=nothing`: a [`TileBorders`](@ref) saying where this window's border
  may let water in. Pass it when `bounds` is a tile of a larger region;
  `process_tiles` builds and passes it for you.
- `return_depth::Bool=false`: also return the static flood depth over newly
  inundated land (see [`static_depth`](@ref)), and add its statistics to the
  metadata.
- `sources=nothing`: where the levels come from, by part: "tide", "surge", "slr",
  or "level" for a published total water level given as `tide_zh` with `surge`
  and `slr` 0. Kept in the metadata and written to the GeoTIFF tags; it does not
  change the result.
- `level_points=nothing`, `baseline_points=nothing`: a level that varies along the
  coast, for the scenario or the baseline: vectors of [`LevelPoint`](@ref), whose
  reference is at the level given by the other arguments. The ground is shifted
  row by row by the local level's difference from that level, so flooding,
  connectivity and depth follow the sloping surface.
- `verbose::Bool=true`

# Returns
`(flood_mask, geotransform, metadata)`. `flood_mask` is a classified
`Matrix{UInt8}` (0 dry, 1 newly inundated land, 2 baseline water) indexed
`(longitude, latitude)` from the north-west corner, `geotransform` is GDAL's, and
`metadata` carries `flooded_area_new_km2` (headline), `flooded_area_gross_km2`
and `baseline_area_km2`.

With `return_depth=true` the result is `(flood_mask, depth, geotransform,
metadata)`, where `depth` is a `Matrix{Float32}` in metres with NaN where
nothing new floods.

# Example
```julia
mask, gt, meta = run_simulation_on_vrt(
    "portugal_coast_wgs84.vrt",
    3.8,   # tide, ZH
    0.6,   # surge
    1.13,  # sea-level rise
    (-8.70, 40.95, -8.60, 41.03),
)
meta["flooded_area_new_km2"]
```
"""
function run_simulation_on_vrt(vrt_path::String, tide_zh::Real, surge::Real,
                               slr::Real, bounds::Tuple;
                               datum_offset::Union{Nothing,Real}=nothing,
                               baseline_tide_zh=nothing,
                               baseline_surge::Real=0.0,
                               baseline_slr::Real=0.0,
                               water_mask_path=nothing,
                               water_polygon_is_land::Bool=false,
                               downsample::Integer=1,
                               borders=nothing,
                               return_depth::Bool=false,
                               sources=nothing,
                               level_points=nothing,
                               baseline_points=nothing,
                               verbose::Bool=true,
                               region::Region=PORTUGAL)

    check_region(region, bounds)
    levels = compute_thresholds(tide_zh, surge, slr;
                                datum_offset=datum_offset,
                                baseline_tide_zh=baseline_tide_zh,
                                baseline_surge=baseline_surge,
                                baseline_slr=baseline_slr,
                                region=region)
    check_scenario_above_baseline(level_points, levels.total_water_level,
                                  baseline_points, levels.baseline_water_level)

    if verbose
        println("Scenario TWL: $(round(levels.total_water_level, digits=2))m ($(region.chart_datum)) -> " *
                "threshold $(round(levels.flood_threshold, digits=2))m ($(region.dem_datum))")
        println("Baseline TWL: $(round(levels.baseline_water_level, digits=2))m ($(region.chart_datum)) -> " *
                "threshold $(round(levels.baseline_threshold, digits=2))m ($(region.dem_datum))")
    end

    # --- 1. LOAD & CLIP DATA -------------------------------------------
    window = read_dem_window(vrt_path, bounds; downsample=downsample)
    dem = window.dem

    if verbose
        println("DEM window: $(size(dem, 1)) x $(size(dem, 2)) px " *
                "(downsample=$downsample), " *
                "$(round(mean(window.nodata_mask) * 100, digits=1))% NoData")
    end

    # A sloping level: shift the ground instead of the water.
    scenario_dem = shift_dem(dem, window.nodata_mask, shift_for_rows(
        vrt_path, bounds, downsample, level_points, levels.total_water_level))
    baseline_dem = shift_dem(dem, window.nodata_mask, shift_for_rows(
        vrt_path, bounds, downsample, baseline_points, levels.baseline_water_level))

    # --- 2. SCENARIO FLOODING ------------------------------------------
    allowed(which) = borders === nothing ? nothing :
        border_mask(borders, which, size(dem))
    nodata_border = allowed(:nodata)

    verbose && println("Calculating hydrological connectivity (scenario)...")
    scenario = connected_flood(scenario_dem, levels.flood_threshold;
                               nodata_mask=window.nodata_mask,
                               border_allowed=allowed(:scenario),
                               nodata_border_allowed=nodata_border)

    # --- 3. BASELINE WATER ---------------------------------------------
    local baseline, baseline_source
    if water_mask_path !== nothing
        verbose && println("Baseline water from polygon: $water_mask_path")
        baseline = baseline_from_polygon(water_mask_path, size(dem),
                                         window.geotransform;
                                         polygon_is_land=water_polygon_is_land)
        baseline_source = "polygon:" * basename(water_mask_path)
    else
        verbose && println("Calculating hydrological connectivity (baseline)...")
        baseline = connected_flood(baseline_dem, levels.baseline_threshold;
                                   nodata_mask=window.nodata_mask,
                                   border_allowed=allowed(:baseline),
                                   nodata_border_allowed=nodata_border)
        baseline_source = "morphological"
    end

    # --- 4. CLASSIFY ----------------------------------------------------
    # Baseline wins over scenario: a pixel that is water today is baseline
    # water, not new inundation. With a morphological baseline the baseline is
    # a subset of the scenario, so gross == scenario; with a polygon baseline
    # it need not be, and gross is then the union of the two.
    flood_mask = fill(CLASS_DRY, size(dem))
    flood_mask[baseline] .= CLASS_BASELINE
    flood_mask[scenario .& .!baseline] .= CLASS_NEW

    # --- 5. STATISTICS ---------------------------------------------------
    metadata = summarize_mask(flood_mask, window.geotransform, window.bounds;
                              nodata_mask=window.nodata_mask)

    for (k, v) in pairs(levels)
        metadata[String(k)] = v
    end
    metadata["baseline_source"] = baseline_source
    metadata["downsample"] = Int(downsample)
    metadata["sources"] = sources === nothing ? Dict{String,String}() :
                          Dict{String,String}(sources)
    metadata["level_points"] = collect(something(level_points, LevelPoint[]))
    metadata["baseline_points"] = collect(something(baseline_points, LevelPoint[]))
    metadata["bounds_requested"] = bounds
    metadata["region"] = region
    metadata["geotransform"] = window.geotransform
    metadata["crs"] = window.crs

    if return_depth
        # L0 - z' is the local level minus the ground.
        depth = static_depth(scenario_dem, levels.flood_threshold, flood_mask)
        merge!(metadata, depth_statistics(depth, window.geotransform, window.bounds))
        verbose && print_summary(metadata)
        return flood_mask, depth, window.geotransform, metadata
    end

    verbose && print_summary(metadata)
    return flood_mask, window.geotransform, metadata
end


"""
    print_summary(metadata; indent="")

Print the headline figures, net first.
"""
function print_summary(metadata::Dict; indent::String="")
    w, h = metadata["pixel_size_m"]
    println("$(indent)Pixel size: $(round(w, digits=2))m × $(round(h, digits=2))m")
    println("$(indent)NEWLY INUNDATED LAND: " *
            "$(round(metadata["flooded_area_new_km2"], digits=3)) km² " *
            "($(round(Int, metadata["flooded_area_new_m2"])) m², " *
            "$(metadata["pixels_new"]) px)")
    println("$(indent)  baseline water (already water): " *
            "$(round(metadata["baseline_area_km2"], digits=3)) km²")
    println("$(indent)  gross below water level (net + baseline): " *
            "$(round(metadata["flooded_area_gross_km2"], digits=3)) km²")
    haskey(metadata, "depth_band_km2") && print_depth_summary(metadata; indent=indent)
end
