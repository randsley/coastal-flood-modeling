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

    dem_files = sorted(str(p) for p in Path(dem_folder).glob("*.tif"))
    if not dem_files:
        raise FileNotFoundError(f"No .tif files in {dem_folder}")
    print(f"Found {len(dem_files)} files.")

    mosaic = str(Path(output_folder) / "portugal_coast_mosaic.vrt")
    wgs84 = str(Path(output_folder) / "portugal_coast_wgs84.vrt")
    # Assigning None closes the dataset, which is what writes the file.
    dataset = gdal.BuildVRT(mosaic, dem_files)
    dataset = None
    dataset = gdal.Warp(wgs84, mosaic, format="VRT", dstSRS="EPSG:4326")
    dataset = None  # noqa: F841
    print(f"✓ Wrote {mosaic} and {wgs84}")
    return wgs84
