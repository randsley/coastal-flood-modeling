"""Region files: another country's values reach every output, and none is guessed."""

import json
import tomllib
from pathlib import Path

import pytest
import rasterio
from coastal_flood import (
    PORTUGAL,
    building_class,
    compute_thresholds,
    damage_fraction,
    load_config,
    load_region,
    max_damage_eur_m2,
    run_config,
    run_simulation_on_vrt,
)
from test_config import SCENARIO, write, write_dem
from test_exposure import write_buildings
from test_flood_simulation import make_synthetic_dem
from test_sections import write_sections

TESTLAND = Path(__file__).parents[2] / "parity" / "regions" / "testland.toml"
MINIMAL = """name = "Nowhere"
bounds = [-10.0, 40.0, -8.0, 42.0]
[datum]
chart = "LAT"
dem = "TVD"
dem_name = "Test 1900"
"""


def region_file(folder, text=MINIMAL):
    path = folder / "region.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_portugal_is_the_default():
    assert load_region("portugal") == PORTUGAL
    assert len(PORTUGAL.municipalities) == 308
    assert compute_thresholds(3.8, 0.6, 1.13)["datum_offset"] == 2.0
    assert max_damage_eur_m2("residential") == 617.67784904323048 * (125.2 / 81.0)


def test_values_come_from_the_region():
    region = load_region(TESTLAND)
    assert max_damage_eur_m2("commercial", region) == pytest.approx(2200)
    assert damage_fraction(0.5, "residential", region) == pytest.approx(0.25)
    assert damage_fraction(9.0, "industrial", region) == pytest.approx(0.8)
    assert building_class({}, "1.2.1.1", region) == ("residential", "tlu:1.2.1.1")
    assert building_class({}, "1.2.1.1") == ("industrial", "cos:1.2.1.1")
    assert compute_thresholds(3, 0, 0, region=region)["flood_threshold"] == 1.5


def test_what_a_region_lacks_is_an_error(tmp_path):
    region = load_region(region_file(tmp_path))
    with pytest.raises(ValueError, match="datum.offset"):
        compute_thresholds(3, 0, 0, region=region)
    with pytest.raises(ValueError, match=r"Nowhere has no \[damage\]"):
        max_damage_eur_m2("residential", region)
    with pytest.raises(ValueError, match=r"no \[landuse\]"):
        building_class({}, "1.1.1", region)
    text = 'region = "region.toml"\n' + SCENARIO + '[exposure]\nbuildings = "b"\n'
    with pytest.raises(ValueError, match=r"no \[damage\]"):
        load_config(write(tmp_path, text))


def test_portugal_is_refused_elsewhere(tmp_path):
    elsewhere = SCENARIO.replace("[-8.70, 40.99, -8.69, 41.00]",
                                 "[4.70, 52.99, 4.71, 53.00]")
    with pytest.raises(ValueError, match="outside Portugal"):
        load_config(write(tmp_path, elsewhere))
    with pytest.raises(ValueError, match="outside Portugal"):
        run_simulation_on_vrt("no.vrt", 1, 0, 0, (4.70, 52.99, 4.71, 53.00))
    with pytest.raises(FileNotFoundError, match="region file not found"):
        load_config(write(tmp_path, 'region = "absent.toml"\n' + SCENARIO))


DAMAGE = """[damage]
source = "x"
value_year = 2020
price_year = 2020
depths_m = [0, 1]
[damage.max_eur_m2]
residential = 1
commercial = 1
industrial = 1
[damage.curves]
residential = [0, 1]
commercial = [0, 1]
industrial = [0, 1]
"""


def test_no_price_index_is_needed_in_the_same_year(tmp_path):
    region = load_region(region_file(tmp_path, MINIMAL + DAMAGE))
    assert region.damage.price_factor == 1.0


@pytest.mark.parametrize("text, message", [
    ('nam = "x"\n' + MINIMAL, "nam"),
    (MINIMAL.replace('dem = "TVD"\n', ""), "missing.*dem"),
    (MINIMAL.replace('"TVD"', '"t v"'), "datum.dem"),
    (MINIMAL.replace("-10.0", "10.0"), "bounds"),
    (MINIMAL.split("[datum]")[0], "datum"),
    (MINIMAL + '[report]\nlanguages = ["fr"]\n', "languages"),
    (MINIMAL + '[report]\nlanguages = ["en"]\n[report.en]\nnotes = "x"\n', "notes"),
    (MINIMAL + DAMAGE.replace("price_year = 2020", "price_year = 2024"), "price_index"),
    (MINIMAL + DAMAGE.replace("depths_m = [0, 1]", "depths_m = [0, 1, 1]"), "rise"),
    (MINIMAL + DAMAGE.replace("commercial = [0, 1]", "commercial = [0, 2]"),
     "curves.commercial"),
    (MINIMAL + DAMAGE.replace("industrial = 1\n", ""), "max_eur_m2"),
])
def test_mistakes_are_reported(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_region(region_file(tmp_path, text))


def test_datum_names_reach_the_outputs(tmp_path):
    write_dem(tmp_path)
    region_file(tmp_path)
    result = run_config(write(tmp_path, 'region = "region.toml"\n' + SCENARIO))
    assert result["region"].name == "Nowhere"
    with rasterio.open(tmp_path / "out" / "flood.tif") as src:
        assert "FLOOD_THRESHOLD_TVD" in src.tags()
        assert "FLOOD_THRESHOLD_NMM" not in src.tags()
    page = (tmp_path / "out" / "flood.html").read_text(encoding="utf-8")
    assert "Test 1900" in page and "Cascais" not in page and "(ZH)" not in page


def test_a_region_without_municipalities(tmp_path):
    make_synthetic_dem(tmp_path / "dem.tif")
    write_buildings(tmp_path / "b.geojson")
    write_sections(tmp_path / "s.geojson")
    census = tomllib.loads(
        Path(PORTUGAL_FILE).read_text(encoding="utf-8"))["census"]
    region_file(tmp_path, MINIMAL + DAMAGE + "[census]\n" + "".join(
        f"{k} = {json.dumps(v)}\n" for k, v in census.items()))
    text = 'region = "region.toml"\n' + SCENARIO.replace(
        "[-8.70, 40.99, -8.69, 41.00]", "[-8.7, 40.988, -8.684, 41.0]")
    run_config(write(tmp_path, text + '[exposure]\nbuildings = "b.geojson"\n'
                                      'census = "s.geojson"\n'))
    page = (tmp_path / "out" / "report.html").read_text(encoding="utf-8")
    data = json.loads(page.split('type="application/json">')[1].split("</script>")[0])
    assert data["municipalities"] is None and data["region"]["price_source"] is None
    header = (tmp_path / "out" / "sections.csv").read_text().splitlines()[0]
    assert header.endswith("damage_eur_2020")


PORTUGAL_FILE = Path(load_region.__code__.co_filename).with_name("portugal.toml")
