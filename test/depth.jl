# Flood depth: hand-computed values, hazard bands, tiling and output files.
# Uses the synthetic DEM and helpers of runtests.jl.

# Depths are Float32: a few metres are resolved to about 2.4e-7 m.
const FLOAT32_TOLERANCE_M = 1e-6

@testset "flood depth" begin
    @testset "static depth matches hand values" begin
        dem = Float32[1.4 1.0 0.0 -1.0 -0.5 5.0 -2.0]
        mask = UInt8[fill(CLASS_NEW, 1, 5) [CLASS_DRY CLASS_BASELINE]]
        depth = static_depth(dem, 1.5, mask)

        @test eltype(depth) == Float32
        @test isapprox(vec(depth[1, 1:5]), [0.1, 0.5, 1.5, 2.5, 2.0];
                       atol=FLOAT32_TOLERANCE_M)
        # Dry land has no depth, and neither has baseline water, where the
        # survey measured the water surface.
        @test all(isnan, depth[1, 6:7])
    end

    @testset "band limits belong to the lower band" begin
        # 0-0.3 m, 0.3-1 m, 1-2 m, > 2 m, each including its upper limit.
        depths = [0.01, 0.3, 0.31, 1.0, 1.01, 2.0, 2.01, 9.0]
        @test depth_band.(depths) == [1, 1, 2, 2, 3, 3, 4, 4]
        # A Float32 0.3 is slightly above 0.3, and is compared exactly.
        @test depth_band(0.3f0) == 2
    end

    @testset "depth statistics match hand values" begin
        depth = reshape(Float32[0.1, 0.5, 1.5, 2.5, 2.0, NaN], 6, 1)
        gt = [-8.70, PIXEL_DEG, 0.0, 41.0, 0.0, -PIXEL_DEG]
        bounds = (-8.70, 41.0 - PIXEL_DEG, -8.70 + 6 * PIXEL_DEG, 41.0)
        stats = depth_statistics(depth, gt, bounds)

        @test stats["depth_band_pixels"] == [1, 1, 2, 1]
        lat = deg2rad(41.0 - PIXEL_DEG / 2)
        pixel_km2 = (PIXEL_DEG * 111_320 * cos(lat)) * (PIXEL_DEG * 111_320) / 1e6
        @test isapprox(stats["depth_band_km2"], [1, 1, 2, 1] .* pixel_km2; rtol=1e-3)
        @test isapprox(stats["depth_max_m"], 2.5; atol=FLOAT32_TOLERANCE_M)
        @test isapprox(stats["depth_mean_m"], 6.6 / 5; atol=FLOAT32_TOLERANCE_M)
    end

    @testset "nothing flooded gives zero depth figures" begin
        stats = depth_statistics(fill(NaN32, 3, 3), [0.0, 0.1, 0.0, 1.0, 0.0, -0.1],
                                 (0.0, 0.7, 0.3, 1.0))
        @test stats["depth_band_pixels"] == [0, 0, 0, 0]
        @test stats["depth_max_m"] == stats["depth_mean_m"] == 0.0
    end

    mktempdir() do tmp
        dem_path = joinpath(tmp, "dem.tif")
        make_synthetic_dem(dem_path)

        @testset "depth on the synthetic DEM" begin
            mask, depth, _, meta = run_on_synthetic(dem_path; return_depth=true)
            # The coastal strip is at 1.0 m and the scenario water at 1.5 m.
            strip = depth[(SEA_END + 1):STRIP_END, :]
            @test all(==(0.5f0), strip)
            @test all(isnan, depth[1:SEA_END, :])       # the sea is baseline water
            @test all(isnan, depth[POND_X, POND_Y])     # the closed pond stays dry
            @test all(isnan, depth[(STRIP_END + 1):end, :])
            @test .!isnan.(depth) == (mask .== CLASS_NEW)
            @test meta["depth_band_pixels"] == [0, length(strip), 0, 0]
            @test meta["depth_max_m"] ≈ 0.5
        end

        @testset "tiled depth reproduces the single pass" begin
            tiles = create_tiles(SYNTHETIC_BOUNDS, 0.00275, overlap=0.0005)
            for downsample in (1, 2, 4)
                _, single, gt1, meta = run_on_synthetic(
                    dem_path; downsample=downsample, return_depth=true)
                dir = joinpath(tmp, "tiles$downsample")
                results, totals = process_tiles(
                    dem_path, tiles, SCENARIO_TIDE, 0.0, 0.0;
                    output_dir=dir, datum_offset=DATUM_OFFSET,
                    baseline_tide_zh=BASELINE_TIDE, save_individual_maps=false,
                    downsample=downsample, global_seed_downsample=1)
                @test totals["tiles_failed"] == 0

                mosaic = fill(-1.0f0, size(single))
                for (_, depth_core, meta_core, tile) in results
                    gt = meta_core["geotransform"]
                    x = round(Int, (gt[1] - gt1[1]) / gt1[2])
                    y = round(Int, (gt[4] - gt1[4]) / gt1[6])
                    nx, ny = size(depth_core)
                    mosaic[x .+ (1:nx), y .+ (1:ny)] .= depth_core
                    @test isfile(joinpath(dir, "tile_$(lpad(tile.index, 3, '0'))_depth.tif"))
                end

                @test isequal(mosaic, single)    # NaN where there is no depth
                @test totals["depth_band_pixels"] == meta["depth_band_pixels"]
                @test totals["depth_max_m"] == meta["depth_max_m"]
                @test totals["depth_mean_m"] ≈ meta["depth_mean_m"]
            end
        end

        function write_scenario(dir; extra="")
            make_synthetic_dem(joinpath(dir, "dem.tif"))
            bounds = collect(SYNTHETIC_BOUNDS)
            path = joinpath(dir, "case.toml")
            write(path, """
                dem = "dem.tif"
                output = "out"
                bounds = $bounds
                $extra
                [scenario]
                tide_zh = $SCENARIO_TIDE
                surge = 0.0
                slr = 0.0
                datum_offset = $DATUM_OFFSET
                [baseline]
                tide_zh = $BASELINE_TIDE
                """)
            return path
        end

        @testset "run_config writes the depth raster" begin
            dir = mktempdir(tmp)
            meta = run_config(write_scenario(dir))
            ArchGDAL.read(joinpath(dir, "out", "depth.tif")) do ds
                band = ArchGDAL.getband(ds, 1)
                @test ArchGDAL.pixeltype(band) == Float32
                @test isnan(ArchGDAL.getnodatavalue(band))
                values = ArchGDAL.read(band)
                @test maximum(filter(!isnan, values)) == 0.5f0
                tags = Dict(split(t, "="; limit=2) for t in ArchGDAL.metadata(ds))
                @test tags["DEPTH_MAX_M"] == "0.500"
                @test occursin("upper bound", tags["DEPTH"])
                @test parse(Float64, tags["AREA_KM2_BAND_2"]) ≈ meta["depth_band_km2"][2] atol = 1e-6
            end
            html = read(joinpath(dir, "out", "flood.html"), String)
            @test occursin("0.3–1 m", html) && occursin("upper bound", html)
        end

        @testset "depth can be switched off" begin
            dir = mktempdir(tmp)
            run_config(write_scenario(dir; extra="depth = false\nhtml_maps = false"))
            @test isfile(joinpath(dir, "out", "flood.tif"))
            @test !ispath(joinpath(dir, "out", "depth.tif"))
        end

        @testset "a map without depth keeps one colour" begin
            mask, _, meta = run_on_synthetic(dem_path)
            file = joinpath(tmp, "map.html")
            save_html_map(mask, meta, file)
            html = read(file, String)
            @test occursin("Newly inundated land<br>", html) && !occursin("0.3–1 m", html)
        end
    end
end
