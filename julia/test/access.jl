# Roads, routes and critical sites. Mirrors python/tests/test_access.py, with
# the same roads and sites over the buildings and sections of the other suites.

function road_path(corners...; step=5)
    points = [Float64.(corners[1])]
    for ((c0, r0), (c1, r1)) in zip(corners, corners[2:end])
        n = max(abs(c1 - c0), abs(r1 - r0)) ÷ step
        append!(points, [(c0 + (c1 - c0) * k / n, r0 + (r1 - r0) * k / n) for k in 1:n])
    end
    return points
end

# (points, oneway, off_ground). The direct road from the station crosses the
# strip that floods 0.5 m deep to the far side; the bridge gets there too, over
# 2 km longer. The lane belongs to no network.
const DIRECT = (road_path((150, 12), (10, 12)), 0, 0)
const BRIDGE = (road_path((150, 12), (150, 115), (10, 115), (10, 12)), 0, 1)
const LANE = (road_path((101, 11), (103, 11); step=1), 0, 0)

const SITES = [("Quartel, \"novo\"", "fire_station", 150, 12), ("Escola", "school", 50, 12),
               ("Lar", "care_home", 12, 12), ("Clínica", "health_centre", 100, 12),
               ("Hospital", "hospital", 100, 60)]

function write_roads(path, roads=(DIRECT, BRIDGE, LANE))
    features = map(collect(roads)) do (points, oneway, off)
        coords = join([string(lonlat(p...)) for p in points], ", ")
        """{"type": "Feature", "properties": {"oneway": $oneway, "off_ground": $off},
            "geometry": {"type": "LineString", "coordinates": [$coords]}}"""
    end
    write(path, """{"type": "FeatureCollection", "features": [$(join(features, ",\n"))]}""")
    return path
end

function write_sites(path, sites=SITES)
    open(path, "w") do io
        println(io, "name,category,lon,lat")
        for (name, category, col, row) in sites
            lon, lat = lonlat(col, row)
            println(io, "\"", replace(name, "\"" => "\"\""), "\",$category,$lon,$lat")
        end
    end
    return path
end

make_graph(lines...; oneway=zeros(Int, length(lines))) = CoastalFlood.RoadGraph(
    [reduce(vcat, [Float64[x y] for (x, y) in line]) for line in lines],
    oneway, zeros(Int, length(lines)))

@testset "access" begin
    @testset "routes follow one-way streets and closures" begin
        a, b, c = (0.0, 0.0), (0.001, 0.0), (0.002, 0.0)
        g = make_graph([a, b, c], [c, (0.001, 0.0005), a]; oneway=[0, 1])
        all_open = trues(length(g.from))
        ia, ib, ic = (findfirst(i -> (g.x[i], g.y[i]) == p, eachindex(g.x)) for p in (a, b, c))
        step = 0.001 * 111320
        @test CoastalFlood.distances(g, [ia], all_open)[ic] ≈ 2step
        closed = copy(all_open)
        closed[2] = false  # b - c
        @test CoastalFlood.distances(g, [ia], closed)[ic] == Inf
        @test CoastalFlood.distances(g, [ic], closed)[ia] ≈ 2hypot(step, step / 2) rtol = 1e-6
        @test CoastalFlood.distances(g, [ia, ic], all_open)[ib] ≈ step
        @test CoastalFlood.distances(g, Int[], all_open)[ia] == Inf
    end

    @testset "the shortest of parallel roads wins" begin
        a, b = (0.0, 0.0), (0.001, 0.0)
        g = make_graph([a, b], [a, b], [a, (0.0005, 0.001), b])
        @test CoastalFlood.distances(g, [1], trues(length(g.from)))[findfirst(==(0.001), g.x)] ≈ 111.32
    end

    @testset "the heap returns its items in order" begin
        heap = Tuple{Float64,Int}[]
        items = [(Float64((7919i) % 101), i) for i in 1:200]
        foreach(x -> CoastalFlood.heap_push!(heap, x), items)
        @test [CoastalFlood.heap_pop!(heap) for _ in items] == sort(items)
        @test isempty(heap)
    end

    @testset "points take the nearest vertex of the main network" begin
        g = make_graph([(0, 0), (0.001, 0), (0.002, 0)], [(0.001, 0.0005), (0.0011, 0.0005)])
        main = CoastalFlood.main_part(g)
        @test main == [true, true, false, false, true]
        @test CoastalFlood.nearest_vertices(g, [0.00105, 0.5], [0.0005, 0.5], main) == [2, 0]
    end

    @testset "access classes" begin
        class = CoastalFlood.access_class
        @test class(100.0, 100.0, 2000.0) == class(100.0, 2100.0, 2000.0) == "reachable"
        @test class(100.0, 2100.5, 2000.0) == "detour"
        @test class(100.0, Inf, 2000.0) == "cut_off"
        @test class(Inf, Inf, 2000.0) == "unknown"
    end

    mktempdir() do dir
        make_synthetic_dem(joinpath(dir, "dem.tif"))
        buildings = write_buildings(joinpath(dir, "b.geojson"))
        census = write_sections(joinpath(dir, "s.geojson"))
        network = write_roads(joinpath(dir, "roads.geojson"))
        sites = write_sites(joinpath(dir, "sites.csv"))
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
            [access]
            network = "roads.geojson"
            sites = "sites.csv"
            emergency_depth = 0.6
            """)
        meta = run_config(case)
        depth = joinpath(dir, "out", "depth.tif")
        records, _ = assess_buildings(depth, buildings; include_dry=true)
        sections, _ = assess_sections(records, depth, census)
        assess(; roads=network, sites_path=sites, options...) =
            assess_access(records, depth, roads; sites_path, sections, options...)

        @testset "flooded roads cut buildings off" begin
            result = assess(; emergency_depth=0.6, car_depth=0.3)
            access = Dict(r["building_id"] => b for (r, b) in zip(records, result["buildings"]))
            @test access["house"]["access_emergency"] == "reachable"
            @test access["house"]["access_car"] == "cut_off"
            @test access["sea"]["access_emergency"] == "reachable"
            @test access["sea"]["access_car"] == "detour"
            @test access["sea"]["distance_car_m"] > access["sea"]["distance_dry_m"] + 2000
            @test access["upland"]["access_car"] == "reachable"
            @test access["upland"]["distance_dry_m"] ≈ 50 * 0.0001 * 111320 * cosd(41) rtol = 0.05
            @test access["pond"]["access_car"] == "unknown"

            summary = result["summary"]
            @test summary["road_km_closed_emergency"] == 0.0
            @test summary["road_km_closed_car"] == summary["road_km_flooded"] > 0.15
            @test Set(r["closed_to"] for r in result["roads"]) == Set(["car"])
            a = result["sections"][1]
            @test a["residents_cut_off_car"] ≈ 60 rtol = 1e-5
            @test a["residents_65_cut_off_car"] ≈ 12 rtol = 1e-5
            @test a["residents_cut_off_dry_car"] == a["residents_cut_off_emergency"] == 0.0
        end

        @testset "site status" begin
            result = assess(; emergency_depth=0.4)
            @test Dict(s["name"] => (s["status"], s["access_emergency"]) for s in result["sites"]) ==
                  Dict("Quartel, \"novo\"" => ("operational", "reachable"),
                       "Escola" => ("flooded", "cut_off"), "Lar" => ("operational", "detour"),
                       "Clínica" => ("operational", "reachable"),
                       "Hospital" => ("unknown", "unknown"))
            @test result["sections"][1]["access"] == "partly_cut_off"

            # Without the bridge there is no way round.
            low = write_roads(joinpath(dir, "low.geojson"), (DIRECT, (BRIDGE[1], 0, 0)))
            @test assess(; roads=low, emergency_depth=0.4)["sites"][3]["status"] == "cut_off"

            one = write_sites(joinpath(dir, "one.csv"), [
                ("Quartel", "fire_station", 50, 12), ("Clínica", "health_centre", 100, 12)])
            result = assess(; sites_path=one, emergency_depth=0.6)
            @test result["summary"]["bases_flooded"] == 1
            @test [s["status"] for s in result["sites"]] == ["flooded", "cut_off"]

            half = write_sites(joinpath(dir, "half.csv"), [SITES[1], ("Escola", "school", 62, 22)])
            school = assess(; sites_path=half)["sites"][2]
            @test school["depth_m"] ≈ 0.5 && school["status"] == "flooded"
        end

        @testset "bad inputs are refused" begin
            none = write_sites(joinpath(dir, "none.csv"), SITES[2:end])
            @test_throws ArgumentError assess(; sites_path=none)
            odd = write_sites(joinpath(dir, "odd.csv"), [("X", "castle", 1, 1)])
            @test_throws ArgumentError assess(; sites_path=odd)
            @test_throws ArgumentError assess(; roads=buildings)
        end

        @testset "the impact map holds every layer" begin
            odd = write_sites(joinpath(dir, "script.csv"),
                              [SITES; ("</script><b>\\", "school", 100, 12)])
            access = assess(; sites_path=odd, emergency_depth=0.6)
            file = save_impact_map(records, depth, meta["exposure"],
                                   Dict("tide_zh" => 3.8, "surge" => 0, "slr" => 1),
                                   joinpath(dir, "map.html"); access)
            text = split(split(read(file, String), "type=\"application/json\">")[2], "</script>")[1]
            @test endswith(text, "}") && occursin("\"\\u003c/script>\\u003cb>\\\\\"", text)
            data = CoastalFlood.impact_data(records, depth, meta["exposure"],
                Dict("tide_zh" => 3.8, "surge" => 0, "slr" => 1); access)
            @test data["sites"][2]["distance_car_m"] === nothing
            @test data["totals"]["residents_affected"] === nothing
            ids = [b["id"] for b in data["buildings"]]
            @test "sea" in ids && !("upland" in ids)
            @test length(data["roads"]) == 1 && data["roads"][1]["depth_m"] == 0.5
            @test_throws ArgumentError CoastalFlood.write_json(IOBuffer(), NaN)
        end

        @testset "depth images keep the greatest depth" begin
            @test CoastalFlood.block_maxima(Float32[NaN 0.2 NaN; 0.7 NaN NaN; NaN NaN 1], 2) ==
                  Float32[0.7 0; 0 1]
            images, bounds = CoastalFlood.depth_images(depth; max_pixels=2134)
            (south, west), (north, east) = only(images)["bounds"]
            @test (north, west) == (bounds[2][1], bounds[1][2])
            @test east - west ≈ 162 * PIXEL_DEG
        end

        @testset "maps of more than 2^31 pixels" begin
            vrt = joinpath(dir, "large.vrt")
            write(vrt, """<VRTDataset rasterXSize="50000" rasterYSize="50000">
                <GeoTransform>-9, 0.0001, 0, 42, 0, -0.0001</GeoTransform>
                <VRTRasterBand dataType="Byte" band="1"/></VRTDataset>""")
            blocks = Int[]
            CoastalFlood.raster_images((_, k) -> (push!(blocks, k); nothing), vrt, 40_000_000)
            @test unique(blocks) == [8]
        end

        @testset "water images leave new land to the depth layer" begin
            mask = zeros(UInt8, 8, 5)
            mask[1:3, :] .= CLASS_BASELINE
            mask[4, :] .= CLASS_NEW   # in the second block with the sea
            @test CoastalFlood.water_blocks(mask, 2) ==
                  [trues(1, 3); falses(3, 3)]
            with_water = CoastalFlood.impact_data(records, depth, meta["exposure"],
                Dict("tide_zh" => 3.8, "surge" => 0, "slr" => 1);
                mask_path=joinpath(dir, "out", "flood.tif"))
            @test !isempty(with_water["water"])
        end

        @testset "municipalities gather their sections" begin
            section(code, affected, residents, members) = Dict{String,Any}(
                "section_id" => code, "buildings_affected" => affected, "damage_eur" => 1.0,
                "residents_affected" => residents, "members" => members)
            buildings = [Dict{String,Any}("anchor" => a, "flooded_pixels" => n)
                         for (a, n) in (((-8.7, 40.6), 1), ((-8.6, 40.8), 3), ((0.0, 0.0), 0))]
            parts = [section("01050100101", 1, 10.0, [1, 3]),
                     section("01050100102", 1, 4.96, [2]),
                     section("01100100101", 0, 0.0, Int[]),
                     section("99990100101", 1, 40.0, [2])]
            rows = CoastalFlood.municipality_rows(buildings, parts)
            @test [r["name"] for r in rows] == ["9999", "Aveiro"]   # Ílhavo is unaffected
            @test rows[2]["buildings_affected"] == 2
            @test rows[2]["residents_affected"] ≈ 14.96   # not rounded: the page does that
            @test (rows[2]["lon"], rows[2]["lat"]) == (-8.65, 40.7)
            cut = Dict("sections" => [Dict("residents_cut_off_emergency" => v)
                                      for v in (0.0, 0.0, 7.0, 0.0)])
            ilhavo = CoastalFlood.municipality_rows(buildings, parts, cut)[end]
            @test ilhavo["name"] == "Ílhavo" && ilhavo["lat"] === nothing
        end

        @testset "run_config writes the access outputs" begin
            @test isfile(joinpath(dir, "out", "impact_map.html"))
            page = read(joinpath(dir, "out", "report.html"), String)
            @test occursin("\"level_m\":", page) && !occursin("@@DATA@@", page)
            @test meta["access"]["depth_limits_m"] == Dict("emergency" => 0.6, "car" => 0.3)
            ArchGDAL.read(joinpath(dir, "out", "access.gpkg")) do ds
                @test ArchGDAL.nfeature(ArchGDAL.getlayer(ds, "roads")) > 0
                @test ArchGDAL.nfeature(ArchGDAL.getlayer(ds, "buildings")) > 0
            end
            rows = readlines(joinpath(dir, "out", "sites.csv"))
            @test endswith(rows[2], ",\"Quartel, \"\"novo\"\"\"")
            @test occursin("cut_off", rows[3])
            @test occursin(",60.00,", readlines(joinpath(dir, "out", "sections_access.csv"))[2])
        end
    end
end
