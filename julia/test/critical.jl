# Tests for the critical-level raster.

# A rough DEM without a random-number generator, the same on every Julia version:
# heights 0.0 to 5.0 in steps of 0.1, and NoData in about one pixel in twenty.
function rough_dem(seed, nx=80, ny=60)
    dem = Float32[mod(7919x + 104729y + 31seed * x * y, 51) / 10 for x in 1:nx, y in 1:ny]
    nodata = [mod(13x + 17y * seed + 3, 20) == 0 for x in 1:nx, y in 1:ny]
    nodata[1:4, :] .= iseven(seed)    # NoData outside the coverage, or not
    dem[nodata] .= CoastalFlood.NODATA_FILL
    return dem, nodata
end

@testset "critical level" begin
    for seed in 0:5
        dem, nodata = rough_dem(seed)
        level = critical_level(dem; nodata_mask=nodata)
        levels = vcat(unique(dem[.!nodata]), range(-1, 6; length=50))
        @test length(levels) >= 50
        @test all(x -> (level .< Float32(x)) == connected_flood(dem, x; nodata_mask=nodata),
                  levels)
    end

    # A basin behind a 3 m ridge, reached only through a known shared level.
    dem = fill(3.0f0, 7, 5)
    dem[2:6, 2:4] .= 1.0f0
    @test all(==(3.0f0), critical_level(dem)[2:6, 2:4])
    seeds = fill(Inf32, size(dem))
    seeds[4, 3] = 0.5f0
    level = critical_level(dem; seed_levels=seeds)
    @test all(==(1.0f0), level[2:6, 2:4]) && all(==(3.0f0), level[:, 1])
    @test all(isinf, critical_level(dem; border_allowed=falses(size(dem))))

    # Tiles equal a single pass: a winding channel crosses tile borders many times.
    mktempdir() do dir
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
        band(p) = ArchGDAL.read(ds -> ArchGDAL.read(ds, 1), p)
        geotransform(p) = ArchGDAL.read(ArchGDAL.getgeotransform, p)
        # The last bounds are off the pixel grid: the cores leave out the
        # outermost pixels, which are still the region's edge.
        for (tile_size, bounds) in ((0.004, (-8.70, 40.99, -8.688, 41.0)),
                               (0.0013, (-8.70, 40.99, -8.688, 41.0)),
                               (0.004, (-8.69996, 40.99004, -8.68806, 40.99997)))
            level, mask, single_gt, crs = critical_level_on_vrt(path, bounds)
            single = save_critical_geotiff(level, mask, single_gt, crs,
                                           joinpath(dir, "single.tif"); maximum=4.0)
            full = band(single)
            @test maximum(filter(!isnan, full)) == 4.0f0
            out = mkpath(joinpath(dir, "$(tile_size)_$(bounds[1])"))
            tiles = redirect_stdout(devnull) do
                create_tiles(bounds, tile_size; overlap=0.0005)
            end
            result = process_critical_tiles(path, tiles, out; maximum=4.0, verbose=false)
            @test result.rounds > 1
            merged = joinpath(out, "merged.vrt")
            redirect_stdout(devnull) do
                merge_tiles_to_vrt(result.files, merged)
            end
            tiled, gt = band(merged), geotransform(merged)
            x = round(Int, (gt[1] - single_gt[1]) / single_gt[2])
            y = round(Int, (gt[4] - single_gt[4]) / single_gt[6])
            @test 0 <= x <= 1 && 0 <= y <= 1
            @test isequal(tiled, full[x .+ (1:size(tiled, 1)), y .+ (1:size(tiled, 2))])
        end
    end

    # Reads are made of whole blocks, and keep the pixels GDAL's decimated read keeps.
    mktempdir() do dir
        path = joinpath(dir, "tiled.tif")
        values = Float32[x + 100y for x in 1:90, y in 1:70]
        ArchGDAL.create(path; driver=ArchGDAL.getdriver("GTiff"), width=90, height=70,
                        nbands=1, dtype=Float32,
                        options=["TILED=YES", "BLOCKXSIZE=16", "BLOCKYSIZE=16"]) do ds
            ArchGDAL.write!(ArchGDAL.getband(ds, 1), values)
        end
        ArchGDAL.read(path) do ds
            band = ArchGDAL.getband(ds, 1)
            for ds_factor in (1, 3, 4)
                w, h = 81 ÷ ds_factor * ds_factor, 61 ÷ ds_factor * ds_factor
                out_w, out_h = w ÷ ds_factor, h ÷ ds_factor
                expected = Matrix{Float32}(undef, out_w, out_h)
                ArchGDAL.read!(band, expected, 5, 7, w, h)
                @test CoastalFlood.read_in_blocks(band, 5, 7, w, h, out_w, out_h) == expected
            end
        end
    end

    mktempdir() do dir
        for (text, message) in ("critical_level_max = 1e5\n" * SCENARIO => "critical_level_max",
                                "critical_level_max = inf\n" * SCENARIO => "critical_level_max",
                                "critical_level_maximum = 4\n" * SCENARIO =>
                                    "critical_level_maximum")
            error = try
                load_config(write_scenario(dir, text))
            catch e
                e
            end
            @test error isa ArgumentError && occursin(message, error.msg)
        end
        config = load_config(write_scenario(dir, SCENARIO))
        @test !config.critical_level && config.critical_level_max == 10.0
    end
end
