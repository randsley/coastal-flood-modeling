"""Reading DEM windows, and the geometry of their pixels."""

import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.windows import Window, from_bounds
from rasterio.windows import bounds as window_bounds

# Elevation used to stand in for NoData so it can never be flooded.
NODATA_FILL = 9999.0

# Portugal has no land below this elevation; anything lower is bad data.
MIN_PLAUSIBLE_ELEVATION = -100.0

#: Metres per degree of latitude (and of longitude at the equator).
METERS_PER_DEG_LAT = 111320.0

#: Tolerance, in pixels, when turning coordinates into pixel indices. Larger
#: than the rounding error of the division, far smaller than a pixel.
PIXEL_EDGE_TOL = 1e-6


def _source_window(src, bounds, downsample):
    """The pixels of `src` that `bounds` covers, in whole output pixels."""
    win = from_bounds(*bounds, transform=src.transform)

    # Snap outwards to whole output pixels, then clip to the raster. The
    # output grid is anchored at the raster's origin, not the window's, so
    # every tile of a decimated run samples the same source pixels.
    def first(x):
        return max(0, int(np.floor(x + PIXEL_EDGE_TOL)) // downsample * downsample)

    def last(x, size):
        end = int(np.ceil(x - PIXEL_EDGE_TOL))
        return min(size, -(-end // downsample) * downsample)

    col_off = first(win.col_off)
    row_off = first(win.row_off)
    col_end = last(win.col_off + win.width, src.width)
    row_end = last(win.row_off + win.height, src.height)

    if col_end <= col_off or row_end <= row_off:
        raise ValueError(
            f"Requested bounds {bounds} do not overlap the raster extent "
            f"{tuple(src.bounds)}"
        )

    # Trim to a whole multiple of `downsample` so the output pixel size is
    # exactly downsample x the source pixel size.
    width = col_end - col_off
    height = row_end - row_off
    if downsample > 1:
        width = max(downsample, (width // downsample) * downsample)
        height = max(downsample, (height // downsample) * downsample)
        # Clipped at the raster's far edge: back to whole output pixels.
        width = min(width, (src.width - col_off) // downsample * downsample
                    or src.width - col_off)
        height = min(height, (src.height - row_off) // downsample * downsample
                     or src.height - row_off)

    return Window(col_off, row_off, width, height)


def output_window(vrt_path, bounds, downsample=1):
    """
    The window `read_dem_window` would return, without reading it.

    Returns
    -------
    window : tuple
        (col0, row0, col1, row1) on the output grid of the whole raster, the
        ends exclusive.
    transform : rasterio.Affine
        Transform of that grid.
    """
    downsample = max(1, int(downsample))
    with rasterio.open(vrt_path) as src:
        win = _source_window(src, bounds, downsample)
        t = src.transform
    col0, row0 = win.col_off // downsample, win.row_off // downsample
    return ((col0, row0, col0 + max(1, win.width // downsample),
             row0 + max(1, win.height // downsample)),
            Affine(t.a * downsample, 0.0, t.c, 0.0, t.e * downsample, t.f))


def read_in_blocks(src, window, out_w, out_h):
    """
    Band 1 of `window`, decimated to (out_h, out_w) by nearest neighbour,
    read one block of the raster at a time.

    The WGS84 mosaic is a warped VRT. GDAL warps each of its blocks the same
    way every time, but a large request is warped in one piece with a
    reprojection approximated over the whole request, so the heights read for a
    place would depend on where the read starts. Reading whole blocks keeps
    them the same. The pixels kept are those GDAL's own decimated read keeps:
    the one at or after the middle of each block of `downsample` pixels.
    """
    cols = window.col_off + np.floor(
        (np.arange(out_w) + 0.5) * (window.width / out_w)).astype(np.int64)
    rows = window.row_off + np.floor(
        (np.arange(out_h) + 0.5) * (window.height / out_h)).astype(np.int64)
    block_h, block_w = src.block_shapes[0]
    out = np.empty((out_h, out_w), dtype=src.dtypes[0])
    for row0 in range(rows[0] // block_h * block_h, rows[-1] + 1, block_h):
        in_rows = np.flatnonzero((rows >= row0) & (rows < row0 + block_h))
        if not in_rows.size:
            continue
        for col0 in range(cols[0] // block_w * block_w, cols[-1] + 1, block_w):
            in_cols = np.flatnonzero((cols >= col0) & (cols < col0 + block_w))
            if not in_cols.size:
                continue
            block = src.read(1, window=Window(
                col0, row0, min(block_w, src.width - col0),
                min(block_h, src.height - row0)))
            out[np.ix_(in_rows, in_cols)] = block[np.ix_(rows[in_rows] - row0,
                                                         cols[in_cols] - col0)]
    return out


def read_dem_window(vrt_path, bounds, downsample=1):
    """
    Read a DEM subset, optionally decimated, and clean its NoData.

    Parameters
    ----------
    vrt_path : str
        Path to the VRT (or any GDAL-readable raster).
    bounds : tuple
        (min_lon, min_lat, max_lon, max_lat). Clipped to the raster extent.
    downsample : int, optional
        Integer decimation factor. 1 reads at native resolution; 4 reads every
        4th pixel (GDAL nearest-neighbour), which is how large regions are kept
        within RAM. The Julia implementation issues the identical GDAL call, so
        both read exactly the same pixels.

    Returns
    -------
    dem : numpy.ndarray (float32)
        Elevation with NoData replaced by NODATA_FILL.
    nodata_mask : numpy.ndarray (bool)
        True where the source had no data.
    transform : rasterio.Affine
        Transform of the returned array.
    bounds_read : tuple
        The extent actually read, which may be smaller than `bounds` where the
        request falls outside the raster. Use this (not the request) to place
        image overlays, or they will be stretched into the wrong position.
    crs : rasterio.crs.CRS
    """
    downsample = max(1, int(downsample))

    with rasterio.open(vrt_path) as src:
        win = _source_window(src, bounds, downsample)
        width, height = win.width, win.height
        out_w = max(1, width // downsample)
        out_h = max(1, height // downsample)

        arr = read_in_blocks(src, win, out_w, out_h)

        corner = src.window_transform(win)
        transform = Affine(corner.a * (width / out_w), 0.0, corner.c,
                           0.0, corner.e * (height / out_h), corner.f)
        bounds_read = tuple(window_bounds(win, src.transform))
        nodata_value = src.nodata if src.nodata is not None else -9999.0
        crs = src.crs

    arr = arr.astype(np.float32, copy=False)
    nodata_mask = (np.isnan(arr) | (arr == nodata_value)
                   | (arr < MIN_PLAUSIBLE_ELEVATION))
    dem = np.where(nodata_mask, np.float32(NODATA_FILL), arr)

    return dem, nodata_mask, transform, bounds_read, crs


def pixel_dimensions_m(transform, center_lat):
    """
    Pixel size in metres for a raster in geographic coordinates.

    1 degree of latitude is ~111,320 m; 1 degree of longitude is that times
    cos(latitude). Returns (width_m, height_m, area_m2).
    """
    x_step_deg = abs(transform[0])
    y_step_deg = abs(transform[4])

    meters_per_deg_lon = METERS_PER_DEG_LAT * np.cos(np.radians(center_lat))

    width_m = x_step_deg * meters_per_deg_lon
    height_m = y_step_deg * METERS_PER_DEG_LAT
    return width_m, height_m, width_m * height_m


def core_offsets(shape, transform, core_bounds):
    """
    The pixels of an array of `shape` that a tile's core covers, as
    (col0, row0, col1, row1), the ends exclusive; see `crop_to_core`.
    """
    height, width = shape
    win = from_bounds(*core_bounds, transform=transform)

    # Half pixels always round up. Neighbouring tiles must make the same choice
    # at a shared edge, which round-half-to-even does not guarantee.
    def nearest(x):
        return int(np.floor(x + 0.5 + PIXEL_EDGE_TOL))

    col_off = max(0, nearest(win.col_off))
    row_off = max(0, nearest(win.row_off))
    col_end = min(width, nearest(win.col_off + win.width))
    row_end = min(height, nearest(win.row_off + win.height))

    if col_end <= col_off or row_end <= row_off:
        raise ValueError(f"Core bounds {core_bounds} fall outside the tile")
    return col_off, row_off, col_end, row_end


def crop_to_core(mask, transform, core_bounds, nodata_mask=None):
    """
    Crop a tile result to its non-overlapping core extent.

    Tiles are computed with an overlap so flooding can propagate across their
    boundaries; counting the padded result would count the overlap strips
    twice. Cropping to the core makes every pixel of the region belong to
    exactly one tile.

    Returns
    -------
    (mask_core, transform_core, bounds_core, nodata_core)
    """
    col_off, row_off, col_end, row_end = core_offsets(mask.shape, transform,
                                                      core_bounds)

    sliced = mask[row_off:row_end, col_off:col_end]
    transform_core = Affine(
        transform.a, 0.0, transform.c + col_off * transform.a,
        0.0, transform.e, transform.f + row_off * transform.e)
    bounds_core = tuple(window_bounds(
        Window(col_off, row_off, col_end - col_off, row_end - row_off),
        transform,
    ))
    nodata_core = (None if nodata_mask is None
                   else nodata_mask[row_off:row_end, col_off:col_end])

    return sliced, transform_core, bounds_core, nodata_core
