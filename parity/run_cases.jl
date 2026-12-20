# Run the parity cases in Julia: run_cases.jl DEM_DIR OUTPUT_DIR

using TOML

include(joinpath(@__DIR__, "..", "simul_flood_tiled.jl"))

function run_case(case, dem_dir, out_dir)
    dem = joinpath(dem_dir, case["dem"])
    bounds = Tuple(case["bounds"])
    levels = (case["tide_zh"], case["surge"], case["slr"])
    options = (
        datum_offset = case["datum_offset"],
        baseline_tide_zh = case["baseline_tide_zh"],
        downsample = case["downsample"],
    )
    case_dir = joinpath(out_dir, case["name"])
    mkpath(case_dir)

    if haskey(case, "tile_size")
        tiles = create_tiles(bounds, case["tile_size"]; overlap=case["overlap"])
        _, totals = process_tiles(
            dem, tiles, levels...; output_dir=case_dir,
            save_individual_maps=false,
            global_seed_downsample=case["global_seed_downsample"], options...)
        totals["tiles_failed"] == 0 ||
            error("$(case["name"]): $(totals["tiles_failed"]) tile(s) failed")
    else
        result, _, _ = run_simulation_on_vrt(
            dem, levels..., bounds; verbose=false, options...)
        save_flood_geotiff(result, joinpath(case_dir, "single.tif"))
    end
end

for case in TOML.parsefile(joinpath(@__DIR__, "cases.toml"))["case"]
    run_case(case, ARGS[1], ARGS[2])
end
