"""Tests for build_vrt; skipped without the GDAL Python bindings."""

import numpy as np
import pytest
import rasterio
from coastal_flood.vrt import build_vrt

gdal = pytest.importorskip("osgeo.gdal")
osr = pytest.importorskip("osgeo.osr")

# EPSG:3763 as some DGT tiles describe it: other names, and parameters that
# differ from the official ones in the last digits.
DGT_VARIANT = """PROJCRS["ETRS89_Portugal_TM06",
    BASEGEOGCRS["ETRS89",
        DATUM["European Terrestrial Reference System 1989",
            ELLIPSOID["GRS 1980",6378137,298.257222101004,LENGTHUNIT["metre",1]]],
        PRIMEM["Greenwich",0,ANGLEUNIT["degree",0.0174532925199433]],
        ID["EPSG",4258]],
    CONVERSION["unknown",
        METHOD["Transverse Mercator",ID["EPSG",9807]],
        PARAMETER["Latitude of natural origin",39.6682583333324,
            ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8801]],
        PARAMETER["Longitude of natural origin",-8.13310833333345,
            ANGLEUNIT["degree",0.0174532925199433],ID["EPSG",8802]],
        PARAMETER["Scale factor at natural origin",1,
            SCALEUNIT["unity",1],ID["EPSG",8805]],
        PARAMETER["False easting",0,LENGTHUNIT["metre",1],ID["EPSG",8806]],
        PARAMETER["False northing",0,LENGTHUNIT["metre",1],ID["EPSG",8807]]],
    CS[Cartesian,2],
        AXIS["(E)",east,ORDER[1],LENGTHUNIT["metre",1]],
        AXIS["(N)",north,ORDER[2],LENGTHUNIT["metre",1]],
    ID["EPSG",3763]]"""


def write_tile(path, x, value, crs):
    gdal.UseExceptions()
    srs = osr.SpatialReference()
    srs.SetFromUserInput(crs)
    tile = gdal.GetDriverByName("GTiff").Create(str(path), 20, 20, 1, gdal.GDT_Float32)
    tile.SetGeoTransform((x, 50, 0, 145000, 0, -50))
    tile.SetSpatialRef(srs)
    tile.GetRasterBand(1).SetNoDataValue(-999)
    tile.GetRasterBand(1).Fill(value)
    tile = None  # noqa: F841  (closes the file)


def test_tiles_describing_the_same_crs_differently_are_all_used(tmp_path):
    write_tile(tmp_path / "a.tif", -46000, 1.0, "EPSG:3763")
    # GDAL tidies the description when it writes a GeoTIFF, so tile b is a VRT
    # (GDAL goes by the content, not the extension), which keeps it as given.
    write_tile(tmp_path / "b.source", -45000, 2.0, "EPSG:3763")
    gdal.Translate(str(tmp_path / "b.tif"), str(tmp_path / "b.source"),
                   format="VRT", outputSRS=DGT_VARIANT)
    with rasterio.open(build_vrt(tmp_path, tmp_path)) as src:
        assert {1.0, 2.0} <= set(np.unique(src.read(1)).tolist())


def test_tiles_in_different_systems_are_rejected(tmp_path):
    write_tile(tmp_path / "a.tif", -46000, 1.0, "EPSG:3763")
    write_tile(tmp_path / "b.tif", -45000, 2.0, "EPSG:32629")
    with pytest.raises(ValueError, match="one coordinate system"):
        build_vrt(tmp_path, tmp_path)


def test_adding_tiles_keeps_the_grid(tmp_path):
    from coastal_flood.vrt import ALIGN_PIXELS, PIXEL_DEG

    one, three = tmp_path / "one", tmp_path / "three"
    one.mkdir()
    three.mkdir()
    write_tile(one / "a.tif", -46000, 1.0, "EPSG:3763")
    # Tile c's corner is off the 50 m pixel grid, as some DGT tiles are.
    for name, x in (("a", -46000), ("b", -45000), ("c", -48512.5)):
        write_tile(three / f"{name}.tif", x, 1.0, "EPSG:3763")
    grids = []
    for folder in (one, three):
        with rasterio.open(build_vrt(folder, folder)) as src:
            grids.append(src.transform)
        with rasterio.open(folder / "portugal_coast_mosaic.vrt") as src:
            # The native mosaic stays on whole pixels of the tiles' grid.
            assert src.transform.c % 50 == 0 and src.transform.f % 50 == 0
    for t in grids:
        assert t.a == pytest.approx(PIXEL_DEG) and t.e == pytest.approx(-PIXEL_DEG)
    # Tile c lies to the west, so the corner moves, but by whole blocks: every
    # n-th pixel for n dividing ALIGN_PIXELS is the same pixel in both mosaics.
    shift = ((grids[1].c - grids[0].c) / PIXEL_DEG,
             (grids[1].f - grids[0].f) / PIXEL_DEG)
    assert shift[0] < 0
    for s in shift:
        assert abs(s / ALIGN_PIXELS - round(s / ALIGN_PIXELS)) < 1e-6
