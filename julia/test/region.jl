# Region files. Mirrors python/tests/test_region.py.

const MINIMAL_REGION = """
name = "Nowhere"
bounds = [-10.0, 40.0, -8.0, 42.0]
[datum]
chart = "LAT"
dem = "TVD"
dem_name = "Test 1900"
"""

const TEST_DAMAGE = """
[damage]
source = "x"
value_year = 2020
price_year = 2020
depths_m = [0, 1, 3]
[damage.max_eur_m2]
residential = 1000
commercial = 2000
industrial = 500.5
[damage.curves]
residential = [0, 0.5, 1]
commercial = [0, 1, 1]
industrial = [0, 0, 0.8]
"""

# The error that `f` throws.
thrown(f) = try f(); nothing catch e; e end

@testset "regions" begin
    mktempdir() do dir
        function region_file(text)
            path = joinpath(dir, "region.toml")
            write(path, text)
            return path
        end

        @testset "Portugal is the default" begin
            @test sprint(show, PORTUGAL) == "Region(\"Portugal\")"
            @test length(PORTUGAL.municipalities) == 308
            @test PORTUGAL.municipalities["0101"] == "Águeda"
            @test compute_thresholds(3.8, 0.6, 1.13).datum_offset == 2.0
            @test max_damage_eur_m2("residential") == 617.67784904323048 * (125.2 / 81.0)
        end

        @testset "values come from the region" begin
            region = load_region(region_file(MINIMAL_REGION * "offset = 1.5\n" * TEST_DAMAGE * """
                [landuse]
                name = "Test land use"
                tag = "tlu"
                field = "use_code"
                classes = [["1.2.", "residential"]]
                """))
            @test max_damage_eur_m2("commercial"; region) == 2000
            @test max_damage_eur_m2("none"; region) == 0
            @test damage_fraction(0.5, "residential"; region) ≈ 0.25
            @test damage_fraction(9.0, "industrial"; region) ≈ 0.8
            @test building_class(Dict(), "1.2.1.1"; region) == ("residential", "tlu:1.2.1.1")
            @test building_class(Dict(), "1.2.1.1") == ("industrial", "cos:1.2.1.1")
            @test compute_thresholds(3, 0, 0; region).flood_threshold == 1.5
        end

        @testset "what a region lacks is an error" begin
            region = load_region(region_file(MINIMAL_REGION))
            for (f, message) in (
                (() -> compute_thresholds(3, 0, 0; region)) => "datum.offset",
                (() -> max_damage_eur_m2("residential"; region)) => "Nowhere has no [damage]",
                (() -> building_class(Dict(), "1.1.1"; region)) => "no [landuse]",
                (() -> load_config(write_scenario(dir, "region = \"region.toml\"\n" *
                    SCENARIO * "[exposure]\nbuildings = \"b\"\n"))) => "no [damage]",
            )
                e = thrown(f)
                @test e isa ArgumentError && occursin(message, e.msg)
            end
        end

        @testset "Portugal is refused elsewhere" begin
            elsewhere = replace(SCENARIO,
                "[-8.70, 40.99, -8.69, 41.00]" => "[4.70, 52.99, 4.71, 53.00]")
            for (f, message) in (
                (() -> load_config(write_scenario(dir, elsewhere))) => "outside Portugal",
                (() -> run_simulation_on_vrt("no.vrt", 1, 0, 0, (4.70, 52.99, 4.71, 53.0))) =>
                    "outside Portugal",
                (() -> load_config(write_scenario(dir, "region = \"absent.toml\"\n" *
                    SCENARIO))) => "region file not found",
            )
                e = thrown(f)
                @test e isa ArgumentError && occursin(message, e.msg)
            end
        end

        @testset "mistakes are reported" begin
            for (text, message) in (
                "nam = \"x\"\n" * MINIMAL_REGION => "nam",
                replace(MINIMAL_REGION, "dem = \"TVD\"\n" => "") => "missing setting(s) in [datum]: dem",
                replace(MINIMAL_REGION, "TVD" => "t v") => "datum.dem",
                replace(MINIMAL_REGION, "-10.0" => "10.0") => "bounds",
                first(split(MINIMAL_REGION, "[datum]")) => "[datum]",
                MINIMAL_REGION * "[report]\nlanguages = [\"fr\"]\n" => "languages",
                MINIMAL_REGION * "[report]\nlanguages = [\"en\"]\n[report.en]\nnotes = \"x\"\n" => "notes",
                MINIMAL_REGION * replace(TEST_DAMAGE, "price_year = 2020" => "price_year = 2024") => "price_index",
                MINIMAL_REGION * replace(TEST_DAMAGE, "[0, 1, 3]" => "[0, 1, 1]") => "rise",
                MINIMAL_REGION * replace(TEST_DAMAGE, "[0, 1, 1]" => "[0, 1, 2]") => "curves.commercial",
                MINIMAL_REGION * replace(TEST_DAMAGE, "industrial = 500.5\n" => "") => "max_eur_m2",
            )
                e = thrown(() -> load_region(region_file(text)))
                @test e isa ArgumentError && occursin(message, e.msg)
            end
        end

        @testset "datum names reach the outputs" begin
            make_synthetic_dem(joinpath(dir, "dem.tif"))
            region_file(MINIMAL_REGION)
            result = run_config(write_scenario(dir, "region = \"region.toml\"\n" * SCENARIO))
            @test result["region"].name == "Nowhere"
            tags = ArchGDAL.read(joinpath(dir, "out", "flood.tif")) do ds
                ArchGDAL.metadata(ds)
            end
            @test any(startswith("FLOOD_THRESHOLD_TVD="), tags)
            @test !any(startswith("FLOOD_THRESHOLD_NMM="), tags)
            page = read(joinpath(dir, "out", "flood.html"), String)
            @test occursin("Test 1900", page)
            @test !occursin("Cascais", page) && !occursin("(ZH)", page)
        end
    end
end
