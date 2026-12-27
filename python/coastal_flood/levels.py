"""
A water level that varies along the coast.

The level is given at a few points (sites with a published level) and
interpolated linearly in latitude between them, held at the end values beyond
the northernmost and southernmost points. Each row of the DEM gets one level,
from the latitude of its centre.

Flooding under a sloping water surface is computed by shifting the ground
instead of the water: with `L(p)` the level at a pixel and `L0` the scenario's
level, the ground becomes ``z' = z - (L(p) - L0)`` and is flooded at `L0`
exactly as with one level. A pixel is wet when it is connected to the sea
through ground below the local level, and its depth, ``L0 - z'``, is
``L(p) - z``. Flooding at one level and comparing each pixel with its own level
afterwards would not do: it can leave wet pixels with no connection to the sea.
"""

import math

import numpy as np
import rasterio

from .dem import NODATA_FILL, _source_window

#: The keys of a level point in a scenario file.
POINT_KEYS = {"name", "lat", "level_zh", "source", "reference"}


def check_points(points, where):
    """
    Check the level points of a scenario file and return them sorted from south
    to north, as dicts with name, lat, level_zh, source and reference.

    Raises
    ------
    ValueError
        With `where` in the message, if a point is incomplete or there is not
        exactly one reference among at least two points at distinct latitudes.
    """
    if not isinstance(points, list) or len(points) < 2:
        raise ValueError(f"{where}: give at least two level_point entries")
    checked = []
    for i, point in enumerate(points, start=1):
        if not isinstance(point, dict):
            raise ValueError(f"{where}: level_point {i} must be a table")
        unknown = sorted(set(point) - POINT_KEYS)
        if unknown:
            raise ValueError(f"{where}: unknown setting(s) in level_point {i}: "
                             + ", ".join(unknown))
        missing = sorted({"name", "lat", "level_zh", "source"} - set(point))
        if missing:
            raise ValueError(f"{where}: level_point {i} needs " + ", ".join(missing))
        if not (isinstance(point["name"], str) and isinstance(point["source"], str)):
            raise ValueError(f"{where}: level_point {i}: name and source must be text")
        lat, level = float(point["lat"]), float(point["level_zh"])
        if not (math.isfinite(lat) and -90 <= lat <= 90 and math.isfinite(level)):
            raise ValueError(f"{where}: level_point {i}: lat and level_zh must be "
                             "finite, lat between -90 and 90")
        reference = point.get("reference", False)
        if not isinstance(reference, bool):
            raise ValueError(f"{where}: level_point {i}: reference must be true "
                             "or false")
        checked.append({"name": point["name"], "lat": lat, "level_zh": level,
                        "source": point["source"], "reference": reference})
    if sum(p["reference"] for p in checked) != 1:
        raise ValueError(f"{where}: mark exactly one level_point with "
                         "reference = true")
    checked.sort(key=lambda p: p["lat"])
    if any(a["lat"] == b["lat"] for a, b in zip(checked, checked[1:])):
        raise ValueError(f"{where}: two level points have the same latitude")
    return checked


def reference_level(points):
    """The level, in metres above ZH, of the point marked as the reference."""
    return next(p["level_zh"] for p in points if p["reference"])


def level_offsets(lats, points, level_zh):
    """
    The level at each latitude minus `level_zh`, in metres, as float64.

    Linear in latitude between the points, held at the end values beyond them.
    The arithmetic is written out, operation for operation as in Julia, so the
    two give the same numbers. With every point at `level_zh` the offsets are
    exactly 0.

    Parameters
    ----------
    lats : array_like
        Latitudes, degrees.
    points : list of dict
        From `check_points`, sorted from south to north.
    level_zh : float
        The level the offsets are counted from: the scenario's level, which is
        that of the reference point.
    """
    lats = np.asarray(lats, dtype=np.float64)
    at = np.array([p["lat"] for p in points], dtype=np.float64)
    off = np.array([p["level_zh"] - level_zh for p in points], dtype=np.float64)
    out = np.empty(lats.shape, dtype=np.float64)
    i = np.searchsorted(at, lats, side="right") - 1   # at[i] <= lat < at[i + 1]
    south, north = i < 0, i >= len(at) - 1
    out[south] = off[0]
    out[north] = off[-1]
    mid = ~(south | north)
    j = i[mid]
    out[mid] = (off[j] + (lats[mid] - at[j]) * (off[j + 1] - off[j])
                / (at[j + 1] - at[j]))
    return out


def row_latitudes(vrt_path, bounds, downsample=1):
    """
    The latitude of the centre of each row `read_dem_window` returns for these
    bounds, from the row's place in the whole raster, so that every tile
    computes the same latitude for the same row.
    """
    downsample = max(1, int(downsample))
    with rasterio.open(vrt_path) as src:
        win = _source_window(src, bounds, downsample)
        origin, step = src.transform.f, src.transform.e
    out_h = max(1, win.height // downsample)
    pixel = win.height / out_h
    rows = win.row_off + (np.arange(out_h, dtype=np.float64) + 0.5) * pixel
    return origin + rows * step


def shift_for_rows(vrt_path, bounds, downsample, points, level_zh):
    """
    The float32 amount to subtract from each row of the DEM read for these
    bounds, or None without points (a level that does not vary).
    """
    if not points:
        return None
    lats = row_latitudes(vrt_path, bounds, downsample)
    return level_offsets(lats, points, level_zh).astype(np.float32)


def shift_dem(dem, nodata_mask, shift):
    """
    The ground minus the level's rise above the scenario level, row by row:
    ``z' = z - (L(p) - L0)``, in float32. NoData keeps NODATA_FILL.
    `shift` None returns `dem` itself.
    """
    if shift is None:
        return dem
    shifted = dem - shift[:, None]
    shifted[nodata_mask] = np.float32(NODATA_FILL)
    return shifted.astype(np.float32, copy=False)


def check_scenario_above_baseline(points, level_zh, baseline_points,
                                  baseline_level_zh):
    """
    Raise if the scenario's level is below the baseline's anywhere along the
    coast. Both are piecewise linear in latitude and flat beyond their ends,
    so checking at every point of either is enough.
    """
    lats = sorted({p["lat"] for p in [*(points or []), *(baseline_points or [])]})
    if not lats:
        return
    scenario = level_zh + (level_offsets(lats, points, level_zh) if points
                           else np.zeros(len(lats)))
    baseline = baseline_level_zh + (
        level_offsets(lats, baseline_points, baseline_level_zh) if baseline_points
        else np.zeros(len(lats)))
    low = np.flatnonzero(scenario < baseline)
    if low.size:
        lat = lats[low[0]]
        raise ValueError(f"At latitude {lat:.6f} the scenario level "
                         f"({scenario[low[0]]:.2f} m) is below the baseline "
                         f"({baseline[low[0]]:.2f} m); the scenario must be at "
                         "least as high as present-day water everywhere.")


def points_tag(points, chart_datum="ZH"):
    """The text of the LEVEL_POINTS tag: one entry per point, south to north."""
    return "; ".join(
        f"{p['name']}, {p['lat']:.6f} N, {p['level_zh']:.3f} m {chart_datum}"
        + (" (reference)" if p["reference"] else "") + f": {p['source']}"
        for p in points)


#: How levels between the points are found, for tags and reports.
INTERPOLATION = ("linear in latitude between the points, held at the end "
                 "values beyond them; thresholds are those of the reference point")


def point_rows(points):
    """The level points as plain dicts, for the HTML maps and the report."""
    return [{k: p[k] for k in ("name", "lat", "level_zh", "reference", "source")}
            for p in points or []]
