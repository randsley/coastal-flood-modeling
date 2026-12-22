"""Tests for the critical-level raster."""

import numpy as np
import pytest
import rasterio
from coastal_flood import connected_flood, create_tiles, critical_level, load_config
from coastal_flood.critical import (
    critical_level_on_vrt,
    process_critical_tiles,
    save_critical_geotiff,
)
from coastal_flood.dem import NODATA_FILL
from coastal_flood.tiling import merge_tiles_to_vrt
from rasterio.transform import from_origin
from test_config import SCENARIO, write


def random_dem(seed, shape=(60, 80)):
    rng = np.random.default_rng(seed)
    dem = (rng.random(shape) * 5).round(1).astype(np.float32)
    nodata = rng.random(shape) < 0.05
    nodata[:, :4] = seed % 2 == 0      # NoData outside the coverage, or not
    dem[nodata] = NODATA_FILL
    return dem, nodata


@pytest.mark.parametrize("seed", range(6))
def test_thresholds_give_connected_flood(seed):
    dem, nodata = random_dem(seed)
    level = critical_level(dem, nodata)
    heights = np.unique(dem[~nodata])
    levels = np.concatenate([heights, np.linspace(-1, 6, 50)])
    assert levels.size >= 50
    for x in levels.tolist():
        assert np.array_equal(level < np.float32(x), connected_flood(dem, x, nodata)), x


def test_seed_levels_act_as_sources():
    dem = np.full((5, 7), 3.0, dtype=np.float32)
    dem[1:4, 1:6] = 1.0                   # a basin behind a 3 m ridge
    level = critical_level(dem)
    assert (level[1:4, 1:6] == 3.0).all()
    seeds = np.full(dem.shape, np.inf, dtype=np.float32)
    seeds[2, 3] = 0.5                     # known to flood at 1.0 or less
    level = critical_level(dem, seed_levels=seeds)
    assert (level[1:4, 1:6] == 1.0).all() and (level[0] == 3.0).all()
    assert np.isinf(critical_level(dem, border_allowed=np.zeros(dem.shape, bool))).all()


def write_raster(folder, dem, nodata):
    path = folder / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", height=dem.shape[0],
                       width=dem.shape[1], count=1, dtype="float32",
                       crs="EPSG:4326", nodata=-9999.0,
                       transform=from_origin(-8.70, 41.00, 0.0001, 0.0001)) as dst:
        dst.write(np.where(nodata, np.float32(-9999.0), dem), 1)
    return path


@pytest.mark.parametrize("size, bounds", [
    (0.004, (-8.70, 40.99, -8.688, 41.00)),
    (0.0013, (-8.70, 40.99, -8.688, 41.00)),
    # Off the pixel grid: the cores leave out the outermost pixels, which
    # are still the region's edge.
    (0.004, (-8.69996, 40.99004, -8.68806, 40.99997)),
])
def test_tiles_equal_a_single_pass(tmp_path, size, bounds):
    """A winding channel crosses tile borders many times."""
    dem, nodata = random_dem(3, (100, 120))
    dem[~nodata] += 2.0
    dem[10:90:20, 5:115] = 0.5
    dem[10:90, 5:7] = 0.5
    dem[10:90, 113:115] = 0.5
    path = write_raster(tmp_path, dem, nodata)
    level, mask, transform, crs = critical_level_on_vrt(path, bounds)
    single = tmp_path / "single.tif"
    save_critical_geotiff(level, mask, transform, crs, single, maximum=4.0)

    tiles = create_tiles(bounds, size, overlap=0.0005)
    result = process_critical_tiles(path, tiles, tmp_path, maximum=4.0, verbose=False)
    assert result["rounds"] > 1
    merge_tiles_to_vrt(result["files"], tmp_path / "merged.vrt")
    with rasterio.open(single) as a, rasterio.open(tmp_path / "merged.vrt") as b:
        col = round((b.transform.c - a.transform.c) / a.transform.a)
        row = round((b.transform.f - a.transform.f) / a.transform.e)
        assert 0 <= col <= 1 and 0 <= row <= 1
        expected = a.read(1)[row:row + b.height, col:col + b.width]
        assert np.array_equal(expected, b.read(1), equal_nan=True)
        assert np.nanmax(a.read(1)) == 4.0
        assert a.tags()["CRITICAL_LEVEL_MAX_M"] == "4.000"


@pytest.mark.parametrize("text, message", [
    ("critical_level_max = 1e5\n" + SCENARIO, "critical_level_max"),
    ("critical_level_max = inf\n" + SCENARIO, "critical_level_max"),
    ("critical_level_maximum = 4\n" + SCENARIO, "critical_level_maximum"),
])
def test_setting_mistakes(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_config(write(tmp_path, text))


def test_settings_default_off(tmp_path):
    config = load_config(write(tmp_path, SCENARIO))
    assert config.critical_level is False and config.critical_level_max == 10.0


def test_runs_write_the_raster(tmp_path, monkeypatch):
    from coastal_flood import critical
    from coastal_flood.cli import main
    from test_config import write_dem

    write_dem(tmp_path)
    text = "critical_level = true\n" + SCENARIO
    assert main(["run", "--config", str(write(tmp_path, text))]) == 0
    tiled = text + "[tiles]\nsize = 0.004\noverlap = 0.001\n"
    assert main(["run", "--config", str(write(tmp_path, tiled)),
                 "--output", str(tmp_path / "t")]) == 0
    with rasterio.open(tmp_path / "out" / "critical_level.tif") as a, \
            rasterio.open(tmp_path / "t" / "merged_critical.vrt") as b, \
            rasterio.open(tmp_path / "out" / "flood.tif") as m:
        level = a.read(1)
        assert np.array_equal(level, b.read(1), equal_nan=True)
        assert np.array_equal(level < np.float32(1.5), m.read(1) > 0)

    monkeypatch.setattr(critical, "CRITICAL_LEVEL_MAX_PIXELS", 100)
    with pytest.raises(ValueError, match=r"\[tiles\]"):
        from coastal_flood import run_config
        run_config(write(tmp_path, text), output=tmp_path / "x")
    assert not (tmp_path / "x").exists()


class Recorder:
    """A raster that records the windows read from it."""

    def __init__(self, src):
        self.src, self.windows = src, []
        self.block_shapes, self.dtypes = src.block_shapes, src.dtypes
        self.width, self.height = src.width, src.height

    def read(self, band, window):
        self.windows.append(window)
        return self.src.read(band, window=window)


@pytest.mark.parametrize("downsample", [1, 3, 4])
def test_reads_are_whole_blocks(tmp_path, downsample):
    """A warped mosaic gives the same heights for a place only block by block."""
    from coastal_flood.dem import read_in_blocks
    from rasterio.enums import Resampling
    from rasterio.windows import Window

    values = np.arange(70 * 90, dtype=np.float32).reshape(70, 90)
    path = tmp_path / "tiled.tif"
    with rasterio.open(path, "w", driver="GTiff", height=70, width=90, count=1,
                       dtype="float32", tiled=True, blockxsize=16, blockysize=16,
                       transform=from_origin(0, 0, 1, 1)) as dst:
        dst.write(values, 1)
    window = Window(5, 7, 81 // downsample * downsample, 61 // downsample * downsample)
    out_w, out_h = window.width // downsample, window.height // downsample
    with rasterio.open(path) as src:
        recorder = Recorder(src)
        got = read_in_blocks(recorder, window, out_w, out_h)
        expected = src.read(1, window=window, out_shape=(out_h, out_w),
                            resampling=Resampling.nearest)
    assert np.array_equal(got, expected)
    for w in recorder.windows:
        assert w.col_off % 16 == 0 and w.row_off % 16 == 0
        assert w.width == min(16, 90 - w.col_off)
        assert w.height == min(16, 70 - w.row_off)
