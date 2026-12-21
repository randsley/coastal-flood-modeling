"""
Flood depth over newly inundated land, and its hazard bands.

Depth is handled as a plain float32 array with NaN where there is no depth, so
the statistics, GeoTIFF and map functions accept depth from any source. The
static estimate here can later be replaced by a time-dependent model without
changing them.
"""

import numpy as np

from .dem import pixel_dimensions_m

#: Upper limits of the hazard bands in metres. Each band includes its upper
#: limit: 0-0.3 m, 0.3-1 m, 1-2 m, and more than 2 m.
DEPTH_BAND_EDGES_M = (0.3, 1.0, 2.0)
DEPTH_BAND_LABELS = ("0–0.3 m", "0.3–1 m", "1–2 m", "> 2 m")


def static_depth(dem, flood_threshold, flood_mask):
    """
    Static flood depth: the scenario water level minus the ground.

    Only newly inundated land gets a depth. Elsewhere the result is NaN,
    including over baseline water: there the DGT survey measured the water
    surface, not the bed, so a depth would be meaningless.

    The sea is assumed to hold its peak level for as long as it takes to fill
    every connected low area, so this is an upper bound on the real depth.

    Parameters
    ----------
    dem : numpy.ndarray
        Ground elevation in the same datum as `flood_threshold`.
    flood_threshold : float
        Scenario water level in that datum, in metres.
    flood_mask : numpy.ndarray (uint8)
        Classified mask of the same shape (CLASS_NEW marks newly inundated land).

    Returns
    -------
    numpy.ndarray (float32)
        Depth in metres, positive, and NaN where there is none. The difference
        is taken in double precision and then rounded to single, the same in
        the Julia implementation.
    """
    from .simulation import CLASS_NEW  # simulation imports this module

    if dem.shape != flood_mask.shape:
        raise ValueError(f"dem {dem.shape} and mask {flood_mask.shape} "
                         "differ in shape")
    depth = np.full(dem.shape, np.nan, dtype=np.float32)
    new = flood_mask == CLASS_NEW
    depth[new] = (float(flood_threshold)
                  - dem[new].astype(np.float64)).astype(np.float32)
    return depth


def depth_band_index(depth_m):
    """
    Hazard band of each depth: 0 for 0-0.3 m, 1, 2, and 3 for more than 2 m.

    Depths are compared in double precision, so a float32 depth that rounds to
    a band limit is placed the same way in both implementations.
    """
    return np.searchsorted(DEPTH_BAND_EDGES_M,
                           np.asarray(depth_m, dtype=np.float64), side="left")


def depth_statistics(depth, transform, bounds):
    """
    Depth figures for newly inundated land.

    Parameters
    ----------
    depth : numpy.ndarray
        Depth in metres, NaN where there is none.
    transform : rasterio.Affine
    bounds : tuple
        Extent of `depth`, used for the latitude-dependent area conversion.

    Returns
    -------
    dict
        depth_max_m and depth_mean_m (0.0 when nothing floods), and per band
        depth_band_pixels and depth_band_km2, in the order of
        DEPTH_BAND_LABELS.
    """
    center_lat = (bounds[1] + bounds[3]) / 2
    _, _, pixel_area_m2 = pixel_dimensions_m(transform, center_lat)

    values = depth[~np.isnan(depth)].astype(np.float64)
    pixels = np.bincount(depth_band_index(values),
                         minlength=len(DEPTH_BAND_LABELS))
    band_pixels = [int(n) for n in pixels]
    return {
        "depth_max_m": float(values.max()) if values.size else 0.0,
        "depth_mean_m": float(values.mean()) if values.size else 0.0,
        "depth_band_pixels": band_pixels,
        "depth_band_km2": [n * pixel_area_m2 / 1_000_000 for n in band_pixels],
    }
