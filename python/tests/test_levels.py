"""Tests for a water level that varies along the coast."""

import numpy as np
import pytest
import rasterio
from coastal_flood import connected_flood, create_tiles, load_config
from coastal_flood.critical import critical_level_on_vrt, process_critical_tiles
from coastal_flood.levels import (
    check_points,
    level_offsets,
    row_latitudes,
    shift_dem,
)
from coastal_flood.simulation import run_simulation_on_vrt
from coastal_flood.tiling import merge_tiles_to_vrt, process_tiles
from test_config import write, write_dem
from test_critical import random_dem, write_raster

BOUNDS = (-8.70, 40.99, -8.688, 41.00)


def points(north, south, reference="north", north_lat=40.998, south_lat=40.992):
    return check_points([
        {"name": "North", "lat": north_lat, "level_zh": north, "source": "test",
         "reference": reference == "north"},
        {"name": "South", "lat": south_lat, "level_zh": south, "source": "test",
         "reference": reference == "south"},
    ], "test")


def channel_dem(tmp_path, seed=3):
    """A winding channel that crosses tile borders many times."""
    dem, nodata = random_dem(seed, (100, 120))
    dem[~nodata] += 2.0
    dem[10:90:20, 5:115] = 0.5
    dem[10:90, 5:7] = 0.5
    dem[10:90, 113:115] = 0.5
    return write_raster(tmp_path, dem, nodata), dem, nodata


def test_offsets_are_linear_and_held_beyond_the_ends():
    p = points(3.0, 2.0)
    got = level_offsets([40.0, 40.992, 40.995, 40.998, 42.0], p, 3.0)
    assert got[0] == -1.0 and got[1] == -1.0
    assert got[2] == pytest.approx(-0.5, abs=1e-12)
    assert got[3] == 0.0 and got[4] == 0.0
    assert not level_offsets(np.linspace(40, 42, 101), points(2.5, 2.5), 2.5).any()


@pytest.mark.parametrize("bad, message", [
    ([{"name": "A", "lat": 41, "level_zh": 3, "source": "s", "reference": True}],
     "at least two"),
    ([{"name": "A", "lat": 41, "level_zh": 3, "source": "s"},
      {"name": "B", "lat": 40, "level_zh": 3, "source": "s"}], "exactly one"),
    ([{"name": "A", "lat": 41, "level_zh": 3, "source": "s", "reference": True},
      {"name": "B", "lat": 41, "level_zh": 3, "source": "s"}], "same latitude"),
    ([{"name": "A", "lat": 41, "level_zh": 3, "source": "s", "reference": True},
      {"name": "B", "lat": 40, "level_zh": 3}], "needs source"),
    ([{"name": "A", "lat": 41, "level_zh": 3, "source": "s", "reference": True},
      {"name": "B", "lat": 40, "level_zh": 3, "source": "s", "height": 1}], "height"),
])
def test_point_mistakes(bad, message):
    with pytest.raises(ValueError, match=message):
        check_points(bad, "test")


def test_equal_levels_reproduce_one_level(tmp_path):
    path, _, _ = channel_dem(tmp_path)
    kwargs = dict(datum_offset=0.0, baseline_tide_zh=1.0, return_depth=True,
                  verbose=False)
    flat = run_simulation_on_vrt(path, 2.6, 0.0, 0.0, BOUNDS, **kwargs)
    level = run_simulation_on_vrt(path, 2.6, 0.0, 0.0, BOUNDS, **kwargs,
                                  level_points=points(2.6, 2.6),
                                  baseline_points=points(1.0, 1.0, "south"))
    assert np.array_equal(flat[0], level[0])
    assert np.array_equal(flat[1], level[1], equal_nan=True)


def test_a_slope_floods_the_shifted_ground(tmp_path):
    """The flood is connected_flood on z - (L(p) - L0), not a flat flood cut."""
    path, _, _ = channel_dem(tmp_path)
    p = points(3.2, 2.2)
    mask, depth, transform, meta = run_simulation_on_vrt(
        path, 3.2, 0.0, 0.0, BOUNDS, datum_offset=0.0, baseline_tide_zh=1.0,
        return_depth=True, level_points=p, verbose=False)
    with rasterio.open(path) as src:
        dem = src.read(1)[:mask.shape[0], :mask.shape[1]]
    nodata = dem == -9999.0
    dem = np.where(nodata, np.float32(9999), dem)
    lats = row_latitudes(path, BOUNDS)
    shifted = shift_dem(dem, nodata, level_offsets(lats, p, 3.2).astype(np.float32))
    expected = connected_flood(shifted, 3.2, nodata)
    assert np.array_equal(mask > 0, expected)
    assert not np.array_equal(expected, connected_flood(dem, 3.2, nodata))
    # Depth is the local level minus the ground.
    local = (3.2 + level_offsets(lats, p, 3.2)).astype(np.float32)[:, None]
    new = mask == 1
    assert np.allclose(depth[new], (local - dem)[new], atol=1e-5)
    assert meta["level_points"] == p


@pytest.mark.parametrize("size", [0.004, 0.0013])
def test_tiles_equal_a_single_pass_with_a_slope(tmp_path, size):
    path, _, _ = channel_dem(tmp_path)
    p = points(3.0, 2.4)
    b = points(2.3, 2.0, "south")
    tiles = create_tiles(BOUNDS, size, overlap=0.0005)
    results, _ = process_tiles(path, tiles, 3.0, 0.0, 0.0, output_dir=tmp_path / "t",
                               datum_offset=0.0, baseline_tide_zh=2.0,
                               save_individual_maps=False, level_points=p,
                               baseline_points=b)
    merge_tiles_to_vrt([tmp_path / "t" / f"tile_{t.index:03d}.tif" for t in tiles],
                       tmp_path / "merged.vrt")
    single, _, _ = run_simulation_on_vrt(path, 3.0, 0.0, 0.0, BOUNDS, datum_offset=0.0,
                                         baseline_tide_zh=2.0, level_points=p,
                                         baseline_points=b, verbose=False)
    with rasterio.open(tmp_path / "merged.vrt") as m:
        merged = m.read(1)
    assert np.array_equal(single[:merged.shape[0], 1:1 + merged.shape[1]], merged) \
        or np.array_equal(single[:merged.shape[0], :merged.shape[1]], merged)
    assert (merged == 1).any() and (merged == 2).any()

    # The critical level, thresholded at the reference level, is the same flood.
    level, nodata, _, _ = critical_level_on_vrt(path, BOUNDS, level_points=p,
                                                level_zh=3.0)
    assert np.array_equal(level < np.float32(3.0), single > 0)
    result = process_critical_tiles(path, tiles, tmp_path / "c", maximum=10.0,
                                    verbose=False, level_points=p, level_zh=3.0)
    merge_tiles_to_vrt(result["files"], tmp_path / "c.vrt")
    with rasterio.open(tmp_path / "c.vrt") as c:
        tiled = c.read(1)
    rows, cols = tiled.shape
    clipped = np.where(nodata, np.nan, np.minimum(level, np.float32(10.0)))
    assert any(np.array_equal(clipped[:rows, k:k + cols], tiled, equal_nan=True)
               for k in (0, 1))


LEVELS = """
dem = "dem.tif"
output = "out"
bounds = [-8.70, 40.99, -8.69, 41.00]

[scenario]
datum_offset = 0.0
[[scenario.level_point]]
name = "North"
lat = 40.998
level_zh = 1.6
source = "north source"
reference = true
[[scenario.level_point]]
name = "South"
lat = 40.992
level_zh = 1.0
source = "south source"

[baseline]
tide_zh = 0.5
"""


def test_scenario_files_take_points(tmp_path):
    config = load_config(write(tmp_path, LEVELS))
    assert (config.tide_zh, config.surge, config.slr) == (1.6, 0.0, 0.0)
    assert [p["name"] for p in config.level_points] == ["South", "North"]
    assert config.baseline_points is None and config.baseline_tide_zh == 0.5


@pytest.mark.parametrize("old, new, message", [
    ("datum_offset = 0.0\n", "datum_offset = 0.0\ntide_zh = 1\n", "remove tide_zh"),
    ("[baseline]\ntide_zh = 0.5\n", "", "baseline.tide_zh"),
    ("[baseline]\ntide_zh = 0.5\n", "[baseline]\ntide_zh = 1.2\n",
     "below the baseline"),
    ("[baseline]\ntide_zh = 0.5\n",
     "[baseline]\ntide_zh = 0.5\n[[baseline.level_point]]\nname = 'x'\n", "not both"),
    ("reference = true\n", "", "exactly one"),
])
def test_level_point_mistakes(tmp_path, old, new, message):
    assert old in LEVELS
    with pytest.raises(ValueError, match=message):
        load_config(write(tmp_path, LEVELS.replace(old, new)))


def test_runs_tag_the_points(tmp_path):
    from coastal_flood.cli import main

    write_dem(tmp_path)
    assert main(["run", "--config", str(write(tmp_path, LEVELS))]) == 0
    with rasterio.open(tmp_path / "out" / "flood.tif") as f:
        tags = f.tags()
    assert tags["LEVEL_POINTS"] == (
        "South, 40.992000 N, 1.000 m ZH: south source; "
        "North, 40.998000 N, 1.600 m ZH (reference): north source")
    assert "latitude" in tags["LEVEL_INTERPOLATION"]
    assert tags["WATER_LEVEL_ZH"] == "1.600" and tags["FLOOD_THRESHOLD_NMM"] == "1.600"
    html = (tmp_path / "out" / "flood.html").read_text(encoding="utf-8")
    assert "North 1.60 m, South 1.00 m" in html
