# Run a scenario file from start to finish.

"""
    run_config(path; output=nothing)

Run the scenario file at `path` and write its outputs to `output`, or to the
directory the file names.

A single region gives `flood.tif`, `depth.tif` and `flood.html`. With a
`[tiles]` table, each tile gives `tile_NNN.tif`, `tile_NNN_depth.tif` and
`tile_NNN.html`, plus `tile_index.html` and the mosaics `merged.vrt` and
`merged_depth.vrt`. The depth files are left out when the file sets
`depth = false`. With an `[exposure]` table, `buildings.gpkg` and
`buildings_by_class.csv` follow, and the returned `Dict` gains an `"exposure"`
summary; if the table names a census layer, `sections.csv` too, and a
`"sections"` summary. An `[access]` table adds `access.gpkg`, `sites.csv` and,
with a census, `sections_access.csv`, and an `"access"` summary.
Unless the file sets `html_maps = false`, `impact_map.html` shows all of it, and
`report.html` sums it up on a page in each language of the region.

Returns the metadata of a single region, or the totals of a tiled run.
"""
function run_config(path::AbstractString; output=nothing)
    config = load_config(path)
    dir = output === nothing ? config.output : String(output)
    isfile(config.dem) || error(
        "DEM not found: $(config.dem). Build it with `coastal-flood build-vrt`.")
    config.critical_level && config.tile_size === nothing &&
        check_window(config.dem, config.bounds; downsample=config.downsample)
    mkpath(dir)

    levels = (config.tide_zh, config.surge, config.slr)
    options = (
        datum_offset = config.datum_offset,
        baseline_tide_zh = config.baseline_tide_zh,
        baseline_surge = config.baseline_surge,
        baseline_slr = config.baseline_slr,
        water_mask_path = config.water_mask,
        water_polygon_is_land = config.water_mask_is_land,
        downsample = config.downsample,
        sources = config.sources,
        level_points = config.level_points,
        baseline_points = config.baseline_points,
        region = config.region,
    )
    # The scenario's level, that of its reference point if it has points.
    level_zh = config.tide_zh + config.surge + config.slr

    if config.tile_size === nothing
        result = run_simulation_on_vrt(
            config.dem, levels..., config.bounds; return_depth=config.depth, options...)
        mask, depth, geotransform, metadata = config.depth ? result :
            (result[1], nothing, result[2], result[3])
        save_flood_geotiff(mask, geotransform, metadata, joinpath(dir, "flood.tif"))
        depth === nothing ||
            save_depth_geotiff(depth, geotransform, metadata, joinpath(dir, "depth.tif"))
        config.html_maps &&
            save_html_map(mask, metadata, joinpath(dir, "flood.html"); depth=depth)
        if config.critical_level
            level, nodata_mask, gt, crs = critical_level_on_vrt(
                config.dem, config.bounds; downsample=config.downsample,
                level_points=config.level_points, level_zh=level_zh)
            save_critical_geotiff(level, nodata_mask, gt, crs,
                                  joinpath(dir, "critical_level.tif");
                                  maximum=config.critical_level_max,
                                  region=config.region)
        end
        run_exposure(config, joinpath(dir, "depth.tif"), joinpath(dir, "flood.tif"),
                     dir, metadata)
        return metadata
    end

    tiles = create_tiles(config.bounds, config.tile_size; overlap=config.overlap)
    create_index_map(tiles, joinpath(dir, "tile_index.html"))
    _, totals = process_tiles(
        config.dem, tiles, levels...; output_dir=dir,
        save_individual_maps=config.html_maps,
        depth=config.depth, options...)
    totals["tiles_failed"] == 0 || error(
        "$(totals["tiles_failed"]) of $(length(tiles)) tiles failed; " *
        "the totals are incomplete")
    merge_tiles_to_vrt([joinpath(dir, "tile_$(lpad(t.index, 3, '0')).tif")
                        for t in tiles], joinpath(dir, "merged.vrt"))
    if config.critical_level
        critical = process_critical_tiles(config.dem, tiles, dir;
                                          downsample=config.downsample,
                                          maximum=config.critical_level_max,
                                          level_points=config.level_points,
                                          level_zh=level_zh, region=config.region)
        merge_tiles_to_vrt(critical.files, joinpath(dir, "merged_critical.vrt"))
    end
    if config.depth
        merge_tiles_to_vrt([joinpath(dir, "tile_$(lpad(t.index, 3, '0'))_depth.tif")
                            for t in tiles], joinpath(dir, "merged_depth.vrt"))
    end
    run_exposure(config, joinpath(dir, "merged_depth.vrt"), joinpath(dir, "merged.vrt"),
                 dir, totals)
    return totals
end


# Assess the buildings of an [exposure] table against the depth raster.
function run_exposure(config::Config, depth_path, mask_path, dir, result::Dict)
    config.buildings === nothing && return
    records, summary = assess_buildings(depth_path, config.buildings;
                                        layer=config.buildings_layer,
                                        include_dry=config.census !== nothing ||
                                                    config.network !== nothing,
                                        landuse_path=config.landuse,
                                        landuse_layer=config.landuse_layer,
                                        region=config.region)
    affected = [r for r in records if r["flooded_pixels"] > 0]
    wkt = ArchGDAL.read(ArchGDAL.getproj, depth_path)
    save_buildings_gpkg(affected, wkt, joinpath(dir, "buildings.gpkg"); config.region)
    save_class_table(summary, joinpath(dir, "buildings_by_class.csv"))
    print_exposure_summary(summary)
    result["exposure"] = summary
    sections = totals = access = nothing
    if config.census !== nothing
        sections, totals = assess_sections(records, depth_path, config.census;
                                           layer=config.census_layer, config.region)
        save_section_table(sections, joinpath(dir, "sections.csv"); config.region)
        print_section_summary(totals)
        result["sections"] = totals
    end
    if config.network !== nothing
        access = assess_access(records, depth_path, config.network;
                               sites_path=config.sites, sections=sections,
                               emergency_depth=config.emergency_depth,
                               car_depth=config.car_depth, detour_m=config.detour)
        save_access_gpkg(access, records, wkt, joinpath(dir, "access.gpkg"))
        save_site_table(access["sites"], joinpath(dir, "sites.csv"))
        sections === nothing || save_section_access_table(
            access["sections"], joinpath(dir, "sections_access.csv"))
        print_access_summary(access["summary"])
        result["access"] = access["summary"]
    end
    if config.html_maps
        save_impact_map(records, depth_path, summary,
                        Dict{String,Any}("tide_zh" => config.tide_zh,
                                         "surge" => config.surge, "slr" => config.slr,
                                         "level_zh" => config.level_zh,
                                         "sources" => config.sources,
                                         "level_points" => config.level_points),
                        joinpath(dir, "impact_map.html"); sections=totals, access, mask_path,
                        config.region)
        levels = compute_thresholds(
            config.tide_zh, config.surge, config.slr; config.datum_offset,
            config.baseline_tide_zh, config.baseline_surge, config.baseline_slr)
        levels = merge(levels, (level_zh=config.level_zh, sources=config.sources,
                                level_points=config.level_points,
                                baseline_points=config.baseline_points))
        save_report(result, levels, records, depth_path, joinpath(dir, "report.html");
                    mask_path, sections, access, config.region)
    end
    return
end


"""
    main(args)

The command line behind `bin/coastal_flood.jl`. Returns the exit code.
"""
function main(args::Vector{String})
    usage = "usage: coastal_flood.jl run --config FILE [--output DIR]"
    options = Dict{String,String}()
    valid = !isempty(args) && args[1] == "run" && isodd(length(args))
    if valid
        for i in 2:2:length(args)
            valid &= args[i] in ("--config", "--output")
            options[args[i]] = args[i + 1]
        end
    end
    if !valid || !haskey(options, "--config")
        println(stderr, usage)
        return 2
    end

    try
        run_config(options["--config"]; output=get(options, "--output", nothing))
    catch e
        e isa Union{ArgumentError,ErrorException,SystemError} || rethrow()
        println(stderr, "coastal_flood: ", sprint(showerror, e))
        return 1
    end
    return 0
end
