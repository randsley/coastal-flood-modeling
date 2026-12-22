"""Road network, routes and critical sites, on the synthetic DEM."""

import base64
import csv
import json
from io import BytesIO

import numpy as np
import pyogrio
import pytest
import rasterio
from coastal_flood import (
    assess_access,
    assess_buildings,
    assess_sections,
    run_config,
    save_impact_map,
)
from coastal_flood.access import RoadGraph, access_class, read_network, read_sites
from coastal_flood.impact import depth_images, water_images
from coastal_flood.network import (
    build_network,
    densify,
    is_open,
    off_ground,
    parse_tags,
    road_direction,
    site_category,
)
from coastal_flood.report import municipality_rows
from PIL import Image
from rasterio.crs import CRS
from rasterio.transform import from_origin
from test_depth import write_scenario
from test_exposure import lonlat, write_buildings, write_depth
from test_sections import write_sections


def path(*corners, step=5):
    """A line through corners given in pixels, with a vertex every `step`."""
    points = [corners[0]]
    for (c0, r0), (c1, r1) in zip(corners, corners[1:]):
        n = max(abs(c1 - c0), abs(r1 - r0)) // step
        points += [(c0 + (c1 - c0) * k / n, r0 + (r1 - r0) * k / n)
                   for k in range(1, n + 1)]
    return points


# (points, oneway, off_ground). The direct road from the station, at (150, 12),
# crosses the strip that floods 0.5 m deep, columns 40-59, to the far side. The
# bridge gets there too, over 2 km longer. The lane belongs to no network.
DIRECT = (path((150, 12), (10, 12)), 0, 0)
BRIDGE = (path((150, 12), (150, 115), (10, 115), (10, 12)), 0, 1)
LANE = (path((101, 11), (103, 11), step=1), 0, 0)

SITES = [("Quartel, \"novo\"", "fire_station", 150, 12), ("Escola", "school", 50, 12),
         ("Lar", "care_home", 12, 12), ("Clínica", "health_centre", 100, 12),
         ("Hospital", "hospital", 100, 60)]


def write_roads(file, roads=(DIRECT, BRIDGE, LANE)):
    features = [{"type": "Feature", "properties": {"oneway": o, "off_ground": g},
                 "geometry": {"type": "LineString",
                              "coordinates": [lonlat(*p) for p in points]}}
                for points, o, g in roads]
    file.write_text(json.dumps({"type": "FeatureCollection", "features": features}),
                    encoding="utf-8")
    return file


def write_sites(file, sites=SITES):
    with open(file, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["name", "category", "lon", "lat"])
        writer.writerows([name, category, *lonlat(col, row)]
                         for name, category, col, row in sites)
    return file


def graph(*lines, oneway=None, off=None):
    lines = [np.array(line, dtype=float) for line in lines]
    return RoadGraph(lines, oneway or [0] * len(lines), off or [0] * len(lines))


def test_routes_follow_one_way_streets_and_closures():
    #  a - b - c, with a one-way short cut from c back to a.
    a, b, c = (0.0, 0.0), (0.001, 0.0), (0.002, 0.0)
    g = graph([a, b, c], [c, (0.001, 0.0005), a], oneway=[0, 1])
    all_open = np.ones(len(g.start), dtype=bool)
    ia, ib, ic = (int(np.flatnonzero((g.x == p[0]) & (g.y == p[1]))[0])
                  for p in (a, b, c))
    step = 0.001 * 111320
    assert g.distances([ia], all_open)[ic] == pytest.approx(2 * step)
    closed = all_open.copy()
    closed[1] = False  # b - c
    assert g.distances([ia], closed)[ic] == np.inf
    assert g.distances([ic], closed)[ia] == pytest.approx(
        2 * np.hypot(step, step / 2), rel=1e-6)
    assert g.distances([ia, ic], all_open)[ib] == pytest.approx(step)
    assert g.distances([], all_open)[ia] == np.inf


def test_parallel_roads_count_once_and_the_shortest_wins():
    a, b = (0.0, 0.0), (0.001, 0.0)
    g = graph([a, b], [a, b], [a, (0.0005, 0.001), b])
    distance = g.distances([0], np.ones(len(g.start), dtype=bool))
    assert distance[np.flatnonzero(g.x == 0.001)[0]] == pytest.approx(111.32)


def test_points_take_the_nearest_vertex_of_the_main_network():
    g = graph([(0, 0), (0.001, 0), (0.002, 0)], [(0.001, 0.0005), (0.0011, 0.0005)])
    main = g.main_part()
    assert main.tolist() == [True, True, False, False, True]
    found = g.nearest([0.00105, 0.5], [0.0005, 0.5], main)
    assert found.tolist() == [1, -1]


def test_access_classes():
    assert access_class(100.0, 100.0, 2000) == "reachable"
    assert access_class(100.0, 2100.0, 2000) == "reachable"
    assert access_class(100.0, 2100.5, 2000) == "detour"
    assert access_class(100.0, np.inf, 2000) == "cut_off"
    assert access_class(np.inf, np.inf, 2000) == "unknown"


@pytest.fixture
def region(tmp_path):
    depth = write_depth(tmp_path)
    records, _ = assess_buildings(depth, write_buildings(tmp_path / "b.geojson"),
                                  include_dry=True)
    census = write_sections(tmp_path / "s.geojson")
    sections, _ = assess_sections(records, depth, census)
    return {"records": records, "depth_path": depth, "sections": sections,
            "network_path": write_roads(tmp_path / "roads.geojson"),
            "sites_path": write_sites(tmp_path / "sites.csv")}


def test_flooded_roads_cut_buildings_off(region):
    result = assess_access(**region, emergency_depth=0.6, car_depth=0.3)
    access = {r["building_id"]: b
              for r, b in zip(region["records"], result["buildings"])}
    # In the strip: an emergency vehicle gets through 0.5 m, a car does not.
    assert access["house"]["access_emergency"] == "reachable"
    assert access["house"]["access_car"] == "cut_off"
    # Beyond it: a car has to take the bridge.
    assert access["sea"]["access_emergency"] == "reachable"
    assert access["sea"]["access_car"] == "detour"
    assert access["sea"]["distance_car_m"] > access["sea"]["distance_dry_m"] + 2000
    # The lane beside it is no use: the upland house takes the direct road.
    assert access["upland"]["access_car"] == "reachable"
    assert access["upland"]["distance_dry_m"] == pytest.approx(
        50 * 0.0001 * 111320 * np.cos(np.radians(41)), rel=0.05)
    # The pond is more than 250 m from any road.
    assert access["pond"]["access_car"] == "unknown"

    summary = result["summary"]
    assert summary["road_km_closed_emergency"] == 0.0
    assert summary["road_km_closed_car"] == summary["road_km_flooded"] > 0.15
    assert {r["closed_to"] for r in result["roads"]} == {"car"}
    # Section A: 30 of its 50 pixels of dwellings, the house, are cut off to
    # cars; the house is flooded itself.
    a = result["sections"][0]
    assert a["residents_cut_off_car"] == pytest.approx(60, rel=1e-5)
    assert a["residents_65_cut_off_car"] == pytest.approx(12, rel=1e-5)
    assert a["residents_cut_off_dry_car"] == a["residents_cut_off_emergency"] == 0.0


def test_site_status(region):
    result = assess_access(**region, emergency_depth=0.4)
    status = {s["name"]: (s["status"], s["access_emergency"]) for s in result["sites"]}
    assert status == {'Quartel, "novo"': ("operational", "reachable"),
                      "Escola": ("flooded", "cut_off"),
                      "Lar": ("operational", "detour"),
                      "Clínica": ("operational", "reachable"),
                      "Hospital": ("unknown", "unknown")}
    assert result["sections"][0]["access"] == "partly_cut_off"


def test_a_road_at_ground_level_floods_but_a_bridge_does_not(region, tmp_path):
    region["network_path"] = write_roads(
        tmp_path / "low.geojson", [DIRECT, (BRIDGE[0], 0, 0)])
    result = assess_access(**region, emergency_depth=0.4)
    assert {s["name"]: s["status"] for s in result["sites"]}["Lar"] == "cut_off"


def test_a_flooded_station_sends_no_vehicles(region, tmp_path):
    region["sites_path"] = write_sites(tmp_path / "one.csv", [
        ("Quartel", "fire_station", 50, 12), ("Clínica", "health_centre", 100, 12)])
    result = assess_access(**region, emergency_depth=0.6)
    assert result["summary"]["bases_flooded"] == 1
    assert [s["status"] for s in result["sites"]] == ["flooded", "cut_off"]


def test_a_site_takes_the_depth_of_its_building(region, tmp_path):
    # "half" covers columns 55-64, and only floods up to 59.
    region["sites_path"] = write_sites(tmp_path / "half.csv", [
        SITES[0], ("Escola", "school", 62, 22)])
    school = assess_access(**region)["sites"][1]
    assert school["depth_m"] == pytest.approx(0.5) and school["status"] == "flooded"


def test_bad_inputs_are_refused(region, tmp_path):
    with pytest.raises(ValueError, match="no fire or ambulance station"):
        assess_access(**{**region, "sites_path": write_sites(
            tmp_path / "none.csv", SITES[1:])})
    with pytest.raises(ValueError, match="unknown category"):
        read_sites(write_sites(tmp_path / "odd.csv", [("X", "castle", 1, 1)]))
    with pytest.raises(ValueError, match="build-network"):
        read_network(tmp_path / "b.geojson", CRS.from_epsg(4326))


def test_run_config_writes_the_access_outputs(tmp_path):
    write_buildings(tmp_path / "b.geojson")
    write_sections(tmp_path / "s.geojson")
    write_roads(tmp_path / "roads.geojson")
    write_sites(tmp_path / "sites.csv")
    case = write_scenario(tmp_path)
    with open(case, "a", encoding="utf-8") as f:
        f.write('[exposure]\nbuildings = "b.geojson"\ncensus = "s.geojson"\n'
                '[access]\nnetwork = "roads.geojson"\nsites = "sites.csv"\n'
                'emergency_depth = 0.6\n')
    meta = run_config(case)
    assert meta["access"]["depth_limits_m"] == {"emergency": 0.6, "car": 0.3}

    out = tmp_path / "out"
    info = pyogrio.read_info(out / "access.gpkg", layer="buildings")
    assert info["layer_metadata"]["EMERGENCY_DEPTH_LIMIT_M"] == "0.60"
    assert pyogrio.read_info(out / "access.gpkg", layer="roads")["features"] > 0
    assert (out / "impact_map.html").is_file()
    page = (out / "report.html").read_text(encoding="utf-8")
    report = json.loads(page.split('type="application/json">')[1].split("</script>")[0])
    assert report["scenario"]["level_m"] == meta["flood_threshold"]
    assert report["totals"]["new_km2"] == pytest.approx(
        meta["flooded_area_new_km2"], abs=0.0005)
    assert report["access"]["residents_cut_off"] == pytest.approx(
        meta["access"]["residents_cut_off_emergency"], rel=1e-12)
    assert sum(s["flooded"] + s["cut_off"] for s in report["sites"]) > 0
    assert sum(m["buildings_affected"] for m in report["municipalities"]) > 0
    with open(out / "sites.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["name"] == 'Quartel, "novo"'
    assert rows[1]["distance_car_m"] == "" and rows[1]["access_car"] == "cut_off"
    with open(out / "sections_access.csv", newline="", encoding="utf-8") as f:
        assert next(csv.DictReader(f))["residents_cut_off_car"] == "60.00"


def test_municipalities_gather_their_sections():
    def section(code, affected, residents, members):
        return {"section_id": code, "buildings_affected": affected, "damage_eur": 1.0,
                "residents_affected": residents, "members": members}

    records = [{"anchor": (-8.7, 40.6), "flooded_pixels": 1},
               {"anchor": (-8.6, 40.8), "flooded_pixels": 3},
               {"anchor": (0.0, 0.0), "flooded_pixels": 0}]
    sections = [section("01050100101", 1, 10.0, [0, 2]),
                section("01050100102", 1, 4.96, [1]),
                section("01100100101", 0, 0.0, []),
                section("99990100101", 1, 40.0, [1])]
    rows = municipality_rows(records, sections)
    assert [r["name"] for r in rows] == ["9999", "Aveiro"]  # Ílhavo is unaffected
    assert rows[1]["buildings_affected"] == 2
    # Not rounded here: the page rounds residents once, for display.
    assert rows[1]["residents_affected"] == pytest.approx(14.96)
    assert (rows[1]["lon"], rows[1]["lat"]) == pytest.approx((-8.65, 40.7))
    assert rows[1]["residents_cut_off"] is None
    access = {"sections": [{"residents_cut_off_emergency": v} for v in (0, 0, 7, 0)]}
    ilhavo = municipality_rows(records, sections, access)[-1]
    assert ilhavo["name"] == "Ílhavo" and ilhavo["lat"] is None


def test_osm_tags_are_interpreted():
    tags = parse_tags('"oneway"=>"yes","name"=>"a \\"b\\", c"')
    assert tags == {"oneway": "yes", "name": 'a \\"b\\", c'}
    assert road_direction("residential", tags) == 1
    assert road_direction("primary", {"oneway": "-1"}) == -1
    assert road_direction("motorway", {}) == 1
    assert road_direction("motorway", {"oneway": "no"}) == 0
    assert road_direction("tertiary", {"junction": "roundabout"}) == 1
    assert off_ground({"bridge": "yes"}) and off_ground({"tunnel": "yes"})
    assert not off_ground({"tunnel": "building_passage"}) and not off_ground({})
    assert not is_open({"access": "no"}) and is_open({"access": "private"})
    assert is_open({"access": "no", "motor_vehicle": "yes"})
    assert site_category({"amenity": "social_facility",
                          "social_facility": "nursing_home"}) == "care_home"
    assert site_category({"amenity": "social_facility",
                          "social_facility": "food_bank"}) is None
    assert site_category({"healthcare": "centre"}) == "health_centre"


def test_densify_keeps_the_original_vertices():
    line = np.array([(-8.7, 41.0), (-8.7, 41.0), (-8.699, 41.0), (-8.699, 41.0001)])
    dense = densify(line)
    assert {tuple(p) for p in line} <= {tuple(p) for p in dense}
    assert len(dense) == 4  # 84 m in two steps, and 11 m in one
    assert dense[1].tolist() == pytest.approx([-8.6995, 41.0])


def test_network_from_an_osm_file(tmp_path):
    nodes = {1: (-8.700, 41.0), 2: (-8.699, 41.0), 3: (-8.698, 41.0),
             4: (-8.7, 41.001), 5: (-8.699, 41.001), 6: (-8.699, 41.002),
             7: (-8.7, 41.002)}
    points = {8: (-8.6995, 41.0015, {"amenity": "school", "name": "Dentro"}),
              9: (-8.698, 41.0015, {"amenity": "school", "name": "Fora"}),
              10: (-8.698, 41.0016, {"amenity": "school", "name": "Fora"}),
              11: (-8.698, 41.0, {"emergency": "ambulance_station"})}
    ways = {1: ([1, 2], {"highway": "residential", "name": "Rua"}),
            2: ([2, 3], {"highway": "primary", "bridge": "yes", "oneway": "yes"}),
            3: ([1, 4], {"highway": "footway"}),
            4: ([1, 4], {"highway": "service", "access": "no"}),
            5: ([4, 5, 6, 7, 4], {"amenity": "school", "name": "Escola"})}

    def tag(tags):
        return "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags.items())

    osm = tmp_path / "small.osm"
    osm.write_text(
        '<?xml version="1.0"?><osm version="0.6">'
        + "".join(f'<node id="{i}" lon="{x}" lat="{y}"/>'
                  for i, (x, y) in nodes.items())
        + "".join(f'<node id="{i}" lon="{x}" lat="{y}">{tag(t)}</node>'
                  for i, (x, y, t) in points.items())
        + "".join(f'<way id="{i}">' + "".join(f'<nd ref="{n}"/>' for n in refs)
                  + tag(t) + "</way>" for i, (refs, t) in ways.items())
        + "</osm>", encoding="utf-8")
    output = tmp_path / "network.gpkg"
    assert build_network(osm, output, (-9, 40, -8, 42)) == (2, 3)

    g = read_network(output, CRS.from_epsg(4326))
    assert g.oneway.tolist() == [0, 0, 1, 1]  # 84 m each, in two steps
    assert g.off_ground.tolist() == [False, False, True, True]
    assert g.main_part().all()  # joined at node 2
    # The point inside the school's outline, and the second "Fora", are repeats.
    assert [(s["site_id"], s["category"]) for s in read_sites(output)] == [
        ("n11", "ambulance_station"), ("n9", "school"), ("w5", "school")]


def test_impact_map_holds_every_layer(region, tmp_path):
    region["sites_path"] = write_sites(tmp_path / "odd.csv", [
        *SITES, ("</script><b>", "school", 100, 12)])
    access = assess_access(**region, emergency_depth=0.6)
    exposure = {"buildings_affected": 5, "damage_eur": 1.0, "price_year": 2025}
    save_impact_map(region["records"], region["depth_path"], exposure,
                    {"tide_zh": 3.8, "surge": 0, "slr": 1}, tmp_path / "map.html",
                    access=access)
    page = (tmp_path / "map.html").read_text(encoding="utf-8")
    text = page.split('type="application/json">')[1].split("</script>")[0]
    data = json.loads(text)  # the site's name does not end the data early
    assert data["sites"][-1]["name"] == "</script><b>"
    assert data["sites"][1]["distance_car_m"] is None
    assert data["totals"]["residents_affected"] is None
    ids = {b["id"] for b in data["buildings"]}
    assert "sea" in ids and "upland" not in ids  # a detour by car; unaffected
    # The steps across the strip make one line, 20 columns long or a little more.
    assert len(data["roads"]) == 1 and data["roads"][0]["depth_m"] == 0.5
    lons = [p[1] for p in data["roads"][0]["line"]]
    assert 19.9 < (max(lons) - min(lons)) / 0.0001 < 30.1


def test_depth_images_keep_the_greatest_depth(region):
    images, bounds = depth_images(region["depth_path"], max_pixels=2134)
    (image,) = images
    pixels = np.asarray(Image.open(BytesIO(base64.b64decode(
        image["png"].split(",")[1]))))
    assert pixels.shape == (40, 54, 4)  # blocks of 3 x 3; 160 columns need 54
    # The strip, columns 40 to 59, touches blocks 13 to 19.
    assert np.flatnonzero(pixels[0, :, 3]).tolist() == list(range(13, 20))
    assert pixels[0, 15].tolist() == [253, 141, 60, 255]  # 0.3 to 1 m
    (south, west), (north, east) = image["bounds"]
    assert (north, west) == pytest.approx((bounds[1][0], bounds[0][1]))
    assert east - west == pytest.approx(162 * 0.0001)


def test_water_images_leave_new_land_to_the_depth_layer(tmp_path):
    mask = np.zeros((5, 8), dtype=np.uint8)
    mask[:, :3] = 2   # sea
    mask[:, 3] = 1    # newly inundated, in the second block with the sea
    path = tmp_path / "flood.tif"
    with rasterio.open(path, "w", driver="GTiff", height=5, width=8, count=1,
                       dtype="uint8", crs="EPSG:4326",
                       transform=from_origin(-8.7, 41.0, 0.1, 0.1)) as dst:
        dst.write(mask, 1)
    (image,) = water_images(path, max_pixels=10)
    pixels = np.asarray(Image.open(BytesIO(base64.b64decode(
        image["png"].split(",")[1]))))
    assert pixels.shape == (3, 4, 4)  # blocks of 2 x 2
    assert (pixels[..., 3] > 0).tolist() == [[True, False, False, False]] * 3
    assert image["bounds"][0] == pytest.approx([40.4, -8.7])
