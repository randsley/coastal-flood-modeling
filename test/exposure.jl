# Exposure and damage: classes, curves, footprints, and buildings on the
# synthetic DEM. Mirrors python/tests/test_exposure.py, with the same buildings.

# (name, tags, [exterior, hole...]) with corners in 0-based pixel coordinates
# (col, row) of the synthetic DEM. The strip, columns 40-59, floods 0.5 m deep;
# the sea is baseline water with no depth; the pond and the upland stay dry.
const BUILDINGS = [
    ("house", ["building" => "house"], [[(42, 10), (48, 10), (48, 15), (42, 15)]]),
    ("half", ["building" => "retail"], [[(55, 20), (65, 20), (65, 24), (55, 24)]]),
    ("upland", ["building" => "house"], [[(100, 10), (105, 10), (105, 14), (100, 14)]]),
    ("pond", ["building" => "yes"], [[(105, 75), (110, 75), (110, 80), (105, 80)]]),
    ("roof", ["building" => "roof"], [[(50, 30), (53, 30), (53, 33), (50, 33)]]),
    ("shed", ["building" => "shed"],
     [[(44.2, 50.2), (44.6, 50.2), (44.6, 50.6), (44.2, 50.6)]]),
    ("bakery", ["building" => "yes", "shop" => "bakery"],
     [[(40, 60), (50, 60), (50, 70), (40, 70)], [(43, 63), (47, 63), (47, 67), (43, 67)]]),
    ("sea", ["building" => "yes"], [[(10, 10), (15, 10), (15, 15), (10, 15)]]),
]

lonlat(col, row) = [ORIGIN_LON + col * PIXEL_DEG, ORIGIN_LAT - row * PIXEL_DEG]

function write_buildings(path, buildings=BUILDINGS)
    features = map(buildings) do (name, tags, rings)
        props = join(["\"id\": \"$name\""; ["\"$k\": \"$v\"" for (k, v) in tags]], ", ")
        coords = join(["[" * join([string(lonlat(p...)) for p in [ring; ring[1:1]]], ", ") * "]"
                       for ring in rings], ", ")
        """{"type": "Feature", "properties": {$props},
            "geometry": {"type": "Polygon", "coordinates": [$coords]}}"""
    end
    write(path, """{"type": "FeatureCollection", "features": [$(join(features, ",\n"))]}""")
    return path
end

pixel_area_at(row) = pixel_dimensions_m(
    [ORIGIN_LON, PIXEL_DEG, 0.0, ORIGIN_LAT, 0.0, -PIXEL_DEG], ORIGIN_LAT - row * PIXEL_DEG)[3]

@testset "exposure" begin
    @testset "classes follow the building tag, then the use tags" begin
        d(pairs...) = Dict{String,Union{Nothing,String}}(pairs...)
        @test building_class(d("building" => "house")) == ("residential", "building")
        @test building_class(d("building" => "warehouse")) == ("industrial", "building")
        @test building_class(d("building" => "roof")) == ("none", "building")
        @test building_class(d("building" => "yes", "shop" => "bakery")) == ("commercial", "shop")
        @test building_class(d("building" => "yes", "craft" => "carpenter")) == ("industrial", "craft")
        @test building_class(d("building" => "house", "shop" => "x")) == ("residential", "building")
        @test building_class(d("building" => "yes", "shop" => nothing)) == ("residential", "default")
        @test building_class(d()) == ("residential", "default")
    end

    @testset "land use decides only when no tag does" begin
        untagged = Dict("building" => "yes")
        @test building_class(untagged, "1.2.1.1") == ("industrial", "cos:1.2.1.1")
        @test building_class(untagged, "1.2.1.2") == ("commercial", "cos:1.2.1.2")
        @test building_class(untagged, "1.1.2.1") == ("residential", "cos:1.1.2.1")
        @test building_class(untagged, "2.1.1.1") == ("residential", "default")
        @test building_class(untagged, "1.5.1.1") == ("residential", "default")
        @test building_class(Dict("building" => "house"), "1.2.1.1") == ("residential", "building")
    end

    @testset "locate sorts points into polygons" begin
        ring(points...) = reduce(vcat, [Float64[x y] for (x, y) in (points..., points[1])])
        outer, hole = ring((0, 0), (4, 0), (4, 4), (0, 4)), ring((1, 1), (2, 1), (2, 2), (1, 2))
        far, late = ring((6, 0), (8, 0), (7, 3)), ring((3, 0), (9, 0), (9, 9), (3, 9))
        xs, ys = [7.0, 0.5, 1.5, 3.5, 20.0, 5.0], [1.0, 3.0, 1.5, 0.5, 1.0, 8.0]
        @test CoastalFlood.locate(xs, ys, [[[outer, hole], [far]], [[late]]]) == [[1, 2, 4], [6]]
        @test CoastalFlood.locate(Float64[], Float64[], [[[outer]]]) == [Int[]]
    end

    @testset "damage curves match the JRC table" begin
        @test damage_fraction.([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0], "residential") ==
              [0.0, 0.25, 0.4, 0.5, 0.6, 0.75, 0.85, 0.95, 1.0]
        @test damage_fraction(0.25, "residential") ≈ 0.125
        @test damage_fraction(2.5, "industrial") ≈ 0.61
        @test damage_fraction.([-1.0, 9.0, NaN], "commercial") == [0.0, 1.0, 0.0]
    end

    @testset "maximum damage is brought to 2025 prices" begin
        @test PRICE_FACTOR ≈ 125.2 / 81.0
        @test max_damage_eur_m2("residential") ≈ 617.67784904323048 * 125.2 / 81.0
        @test max_damage_eur_m2("none") == 0.0
    end

    @testset "WKB polygons and multipolygons are read" begin
        ring(points; T=htol) = vcat(reinterpret(UInt8, [T(UInt32(length(points)))]),
                                    (reinterpret(UInt8, T.(Float64[x, y])) for (x, y) in points)...)
        square = [(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)]
        hole = [(1, 1), (2, 1), (2, 2), (1, 2), (1, 1)]
        polygon = vcat(0x01, reinterpret(UInt8, htol.(UInt32[3, 2])), ring(square), ring(hole))
        big = vcat(0x00, reinterpret(UInt8, hton.(UInt32[3, 1])),
                   ring([(x + 10, y) for (x, y) in square]; T=hton))
        multi = vcat(0x01, reinterpret(UInt8, htol.(UInt32[6, 2])), polygon, big)

        (rings,) = CoastalFlood.parse_wkb_polygons(polygon)
        @test size.(rings) == [(5, 2), (5, 2)]
        polygons = CoastalFlood.parse_wkb_polygons(multi)
        @test length(polygons) == 2 && polygons[2][1][2, :] == [14.0, 0.0]
        @test_throws ArgumentError CoastalFlood.parse_wkb_polygons(
            vcat(0x01, reinterpret(UInt8, htol.(UInt32[1])), zeros(UInt8, 16)))
    end

    @testset "footprint takes the pixel centres inside it" begin
        gt = [0.0, 1.0, 0.0, 10.0, 0.0, -1.0]
        function pixels(rings...)
            polygons = [[reduce(vcat, [[Float64(c) (10.0 - r)] for (c, r) in [ring; ring[1:1]]])
                         for ring in rings]]
            return CoastalFlood.footprint_pixels(CoastalFlood.to_pixels(polygons, gt), 10, 10)
        end
        square = [(2, 3), (5, 3), (5, 6), (2, 6)]
        @test pixels(square) == [(r, c) for r in 3:5 for c in 2:4]
        @test (4, 3) ∉ pixels(square, [(3, 4), (4, 4), (4, 5), (3, 5)])
        @test pixels([(7.1, 1.1), (7.4, 1.1), (7.4, 1.4), (7.1, 1.4)]) == [(1, 7)]
        @test pixels([(8, 8), (12, 8), (12, 12), (8, 12)]) == [(8, 8), (8, 9), (9, 8), (9, 9)]
    end

    mktempdir() do tmp
        dem_path = joinpath(tmp, "dem.tif")
        make_synthetic_dem(dem_path)
        mask, depth, gt, meta = run_on_synthetic(dem_path; return_depth=true)
        depth_path = joinpath(tmp, "depth.tif")
        save_depth_geotiff(depth, gt, meta, depth_path)
        buildings = write_buildings(joinpath(tmp, "buildings.geojson"))

        @testset "buildings on the synthetic DEM" begin
            records, summary = assess_buildings(depth_path, buildings)
            by_id = Dict(r["building_id"] => r for r in records)
            @test sort!(collect(keys(by_id))) == ["bakery", "half", "house", "roof", "shed"]
            @test summary["buildings_considered"] == length(BUILDINGS)
            @test summary["buildings_affected"] == 5

            house = by_id["house"]
            @test (house["class"], house["pixels"], house["flooded_pixels"]) == ("residential", 30, 30)
            @test house["depth_max_m"] ≈ 0.5 && house["depth_mean_m"] ≈ 0.5
            @test house["damage_fraction"] ≈ 0.25
            area = 30 * pixel_area_at(12.5)
            @test house["footprint_m2"] ≈ area rtol = 1e-6
            @test house["damage_eur"] ≈ 0.25 * area * max_damage_eur_m2("residential") rtol = 1e-6

            half = by_id["half"]
            @test (half["class"], half["pixels"], half["flooded_pixels"]) == ("commercial", 40, 20)
            @test half["flooded_share"] == 0.5
            @test half["damage_fraction"] ≈ 0.15 / 2

            @test by_id["roof"]["class"] == "none" && by_id["roof"]["damage_eur"] == 0.0
            @test (by_id["shed"]["class"], by_id["shed"]["pixels"]) == ("industrial", 1)
            @test by_id["shed"]["footprint_m2"] ≈ 0.16 * pixel_area_at(50.4) rtol = 1e-6
            @test (by_id["bakery"]["class"], by_id["bakery"]["class_source"],
                   by_id["bakery"]["pixels"]) == ("commercial", "shop", 84)
            @test summary["damage_eur"] ≈ sum(r["damage_eur"] for r in records)
            @test summary["by_class"]["commercial"]["buildings"] == 2
        end

        @testset "land use classifies untagged buildings" begin
            path = write_buildings(joinpath(tmp, "more.geojson"), [BUILDINGS;
                ("bare", ["building" => "yes"], [[(42, 100), (46, 100), (46, 104), (42, 104)]]);
                ("marsh", ["building" => "yes"], [[(95, 6), (97, 6), (97, 8), (95, 8)]])])
            function write_landuse(name; code="cos25v1_n4_c")
                parts = map((("1.2.1.1", 30, 55, 170, 119), ("8.1.2.1", 90, 5, 110, 20))) do (v, w, n, e, s)
                    ring = join(string.([lonlat(w, n), lonlat(e, n), lonlat(e, s),
                                         lonlat(w, s), lonlat(w, n)]), ", ")
                    """{"type": "Feature", "properties": {"$code": "$v"},
                        "geometry": {"type": "Polygon", "coordinates": [[$ring]]}}"""
                end
                write(joinpath(tmp, name),
                      """{"type": "FeatureCollection", "features": [$(join(parts, ", "))]}""")
                return joinpath(tmp, name)
            end
            records, summary = assess_buildings(depth_path, path; include_dry=true,
                                                landuse_path=write_landuse("cos.geojson"))
            by_id = Dict(r["building_id"] => r for r in records)
            @test summary["by_class"]["industrial"]["buildings"] == 2
            @test by_id["bare"]["class_source"] == "cos:1.2.1.1"
            @test by_id["bakery"]["class_source"] == "shop"
            @test by_id["marsh"]["class"] == "residential" && !by_id["marsh"]["dwelling"]
            @test by_id["upland"]["dwelling"]
            @test_throws ArgumentError assess_buildings(
                depth_path, path; landuse_path=write_landuse("no.geojson"; code="landuse"))
        end

        @testset "buildings in another CRS are refused" begin
            other = joinpath(tmp, "b3857.gpkg")
            ArchGDAL.create(other; driver=ArchGDAL.getdriver("GPKG")) do ds
                layer = ArchGDAL.createlayer(name="b", dataset=ds, geom=ArchGDAL.wkbPolygon,
                                             spatialref=ArchGDAL.importEPSG(3857))
                ArchGDAL.addfeature(layer) do f
                    ArchGDAL.setgeom!(f, ArchGDAL.createpolygon(
                        [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 0.0)]))
                end
            end
            @test_throws ArgumentError assess_buildings(depth_path, other)
        end
    end

    mktempdir() do dir
        @testset "run_config writes the building outputs" begin
            make_synthetic_dem(joinpath(dir, "dem.tif"))
            write_buildings(joinpath(dir, "buildings.geojson"))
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
                buildings = "buildings.geojson"
                """)
            meta = run_config(case)
            ArchGDAL.read(joinpath(dir, "out", "buildings.gpkg")) do ds
                layer = ArchGDAL.getlayer(ds, "buildings")
                @test ArchGDAL.nfeature(layer) == 5
                @test ArchGDAL.getgeomtype(layer) == ArchGDAL.wkbMultiPolygon
                item = ArchGDAL.GDAL.gdalgetmetadataitem(Ptr{Cvoid}(layer.ptr), "DAMAGE_SOURCE", C_NULL)
                @test occursin("Huizinga", item)
            end
            lines = readlines(joinpath(dir, "out", "buildings_by_class.csv"))
            @test lines[1] == "class,buildings_affected,flooded_footprint_m2,damage_eur_2025"
            @test startswith(lines[end], "all,5,")
            @test parse(Float64, split(lines[end], ",")[4]) ≈ meta["exposure"]["damage_eur"] atol = 0.01
        end
    end
end
