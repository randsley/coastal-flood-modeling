"""Which ground the sea reaches at a given water level."""

import numpy as np
from scipy import ndimage

#: Default cut-off of the critical-level raster, in metres above the DEM datum.
#: A storage choice, not a physical value: ground that floods only at this level
#: or higher is written as this level, so that high ground compresses well. It
#: is over twice the highest published total water level on the
#: reference-levels page (3.55 m), and thresholds up to it are exact.
CRITICAL_LEVEL_MAX_M = 10.0

# Neighbourhoods for connected_to.
EDGES = ndimage.generate_binary_structure(2, 1)
EDGES_AND_CORNERS = ndimage.generate_binary_structure(2, 2)


def connected_to(passable, sources, structure):
    """
    The passable pixels connected to a source through passable pixels.

    Parameters
    ----------
    passable : numpy.ndarray (bool)
    sources : numpy.ndarray (bool)
        Starting pixels; must be passable themselves.
    structure : numpy.ndarray
        Which neighbours count as connected: EDGES or EDGES_AND_CORNERS.

    Returns
    -------
    numpy.ndarray (bool)
    """
    labels, n = ndimage.label(passable, structure=structure)
    reached = np.zeros(n + 1, dtype=bool)
    reached[labels[sources]] = True
    reached[0] = False      # label 0 is everything impassable
    return reached[labels]


def exterior_nodata_mask(nodata_mask, border_allowed=None):
    """
    The NoData that lies *outside* the DEM's coverage, as opposed to enclosed
    holes within it.

    NoData touching the edge of the array is taken to be outside the surveyed
    area. NoData that does not touch the edge is an enclosed hole — a missing
    DGT tile surrounded by present ones — and is not outside anything.

    Parameters
    ----------
    nodata_mask : numpy.ndarray (bool)
    border_allowed : numpy.ndarray (bool), optional
        When given, only NoData at the edge of the array where it is True is
        outside. A tile's edge can cut through an enclosed hole.

    Returns
    -------
    numpy.ndarray (bool)
    """
    edge = np.zeros_like(nodata_mask)
    edge[0, :] = edge[-1, :] = True
    edge[:, 0] = edge[:, -1] = True
    if border_allowed is not None:
        edge &= border_allowed
    return connected_to(nodata_mask, nodata_mask & edge, EDGES)


def flood_sources(dem, threshold, nodata_mask=None, border_allowed=None,
                  seed_from_nodata=True, nodata_border_allowed=None):
    """
    Where water may enter the window.

    Two kinds of source, both of which must be below `threshold`:

    * **the edge of the array** — the usual "ocean is off the side of the map"
      assumption;
    * **ground that meets the outside of the DEM coverage** — the DGT mosaic is
      a coastal strip with a stair-stepped seaward limit, so for most of the
      region the sea is *inside* the window and simply stops where the survey
      stops. Without this, a window whose edges happen to miss covered water
      seeds nothing at all and the whole region comes back dry.

    Enclosed NoData (a missing tile surrounded by present ones) is not a
    source: nothing is known to connect through it.

    Parameters
    ----------
    dem : numpy.ndarray
    threshold : float
    nodata_mask : numpy.ndarray, optional
    border_allowed : numpy.ndarray, optional
        Restricts the *array edge* sources only; see `connected_flood`. The
        coverage-boundary sources are physical and are not restricted by it.
    seed_from_nodata : bool, optional
    nodata_border_allowed : numpy.ndarray, optional
        See `exterior_nodata_mask`.

    Returns
    -------
    numpy.ndarray (bool)
    """
    below = dem < threshold
    sources = np.zeros_like(below)

    # 1. The edge of the array.
    sources[0, :] = below[0, :]
    sources[-1, :] = below[-1, :]
    sources[:, 0] = below[:, 0]
    sources[:, -1] = below[:, -1]

    if border_allowed is not None:
        if border_allowed.shape != dem.shape:
            raise ValueError("border_allowed must have the same shape as dem")
        sources &= border_allowed

    # 2. Low ground meeting the outside of the DEM coverage.
    if seed_from_nodata and nodata_mask is not None and nodata_mask.any():
        exterior = exterior_nodata_mask(nodata_mask, nodata_border_allowed)
        if exterior.any():
            sources |= below & _dilate_one_pixel(exterior) & ~nodata_mask

    return sources


def connected_flood(dem, threshold, nodata_mask=None, border_allowed=None,
                    seed_from_nodata=True, nodata_border_allowed=None):
    """
    Connected flooding: which pixels below `threshold` are
    hydrologically connected to a water source.

    Isolated depressions below the threshold stay dry, unlike in a bathtub
    fill. Water also passes between pixels that share only a corner. The result
    is that of a morphological reconstruction by erosion, thresholded.

    Parameters
    ----------
    dem : numpy.ndarray
        Elevation, NoData already replaced by a high value.
    threshold : float
        Water level in the DEM's vertical datum (Cascais 1938, "NMM", for DGT data).
    nodata_mask : numpy.ndarray, optional
        Where the source had no data. Used to find the coverage boundary; see
        `flood_sources`.
    border_allowed : numpy.ndarray, optional
        Boolean array the shape of `dem`. When given, only array-edge pixels
        where it is True may act as a water source. This matters when `dem` is
        a tile of a larger region: the tile's interior edges are not really
        coastline, and seeding from them floods any closed depression they
        happen to cut through.
    seed_from_nodata : bool, optional
        Set False to use the edge of the array as the only water source.
    nodata_border_allowed : numpy.ndarray, optional
        Like `border_allowed`, for the NoData at the edge of the array that
        lies outside the DEM's coverage.

    Returns
    -------
    numpy.ndarray (bool)
    """
    if dem.ndim != 2 or min(dem.shape) < 3:
        raise ValueError("DEM must be 2D and at least 3x3 pixels")

    sources = flood_sources(dem, threshold, nodata_mask, border_allowed,
                            seed_from_nodata, nodata_border_allowed)

    return connected_to(dem < threshold, sources, EDGES_AND_CORNERS)


def _dilate_one_pixel(mask):
    """Grow a boolean mask by one pixel in all 8 directions (3x3 box)."""
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    shifted = out.copy()
    out[:, 1:] |= shifted[:, :-1]
    out[:, :-1] |= shifted[:, 1:]
    return out


def critical_level(dem, nodata_mask=None, border_allowed=None,
                   nodata_border_allowed=None, seed_levels=None):
    """
    The lowest water level at which each pixel floods.

    For every pixel this is the lowest, over all paths from a water source,
    of the highest ground on the path: a morphological reconstruction by
    erosion. Thresholding it gives `connected_flood` for any level:
    ``critical_level(dem, m) < float(L)`` equals ``connected_flood(dem, L, m)``.
    The sources are those of `flood_sources`, whatever their height.

    Parameters
    ----------
    dem : numpy.ndarray (float32)
        Elevation, NoData already replaced by a high value.
    nodata_mask, border_allowed, nodata_border_allowed : numpy.ndarray, optional
        As for `connected_flood`.
    seed_levels : numpy.ndarray, optional
        Known upper bounds of the result, inf where there is none: a tile's
        pixels shared with its neighbours, from their results. They act as
        sources at that level.

    Returns
    -------
    numpy.ndarray (float32)
        In the datum of `dem`; inf everywhere if there is no source at all.
        NoData pixels get a value too: mask them afterwards.
    """
    from skimage.morphology import reconstruction

    if dem.ndim != 2 or min(dem.shape) < 3:
        raise ValueError("DEM must be 2D and at least 3x3 pixels")
    dem = np.asarray(dem, dtype=np.float32)
    inf = np.float32(np.inf)
    level = flood_sources(dem, inf, nodata_mask, border_allowed, True,
                          nodata_border_allowed)
    marker = np.where(level, dem, inf)
    if seed_levels is not None:
        marker = np.minimum(marker, np.maximum(seed_levels.astype(np.float32), dem))
    seeded = np.isfinite(marker)
    if not seeded.any():
        return np.full(dem.shape, inf)
    marker[~seeded] = max(dem.max(), marker[seeded].max())
    return reconstruction(marker, dem, method="erosion",
                          footprint=np.ones((3, 3))).astype(np.float32)
