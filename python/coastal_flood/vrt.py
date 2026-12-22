"""Build the input mosaic from a folder of DEM tiles."""

import math
from collections import Counter
from pathlib import Path

#: Pixel size of the WGS84 mosaic, in degrees: about 0.50 m north-south and
#: 0.38 m east-west at 41 degrees N, close to the 50 cm of the DGT tiles. It is
#: fixed so that the grid does not depend on which tiles are in the folder.
PIXEL_DEG = 4.5e-6

#: The mosaic's corners fall on multiples of this many pixels of a grid that
#: starts at 0 degrees, so that reading every n-th pixel, for any n that divides
#: it (downsample 1, 2, 4, 8 ...), picks the same pixels whichever tiles are
#: present. Otherwise adding tiles moves the grid and every figure moves a
#: little with it: the residents cut off from cars changed by 13% that way.
ALIGN_PIXELS = 64


def build_vrt(dem_folder, output_folder="."):
    """
    Mosaic the GeoTIFFs of a folder and reproject the mosaic to WGS84.

    Writes portugal_coast_mosaic.vrt (native projection) and
    portugal_coast_wgs84.vrt (the input of the simulation). Both are small text
    files that refer to the tiles. Needs the GDAL Python bindings.
    """
    try:
        from osgeo import gdal
    except ImportError as e:
        raise ImportError(
            "build-vrt needs the GDAL Python bindings, whose version must match "
            "the installed GDAL library: pip install gdal==$(gdal-config --version)"
        ) from e
    gdal.UseExceptions()
    # Use the official definition of each tile's EPSG code, not the slightly
    # different parameters some DGT files carry alongside it.
    gdal.SetConfigOption("GTIFF_SRS_SOURCE", "EPSG")

    dem_files = sorted(str(p) for p in Path(dem_folder).glob("*.tif"))
    if not dem_files:
        raise FileNotFoundError(f"No .tif files in {dem_folder}")
    print(f"Found {len(dem_files)} files.")

    mosaic = str(Path(output_folder) / "portugal_coast_mosaic.vrt")
    wgs84 = str(Path(output_folder) / "portugal_coast_wgs84.vrt")
    # DGT names the same coordinate system differently in different tiles, and
    # BuildVRT would leave out those that differ from the first. Compare the EPSG
    # codes here, then tell it to ignore the names.
    codes = {_epsg(gdal, path) for path in dem_files}
    if len(codes) != 1 or None in codes:
        raise ValueError(f"The tiles in {dem_folder} must share one coordinate "
                         f"system with an EPSG code; found {codes}")
    # Some DGT tiles have corners off their own pixel grid. BuildVRT would start
    # the mosaic at the westernmost tile's corner, so the grid, and with it every
    # resampled pixel, would depend on which tiles are in the folder. Align it to
    # whole pixels of the tiles' usual size instead.
    sizes = Counter(abs(gdal.Open(path).GetGeoTransform()[1]) for path in dem_files)
    pixel = sizes.most_common(1)[0][0]
    options = gdal.BuildVRTOptions(
        allowProjectionDifference=True, outputSRS=f"EPSG:{codes.pop()}",
        resolution="user", xRes=pixel, yRes=pixel, targetAlignedPixels=True)
    dataset = gdal.BuildVRT(mosaic, dem_files, options=options)
    # The file list also names the VRT itself.
    included = {Path(p).resolve() for p in dataset.GetFileList()}
    skipped = [p for p in dem_files if Path(p).resolve() not in included]
    # Assigning None closes the dataset, which is what writes the file.
    dataset = None
    if skipped:
        Path(mosaic).unlink(missing_ok=True)
        raise RuntimeError(f"GDAL left {len(skipped)} of {len(dem_files)} tiles "
                           f"out of the mosaic, starting with {skipped[0]}")
    # GDAL's own choice of pixel size and corner depends on the mosaic's extent.
    # Take the extent from it, then put the corners on the fixed grid.
    first = gdal.Warp("", mosaic, format="VRT", dstSRS="EPSG:4326")
    x0, dx, _, y1, _, dy = first.GetGeoTransform()
    x1, y0 = x0 + dx * first.RasterXSize, y1 + dy * first.RasterYSize
    first = None  # noqa: F841
    dataset = gdal.Warp(wgs84, mosaic, format="VRT", dstSRS="EPSG:4326",
                        outputBounds=aligned_bounds((x0, y0, x1, y1)),
                        xRes=PIXEL_DEG, yRes=PIXEL_DEG)
    dataset = None  # noqa: F841
    print(f"✓ Wrote {mosaic} and {wgs84}")
    return wgs84


def aligned_bounds(bounds, pixel=PIXEL_DEG, align=ALIGN_PIXELS):
    """
    (west, south, east, north) widened to whole blocks of `align` pixels on
    the grid of `pixel` degrees that starts at 0 degrees.
    """
    block = pixel * align
    west, south, east, north = bounds
    # Counted in whole blocks, so the corners are the same numbers every time.
    w, s = math.floor(west / block), math.floor(south / block)
    e, n = math.ceil(east / block), math.ceil(north / block)
    return (w * block, s * block, e * block, n * block)


def _epsg(gdal, path):
    """The EPSG code of a raster's coordinate system, or None."""
    srs = gdal.Open(path).GetSpatialRef()
    if srs is None:
        return None
    if srs.GetAuthorityCode(None) is None:
        srs.AutoIdentifyEPSG()
    return srs.GetAuthorityCode(None)
