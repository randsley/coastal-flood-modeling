"""Exposure and damage: classes, curves, footprints, and buildings on the
synthetic DEM."""

import json
import struct

import numpy as np
import pyogrio
import pytest
import rasterio
from coastal_flood import (
    PRICE_FACTOR,
    assess_buildings,
    building_class,
    damage_fraction,
    max_damage_eur_m2,
    pixel_dimensions_m,
    run_config,
    save_depth_geotiff,
)
from coastal_flood.exposure import (
    footprint_pixels,
    locate,
    parse_wkb_polygons,
    to_pixels,
)
from rasterio.transform import from_origin
from test_depth import write_scenario
from test_flood_simulation import (
    ORIGIN_LAT,
    ORIGIN_LON,
    PIXEL_DEG,
    make_synthetic_dem,
    run_on_synthetic,
)

# Synthetic buildings, as (name, tags, [exterior, hole...]) with corners in
# pixel coordinates (col, row) of the synthetic DEM. The strip, columns 40-59,
# floods 0.5 m deep; the sea (columns 0-39) is baseline water with no depth;
# the pond (rows 70-89, columns 100-129) and the upland stay dry.
BUILDINGS = [
    ("house", {"building": "house"}, [[(42, 10), (48, 10), (48, 15), (42, 15)]]),
    ("half", {"building": "retail"}, [[(55, 20), (65, 20), (65, 24), (55, 24)]]),
    ("upland", {"building": "house"}, [[(100, 10), (105, 10), (105, 14), (100, 14)]]),
    ("pond", {"building": "yes"}, [[(105, 75), (110, 75), (110, 80), (105, 80)]]),
    ("roof", {"building": "roof"}, [[(50, 30), (53, 30), (53, 33), (50, 33)]]),
    ("shed", {"building": "shed"},
     [[(44.2, 50.2), (44.6, 50.2), (44.6, 50.6), (44.2, 50.6)]]),
    ("bakery", {"building": "yes", "shop": "bakery"},
     [[(40, 60), (50, 60), (50, 70), (40, 70)],
      [(43, 63), (47, 63), (47, 67), (43, 67)]]),
    ("sea", {"building": "yes"}, [[(10, 10), (15, 10), (15, 15), (10, 15)]]),
]


def lonlat(col, row):
    return [ORIGIN_LON + col * PIXEL_DEG, ORIGIN_LAT - row * PIXEL_DEG]


def write_buildings(path, buildings=BUILDINGS):
    features = []
    for name, tags, rings in buildings:
        coords = [[lonlat(*p) for p in ring + [ring[0]]] for ring in rings]
        features.append({"type": "Feature", "properties": {"id": name, **tags},
                         "geometry": {"type": "Polygon", "coordinates": coords}})
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}),
                    encoding="utf-8")
    return path


def write_depth(tmp_path):
    dem_path = str(tmp_path / "dem.tif")
    make_synthetic_dem(dem_path)
    mask, depth, transform, meta = run_on_synthetic(dem_path, return_depth=True)
    save_depth_geotiff(depth, transform, meta, str(tmp_path / "depth.tif"))
    return tmp_path / "depth.tif"


def pixel_area_at(row):
    transform = from_origin(ORIGIN_LON, ORIGIN_LAT, PIXEL_DEG, PIXEL_DEG)
    return pixel_dimensions_m(transform, ORIGIN_LAT - row * PIXEL_DEG)[2]


def test_classes_follow_the_building_tag_then_the_use_tags():
    assert building_class({"building": "house"}) == ("residential", "building")
    assert building_class({"building": "warehouse"}) == ("industrial", "building")
    assert building_class({"building": "roof"}) == ("none", "building")
    assert building_class({"building": "yes", "shop": "bakery"}) == (
        "commercial", "shop")
    assert building_class({"building": "yes", "craft": "carpenter"}) == (
        "industrial", "craft")
    # A specific building tag wins over a use tag.
    assert building_class({"building": "house", "shop": "x"}) == (
        "residential", "building")
    assert building_class({"building": "yes"}) == ("residential", "default")
    assert building_class({}) == ("residential", "default")


def test_land_use_decides_only_when_no_tag_does():
    untagged = {"building": "yes"}
    assert building_class(untagged, "1.2.1.1") == ("industrial", "cos:1.2.1.1")
    assert building_class(untagged, "1.2.1.2") == ("commercial", "cos:1.2.1.2")
    assert building_class(untagged, "1.1.2.1") == ("residential", "cos:1.1.2.1")
    # Farmland and roads say little about a building.
    assert building_class(untagged, "2.1.1.1") == ("residential", "default")
    assert building_class(untagged, "1.5.1.1") == ("residential", "default")
    assert building_class({"building": "house"}, "1.2.1.1") == (
        "residential", "building")


def test_locate_sorts_points_into_polygons():
    def ring(*points):
        return np.array([*points, points[0]], dtype=float)

    outer = ring((0, 0), (4, 0), (4, 4), (0, 4))
    hole = ring((1, 1), (2, 1), (2, 2), (1, 2))
    far, late = ring((6, 0), (8, 0), (7, 3)), ring((3, 0), (9, 0), (9, 9), (3, 9))
    xs = np.array([7.0, 0.5, 1.5, 3.5, 20.0, 5.0])
    ys = np.array([1.0, 3.0, 1.5, 0.5, 1.0, 8.0])
    found = locate(xs, ys, [[[outer, hole], [far]], [[late]]])
    # The hole's point is in neither; the overlap goes to the first.
    assert [f.tolist() for f in found] == [[0, 1, 3], [5]]
    assert [f.tolist() for f in locate(xs[:0], ys[:0], [[[outer]]])] == [[]]


def test_damage_curves_match_the_jrc_table():
    depths = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0]
    np.testing.assert_array_equal(
        damage_fraction(depths, "residential"),
        [0.0, 0.25, 0.4, 0.5, 0.6, 0.75, 0.85, 0.95, 1.0])
    # Linear between the points, flat beyond them, nothing without water.
    assert damage_fraction(0.25, "residential") == pytest.approx(0.125)
    assert damage_fraction(2.5, "industrial") == pytest.approx(0.61)
    assert damage_fraction([-1.0, 9.0, np.nan], "commercial").tolist() == [
        0.0, 1.0, 0.0]


def test_maximum_damage_is_brought_to_2025_prices():
    assert PRICE_FACTOR == pytest.approx(125.2 / 81.0)
    assert max_damage_eur_m2("residential") == pytest.approx(
        617.67784904323048 * 125.2 / 81.0)
    assert max_damage_eur_m2("none") == 0.0


def test_wkb_polygons_and_multipolygons_are_read():
    def ring(points):
        return struct.pack("<I", len(points)) + b"".join(
            struct.pack("<dd", *p) for p in points)

    square = [(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)]
    hole = [(1, 1), (2, 1), (2, 2), (1, 2), (1, 1)]
    polygon = struct.pack("<BII", 1, 3, 2) + ring(square) + ring(hole)
    multi = struct.pack("<BII", 1, 6, 2) + polygon + struct.pack(
        ">BII", 0, 3, 1) + struct.pack(">I", 5) + b"".join(
        struct.pack(">dd", x + 10, y) for x, y in square)

    (rings,) = parse_wkb_polygons(polygon)
    assert [r.shape for r in rings] == [(5, 2), (5, 2)]
    polygons = parse_wkb_polygons(multi)
    assert len(polygons) == 2 and polygons[1][0][1].tolist() == [14.0, 0.0]
    with pytest.raises(ValueError, match="polygons"):
        parse_wkb_polygons(struct.pack("<BIdd", 1, 1, 0.0, 0.0))


def test_footprint_takes_the_pixel_centres_inside_it():
    transform = from_origin(0.0, 10.0, 1.0, 1.0)

    def pixels(*rings):
        polygons = [[np.array([(c, 10.0 - r) for c, r in ring + [ring[0]]],
                              dtype=float) for ring in rings]]
        return footprint_pixels(to_pixels(polygons, transform), 10, 10)

    square = [(2, 3), (5, 3), (5, 6), (2, 6)]
    assert pixels(square) == [(r, c) for r in (3, 4, 5) for c in (2, 3, 4)]
    # A hole removes the pixels it contains.
    assert (4, 3) not in pixels(square, [(3, 4), (4, 4), (4, 5), (3, 5)])
    # Too small to contain a centre: the pixel under it.
    assert pixels([(7.1, 1.1), (7.4, 1.1), (7.4, 1.4), (7.1, 1.4)]) == [(1, 7)]
    # Clipped to the raster.
    assert pixels([(8, 8), (12, 8), (12, 12), (8, 12)]) == [
        (8, 8), (8, 9), (9, 8), (9, 9)]


def test_buildings_on_the_synthetic_dem(tmp_path):
    depth_path = write_depth(tmp_path)
    buildings = write_buildings(tmp_path / "buildings.geojson")
    records, summary = assess_buildings(depth_path, buildings)
    by_id = {r["building_id"]: r for r in records}

    # Dry, baseline water and the unconnected pond are not affected.
    assert sorted(by_id) == ["bakery", "half", "house", "roof", "shed"]
    assert summary["buildings_considered"] == len(BUILDINGS)
    assert summary["buildings_affected"] == 5

    house = by_id["house"]
    assert (house["class"], house["pixels"], house["flooded_pixels"]) == (
        "residential", 30, 30)
    assert house["depth_max_m"] == house["depth_mean_m"] == pytest.approx(0.5)
    assert house["damage_fraction"] == pytest.approx(0.25)
    area = 30 * pixel_area_at(12.5)
    assert house["footprint_m2"] == pytest.approx(area, rel=1e-6)
    assert house["damage_eur"] == pytest.approx(
        0.25 * area * max_damage_eur_m2("residential"), rel=1e-6)

    half = by_id["half"]
    assert (half["class"], half["pixels"], half["flooded_pixels"]) == (
        "commercial", 40, 20)
    assert half["flooded_share"] == 0.5
    assert half["damage_fraction"] == pytest.approx(0.15 / 2)

    assert by_id["roof"]["class"] == "none" and by_id["roof"]["damage_eur"] == 0.0
    shed = by_id["shed"]
    assert (shed["class"], shed["pixels"]) == ("industrial", 1)
    assert shed["footprint_m2"] == pytest.approx(0.16 * pixel_area_at(50.4), rel=1e-6)
    bakery = by_id["bakery"]
    assert (bakery["class"], bakery["class_source"], bakery["pixels"]) == (
        "commercial", "shop", 84)

    assert summary["damage_eur"] == pytest.approx(sum(r["damage_eur"] for r in records))
    assert summary["by_class"]["commercial"]["buildings"] == 2


def test_buildings_in_another_crs_are_refused(tmp_path):
    depth_path = write_depth(tmp_path)
    src = write_buildings(tmp_path / "b.geojson")
    other = tmp_path / "b3857.gpkg"
    meta, _, geometry, data = pyogrio.raw.read(str(src))
    pyogrio.raw.write(str(other), geometry, data, meta["fields"], crs="EPSG:3857",
                      geometry_type="Polygon", driver="GPKG")
    with pytest.raises(ValueError, match="CRS"):
        assess_buildings(depth_path, other)


def test_run_config_writes_the_building_outputs(tmp_path):
    write_buildings(tmp_path / "buildings.geojson")
    case = write_scenario(tmp_path)
    case.write_text(case.read_text(encoding="utf-8")
                    + '[exposure]\nbuildings = "buildings.geojson"\n',
                    encoding="utf-8")
    meta = run_config(case)
    out = tmp_path / "out"

    info = pyogrio.read_info(out / "buildings.gpkg", layer="buildings")
    assert info["features"] == 5
    assert info["geometry_type"] == "MultiPolygon"
    assert "Huizinga" in info["layer_metadata"]["DAMAGE_SOURCE"]
    with rasterio.open(out / "depth.tif") as src:
        assert rasterio.crs.CRS.from_user_input(info["crs"]) == src.crs

    table = (out / "buildings_by_class.csv").read_bytes()
    assert b"\r" not in table  # the same line endings as Julia
    lines = table.decode("utf-8").splitlines()
    assert lines[0] == ("class,buildings_affected,flooded_footprint_m2,"
                        "damage_eur_2025")
    assert lines[-1].startswith("all,5,")
    assert float(lines[-1].split(",")[3]) == pytest.approx(
        meta["exposure"]["damage_eur"], abs=0.01)


def write_landuse(path, code="cos25v1_n4_c"):
    """Industry around the pond and the bakery, marsh round the upland house."""
    features = []
    for value, west, north, east, south in (
            ("1.2.1.1", 30, 55, 170, 119), ("8.1.2.1", 90, 5, 110, 20)):
        ring = [lonlat(*p) for p in ((west, north), (east, north), (east, south),
                                     (west, south), (west, north))]
        features.append({"type": "Feature", "properties": {code: value},
                         "geometry": {"type": "Polygon", "coordinates": [ring]}})
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}),
                    encoding="utf-8")
    return path


def test_land_use_classifies_untagged_buildings(tmp_path):
    write_buildings(tmp_path / "b.geojson", BUILDINGS + [
        ("bare", {"building": "yes"}, [[(42, 100), (46, 100), (46, 104), (42, 104)]]),
        ("marsh", {"building": "yes"}, [[(95, 6), (97, 6), (97, 8), (95, 8)]])])
    write_landuse(tmp_path / "cos.geojson")
    case = write_scenario(tmp_path)
    with open(case, "a", encoding="utf-8") as f:
        f.write('[exposure]\nbuildings = "b.geojson"\nlanduse = "cos.geojson"\n')
    meta = run_config(case)
    industrial = meta["exposure"]["by_class"]["industrial"]
    assert industrial["buildings"] == 2  # the shed, and "bare"

    records, _ = assess_buildings(
        tmp_path / "out" / "depth.tif", tmp_path / "b.geojson", include_dry=True,
        landuse_path=tmp_path / "cos.geojson")
    by_id = {r["building_id"]: r for r in records}
    assert by_id["bare"]["class_source"] == "cos:1.2.1.1"
    assert by_id["bakery"]["class_source"] == "shop"
    assert by_id["marsh"]["class"] == "residential" and not by_id["marsh"]["dwelling"]
    assert by_id["upland"]["dwelling"]  # tagged as a house


def test_a_layer_that_is_not_cos_is_refused(tmp_path):
    depth_path = write_depth(tmp_path)
    buildings = write_buildings(tmp_path / "b.geojson")
    landuse = write_landuse(tmp_path / "cos.geojson", code="landuse")
    with pytest.raises(ValueError, match="COS"):
        assess_buildings(depth_path, buildings, landuse_path=landuse)


def test_exposure_needs_depth(tmp_path):
    case = write_scenario(tmp_path, depth=False)
    case.write_text(case.read_text(encoding="utf-8")
                    + '[exposure]\nbuildings = "b.geojson"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="depth = true"):
        run_config(case)
