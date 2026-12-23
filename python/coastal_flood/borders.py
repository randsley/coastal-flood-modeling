"""Where the borders of a tile may let water in, from the whole region."""

from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components

from .dem import output_window, read_dem_window
from .flood import EDGES, EDGES_AND_CORNERS
from .levels import shift_dem, shift_for_rows

LAYERS = ("nodata", "scenario", "baseline")


@dataclass
class TileBorders:
    """
    What reaches the border of one tile.

    A tile's border is mostly an artefact of tiling, not coastline. Letting
    water in along all of it floods every closed basin the border cuts through.
    `scenario` and `baseline` say, for each border pixel, whether the sea
    reaches it in the whole region, and `nodata` whether it is NoData outside
    the DEM's coverage and not a hole in it.
    """

    rows: np.ndarray
    cols: np.ndarray
    nodata: np.ndarray
    scenario: np.ndarray
    baseline: np.ndarray

    def mask(self, which, shape):
        """Boolean array of `shape`, True on the border pixels `which` reaches."""
        out = np.zeros(shape, dtype=bool)
        out[self.rows, self.cols] = getattr(self, which)
        return out


def _ring(window):
    """Rows and columns of the outermost pixels of (col0, row0, col1, row1)."""
    col0, row0, col1, row1 = window
    cols = np.arange(col0, col1)
    rows = np.arange(row0, row1)
    return (np.concatenate([np.full(cols.size, row0), np.full(cols.size, row1 - 1),
                            rows, rows]),
            np.concatenate([cols, cols, np.full(rows.size, col0),
                            np.full(rows.size, col1 - 1)]))


def _touching(water, nodata):
    """The distinct (water label, NoData label) pairs of neighbouring pixels."""
    rows, cols = np.nonzero(
        (water > 0) & ndimage.binary_dilation(nodata > 0, EDGES_AND_CORNERS))
    pairs = []
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            r, c = rows + dr, cols + dc
            inside = ((r >= 0) & (r < water.shape[0])
                      & (c >= 0) & (c < water.shape[1]))
            pair = np.stack([water[rows[inside], cols[inside]],
                             nodata[r[inside], c[inside]]])
            pairs.append(np.unique(pair[:, pair[1] > 0], axis=1))
    return np.unique(np.concatenate(pairs, axis=1), axis=1)


def _reached(n, links, sources):
    """Which of the pieces 0..n are joined to a source. Piece 0 is no piece."""
    a, b = links
    graph = coo_array((np.ones(a.size, dtype=np.int8), (a, b)), shape=(n + 1, n + 1))
    _, group = connected_components(graph, directed=False)
    wet = np.zeros(n + 1, dtype=bool)
    wet[group[sources[sources > 0]]] = True
    reached = wet[group]
    reached[0] = False
    return reached


def tile_borders(vrt_path, tiles, flood_threshold, baseline_threshold,
                 downsample=1, level_points=None, baseline_points=None,
                 level_zh=None, baseline_level_zh=None):
    """
    Work out where the borders of each tile may let water in.

    Every tile's low ground is split into connected pieces, at the resolution
    of the run, and pieces of different tiles that share a pixel are joined.
    Those joined to the sea are wet, whichever tiles the water crosses on the
    way, so the tiles together flood exactly what a single pass over the whole
    region would. Only one tile is in memory at a time.

    Parameters
    ----------
    vrt_path : str
    tiles : list of Tile
        They should cover their common bounding box, whose edge counts as open
        water where it is low.
    flood_threshold, baseline_threshold : float
        Water levels in the DEM datum (Cascais 1938, "NMM").
    downsample : int, optional
    level_points, baseline_points : list of dict, optional
        A level that varies along the coast, as in `run_simulation_on_vrt`,
        with `level_zh` and `baseline_level_zh` the levels (ZH) of their
        reference points, those of the thresholds.

    Returns
    -------
    list of TileBorders
        One per tile, None for a tile outside the raster.
    """
    windows = []
    for tile in tiles:
        try:
            windows.append(output_window(vrt_path, tile.bounds, downsample))
        except ValueError:
            windows.append(None)
    used = [w for w, _ in filter(None, windows)]
    if not used:
        return [None] * len(tiles)
    region = (min(w[0] for w in used), min(w[1] for w in used),
              max(w[2] for w in used), max(w[3] for w in used))

    # One pixel more on every side, so that any two neighbouring pixels are
    # together in some tile even if the tiles do not overlap.
    grown = [w and (max(w[0][0] - 1, region[0]), max(w[0][1] - 1, region[1]),
                    min(w[0][2] + 1, region[2]), min(w[0][3] + 1, region[3]))
             for w in windows]
    rings = [g and _ring(g) for g in grown]

    count = dict.fromkeys(LAYERS, 0)
    # Per layer: piece numbers on each ring, the same pixels as other tiles
    # number them, those on the region's edge, and those on the tile's border.
    on_ring = {name: {} for name in LAYERS}
    seen = {name: [] for name in LAYERS}
    sources = {name: [] for name in LAYERS}
    on_border = {name: {} for name in LAYERS}
    touching = {"scenario": [], "baseline": []}

    for k, window in enumerate(windows):
        if window is None:
            continue
        (col0, row0, col1, row1), transform = window
        g = grown[k]
        bounds = (transform.c + g[0] * transform.a, transform.f + g[3] * transform.e,
                  transform.c + g[2] * transform.a, transform.f + g[1] * transform.e)
        dem, nodata_mask, _, _, _ = read_dem_window(vrt_path, bounds, downsample)
        scenario_dem = shift_dem(dem, nodata_mask, shift_for_rows(
            vrt_path, bounds, downsample, level_points, level_zh))
        baseline_dem = shift_dem(dem, nodata_mask, shift_for_rows(
            vrt_path, bounds, downsample, baseline_points, baseline_level_zh))
        if dem.shape != (g[3] - g[1], g[2] - g[0]):
            raise RuntimeError(f"tile {tiles[k].index}: read {dem.shape}, "
                               f"expected {(g[3] - g[1], g[2] - g[0])}")

        rows, cols = rings[k]
        at_edge = ((rows == region[1]) | (rows == region[3] - 1)
                   | (cols == region[0]) | (cols == region[2] - 1))
        border = _ring((col0, row0, col1, row1))
        nodata_labels = nodata_offset = None
        for name, passable, structure in (
                ("nodata", nodata_mask, EDGES),
                ("scenario", scenario_dem < flood_threshold, EDGES_AND_CORNERS),
                ("baseline", baseline_dem < baseline_threshold, EDGES_AND_CORNERS)):
            labels, n = ndimage.label(passable, structure=structure)
            offset = count[name]
            count[name] += n

            def pieces(r, c, g=g, labels=labels, offset=offset):
                found = labels[r - g[1], c - g[0]].astype(np.int64)
                return np.where(found > 0, found + offset, 0)

            on_ring[name][k] = pieces(rows, cols)
            sources[name].append(on_ring[name][k][at_edge])
            on_border[name][k] = pieces(*border)
            for j, ring in enumerate(rings):
                if ring is None or j == k:
                    continue
                here = np.flatnonzero((ring[0] >= g[1]) & (ring[0] < g[3])
                                      & (ring[1] >= g[0]) & (ring[1] < g[2]))
                if here.size:
                    seen[name].append((j, here, pieces(ring[0][here], ring[1][here])))
            if name == "nodata":
                nodata_labels, nodata_offset = labels, offset
            elif nodata_mask.any():
                pair = _touching(labels, nodata_labels).astype(np.int64)
                touching[name].append(pair + [[offset], [nodata_offset]])

    reached = {}
    for name in LAYERS:
        found = [np.zeros((2, 0), dtype=np.int64)]
        for j, here, theirs in seen[name]:
            pair = np.stack([on_ring[name][j][here], theirs])
            found.append(np.unique(pair[:, pair.min(axis=0) > 0], axis=1))
        start = list(sources[name])
        for water, outside in touching.get(name, []):
            start.append(water[reached["nodata"][outside]])
        reached[name] = _reached(count[name], np.concatenate(found, axis=1),
                                 np.concatenate(start))

    out = []
    for k, window in enumerate(windows):
        if window is None:
            out.append(None)
            continue
        rows, cols = _ring(window[0])
        out.append(TileBorders(
            rows - window[0][1], cols - window[0][0],
            *(reached[name][on_border[name][k]] for name in LAYERS)))
    return out
