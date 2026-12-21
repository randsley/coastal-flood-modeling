"""Census sections: placing buildings, sharing residents, and the outputs."""

import json

import pytest
from coastal_flood import assess_buildings, assess_sections, run_config
from test_depth import write_scenario
from test_exposure import lonlat, write_buildings, write_depth


def box(west, north, east, south):
    ring = [(west, north), (east, north), (east, south), (west, south), (west, north)]
    return [[lonlat(*p) for p in ring]]


# (code, buildings, residents, aged 65+, parts), over the buildings of
# test_exposure, in pixel coordinates of the synthetic DEM.
SECTIONS = [
    # Beyond the raster's east edge: the bakery (wet, not a dwelling), and an
    # untagged building (dry).
    ("C", 5, 80, 8, [box(30, 55, 170, 119)]),
    # The house (30 pixels, wet), the shed and the roof; and, in a second part,
    # the dry upland house (20 pixels).
    ("A", 4, 100, 20, [box(30, 1, 58, 55), box(90, 5, 110, 20)]),
    # Only the shop, half wet: its residents have no mapped dwelling.
    ("B", 2, 50, 5, [box(58, 1, 90, 55)]),
]


def write_sections(path, sections=SECTIONS, code="BGRI2021"):
    features = [{
        "type": "Feature",
        "properties": {code: ident, "N_EDIFICIOS_CLASSICOS": float(buildings),
                       "N_INDIVIDUOS": float(residents),
                       "N_INDIVIDUOS_65_OU_MAIS": float(older)},
        "geometry": {"type": "MultiPolygon", "coordinates": parts},
    } for ident, buildings, residents, older, parts in sections]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}),
                    encoding="utf-8")
    return path


def test_residents_are_shared_among_dwellings(tmp_path):
    depth = write_depth(tmp_path)
    buildings = write_buildings(tmp_path / "b.geojson")
    records, exposure = assess_buildings(depth, buildings, include_dry=True)
    assert len(records) == exposure["buildings_considered"] == 8
    assert exposure == assess_buildings(depth, buildings)[1]

    sections, summary = assess_sections(
        records, depth, write_sections(tmp_path / "s.geojson"))
    a, b, c = sections
    assert [s["section_id"] for s in sections] == ["A", "B", "C"]

    # 30 of the 50 pixels of dwellings in A are affected.
    assert a["residents_affected"] == pytest.approx(60, rel=1e-5)
    assert a["residents_65_affected"] == pytest.approx(12, rel=1e-5)
    assert (a["buildings_affected"], a["buildings_osm"]) == (3, 3)  # not the roof
    assert (b["buildings_affected"], b["residents_affected"]) == (1, 0.0)
    assert (c["buildings_affected"], c["residents_affected"]) == (1, 0.0)
    assert [s["whole"] for s in sections] == [True, True, False]
    assert sum(s["damage_eur"] for s in sections) == pytest.approx(
        exposure["damage_eur"])

    assert summary["residents_unplaced"] == 50
    assert summary["buildings_outside"] == 1  # the one at sea
    assert summary["sections_affected_cut"] == 1
    assert (summary["whole_buildings_osm"], summary["whole_buildings_census"]) == (4, 6)


def test_garages_hold_no_residents(tmp_path):
    depth = write_depth(tmp_path)
    ring = [(42, 10), (48, 10), (48, 15), (42, 15)]
    buildings = write_buildings(tmp_path / "b.geojson",
                                [("g", {"building": "garage"}, [ring])])
    records, _ = assess_buildings(depth, buildings, include_dry=True)
    assert records[0]["class"] == "residential" and not records[0]["dwelling"]
    _, summary = assess_sections(
        records, depth, write_sections(tmp_path / "s.geojson"))
    assert summary["residents_affected"] == 0


def test_a_building_on_a_shared_edge_is_counted_once(tmp_path):
    depth = write_depth(tmp_path)
    buildings = write_buildings(tmp_path / "b.geojson")
    records, _ = assess_buildings(depth, buildings, include_dry=True)
    # The mean vertex of "house" is (45, 12.5), on the edge; and "D" overlaps.
    sections = write_sections(tmp_path / "s.geojson", [
        ("A", 1, 10, 1, [box(40, 5, 45, 20)]), ("B", 1, 10, 1, [box(45, 5, 49, 20)]),
        ("D", 1, 10, 1, [box(40, 5, 49, 20)])])
    result, _ = assess_sections(records, depth, sections)
    assert sum(s["buildings_osm"] for s in result) == 1


def test_a_layer_without_the_census_fields_is_refused(tmp_path):
    depth = write_depth(tmp_path)
    path = write_sections(tmp_path / "s.geojson", code="other")
    with pytest.raises(ValueError, match="BGRI2021"):
        assess_sections([], depth, path)


def test_run_config_writes_the_section_table(tmp_path):
    write_buildings(tmp_path / "b.geojson")
    write_sections(tmp_path / "s.geojson")
    case = write_scenario(tmp_path)
    with open(case, "a", encoding="utf-8") as f:
        f.write('[exposure]\nbuildings = "b.geojson"\ncensus = "s.geojson"\n')
    meta = run_config(case)
    table = (tmp_path / "out" / "sections.csv").read_bytes().decode("utf-8")
    lines = table.split("\n")
    assert lines[0].startswith("section_id,whole,buildings_census,buildings_osm,")
    assert lines[1].startswith("A,1,4,3,3,100,20,60.00,12.00,")
    assert "\r" not in table
    assert meta["sections"]["sections"] == 3
