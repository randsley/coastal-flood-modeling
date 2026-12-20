"""Tests for scenario files and the command line."""

import numpy as np
import pytest
import rasterio
from coastal_flood import load_config
from coastal_flood.cli import main
from rasterio.transform import from_origin

SCENARIO = """
dem = "dem.tif"
output = "out"
bounds = [-8.70, 40.99, -8.69, 41.00]

[scenario]
tide_zh = 1
surge = 0.5
slr = 0.0
datum_offset = 0.0
"""


def write(folder, text):
    path = folder / "scenario.toml"
    path.write_text(text, encoding="utf-8")
    return path


def write_dem(folder):
    dem = np.full((100, 100), 10.0, dtype=np.float32)
    dem[:, :40] = -5.0
    dem[:, 40:60] = 1.2
    with rasterio.open(
        folder / "dem.tif", "w", driver="GTiff", height=100, width=100, count=1,
        dtype="float32", crs="EPSG:4326",
        transform=from_origin(-8.70, 41.00, 0.0001, 0.0001),
    ) as dst:
        dst.write(dem, 1)


def test_defaults_and_relative_paths(tmp_path):
    config = load_config(write(tmp_path, SCENARIO))
    assert config.dem == tmp_path / "dem.tif"
    assert config.output == tmp_path / "out"
    assert config.tide_zh == 1.0
    assert config.baseline_tide_zh is None
    assert config.tile_size is None
    assert config.downsample == 1


@pytest.mark.parametrize("text, message", [
    ("downsampel = 4\n" + SCENARIO, "downsampel"),
    (SCENARIO + "sl = 1.0\n", "sl"),
    (SCENARIO + "[tile]\nsize = 0.1\n", "tile"),
    (SCENARIO + "[tiles]\noverlap = 0.1\n", "tiles.size"),
    (SCENARIO.replace("datum_offset = 0.0", ""), "scenario.datum_offset"),
    (SCENARIO.replace("40.99, -8.69", "41.99, -8.69"), "bounds"),
])
def test_mistakes_are_reported(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_config(write(tmp_path, text))


def test_run_writes_the_outputs(tmp_path):
    write_dem(tmp_path)
    assert main(["run", "--config", str(write(tmp_path, SCENARIO))]) == 0
    with rasterio.open(tmp_path / "out" / "flood.tif") as src:
        mask = src.read(1)
    assert (mask[:, :40] == 2).all() and (mask[:, 40:60] == 1).all()
    assert (tmp_path / "out" / "flood.html").is_file()

    path = write(tmp_path, SCENARIO + "[tiles]\nsize = 0.004\noverlap = 0.001\n")
    assert main(["run", "--config", str(path), "--output", str(tmp_path / "t")]) == 0
    with rasterio.open(tmp_path / "t" / "merged.vrt") as src:
        assert np.array_equal(src.read(1), mask)
    assert (tmp_path / "t" / "tile_index.html").is_file()


def test_coverage_report(tmp_path, capsys):
    write_dem(tmp_path)
    assert main(["coverage", "--config", str(write(tmp_path, SCENARIO))]) == 0
    assert "perimeter" in capsys.readouterr().out


def test_a_missing_dem_is_a_clean_failure(tmp_path, capsys):
    assert main(["run", "--config", str(write(tmp_path, SCENARIO))]) == 1
    assert "DEM not found" in capsys.readouterr().err
