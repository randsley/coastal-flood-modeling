"""Which ground the sea reaches at a given water level."""

import numpy as np
from scipy import ndimage

from .dem import read_dem_window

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


def exterior_nodata_mask(nodata_mask):
    """
    The NoData that lies *outside* the DEM's coverage, as opposed to enclosed
    holes within it.

    NoData touching the edge of the array is taken to be outside the surveyed
    area. NoData that does not touch the edge is an enclosed hole — a missing
    DGT tile surrounded by present ones — and is not outside anything.

    Parameters
    ----------
    nodata_mask : numpy.ndarray (bool)

    Returns
    -------
    numpy.ndarray (bool)
    """
    edge = np.zeros_like(nodata_mask)
    edge[0, :] = edge[-1, :] = True
    edge[:, 0] = edge[:, -1] = True
    return connected_to(nodata_mask, nodata_mask & edge, EDGES)


def flood_sources(dem, threshold, nodata_mask=None, border_allowed=None,
                  seed_from_nodata=True):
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
        coverage-boundary sources are physical and are never restricted, since
        they do not depend on where the window was drawn.
    seed_from_nodata : bool, optional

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
        exterior = exterior_nodata_mask(nodata_mask)
        if exterior.any():
            sources |= below & _dilate_one_pixel(exterior) & ~nodata_mask

    return sources


def connected_flood(dem, threshold, nodata_mask=None, border_allowed=None,
                    seed_from_nodata=True):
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
        Water level in the DEM's vertical datum (NMM for DGT data).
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

    Returns
    -------
    numpy.ndarray (bool)
    """
    if dem.ndim != 2 or min(dem.shape) < 3:
        raise ValueError("DEM must be 2D and at least 3x3 pixels")

    sources = flood_sources(dem, threshold, nodata_mask, border_allowed,
                            seed_from_nodata)

    return connected_to(dem < threshold, sources, EDGES_AND_CORNERS)


class GlobalSeedMask:
    """
    Coarse whole-region connectivity, used to decide where a tile's border may
    let water in.

    A tile's border is mostly an artefact of tiling, not coastline. Seeding
    from all of it floods every closed basin the border cuts through — around
    Aveiro that means salt pans and drainage basins. This runs one cheap
    connected-flooding pass over the *entire* region at a coarse resolution and
    uses it to allow seeding only where water really does reach.

    The coarse masks are dilated by one coarse pixel so that a connection
    narrower than the coarse grid is not lost.
    """

    def __init__(self, scenario, baseline, transform, bounds, downsample):
        self.scenario = scenario
        self.baseline = baseline
        self.transform = transform
        self.bounds = bounds
        self.downsample = downsample

    def border_allowed(self, which, transform, shape):
        """
        Boolean array of `shape` whose border ring marks the pixels that may
        act as a water source. The interior is left False; it is never read.
        """
        coarse = self.scenario if which == 'scenario' else self.baseline
        height, width = shape
        coarse_h, coarse_w = coarse.shape

        lons = transform.c + (np.arange(width) + 0.5) * transform.a
        lats = transform.f + (np.arange(height) + 0.5) * transform.e

        cols = np.clip(
            np.round((lons - self.transform.c) / self.transform.a - 0.5
                     ).astype(np.int64), 0, coarse_w - 1)
        rows = np.clip(
            np.round((lats - self.transform.f) / self.transform.e - 0.5
                     ).astype(np.int64), 0, coarse_h - 1)

        allowed = np.zeros(shape, dtype=bool)
        allowed[0, :] = coarse[rows[0], cols]
        allowed[-1, :] = coarse[rows[-1], cols]
        allowed[:, 0] = coarse[rows, cols[0]]
        allowed[:, -1] = coarse[rows, cols[-1]]
        return allowed


def _dilate_one_pixel(mask):
    """Grow a boolean mask by one pixel in all 8 directions (3x3 box)."""
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    shifted = out.copy()
    out[:, 1:] |= shifted[:, :-1]
    out[:, :-1] |= shifted[:, 1:]
    return out


def build_global_seed_mask(vrt_path, bounds, flood_threshold, baseline_threshold,
                           downsample=16, verbose=True):
    """
    Run the coarse whole-region connectivity pass behind `GlobalSeedMask`.

    Parameters
    ----------
    vrt_path : str
    bounds : tuple
        The whole region, not a tile.
    flood_threshold, baseline_threshold : float
        Thresholds in the DEM datum (NMM).
    downsample : int, optional
        Decimation for the coarse pass (default 16). At 50 cm source data that
        is an 8 m grid, which costs seconds for a 150 km coastline.
    verbose : bool, optional

    Returns
    -------
    GlobalSeedMask
    """
    if verbose:
        print(f"Coarse whole-region connectivity pass (downsample={downsample})...")

    dem, nodata_mask, transform, bounds_read, _ = read_dem_window(
        vrt_path, bounds, downsample=downsample
    )

    if verbose:
        print(f"  Coarse grid: {dem.shape[1]} x {dem.shape[0]} px, "
              f"{nodata_mask.mean() * 100:.1f}% NoData")

    scenario = _dilate_one_pixel(
        connected_flood(dem, flood_threshold, nodata_mask))
    baseline = _dilate_one_pixel(
        connected_flood(dem, baseline_threshold, nodata_mask))

    if verbose:
        print(f"  Coarse connected fraction: scenario {scenario.mean() * 100:.1f}%, "
              f"baseline {baseline.mean() * 100:.1f}%")

    return GlobalSeedMask(scenario, baseline, transform, bounds_read, downsample)
