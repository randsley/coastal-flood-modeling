# Tests for a water level that varies along the coast.

level_points(north, south; reference=:north, north_lat=40.998, south_lat=40.992) =
    CoastalFlood.check_points([
        Dict{String,Any}("name" => "North", "lat" => north_lat, "level_zh" => north,
                         "source" => "test", "reference" => reference === :north),
        Dict{String,Any}("name" => "South", "lat" => south_lat, "level_zh" => south,
                         "source" => "test", "reference" => reference === :south)],
        "test")

# A winding channel that crosses tile borders many times, as in critical.jl.
function channel_raster(dir)
    dem, nodata = rough_dem(3, 120, 100)
    dem[.!nodata] .+= 2.0f0
    for y in 11:20:90
        dem[6:115, y] .= 0.5f0
    end
    dem[6:7, 11:90] .= 0.5f0
    dem[114:115, 11:90] .= 0.5f0
    path = joinpath(dir, "dem.tif")
    gt = [-8.70, 0.0001, 0.0, 41.0, 0.0, -0.0001]
    ArchGDAL.create(path; driver=ArchGDAL.getdriver("GTiff"),
                    width=120, height=100, nbands=1, dtype=Float32) do ds
        GC.@preserve gt ArchGDAL.setgeotransform!(ds, gt)
        ArchGDAL.setproj!(ds, ArchGDAL.toWKT(ArchGDAL.importEPSG(4326)))
        band = ArchGDAL.getband(ds, 1)
        ArchGDAL.setnodatavalue!(band, -9999.0)
        ArchGDAL.write!(band, ifelse.(nodata, -9999.0f0, dem))
    end
    return path, dem, nodata
end

# The DEM of the config tests: sea, then low land at 1.2 m, then 10 m.
function write_test_dem(dir)
    dem = fill(10.0f0, 100, 100)
    dem[1:40, :] .= -5.0f0
    dem[41:60, :] .= 1.2f0
    gt = [-8.70, 0.0001, 0.0, 41.0, 0.0, -0.0001]
    ArchGDAL.create(joinpath(dir, "dem.tif"); driver=ArchGDAL.getdriver("GTiff"),
                    width=100, height=100, nbands=1, dtype=Float32) do ds
        GC.@preserve gt ArchGDAL.setgeotransform!(ds, gt)
        ArchGDAL.setproj!(ds, ArchGDAL.toWKT(ArchGDAL.importEPSG(4326)))
        ArchGDAL.write!(ds, dem, 1)
    end
end

@testset "sloping level" begin
    p = level_points(3.0, 2.0)
    got = CoastalFlood.level_offsets([40.0, 40.992, 40.995, 40.998, 42.0], p, 3.0)
    @test got[1] == -1.0 && got[2] == -1.0
    @test got[3] ≈ -0.5 atol = 1e-12
    @test got[4] == 0.0 && got[5] == 0.0
    @test all(iszero, CoastalFlood.level_offsets(range(40, 42; length=101),
                                                 level_points(2.5, 2.5), 2.5))

    point(name, lat; kw...) = Dict{String,Any}("name" => name, "lat" => lat,
                                               "level_zh" => 3, "source" => "s",
                                               (String(k) => v for (k, v) in kw)...)
    for (bad, message) in (
            ([point("A", 41; reference=true)], "at least two"),
            ([point("A", 41), point("B", 40)], "exactly one"),
            ([point("A", 41; reference=true), point("B", 41)], "same latitude"),
            ([point("A", 41; reference=true), point("B", 40; height=1)], "height"))
        err = try
            CoastalFlood.check_points(bad, "test"); nothing
        catch e
            e
        end
        @test err isa ArgumentError && occursin(message, err.msg)
    end

    bounds = (-8.70, 40.99, -8.688, 41.0)
    mktempdir() do dir
        path, _, _ = channel_raster(dir)

        # Equal levels at every point reproduce one level, pixel for pixel.
        kw = (datum_offset=0.0, baseline_tide_zh=1.0, return_depth=true, verbose=false)
        flat = run_simulation_on_vrt(path, 2.6, 0.0, 0.0, bounds; kw...)
        same = run_simulation_on_vrt(path, 2.6, 0.0, 0.0, bounds; kw...,
                                     level_points=level_points(2.6, 2.6),
                                     baseline_points=level_points(1.0, 1.0; reference=:south))
        @test flat[1] == same[1] && isequal(flat[2], same[2])

        # A slope floods z - (L(p) - L0) at L0, and the depth is L(p) - z.
        p = level_points(3.2, 2.2)
        mask, depth, _, meta = run_simulation_on_vrt(
            path, 3.2, 0.0, 0.0, bounds; datum_offset=0.0, baseline_tide_zh=1.0,
            return_depth=true, level_points=p, verbose=false)
        w = read_dem_window(path, bounds)
        lats = CoastalFlood.row_latitudes(path, bounds)
        offsets = CoastalFlood.level_offsets(lats, p, 3.2)
        shifted = CoastalFlood.shift_dem(w.dem, w.nodata_mask, Float32.(offsets))
        expected = connected_flood(shifted, 3.2; nodata_mask=w.nodata_mask)
        @test (mask .> 0) == expected
        @test expected != connected_flood(w.dem, 3.2; nodata_mask=w.nodata_mask)
        local_level = reshape(Float32.(3.2 .+ offsets), 1, :)
        new = mask .== 1
        @test all(isapprox.(depth[new], (local_level .- w.dem)[new]; atol=1e-5))
        @test meta["level_points"] == p

        # Tiles equal a single pass with a slope, for the flood and the critical level.
        b = level_points(2.3, 2.0; reference=:south)
        p = level_points(3.0, 2.4)
        single, _, _ = run_simulation_on_vrt(path, 3.0, 0.0, 0.0, bounds;
                                             datum_offset=0.0, baseline_tide_zh=2.0,
                                             level_points=p, baseline_points=b,
                                             verbose=false)
        level, nodata, _, _ = critical_level_on_vrt(path, bounds; level_points=p,
                                                    level_zh=3.0)
        @test (level .< 3.0f0) == (single .> 0)
        for tile_size in (0.004, 0.0013)
            out = joinpath(dir, "t$tile_size")
            tiles = redirect_stdout(devnull) do
                create_tiles(bounds, tile_size; overlap=0.0005)
            end
            redirect_stdout(devnull) do
                process_tiles(path, tiles, 3.0, 0.0, 0.0; output_dir=out,
                              datum_offset=0.0, baseline_tide_zh=2.0,
                              save_individual_maps=false, level_points=p,
                              baseline_points=b)
                merge_tiles_to_vrt([joinpath(out, "tile_$(lpad(t.index, 3, '0')).tif")
                                    for t in tiles], joinpath(out, "merged.vrt"))
            end
            merged = ArchGDAL.read(ds -> ArchGDAL.read(ds, 1), joinpath(out, "merged.vrt"))
            nx, ny = size(merged)
            @test any(k -> single[k .+ (1:nx), 1:ny] == merged, 0:1)
            @test any(==(1), merged) && any(==(2), merged)

            result = process_critical_tiles(path, tiles, joinpath(out, "c"); verbose=false,
                                            level_points=p, level_zh=3.0)
            redirect_stdout(devnull) do
                merge_tiles_to_vrt(result.files, joinpath(out, "c.vrt"))
            end
            tiled = ArchGDAL.read(ds -> ArchGDAL.read(ds, 1), joinpath(out, "c.vrt"))
            clipped = ifelse.(nodata, NaN32, min.(level, 10.0f0))
            nx, ny = size(tiled)
            @test any(k -> isequal(clipped[k .+ (1:nx), 1:ny], tiled), 0:1)
        end
    end

    # Scenario files.
    levels_file = """
        dem = "dem.tif"
        output = "out"
        bounds = [-8.70, 40.99, -8.69, 41.00]

        [scenario]
        datum_offset = 0.0
        [[scenario.level_point]]
        name = "North"
        lat = 40.998
        level_zh = 1.6
        source = "north source"
        reference = true
        [[scenario.level_point]]
        name = "South"
        lat = 40.992
        level_zh = 1.0
        source = "south source"

        [baseline]
        tide_zh = 0.5
        """
    mktempdir() do dir
        file = joinpath(dir, "scenario.toml")
        write(file, levels_file)
        config = load_config(file)
        @test (config.tide_zh, config.surge, config.slr) == (1.6, 0.0, 0.0)
        @test [q.name for q in config.level_points] == ["South", "North"]
        @test config.baseline_points === nothing && config.baseline_tide_zh == 0.5

        for (old, new, message) in (
                ("datum_offset = 0.0\n", "datum_offset = 0.0\ntide_zh = 1\n", "remove tide_zh"),
                ("[baseline]\ntide_zh = 0.5\n", "", "baseline.tide_zh"),
                ("[baseline]\ntide_zh = 0.5\n", "[baseline]\ntide_zh = 1.2\n",
                 "below the baseline"),
                ("[baseline]\ntide_zh = 0.5\n",
                 "[baseline]\ntide_zh = 0.5\n[[baseline.level_point]]\nname = 'x'\n",
                 "not both"),
                ("reference = true\n", "", "exactly one"))
            @test occursin(old, levels_file)
            write(file, replace(levels_file, old => new))
            err = try
                load_config(file); nothing
            catch e
                e
            end
            @test err isa ArgumentError && occursin(message, err.msg)
        end

        write(file, levels_file)
        write_test_dem(dir)
        redirect_stdout(devnull) do
            run_config(file)
        end
        tags = ArchGDAL.read(joinpath(dir, "out", "flood.tif")) do ds
            ArchGDAL.metadata(ds)
        end
        @test "LEVEL_POINTS=South, 40.992000 N, 1.000 m ZH: south source; " *
              "North, 40.998000 N, 1.600 m ZH (reference): north source" in tags
        @test any(t -> startswith(t, "LEVEL_INTERPOLATION=") && occursin("latitude", t), tags)
        @test "WATER_LEVEL_ZH=1.600" in tags && "FLOOD_THRESHOLD_NMM=1.600" in tags
        html = read(joinpath(dir, "out", "flood.html"), String)
        @test occursin("North 1.60 m, South 1.00 m", html)
    end
end
