"""Build the input mosaic from a folder of DEM tiles."""

from pathlib import Path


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
    options = gdal.BuildVRTOptions(
        allowProjectionDifference=True, outputSRS=f"EPSG:{codes.pop()}")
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
    dataset = gdal.Warp(wgs84, mosaic, format="VRT", dstSRS="EPSG:4326")
    dataset = None  # noqa: F841
    print(f"✓ Wrote {mosaic} and {wgs84}")
    return wgs84


def _epsg(gdal, path):
    """The EPSG code of a raster's coordinate system, or None."""
    srs = gdal.Open(path).GetSpatialRef()
    if srs is None:
        return None
    if srs.GetAuthorityCode(None) is None:
        srs.AutoIdentifyEPSG()
    return srs.GetAuthorityCode(None)
