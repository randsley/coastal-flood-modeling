# Census sections. Mirrors python/tests/test_sections.py, with the same
# sections over the buildings of exposure.jl.

section_box(west, north, east, south) =
    [(west, north), (east, north), (east, south), (west, south), (west, north)]

const SECTIONS = [
    ("C", 5, 80, 8, [section_box(30, 55, 170, 119)]),
    ("A", 4, 100, 20, [section_box(30, 1, 58, 55), section_box(90, 5, 110, 20)]),
    ("B", 2, 50, 5, [section_box(58, 1, 90, 55)]),
]

function write_sections(path, sections=SECTIONS; code="BGRI2021")
    features = map(sections) do (id, buildings, residents, older, parts)
        coords = join(["[[" * join([string(lonlat(p...)) for p in ring], ", ") * "]]"
                       for ring in parts], ", ")
        """{"type": "Feature", "properties": {"$code": "$id",
            "N_EDIFICIOS_CLASSICOS": $buildings.0, "N_INDIVIDUOS": $residents.0,
            "N_INDIVIDUOS_65_OU_MAIS": $older.0},
            "geometry": {"type": "MultiPolygon", "coordinates": [$coords]}}"""
    end
    write(path, """{"type": "FeatureCollection", "features": [$(join(features, ",\n"))]}""")
    return path
end

@testset "census sections" begin
    mktempdir() do dir
        make_synthetic_dem(joinpath(dir, "dem.tif"))
        buildings = write_buildings(joinpath(dir, "b.geojson"))
        census = write_sections(joinpath(dir, "s.geojson"))
        case = joinpath(dir, "case.toml")
        write(case, """
            dem = "dem.tif"
            output = "out"
            bounds = $(collect(SYNTHETIC_BOUNDS))
            [scenario]
            tide_zh = $SCENARIO_TIDE
            surge = 0.0
            slr = 0.0
            datum_offset = $DATUM_OFFSET
            [baseline]
            tide_zh = $BASELINE_TIDE
            [exposure]
            buildings = "b.geojson"
            census = "s.geojson"
            """)
        meta = run_config(case)
        depth = joinpath(dir, "out", "depth.tif")
        records, exposure = assess_buildings(depth, buildings; include_dry=true)

        @testset "residents are shared among dwellings" begin
            @test length(records) == exposure["buildings_considered"] == 8
            @test exposure == assess_buildings(depth, buildings)[2]
            sections, summary = assess_sections(records, depth, census)
            a, b, c = sections
            @test [s["section_id"] for s in sections] == ["A", "B", "C"]
            @test a["residents_affected"] ≈ 60 rtol = 1e-5
            @test a["residents_65_affected"] ≈ 12 rtol = 1e-5
            @test (a["buildings_affected"], a["buildings_osm"]) == (3, 3)
            @test (b["buildings_affected"], b["residents_affected"]) == (1, 0.0)
            @test (c["buildings_affected"], c["residents_affected"]) == (1, 0.0)
            @test [s["whole"] for s in sections] == [true, true, false]
            @test sum(s["damage_eur"] for s in sections) ≈ exposure["damage_eur"]
            @test summary["residents_unplaced"] == 50
            @test summary["buildings_outside"] == 1
            @test summary["sections_affected_cut"] == 1
            @test (summary["whole_buildings_osm"], summary["whole_buildings_census"]) == (4, 6)
        end

        @testset "garages hold no residents" begin
            tags = Dict{String,Union{Nothing,String}}(k => nothing for k in CoastalFlood.TAG_KEYS)
            tags["building"] = "garage"
            fp = CoastalFlood.to_pixels([[[42.0 10.0; 48.0 10.0; 48.0 15.0; 42.0 10.0]]],
                                        [0.0, 1.0, 0.0, 0.0, 0.0, 1.0])
            record = CoastalFlood.building_record("g", tags, fp, Float32[0.5],
                                                  [0.0, 1.0, 0.0, 0.0, 0.0, 1.0], false)
            @test record["class"] == "residential" && !record["dwelling"]
        end

        @testset "a building on a shared edge is counted once" begin
            path = write_sections(joinpath(dir, "edge.geojson"), [
                ("A", 1, 10, 1, [section_box(40, 5, 45, 20)]),
                ("B", 1, 10, 1, [section_box(45, 5, 49, 20)]),
                ("D", 1, 10, 1, [section_box(40, 5, 49, 20)])])
            result, _ = assess_sections(records, depth, path)
            @test sum(s["buildings_osm"] for s in result) == 1
        end

        @testset "a layer without the census fields is refused" begin
            path = write_sections(joinpath(dir, "other.geojson"); code="other")
            @test_throws ArgumentError assess_sections(records, depth, path)
        end

        @testset "run_config writes the section table" begin
            lines = readlines(joinpath(dir, "out", "sections.csv"))
            @test startswith(lines[1], "section_id,whole,buildings_census,buildings_osm,")
            @test startswith(lines[2], "A,1,4,3,3,100,20,60.00,12.00,")
            @test meta["sections"]["sections"] == 3
        end
    end
end
