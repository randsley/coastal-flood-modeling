# Tests for scenario files and the command line.

const SCENARIO = """
dem = "dem.tif"
output = "out"
bounds = [-8.70, 40.99, -8.69, 41.00]

[scenario]
tide_zh = 1
surge = 0.5
slr = 0.0
datum_offset = 0.0
"""

function write_scenario(dir, text)
    path = joinpath(dir, "scenario.toml")
    write(path, text)
    return path
end

@testset "scenario files" begin
    mktempdir() do dir
        config = load_config(write_scenario(dir, SCENARIO))
        @test config.dem == joinpath(dir, "dem.tif")
        @test config.tide_zh === 1.0
        @test config.baseline_tide_zh === nothing
        @test config.tile_size === nothing

        for (text, message) in (
            "downsampel = 4\n" * SCENARIO => "downsampel",
            SCENARIO * "sl = 1.0\n" => "sl",
            SCENARIO * "[tile]\nsize = 0.1\n" => "tile",
            SCENARIO * "[tiles]\noverlap = 0.1\n" => "tiles.size",
            replace(SCENARIO, "datum_offset = 0.0" => "") => "scenario.datum_offset",
            replace(SCENARIO, "40.99, -8.69" => "41.99, -8.69") => "bounds",
        )
            error = try
                load_config(write_scenario(dir, text))
            catch e
                e
            end
            @test error isa ArgumentError && occursin(message, error.msg)
        end

        args(path, more...) = ["run", "--config", path, more...]
        scenario = write_scenario(dir, SCENARIO)
        redirect_stderr(devnull) do
            @test CoastalFlood.main(args(scenario)) == 1      # no DEM yet
            @test CoastalFlood.main(["run"]) == 2
            @test CoastalFlood.main(args(scenario, "--outptu", "x")) == 2
        end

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

        band(path) = ArchGDAL.read(ds -> ArchGDAL.read(ds, 1), path)
        @test CoastalFlood.main(args(scenario)) == 0
        mask = band(joinpath(dir, "out", "flood.tif"))
        @test all(==(CLASS_BASELINE), mask[1:40, :])
        @test all(==(CLASS_NEW), mask[41:60, :])
        @test isfile(joinpath(dir, "out", "flood.html"))

        tiled = write_scenario(dir, SCENARIO * "[tiles]\nsize = 0.004\noverlap = 0.001\n")
        @test CoastalFlood.main(args(tiled, "--output", joinpath(dir, "t"))) == 0
        @test band(joinpath(dir, "t", "merged.vrt")) == mask
        @test isfile(joinpath(dir, "t", "tile_index.html"))

        # A published total water level instead of tide, surge and rise.
        level = replace(SCENARIO, "tide_zh = 1\nsurge = 0.5\nslr = 0.0\n" =>
                        "level_zh = 1.5\nlevel_source = \"a published total\"\n")
        baseline = "[baseline]\ntide_zh = 1\n"
        for (text, message) in (
            level => "baseline.tide_zh",
            replace(level, "level_zh = 1.5" => "level_zh = 1.5\nslr = 0.2") * baseline =>
                "not both",
            replace(level, "level_source = \"a published total\"\n" => "") * baseline =>
                "scenario.level_source",
            level * "slr_reference = \"AR6\"\n" * baseline => "use level_source",
            SCENARIO * "level_source = \"x\"\n" => "needs level_zh",
            SCENARIO * "tide_source = 3.8\n" => "must be text",
            replace(SCENARIO, "surge = 0.5\n" => "") => "scenario.surge",
        )
            error = try
                load_config(write_scenario(dir, text))
            catch e
                e
            end
            @test error isa ArgumentError && occursin(message, error.msg)
        end

        tags(path) = ArchGDAL.read(path) do ds
            Dict(split(t, "="; limit=2) for t in ArchGDAL.metadata(ds))
        end
        parts = write_scenario(dir, SCENARIO * "tide_source = \"t\"\nsurge_source = \"s\"\n" *
                               "slr_reference = \"r\"\n" * baseline)
        @test CoastalFlood.main(args(parts, "--output", joinpath(dir, "parts"))) == 0
        tags_a = tags(joinpath(dir, "parts", "flood.tif"))
        config = load_config(write_scenario(dir, level * baseline))
        @test (config.tide_zh, config.surge, config.slr) == (1.5, 0.0, 0.0)
        @test config.level_zh == 1.5 && config.sources == Dict("level" => "a published total")
        totals = write_scenario(dir, level * baseline)
        @test CoastalFlood.main(args(totals, "--output", joinpath(dir, "level"))) == 0
        @test band(joinpath(dir, "level", "flood.tif")) == band(joinpath(dir, "parts", "flood.tif"))
        tags_b = tags(joinpath(dir, "level", "flood.tif"))
        @test (tags_a["TIDE_SOURCE"], tags_a["SURGE_SOURCE"], tags_a["SLR_REFERENCE"]) ==
              ("t", "s", "r")
        @test tags_b["LEVEL_SOURCE"] == "a published total"
        @test tags_b["WATER_LEVEL_ZH"] == "1.500"
        for key in ("FLOOD_THRESHOLD_NMM", "BASELINE_THRESHOLD_NMM", "AREA_NEW_KM2")
            @test tags_a[key] == tags_b[key]
        end
        @test occursin("Total water level: 1.5m (ZH)",
                       read(joinpath(dir, "level", "flood.html"), String))
    end
end
