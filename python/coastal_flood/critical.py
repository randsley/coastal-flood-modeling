"""The critical-level raster: the lowest water level at which each pixel floods."""

import os
from datetime import datetime

import numpy as np
import rasterio
from rasterio.transform import Affine

from .borders import tile_borders
from .dem import NODATA_FILL, core_offsets, output_window, read_dem_window
from .flood import CRITICAL_LEVEL_MAX_M, critical_level
from .levels import shift_dem, shift_for_rows
from .region import PORTUGAL
from .tiling import Tile

#: Largest window `critical_level_on_vrt` takes in one pass. A software limit,
#: not a physical one: scikit-image needs about 100 bytes a pixel, so this is
#: about 5 GB. Larger regions run in tiles, which give the same raster.
CRITICAL_LEVEL_MAX_PIXELS = 50_000_000


def check_window(vrt_path, bounds, downsample=1):
    """Raise before any work if the window is too large for one pass."""
    (col0, row0, col1, row1), _ = output_window(vrt_path, bounds, downsample)
    pixels = (col1 - col0) * (row1 - row0)
    if pixels > CRITICAL_LEVEL_MAX_PIXELS:
        raise ValueError(
            f"critical_level over {pixels:,} pixels in one pass needs too much "
            f"memory (the limit is {CRITICAL_LEVEL_MAX_PIXELS:,}): add a [tiles] "
            "table, which gives the same raster")


def check_maximum(maximum):
    """Raise if `maximum` cannot be a cut-off of the critical-level raster."""
    if not (np.isfinite(maximum) and maximum < NODATA_FILL):
        raise ValueError(f"critical_level_max must be finite and below {NODATA_FILL}")


def save_critical_geotiff(level, nodata_mask, transform, crs, output_file,
                          maximum=CRITICAL_LEVEL_MAX_M, region=PORTUGAL):
    """
    Write a critical-level raster as float32, NaN where the DEM has no data.

    Values at `maximum` mean "floods at this level or higher". A pixel floods
    at water level L, in the DEM datum, when its value is below L, for any L up
    to `maximum`.
    """
    check_maximum(maximum)
    datum = region.dem_datum_name + (
        f" for {region.terrain} data" if region.terrain else "")
    out = np.minimum(level, np.float32(maximum)).astype(np.float32)
    out[nodata_mask] = np.nan
    profile = {"driver": "GTiff", "height": out.shape[0], "width": out.shape[1],
               "count": 1, "dtype": "float32", "crs": crs, "transform": transform,
               "nodata": float("nan"), "compress": "lzw", "predictor": 3}
    with rasterio.open(output_file, "w", **profile) as dst:
        dst.write(out, 1)
        dst.update_tags(
            CRITICAL_LEVEL="lowest water level at which the pixel floods, "
                           f"m above the DEM datum ({datum})",
            CRITICAL_LEVEL_MAX_M=f"{maximum:.3f}",
            CRITICAL_LEVEL_USE="a pixel floods at level L when its value is below "
                               "L, for L up to CRITICAL_LEVEL_MAX_M; values at the "
                               "maximum flood at that level or higher",
        )
        dst.set_band_description(1, "critical level")


def critical_level_on_vrt(vrt_path, bounds, downsample=1, level_points=None,
                          level_zh=None):
    """
    The critical level of one region, in memory.

    With `level_points` (see `levels`) the level varies along the coast, and
    the raster holds the level at the reference point, `level_zh` metres above
    ZH in the scenario, at which each pixel floods.

    Returns
    -------
    (level, nodata_mask, transform, crs)
        `level` is float32 in the DEM datum, unclipped, with values also on
        NoData pixels; `save_critical_geotiff` clips and masks it.
    """
    check_window(vrt_path, bounds, downsample)
    dem, nodata_mask, transform, _, crs = read_dem_window(vrt_path, bounds, downsample)
    dem = shift_dem(dem, nodata_mask, shift_for_rows(
        vrt_path, bounds, downsample, level_points, level_zh))
    return critical_level(dem, nodata_mask), nodata_mask, transform, crs


def _windows(vrt_path, tiles, downsample):
    """
    Each tile's core on the whole raster's grid, and the region: the padded
    windows' extent, as in `tile_borders`. The cores round the region's outer
    edge to the nearest pixel, so they may leave out its outermost pixels.
    """
    cores, padded = [], []
    transform = None
    for tile in tiles:
        try:
            (col0, row0, col1, row1), transform = output_window(
                vrt_path, tile.bounds, downsample)
        except ValueError:
            cores.append(None)
            continue
        padded.append((col0, row0, col1, row1))
        local = _shifted(transform, col0, row0)
        c0, r0, c1, r1 = core_offsets((row1 - row0, col1 - col0), local, tile.core)
        cores.append((col0 + c0, row0 + r0, col0 + c1, row0 + r1))
    if not padded:
        raise ValueError("no tile overlaps the raster")
    region = (min(w[0] for w in padded), min(w[1] for w in padded),
              max(w[2] for w in padded), max(w[3] for w in padded))
    return cores, region, transform


def _shifted(transform, col, row):
    """The transform of the grid that starts `col` and `row` pixels in."""
    return Affine(transform.a, 0.0, transform.c + col * transform.a,
                  0.0, transform.e, transform.f + row * transform.e)


def _overlap(a, b):
    """The window shared by (col0, row0, col1, row1) windows a and b, or None."""
    w = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return w if w[0] < w[2] and w[1] < w[3] else None


def _local(window, part):
    """Slices of `part` within the array of `window`."""
    return (slice(part[1] - window[1], part[3] - window[1]),
            slice(part[0] - window[0], part[2] - window[0]))


def process_critical_tiles(vrt_path, tiles, output_dir, downsample=1,
                           maximum=CRITICAL_LEVEL_MAX_M, verbose=True,
                           level_points=None, level_zh=None, region=PORTUGAL):
    """
    Write the critical level of a tiled region, one GeoTIFF per tile core.

    Each tile is computed on its core grown by one pixel, so that any two
    neighbouring pixels are together in some tile, and out to the region's edge
    where the core stops short of it. The pixels a tile shares
    with its neighbours are seeded with the lowest level any of them has
    found there, and tiles are computed again until no shared level falls.
    The result is that of a single pass over the whole region, while only one
    tile and the shared strips are in memory. Whether NoData lies outside the
    DEM's coverage is decided for the whole region, as `tile_borders` does.

    Parameters
    ----------
    vrt_path : str
    tiles : list of Tile
        As for `process_tiles`; only their cores are used.
    output_dir : str or Path
        Where tile_NNN_critical.tif is written.
    downsample : int, optional
    maximum : float, optional
        Cut-off; see `save_critical_geotiff`.
    verbose : bool, optional
    level_points, level_zh : optional
        A level that varies along the coast; see `critical_level_on_vrt`.
    region : Region, optional
        For the name of the DEM's datum in the tags.

    Returns
    -------
    dict
        files (the GeoTIFFs written, by tile), rounds and tile_runs.
    """
    check_maximum(maximum)
    os.makedirs(output_dir, exist_ok=True)
    start = datetime.now()
    cores, extent, transform = _windows(vrt_path, tiles, downsample)
    def grow(c):
        # One pixel, or to the region's edge if the core is at most one short.
        return tuple(extent[i] if abs(c[i] - extent[i]) <= 1 else
                     c[i] + (-1 if i < 2 else 1) for i in range(4))

    grown = [c and grow(c) for c in cores]

    def bounds_of(w):
        return (transform.c + w[0] * transform.a, transform.f + w[3] * transform.e,
                transform.c + w[2] * transform.a, transform.f + w[1] * transform.e)

    # Whether NoData on each window's border lies outside the coverage.
    windows = [g and Tile(t.index, bounds_of(g), t.core) for t, g in zip(tiles, grown)]
    present = [w for w in windows if w is not None]
    found = tile_borders(vrt_path, present, -np.inf, -np.inf, downsample)
    borders = {w.index: b for w, b in zip(present, found)}

    # The shared strips, once per pair of tiles, with the lowest level found.
    shared = {}
    for k, a in enumerate(grown):
        for j in range(k + 1, len(grown)):
            part = a and grown[j] and _overlap(a, grown[j])
            if part:
                shape = (part[3] - part[1], part[2] - part[0])
                shared[k, j] = (part, np.full(shape, np.inf, dtype=np.float32))
    pairs = {k: [p for p in shared if k in p] for k in range(len(tiles))}
    used = {}
    dirty = [g is not None for g in grown]
    files = {}
    rounds = runs = 0

    while any(dirty):
        rounds += 1
        for k, g in enumerate(grown):
            if not dirty[k]:
                continue
            dirty[k] = False
            seeds = np.full((g[3] - g[1], g[2] - g[0]), np.inf, dtype=np.float32)
            for p in pairs[k]:
                part, est = shared[p]
                view = seeds[_local(g, part)]
                np.minimum(view, est, out=view)

            dem, nodata_mask, _, _, crs = read_dem_window(vrt_path, bounds_of(g),
                                                          downsample)
            dem = shift_dem(dem, nodata_mask, shift_for_rows(
                vrt_path, bounds_of(g), downsample, level_points, level_zh))
            if dem.shape != seeds.shape:
                raise RuntimeError(f"tile {tiles[k].index}: read {dem.shape}, "
                                   f"expected {seeds.shape}")
            edge = np.zeros(dem.shape, dtype=bool)
            edge[0, :] = g[1] == extent[1]
            edge[-1, :] = g[3] == extent[3]
            edge[:, 0] |= g[0] == extent[0]
            edge[:, -1] |= g[2] == extent[2]
            level = critical_level(
                dem, nodata_mask, border_allowed=edge,
                nodata_border_allowed=borders[tiles[k].index].mask("nodata", dem.shape),
                seed_levels=seeds)
            runs += 1

            # Its own results, seeded again, would not change it.
            used[k] = {}
            for p in pairs[k]:
                part, est = shared[p]
                np.minimum(est, level[_local(g, part)], out=est)
                used[k][p] = est.copy()
            for p in pairs[k]:
                other = p[0] if p[1] == k else p[1]
                if other not in used or (shared[p][1] < used[other][p]).any():
                    dirty[other] = True

            core = cores[k]
            c = level[_local(g, core)]
            path = os.path.join(output_dir, f"tile_{tiles[k].index:03d}_critical.tif")
            save_critical_geotiff(c, nodata_mask[_local(g, core)],
                                  _shifted(transform, core[0], core[1]),
                                  crs, path, maximum, region)
            files[tiles[k].index] = path
            if verbose:
                print(f"  critical level, round {rounds}: tile {tiles[k].index}")

    if verbose:
        print(f"Critical level: {runs} tile runs in {rounds} rounds, "
              f"{datetime.now() - start}")
    missing = [t.index for t, g in zip(tiles, grown) if g and t.index not in files]
    if missing:
        raise RuntimeError(f"no water reaches tiles {missing}")
    return {"files": [files[t.index] for t in tiles if t.index in files],
            "rounds": rounds, "tile_runs": runs}

