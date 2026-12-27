"""
A single simulation run, and its classified result.

Output classes (see the CLASS_* constants):
    0  dry land
    1  newly inundated land   <- the headline figure
    2  baseline water (sea, estuaries, permanent water bodies)

gross = (mask > 0), net = (mask == 1), baseline = (mask == 2).
"""

import json
import os

import numpy as np
from rasterio.features import rasterize

from .dem import pixel_dimensions_m, read_dem_window
from .depth import depth_statistics, static_depth
from .flood import connected_flood
from .levels import (
    check_scenario_above_baseline,
    shift_dem,
    shift_for_rows,
)
from .region import PORTUGAL

CLASS_DRY = 0
CLASS_NEW = 1
CLASS_BASELINE = 2


def compute_thresholds(tide_zh, surge, slr, datum_offset=None,
                       baseline_tide_zh=None, baseline_surge=0.0,
                       baseline_slr=0.0, region=PORTUGAL):
    """
    Scenario and baseline water levels and thresholds.

    The baseline defaults to today's highest astronomical tide: the same tide,
    with no surge and no sea-level rise. `datum_offset`, from chart datum to the
    terrain's datum, defaults to the region's.

    Returns
    -------
    dict with total_water_level, flood_threshold, baseline_water_level,
    baseline_threshold and the inputs used.
    """
    datum_offset = region.offset(datum_offset)
    if baseline_tide_zh is None:
        baseline_tide_zh = tide_zh

    total_water_level = tide_zh + surge + slr
    baseline_water_level = baseline_tide_zh + baseline_surge + baseline_slr

    flood_threshold = total_water_level - datum_offset
    baseline_threshold = baseline_water_level - datum_offset

    if flood_threshold < baseline_threshold:
        raise ValueError(
            f"Scenario threshold ({flood_threshold:.2f} m) is below the baseline "
            f"threshold ({baseline_threshold:.2f} m); the scenario must be at "
            "least as high as present-day water."
        )

    return {
        "tide_zh": tide_zh,
        "surge": surge,
        "slr": slr,
        "datum_offset": datum_offset,
        "total_water_level": total_water_level,
        "flood_threshold": flood_threshold,
        "baseline_tide_zh": baseline_tide_zh,
        "baseline_surge": baseline_surge,
        "baseline_slr": baseline_slr,
        "baseline_water_level": baseline_water_level,
        "baseline_threshold": baseline_threshold,
    }


def load_water_polygons(path):
    """
    Read polygon geometries from a vector file.

    GeoJSON is read with the standard library, so it needs nothing extra. Other
    formats (GeoPackage, shapefile) try geopandas, then fiona, then the
    GDAL/OGR bindings, and raise with an actionable message if none is
    installed. Only needed when a land/water polygon is supplied, which is
    always optional.
    """
    path = os.fspath(path)
    if path.lower().endswith(('.geojson', '.json')):
        with open(path, encoding='utf-8') as f:
            data = json.load(f)

        kind = data.get("type")
        if kind == "FeatureCollection":
            return [feat["geometry"] for feat in data.get("features", [])
                    if feat.get("geometry") is not None]
        if kind == "Feature":
            return [data["geometry"]] if data.get("geometry") else []
        if kind in ("Polygon", "MultiPolygon", "GeometryCollection"):
            return [data]
        raise ValueError(f"Unsupported GeoJSON type {kind!r} in {path}")

    try:
        import geopandas as gpd
        return [geom.__geo_interface__ for geom in gpd.read_file(path).geometry
                if geom is not None]
    except ImportError:
        pass

    try:
        import fiona
        with fiona.open(path) as layer:
            return [feat["geometry"] for feat in layer
                    if feat["geometry"] is not None]
    except ImportError:
        pass

    try:
        from osgeo import ogr
        ds = ogr.Open(path)
        if ds is None:
            raise ValueError(f"Could not open vector file: {path}")
        geoms = []
        for i in range(ds.GetLayerCount()):
            layer = ds.GetLayer(i)
            for feature in layer:
                geom = feature.GetGeometryRef()
                if geom is not None:
                    geoms.append(json.loads(geom.ExportToJson()))
        return geoms
    except ImportError:
        pass

    raise ImportError(
        f"Reading {os.path.basename(path)} needs one of geopandas, fiona or "
        "the GDAL Python bindings. Install one (e.g. pip install fiona), "
        "convert the layer to GeoJSON (which needs nothing extra), or omit "
        "water_mask_path to derive the baseline from the DEM instead."
    )


def baseline_from_polygon(path, shape, transform, polygon_is_land=False):
    """
    Rasterise a land/water polygon into a baseline water mask.

    Parameters
    ----------
    path : str
        GeoPackage or shapefile.
    shape : tuple
        (height, width) of the target grid.
    transform : rasterio.Affine
    polygon_is_land : bool, optional
        Set True when the polygon delineates *land*; the baseline water mask is
        then its complement.

    Returns
    -------
    numpy.ndarray (bool)
    """
    geoms = load_water_polygons(path)
    if not geoms:
        raise ValueError(f"No geometries found in {path}")

    burned = rasterize(
        [(geom, 1) for geom in geoms],
        out_shape=shape,
        transform=transform,
        fill=0,
        dtype='uint8',
        all_touched=False,
    ).astype(bool)

    return ~burned if polygon_is_land else burned


def summarize_mask(mask, transform, bounds, nodata_mask=None):
    """
    Area statistics for a classified flood mask.

    Parameters
    ----------
    mask : numpy.ndarray (uint8)
        Values CLASS_DRY / CLASS_NEW / CLASS_BASELINE.
    transform : rasterio.Affine
    bounds : tuple
        Extent of `mask`, used for the latitude-dependent area conversion.
    nodata_mask : numpy.ndarray, optional

    Returns
    -------
    dict
    """
    center_lat = (bounds[1] + bounds[3]) / 2
    width_m, height_m, pixel_area_m2 = pixel_dimensions_m(transform, center_lat)

    pixels_new = int(np.count_nonzero(mask == CLASS_NEW))
    pixels_baseline = int(np.count_nonzero(mask == CLASS_BASELINE))
    pixels_gross = pixels_new + pixels_baseline

    stats = {
        "pixels_total": int(mask.size),
        "pixels_new": pixels_new,
        "pixels_baseline": pixels_baseline,
        "pixels_gross": pixels_gross,
        "flooded_area_new_m2": pixels_new * pixel_area_m2,
        "flooded_area_new_km2": pixels_new * pixel_area_m2 / 1_000_000,
        "baseline_area_m2": pixels_baseline * pixel_area_m2,
        "baseline_area_km2": pixels_baseline * pixel_area_m2 / 1_000_000,
        "flooded_area_gross_m2": pixels_gross * pixel_area_m2,
        "flooded_area_gross_km2": pixels_gross * pixel_area_m2 / 1_000_000,
        "pixel_area_m2": pixel_area_m2,
        "pixel_size_m": (width_m, height_m),
        "center_latitude": center_lat,
        "bounds": tuple(bounds),
    }

    if nodata_mask is not None:
        stats["nodata_pixels"] = int(np.count_nonzero(nodata_mask))
        stats["nodata_fraction"] = float(np.mean(nodata_mask))

    return stats


def run_simulation_on_vrt(vrt_path, tide_zh, surge, slr, bounds,
                          datum_offset=None,
                          baseline_tide_zh=None,
                          baseline_surge=0.0,
                          baseline_slr=0.0,
                          water_mask_path=None,
                          water_polygon_is_land=False,
                          downsample=1,
                          borders=None,
                          return_depth=False,
                          sources=None,
                          level_points=None,
                          baseline_points=None,
                          verbose=True,
                          region=PORTUGAL):
    """
    Run a coastal flood simulation and separate new inundation from water that
    is already there.

    Two connected-flooding passes are run over the same DEM:

    * the *scenario* pass at ``(tide_zh + surge + slr) - datum_offset``;
    * the *baseline* pass at ``baseline_tide_zh - datum_offset``, which by
      default is today's highest astronomical tide with no surge and no
      sea-level rise.

    Newly inundated land is scenario AND NOT baseline. Without this the sea and
    the Ria de Aveiro are inside the DEM's coverage and get counted as
    "flooded", which inflates the figure by an order of magnitude.

    Parameters
    ----------
    vrt_path : str
        Path to the VRT, e.g. 'portugal_coast_wgs84.vrt'.
    tide_zh : float
        Tide level relative to Hydrographic Zero (ZH), in metres.
    surge : float
        Storm surge height in metres.
    slr : float
        Sea level rise scenario in metres.
    bounds : tuple
        (min_lon, min_lat, max_lon, max_lat).
    datum_offset : float, optional
        Chart datum to the DEM's vertical datum, in metres. The default is the
        region's: for Portugal 2.00 m, Hydrographic Zero to Cascais 1938, as on
        most of its coast.
    baseline_tide_zh : float, optional
        Tide level (ZH) defining present-day water. Defaults to `tide_zh`.
    baseline_surge, baseline_slr : float, optional
        Normally no surge: the baseline is a tide, not a storm. `baseline_slr`
        raises it to today's mean sea level, counted from the datum like `slr`.
    water_mask_path : str, optional
        GeoPackage/shapefile to use as the baseline instead of the DEM-derived
        mask. Optional; no polygon is required.
    water_polygon_is_land : bool, optional
        True if `water_mask_path` delineates land rather than water.
    downsample : int, optional
        Integer decimation factor applied when reading (default 1 = native).
    borders : TileBorders, optional
        Where this window's border may let water in, from `tile_borders`. Pass
        this when `bounds` is a tile of a larger region; without it the tile's
        artificial edges flood closed basins they cut through. `process_tiles`
        builds and passes it for you.
    return_depth : bool, optional
        Also return the static flood depth over newly inundated land (see
        `static_depth`), and add its statistics to the metadata.
    sources : dict, optional
        Where the levels come from, by part: "tide", "surge", "slr", or
        "level" for a published total water level given as `tide_zh` with
        `surge` and `slr` 0. Kept in the metadata and written to the GeoTIFF
        tags; it does not change the result.
    level_points, baseline_points : list of dict, optional
        A level that varies along the coast, for the scenario or the baseline:
        points from `levels.check_points`, whose reference is at the level
        given by the other arguments. The ground is shifted row by row by the
        local level's difference from that level (see `levels`), so flooding,
        connectivity and depth follow the sloping surface. Without them the
        level is the same everywhere.
    region : Region, optional
        Names the vertical datums and gives the default of `datum_offset`;
        `bounds` must lie in it. See `load_region`.
    verbose : bool, optional

    Returns
    -------
    flood_mask : numpy.ndarray (uint8)
        Classified: 0 dry, 1 newly inundated land, 2 baseline water.
    transform : rasterio.Affine
    metadata : dict
        Includes `flooded_area_new_km2` (headline), `flooded_area_gross_km2`
        and `baseline_area_km2`.

    With ``return_depth=True`` the result is
    ``(flood_mask, depth, transform, metadata)``, where `depth` is a float32
    array in metres with NaN where nothing new floods.

    Example
    -------
    >>> mask, transform, meta = run_simulation_on_vrt(
    ...     "portugal_coast_wgs84.vrt",
    ...     3.8,   # tide, ZH
    ...     0.6,   # surge
    ...     1.13,  # sea-level rise
    ...     (-8.70, 40.95, -8.60, 41.03),
    ... )
    >>> meta["flooded_area_new_km2"]        # doctest: +SKIP
    """
    region.check(bounds)
    levels = compute_thresholds(
        tide_zh, surge, slr, datum_offset,
        baseline_tide_zh, baseline_surge, baseline_slr, region,
    )
    datum_offset = levels["datum_offset"]
    baseline_tide_zh = levels["baseline_tide_zh"]
    total_water_level = levels["total_water_level"]
    flood_threshold = levels["flood_threshold"]
    baseline_water_level = levels["baseline_water_level"]
    baseline_threshold = levels["baseline_threshold"]
    check_scenario_above_baseline(level_points, total_water_level,
                                  baseline_points, baseline_water_level)

    if verbose:
        print(f"Scenario TWL: {total_water_level:.2f}m ({region.chart_datum}) -> "
              f"threshold {flood_threshold:.2f}m ({region.dem_datum})")
        print(f"Baseline TWL: {baseline_water_level:.2f}m ({region.chart_datum}) -> "
              f"threshold {baseline_threshold:.2f}m ({region.dem_datum})")

    # --- 1. LOAD & CLIP DATA -------------------------------------------
    dem, nodata_mask, transform, bounds_read, crs = read_dem_window(
        vrt_path, bounds, downsample=downsample
    )

    if verbose:
        print(f"DEM window: {dem.shape[1]} x {dem.shape[0]} px "
              f"(downsample={downsample}), "
              f"{np.mean(nodata_mask) * 100:.1f}% NoData")

    # A sloping level: shift the ground instead of the water.
    scenario_dem = shift_dem(dem, nodata_mask, shift_for_rows(
        vrt_path, bounds, downsample, level_points, total_water_level))
    baseline_dem = shift_dem(dem, nodata_mask, shift_for_rows(
        vrt_path, bounds, downsample, baseline_points, baseline_water_level))

    # --- 2. SCENARIO FLOODING ------------------------------------------
    def allowed(which):
        return None if borders is None else borders.mask(which, dem.shape)

    nodata_border = allowed("nodata")

    if verbose:
        print("Calculating hydrological connectivity (scenario)...")
    scenario = connected_flood(scenario_dem, flood_threshold, nodata_mask,
                               allowed("scenario"),
                               nodata_border_allowed=nodata_border)

    # --- 3. BASELINE WATER ---------------------------------------------
    if water_mask_path:
        if verbose:
            print(f"Baseline water from polygon: {water_mask_path}")
        baseline = baseline_from_polygon(
            water_mask_path, dem.shape, transform,
            polygon_is_land=water_polygon_is_land,
        )
        baseline_source = f"polygon:{os.path.basename(water_mask_path)}"
    else:
        if verbose:
            print("Calculating hydrological connectivity (baseline)...")
        baseline = connected_flood(baseline_dem, baseline_threshold, nodata_mask,
                                   allowed("baseline"),
                                   nodata_border_allowed=nodata_border)
        baseline_source = "morphological"

    # --- 4. CLASSIFY ----------------------------------------------------
    # Baseline wins over scenario: a pixel that is water today is baseline
    # water, not new inundation. With a morphological baseline the baseline is
    # a subset of the scenario, so gross == scenario; with a polygon baseline
    # it need not be, and gross is then the union of the two.
    flood_mask = np.full(dem.shape, CLASS_DRY, dtype=np.uint8)
    flood_mask[baseline] = CLASS_BASELINE
    flood_mask[scenario & ~baseline] = CLASS_NEW

    # --- 5. STATISTICS ---------------------------------------------------
    metadata = summarize_mask(flood_mask, transform, bounds_read, nodata_mask)
    metadata.update({
        "tide_zh": tide_zh,
        "surge": surge,
        "slr": slr,
        "datum_offset": datum_offset,
        "total_water_level": total_water_level,
        "flood_threshold": flood_threshold,
        "baseline_tide_zh": baseline_tide_zh,
        "baseline_surge": baseline_surge,
        "baseline_slr": baseline_slr,
        "baseline_water_level": baseline_water_level,
        "baseline_threshold": baseline_threshold,
        "baseline_source": baseline_source,
        "downsample": downsample,
        "sources": dict(sources or {}),
        "level_points": list(level_points or []),
        "baseline_points": list(baseline_points or []),
        "bounds_requested": tuple(bounds),
        "region": region,
        "crs": crs,
        "transform": transform,
    })

    if return_depth:
        # L0 - z' is the local level minus the ground.
        depth = static_depth(scenario_dem, flood_threshold, flood_mask)
        metadata.update(depth_statistics(depth, transform, bounds_read))

    if verbose:
        print_summary(metadata)

    if return_depth:
        return flood_mask, depth, transform, metadata
    return flood_mask, transform, metadata


def print_summary(metadata, indent=""):
    """Print the headline figures, net first."""
    w, h = metadata["pixel_size_m"]
    print(f"{indent}Pixel size: {w:.2f}m × {h:.2f}m")
    print(f"{indent}NEWLY INUNDATED LAND: "
          f"{metadata['flooded_area_new_km2']:.3f} km² "
          f"({metadata['flooded_area_new_m2']:,.0f} m², "
          f"{metadata['pixels_new']:,} px)")
    print(f"{indent}  baseline water (already water): "
          f"{metadata['baseline_area_km2']:.3f} km²")
    print(f"{indent}  gross below water level (net + baseline): "
          f"{metadata['flooded_area_gross_km2']:.3f} km²")
    if "depth_band_km2" in metadata:
        print_depth_summary(metadata, indent)


def print_depth_summary(metadata, indent=""):
    """Print the depth figures of newly inundated land."""
    from .depth import DEPTH_BAND_LABELS

    print(f"{indent}DEPTH over newly inundated land (static, an upper bound): "
          f"mean {metadata['depth_mean_m']:.2f} m, "
          f"max {metadata['depth_max_m']:.2f} m")
    for label, km2 in zip(DEPTH_BAND_LABELS, metadata["depth_band_km2"]):
        print(f"{indent}  {label:>8}: {km2:.3f} km²")
