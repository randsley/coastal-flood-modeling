"""Flood depth: hand-computed values, hazard bands, tiling and output files."""

import os

import numpy as np
import pytest
import rasterio
from coastal_flood import (
    CLASS_BASELINE,
    CLASS_DRY,
    CLASS_NEW,
    create_tiles,
    depth_band_index,
    depth_statistics,
    process_tiles,
    run_config,
    save_html_map,
    static_depth,
)
from rasterio.transform import from_origin
from test_flood_simulation import (
    BASELINE_TIDE,
    DATUM_OFFSET,
    ORIGIN_LAT,
    ORIGIN_LON,
    PIXEL_DEG,
    POND,
    SCENARIO_TIDE,
    SEA_END,
    STRIP_END,
    make_synthetic_dem,
    run_on_synthetic,
)

# Depths are float32: a few metres are resolved to about 2.4e-7 m.
FLOAT32_TOLERANCE_M = 1e-6


def test_static_depth_matches_hand_values():
    dem = np.array([[1.4, 1.0, 0.0, -1.0, -0.5, 5.0, -2.0]], dtype=np.float32)
    mask = np.array([[CLASS_NEW] * 5 + [CLASS_DRY, CLASS_BASELINE]], dtype=np.uint8)
    depth = static_depth(dem, 1.5, mask)

    assert depth.dtype == np.float32
    np.testing.assert_allclose(depth[0, :5], [0.1, 0.5, 1.5, 2.5, 2.0],
                               atol=FLOAT32_TOLERANCE_M)
    # Dry land has no depth, and neither has baseline water, where the survey
    # measured the water surface.
    assert np.isnan(depth[0, 5:]).all()


def test_band_limits_belong_to_the_lower_band():
    # 0-0.3 m, 0.3-1 m, 1-2 m, > 2 m, each including its upper limit.
    depths = [0.01, 0.3, 0.31, 1.0, 1.01, 2.0, 2.01, 9.0]
    assert depth_band_index(depths).tolist() == [0, 0, 1, 1, 2, 2, 3, 3]
    # A float32 0.3 is slightly above 0.3, and is compared exactly.
    assert depth_band_index(np.float32(0.3)) == 1


def test_depth_statistics_match_hand_values():
    depth = np.array([[0.1, 0.5, 1.5, 2.5, 2.0, np.nan]], dtype=np.float32)
    transform = from_origin(-8.70, 41.0, PIXEL_DEG, PIXEL_DEG)
    bounds = (-8.70, 41.0 - PIXEL_DEG, -8.70 + 6 * PIXEL_DEG, 41.0)
    stats = depth_statistics(depth, transform, bounds)

    assert stats["depth_band_pixels"] == [1, 1, 2, 1]
    lat = np.radians(41.0 - PIXEL_DEG / 2)
    pixel_km2 = (PIXEL_DEG * 111_320 * np.cos(lat)) * (PIXEL_DEG * 111_320) / 1e6
    np.testing.assert_allclose(stats["depth_band_km2"],
                               np.array([1, 1, 2, 1]) * pixel_km2, rtol=1e-3)
    assert stats["depth_max_m"] == pytest.approx(2.5, abs=FLOAT32_TOLERANCE_M)
    assert stats["depth_mean_m"] == pytest.approx(6.6 / 5, abs=FLOAT32_TOLERANCE_M)


def test_nothing_flooded_gives_zero_depth_figures():
    depth = np.full((3, 3), np.nan, dtype=np.float32)
    stats = depth_statistics(depth, from_origin(0, 1, 0.1, 0.1), (0, 0.7, 0.3, 1))
    assert stats["depth_band_pixels"] == [0, 0, 0, 0]
    assert stats["depth_max_m"] == stats["depth_mean_m"] == 0.0


def test_depth_on_the_synthetic_dem(tmp_path):
    path = str(tmp_path / "dem.tif")
    make_synthetic_dem(path)
    mask, depth, _, meta = run_on_synthetic(path, return_depth=True)

    # The coastal strip is at 1.0 m and the scenario water at 1.5 m.
    strip = depth[:, SEA_END:STRIP_END]
    assert (strip == np.float32(0.5)).all()
    assert np.isnan(depth[:, :SEA_END]).all(), "the sea is baseline water"
    assert np.isnan(depth[POND]).all(), "the closed pond does not flood"
    assert np.isnan(depth[:, STRIP_END:]).all()
    assert np.array_equal(~np.isnan(depth), mask == CLASS_NEW)
    assert meta["depth_band_pixels"] == [0, strip.size, 0, 0]
    assert meta["depth_max_m"] == pytest.approx(0.5)


def test_tiled_depth_reproduces_the_single_pass(tmp_path):
    path = str(tmp_path / "dem.tif")
    make_synthetic_dem(path)
    bounds = (ORIGIN_LON, ORIGIN_LAT - 120 * PIXEL_DEG,
              ORIGIN_LON + 160 * PIXEL_DEG, ORIGIN_LAT)
    tiles = create_tiles(bounds, 0.00275, overlap=0.0005)

    for downsample in (1, 2, 4):
        _, single, transform, meta = run_on_synthetic(
            path, downsample=downsample, return_depth=True)
        results, totals = process_tiles(
            path, tiles, SCENARIO_TIDE, 0.0, 0.0,
            output_dir=str(tmp_path / f"tiles{downsample}"),
            datum_offset=DATUM_OFFSET, baseline_tide_zh=BASELINE_TIDE,
            save_individual_maps=False, downsample=downsample,
            global_seed_downsample=1)
        assert totals["tiles_failed"] == 0

        mosaic = np.full(single.shape, -1.0, dtype=np.float32)
        for _, depth_core, meta_core, tile in results:
            gt = meta_core["transform"]
            row = round((gt.f - transform.f) / transform.e)
            col = round((gt.c - transform.c) / transform.a)
            mosaic[row:row + depth_core.shape[0],
                   col:col + depth_core.shape[1]] = depth_core
            assert os.path.isfile(tmp_path / f"tiles{downsample}"
                                  / f"tile_{tile.index:03d}_depth.tif")

        np.testing.assert_array_equal(mosaic, single)
        assert totals["depth_band_pixels"] == meta["depth_band_pixels"]
        assert totals["depth_max_m"] == meta["depth_max_m"]
        assert totals["depth_mean_m"] == pytest.approx(meta["depth_mean_m"])


def write_scenario(tmp_path, **top):
    make_synthetic_dem(str(tmp_path / "dem.tif"))
    extra = "".join(f"{k} = {str(v).lower()}\n" for k, v in top.items())
    bounds = [ORIGIN_LON, ORIGIN_LAT - 120 * PIXEL_DEG,
              ORIGIN_LON + 160 * PIXEL_DEG, ORIGIN_LAT]
    path = tmp_path / "case.toml"
    path.write_text(
        f'dem = "dem.tif"\noutput = "out"\nbounds = {bounds}\n{extra}'
        f"[scenario]\ntide_zh = {SCENARIO_TIDE}\nsurge = 0.0\nslr = 0.0\n"
        f"datum_offset = {DATUM_OFFSET}\n[baseline]\ntide_zh = {BASELINE_TIDE}\n",
        encoding="utf-8")
    return path


def test_run_config_writes_the_depth_raster(tmp_path):
    meta = run_config(write_scenario(tmp_path))
    with rasterio.open(tmp_path / "out" / "depth.tif") as src:
        assert src.dtypes[0] == "float32"
        assert np.isnan(src.nodata)
        values = src.read(1)
        assert np.nanmax(values) == np.float32(0.5)
        tags = src.tags()
        assert tags["DEPTH_MAX_M"] == "0.500"
        assert "upper bound" in tags["DEPTH"]
        assert float(tags["AREA_KM2_BAND_2"]) == pytest.approx(
            meta["depth_band_km2"][1], abs=1e-6)
    html = (tmp_path / "out" / "flood.html").read_text(encoding="utf-8")
    assert "0.3–1 m" in html and "upper bound" in html


def test_depth_can_be_switched_off(tmp_path):
    run_config(write_scenario(tmp_path, depth=False, html_maps=False))
    assert (tmp_path / "out" / "flood.tif").is_file()
    assert not (tmp_path / "out" / "depth.tif").exists()


def test_map_without_depth_keeps_one_colour(tmp_path):
    path = str(tmp_path / "dem.tif")
    make_synthetic_dem(path)
    mask, _, meta = run_on_synthetic(path)
    save_html_map(mask, meta, str(tmp_path / "map.html"))
    html = (tmp_path / "map.html").read_text(encoding="utf-8")
    assert "Newly inundated land<br>" in html and "0.3–1 m" not in html
