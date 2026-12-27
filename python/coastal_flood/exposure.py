"""
Exposure and damage: flood depth under each building, and the damage it does.

Buildings are polygons, normally OpenStreetMap footprints. Each building gets
the pixels of the depth raster whose centres fall inside it, and from them its
flooded share, its maximum and mean depth, and a damage estimate from the JRC
depth-damage curves and maximum-damage values of the region (see region.py).

The Julia package implements the same rules, so both give the same buildings,
pixels and figures; see parity/.
"""

import csv
import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.windows import Window

from .dem import pixel_dimensions_m
from .region import DAMAGE_CLASSES, PORTUGAL

#: All building classes. "none" marks structures that are counted but not
#: damaged (roofs without walls, ruins, sites).
CLASSES = DAMAGE_CLASSES + ("none",)

#: Price year of the damage figures for Portugal, and the factor from the year of
#: the published values to it. Another region has its own, in `region.damage`.
PRICE_YEAR = PORTUGAL.damage.price_year
PRICE_FACTOR = PORTUGAL.damage.price_factor

#: OSM tags read from the buildings layer, when it has them.
TAG_KEYS = ("building", "amenity", "shop", "office", "tourism", "craft", "man_made")

#: building=* values, by class. Anything else falls through to the use tags.
BUILDING_VALUES = {
    "residential": {
        "residential", "house", "apartments", "detached", "semidetached_house",
        "terrace", "bungalow", "dormitory", "farm", "cabin", "houseboat",
        "static_caravan", "annexe", "hut", "garage", "garages",
    },
    "commercial": {
        "commercial", "retail", "office", "supermarket", "kiosk", "hotel",
        "school", "university", "college", "kindergarten", "hospital", "public",
        "civic", "government", "church", "chapel", "cathedral", "mosque",
        "synagogue", "temple", "religious", "shrine", "monastery",
        "train_station", "transportation", "sports_hall", "sports_centre",
        "stadium", "pavilion", "fire_station", "toilets", "grandstand", "parking",
    },
    "industrial": {
        "industrial", "warehouse", "factory", "manufacture", "hangar",
        "storage_tank", "service", "barn", "farm_auxiliary", "greenhouse",
        "cowshed", "stable", "sty", "silo", "shed", "boathouse", "digester",
        "water_tower", "transformer_tower",
    },
    "none": {
        "roof", "ruins", "construction", "carport", "bridge", "demolished",
        "proposed", "no",
    },
}

#: Residential building=* values where nobody lives.
NOT_DWELLINGS = {"garage", "garages"}

#: Rows of depth raster read at a time.
STRIP_ROWS = 1024

#: Field order of the per-building GeoPackage, shared with Julia.
FIELDS = ("building_id", "class", "class_source", "footprint_m2", "pixels",
          "flooded_pixels", "flooded_share", "depth_max_m", "depth_mean_m",
          "damage_fraction", "damage_eur")


def building_class(tags, landuse=None, region=PORTUGAL):
    """
    Damage class of a building from its OSM tags, or failing that its land use.

    Parameters
    ----------
    tags : dict
        Tag values by key; missing or empty values are ignored.
    landuse : str, optional
        Land-use code where the building stands, such as "1.2.1.2". Used
        only when no tag decides.
    region : Region, optional
        Its land-use table says what the codes mean.

    Returns
    -------
    (str, str)
        The class, one of CLASSES, and the tag that decided it ("building",
        "shop", ...), or the land-use tag and code ("cos:1.2.1.2"), or
        "default" when neither says, and the building is taken to be
        residential, as most buildings are.
    """
    value = tags.get("building") or ""
    for name, values in BUILDING_VALUES.items():
        if value in values:
            return name, "building"
    for key in ("shop", "office", "tourism", "amenity"):
        if tags.get(key):
            return "commercial", key
    for key in ("craft", "man_made"):
        if tags.get(key):
            return "industrial", key
    if landuse:
        table = region.require("landuse")
        for prefix, name in table.classes:
            if landuse.startswith(prefix):
                return name, f"{table.tag}:{landuse}"
    return "residential", "default"


def locate(xs, ys, shapes):
    """
    Sort points into polygons, by the even-odd rule over all their rings.

    Parameters
    ----------
    xs, ys : numpy.ndarray
        The points.
    shapes : iterable
        Polygons as `parse_wkb_polygons` returns them.

    Yields
    ------
    numpy.ndarray
        For each shape the indices of its points, ascending. A point on an
        edge that two shapes share, or where shapes overlap, goes to the first.
    """
    order = np.argsort(ys, kind="stable")
    x, y = xs[order], ys[order]
    free = np.ones(len(order), dtype=bool)
    for polygons in shapes:
        rings = [ring for part in polygons for ring in part]
        starts = np.concatenate([ring[:-1] for ring in rings])
        ends = np.concatenate([ring[1:] for ring in rings])
        # The points level with each edge: those with (y0 > y) != (y1 > y).
        low = np.searchsorted(y, np.minimum(starts[:, 1], ends[:, 1]))
        high = np.searchsorted(y, np.maximum(starts[:, 1], ends[:, 1]))
        first, last = low.min(), high.max()
        inside = np.zeros(last - first, dtype=bool)
        for e in np.flatnonzero(high > low):
            level = slice(low[e], high[e])
            (x0, y0), (x1, y1) = starts[e], ends[e]
            inside[level.start - first:level.stop - first] ^= (
                x[level] < x0 + (y[level] - y0) * (x1 - x0) / (y1 - y0))
        found = np.flatnonzero(inside & free[first:last]) + first
        free[found] = False
        yield np.sort(order[found])


def read_landuse(path, bounds, raster_crs, layer=None, region=PORTUGAL):
    """
    Codes and polygons of a land-use layer that touch `bounds`: (codes, shapes).

    The code is in the one field whose name matches the region's pattern.
    """
    import pyogrio
    import pyogrio.raw

    table = region.require("landuse")
    names = pyogrio.read_info(str(path), layer=layer)["fields"]
    codes = [n for n in names if re.fullmatch(table.field, n, re.IGNORECASE)]
    if len(codes) != 1:
        raise ValueError(f"{path} is not a {table.name} layer: expected one "
                         f"field matching {table.field}, found {len(codes)}")
    meta, _, geometry, data = pyogrio.raw.read(
        str(path), layer=layer, columns=codes, bbox=bounds, force_2d=True)
    if meta["crs"] is None or CRS.from_user_input(meta["crs"]) != raster_crs:
        raise ValueError(
            f"{path} is not in the depth raster's CRS ({raster_crs}); "
            "reproject it first, e.g. with ogr2ogr -t_srs")
    kept = [i for i, wkb in enumerate(geometry) if wkb is not None]
    return ([str(data[0][i]) for i in kept],
            [parse_wkb_polygons(bytes(geometry[i])) for i in kept])


def damage_fraction(depth_m, damage_class, region=PORTUGAL):
    """
    Fraction of the maximum damage at the given depths, by linear
    interpolation of the region's curve, 0 at or below 0 m and the last value
    beyond its deepest point. NaN (no water) gives 0.

    The arithmetic is spelt out, rather than left to numpy.interp, so that the
    Julia implementation can repeat it operation for operation.
    """
    damage = region.require("damage")
    depths = np.asarray(damage.depths_m)
    fractions = np.asarray(damage.curves[damage_class])
    d = np.asarray(depth_m, dtype=np.float64)
    wet = ~np.isnan(d)
    d = np.clip(np.where(wet, d, 0.0), depths[0], depths[-1])
    j = np.clip(np.searchsorted(depths, d, side="right") - 1, 0, len(depths) - 2)
    slope = (fractions[j + 1] - fractions[j]) / (depths[j + 1] - depths[j])
    return np.where(wet, fractions[j] + (d - depths[j]) * slope, 0.0)


def max_damage_eur_m2(damage_class, region=PORTUGAL):
    """
    Maximum damage in the region, EUR per m2 of footprint, at the prices of its
    price_year; 0 for "none".
    """
    damage = region.require("damage")
    if damage_class not in damage.max_eur_m2:
        return 0.0
    return damage.max_eur_m2[damage_class] * damage.price_factor


def parse_wkb_polygons(wkb):
    """
    Rings of a WKB Polygon or MultiPolygon, 2D.

    Returns
    -------
    list of list of numpy.ndarray
        Polygons, each a list of rings, exterior first, each an (n, 2) array
        of x, y including the closing point.
    """
    def read(fmt, offset, little):
        return struct.unpack_from(("<" if little else ">") + fmt, wkb, offset)

    def polygon(offset):
        little = wkb[offset] == 1
        (kind,) = read("I", offset + 1, little)
        if kind % 1000 != 3:
            raise ValueError(f"expected a polygon, found WKB type {kind}")
        (nrings,) = read("I", offset + 5, little)
        offset += 9
        rings = []
        for _ in range(nrings):
            (n,) = read("I", offset, little)
            coords = np.frombuffer(wkb, dtype=("<f8" if little else ">f8"),
                                   count=2 * n, offset=offset + 4)
            rings.append(coords.reshape(n, 2).astype(np.float64))
            offset += 4 + 16 * n
        return rings, offset

    little = wkb[0] == 1
    (kind,) = read("I", 1, little)
    if kind % 1000 == 3:
        return [polygon(0)[0]]
    if kind % 1000 == 6:
        (n,) = read("I", 5, little)
        offset, polygons = 9, []
        for _ in range(n):
            rings, offset = polygon(offset)
            polygons.append(rings)
        return polygons
    raise ValueError(f"buildings must be polygons; found WKB type {kind}")


@dataclass
class Footprint:
    """A building in pixel coordinates of the depth raster."""

    polygons: list       # of lists of (n, 2) arrays of (col, row)
    anchor: tuple        # (col, row) of the mean exterior vertex
    area_px: float       # polygon area in square pixels
    row_range: tuple     # first and last row of its bounding box, unclipped
    col_range: tuple


def to_pixels(polygons, transform):
    """Convert polygons to pixel coordinates of `transform`."""
    a, c, e, f = transform.a, transform.c, transform.e, transform.f
    pixel_polygons = []
    for rings in polygons:
        pixel_polygons.append([np.column_stack(((ring[:, 0] - c) / a,
                                                (ring[:, 1] - f) / e))
                               for ring in rings])

    exterior = pixel_polygons[0][0][:-1]
    sx = sy = 0.0
    for x, y in exterior.tolist():
        sx += x
        sy += y
    anchor = (sx / len(exterior), sy / len(exterior))

    area = 0.0
    for rings in pixel_polygons:
        for k, ring in enumerate(rings):
            ring_area = abs(_shoelace(ring))
            area += ring_area if k == 0 else -ring_area

    points = np.concatenate([ring for rings in pixel_polygons for ring in rings])
    cols, rows = points[:, 0], points[:, 1]
    row_range = (min(math.floor(rows.min()), math.floor(anchor[1])),
                 max(math.floor(rows.max()), math.floor(anchor[1])))
    col_range = (min(math.floor(cols.min()), math.floor(anchor[0])),
                 max(math.floor(cols.max()), math.floor(anchor[0])))
    return Footprint(pixel_polygons, anchor, area, row_range, col_range)


def _shoelace(ring):
    total = 0.0
    xs, ys = ring[:, 0].tolist(), ring[:, 1].tolist()
    for i in range(len(xs) - 1):
        total += xs[i] * ys[i + 1] - xs[i + 1] * ys[i]
    return total / 2


def footprint_pixels(footprint, height, width):
    """
    Pixels of a building: those whose centres fall inside it (even-odd rule
    over all its rings). A building too small to contain a pixel centre gets
    the pixel under its mean exterior vertex instead.

    Returns
    -------
    list of (row, col)
        In row-major order, clipped to the raster.
    """
    c0, r0, c1, r1 = [], [], [], []
    for rings in footprint.polygons:
        for ring in rings:
            c0.append(ring[:-1, 0])
            r0.append(ring[:-1, 1])
            c1.append(ring[1:, 0])
            r1.append(ring[1:, 1])
    c0, r0 = np.concatenate(c0), np.concatenate(r0)
    c1, r1 = np.concatenate(c1), np.concatenate(r1)

    pixels = []
    first, last = footprint.row_range
    for row in range(max(first, 0), min(last, height - 1) + 1):
        yc = row + 0.5
        crossing = (r0 > yc) != (r1 > yc)
        if not crossing.any():
            continue
        xs = np.sort(c0[crossing] + (yc - r0[crossing]) * (c1[crossing] - c0[crossing])
                     / (r1[crossing] - r0[crossing]))
        for xa, xb in zip(xs[0::2].tolist(), xs[1::2].tolist()):
            start = max(math.ceil(xa - 0.5), 0)
            stop = min(math.ceil(xb - 0.5), width)
            pixels.extend((row, col) for col in range(start, stop))

    if not pixels:
        col, row = (math.floor(v) for v in footprint.anchor)
        if 0 <= row < height and 0 <= col < width:
            pixels.append((row, col))
    return pixels


def read_buildings(path, bounds=None, layer=None):
    """
    Read building polygons and their OSM tags.

    Parameters
    ----------
    path : str or Path
        Any vector file GDAL reads: a GeoPackage or GeoJSON extract, or an OSM
        .pbf (its "multipolygons" layer, read in full, which is slow for a
        whole country: cut an extract first).
    bounds : tuple, optional
        (min_x, min_y, max_x, max_y) to read, in the layer's CRS.
    layer : str, optional

    Returns
    -------
    ids : list of str
    wkb : list of bytes
    tags : list of dict
    crs : str
        The layer's CRS as WKT.
    """
    import pyogrio
    import pyogrio.raw

    path = str(path)
    if layer is None and path.endswith((".pbf", ".osm")):
        layer = "multipolygons"
    info = pyogrio.read_info(path, layer=layer)
    names = list(info["fields"])
    columns = [k for k in TAG_KEYS if k in names]
    osm = "osm_id" in names and "osm_way_id" in names
    if osm:
        columns += ["osm_id", "osm_way_id"]
    elif "id" in names:
        columns.append("id")
    where = "building IS NOT NULL AND building <> 'no'" if "building" in names else None

    meta, fids, geometry, data = pyogrio.raw.read(
        path, layer=layer, columns=columns, where=where, bbox=bounds,
        force_2d=True, return_fids=True)
    fields = dict(zip(meta["fields"], data))

    def value(name, i):
        v = fields[name][i] if name in fields else None
        return None if v is None or v == "" else str(v)

    ids, wkbs, tags = [], [], []
    for i, wkb in enumerate(geometry):
        if wkb is None:
            continue
        if osm:
            way = value("osm_way_id", i)
            ident = f"w{way}" if way else f"r{value('osm_id', i)}"
        elif "id" in fields:
            ident = value("id", i) or ""
        else:
            ident = str(fids[i])
        ids.append(ident)
        wkbs.append(bytes(wkb))
        tags.append({k: value(k, i) for k in TAG_KEYS})
    return ids, wkbs, tags, meta["crs"]


def assess_buildings(depth_path, buildings_path, layer=None, include_dry=False,
                     landuse_path=None, landuse_layer=None, region=PORTUGAL):
    """
    Depth and damage for every building on the depth raster.

    Parameters
    ----------
    depth_path : str or Path
        Depth raster in metres, NaN where dry (depth.tif or merged_depth.vrt).
    buildings_path : str or Path
        Building polygons in the raster's CRS; see `read_buildings`.
    layer : str, optional
    include_dry : bool, optional
        Return a record for every building on the raster, with zero depth and
        damage for the dry ones. The summary is the same either way.
    landuse_path : str or Path, optional
        Land-use polygons in the raster's CRS, for the class of buildings whose
        tags do not give one; see `building_class`.
    landuse_layer : str, optional
    region : Region, optional
        Whose damage values and land-use codes to use; see `load_region`.

    Returns
    -------
    records : list of dict
        One per affected building (at least one flooded pixel), with the keys
        of FIELDS plus "wkb", "anchor" (its mean exterior vertex, in the
        raster's CRS) and "dwelling" (residential, not a garage, and
        not an untagged building in wetland or water), in the order the
        buildings were read.
    summary : dict
        buildings_considered (with at least one pixel on the raster),
        buildings_affected, and per class in CLASSES the affected count,
        flooded footprint and damage, plus totals and the price basis.
    """
    with rasterio.open(depth_path) as src:
        transform, height, width = src.transform, src.height, src.width
        raster_crs, geographic = src.crs, src.crs.is_geographic
        region.require("damage")
        if geographic:
            region.check(src.bounds)
        ids, wkbs, tags, crs = read_buildings(buildings_path, tuple(src.bounds), layer)
        if crs is None or CRS.from_user_input(crs) != raster_crs:
            raise ValueError(
                f"{buildings_path} is not in the depth raster's CRS "
                f"({raster_crs}); reproject it first, e.g. with ogr2ogr -t_srs")

        footprints = [to_pixels(parse_wkb_polygons(w), transform) for w in wkbs]
        landuse = [None] * len(footprints)
        if landuse_path is not None:
            unclear = [i for i, t in enumerate(tags)
                       if building_class(t)[1] == "default"]
            points = np.array([_anchor(footprints[i], transform) for i in unclear],
                              dtype=np.float64).reshape(-1, 2)
            codes, shapes = read_landuse(landuse_path, tuple(src.bounds),
                                         raster_crs, landuse_layer, region)
            for code, found in zip(codes, locate(points[:, 0], points[:, 1], shapes)):
                for k in found:
                    landuse[unclear[k]] = code
        order = sorted((i for i, fp in enumerate(footprints)
                        if fp.row_range[1] >= 0 and fp.row_range[0] < height
                        and fp.col_range[1] >= 0 and fp.col_range[0] < width),
                       key=lambda i: footprints[i].row_range[0])

        results = {}
        considered = 0
        k = 0
        while k < len(order):
            group = [order[k]]
            top = max(footprints[order[k]].row_range[0], 0)
            k += 1
            while (k < len(order)
                   and footprints[order[k]].row_range[0] < top + STRIP_ROWS):
                group.append(order[k])
                k += 1
            bottom = min(max(footprints[i].row_range[1] for i in group), height - 1)
            left = max(min(footprints[i].col_range[0] for i in group), 0)
            right = min(max(footprints[i].col_range[1] for i in group), width - 1)
            strip = src.read(1, window=Window(left, top, right - left + 1,
                                              bottom - top + 1))
            for i in group:
                fp = footprints[i]
                pixels = footprint_pixels(fp, height, width)
                if not pixels:
                    continue
                considered += 1
                depths = np.array([strip[r - top, c - left] for r, c in pixels],
                                  dtype=np.float32)
                wet = ~np.isnan(depths)
                if not wet.any() and not include_dry:
                    continue
                results[i] = _building_record(
                    ids[i], tags[i], fp, depths, wet, transform, geographic,
                    landuse[i], region)

    records = []
    for i in sorted(results):
        record = results[i]
        record["wkb"] = wkbs[i]
        records.append(record)
    return records, _summarize(records, considered, region)


def _anchor(footprint, transform):
    """Mean exterior vertex in the raster's CRS."""
    return (transform.c + footprint.anchor[0] * transform.a,
            transform.f + footprint.anchor[1] * transform.e)


def _building_record(ident, tags, footprint, depths, wet, transform, geographic,
                     landuse=None, region=PORTUGAL):
    damage_class, source = building_class(tags, landuse, region)
    uninhabited = region.landuse.uninhabited if region.landuse else ()
    if geographic:
        lat = transform.f + footprint.anchor[1] * transform.e
        pixel_area = pixel_dimensions_m(transform, lat)[2]
    else:
        pixel_area = abs(transform.a * transform.e)
    footprint_m2 = float(footprint.area_px * pixel_area)

    wet_depths = depths[wet].astype(np.float64).tolist()
    total = 0.0
    for d in wet_depths:
        total += d
    if damage_class in DAMAGE_CLASSES:
        fraction = 0.0
        for v in damage_fraction(depths, damage_class, region).tolist():
            fraction += v
        fraction /= len(depths)
    else:
        fraction = 0.0
    return {
        "building_id": ident,
        "class": damage_class,
        "class_source": source,
        "footprint_m2": footprint_m2,
        "pixels": len(depths),
        "flooded_pixels": len(wet_depths),
        "flooded_share": len(wet_depths) / len(depths),
        "depth_max_m": max(wet_depths, default=0.0),
        "depth_mean_m": total / len(wet_depths) if wet_depths else 0.0,
        "damage_fraction": fraction,
        "damage_eur": (max_damage_eur_m2(damage_class, region) * footprint_m2
                       * fraction),
        "anchor": _anchor(footprint, transform),
        "dwelling": (damage_class == "residential"
                     and tags.get("building") not in NOT_DWELLINGS
                     and not (landuse or "").startswith(uninhabited)),
    }


def _summarize(records, considered, region):
    records = [r for r in records if r["flooded_pixels"] > 0]
    by_class = {name: {"buildings": 0, "footprint_m2": 0.0, "damage_eur": 0.0}
                for name in CLASSES}
    for r in records:
        row = by_class[r["class"]]
        row["buildings"] += 1
        row["footprint_m2"] += r["footprint_m2"] * r["flooded_share"]
        row["damage_eur"] += r["damage_eur"]
    return {
        "buildings_considered": considered,
        "buildings_affected": len(records),
        "by_class": by_class,
        "flooded_footprint_m2": sum(v["footprint_m2"] for v in by_class.values()),
        "damage_eur": sum(v["damage_eur"] for v in by_class.values()),
        "price_year": region.damage.price_year,
        "price_factor": region.damage.price_factor,
    }


def save_buildings_gpkg(records, crs, path, region=PORTUGAL):
    """
    Write the affected buildings, with the fields of FIELDS, to a GeoPackage
    (layer "buildings"). The damage basis is stored in the layer metadata.
    """
    import pyogrio.raw

    path = Path(path)
    path.unlink(missing_ok=True)
    geometry = np.array([r["wkb"] for r in records], dtype=object)
    data = []
    for name in FIELDS:
        values = [r[name] for r in records]
        if name in ("pixels", "flooded_pixels"):
            data.append(np.array(values, dtype=np.int64))
        elif name in ("building_id", "class", "class_source"):
            data.append(np.array(values, dtype=object))
        else:
            data.append(np.array(values, dtype=np.float64))
    pyogrio.raw.write(
        str(path), geometry, data, list(FIELDS), layer="buildings", driver="GPKG",
        geometry_type="MultiPolygon", promote_to_multi=True, crs=crs,
        layer_metadata=exposure_tags(region))


def exposure_tags(region=PORTUGAL):
    """Metadata recording the damage basis, written with every output."""
    damage = region.require("damage")
    return {
        "DAMAGE_SOURCE": damage.source,
        "PRICE_SOURCE": damage.price_source or "as published, no price index applied",
        "PRICE_YEAR": str(damage.price_year),
        "DEPTH": "static depth, an upper bound; see the depth raster",
    }


def save_class_table(summary, path):
    """
    Write the per-class totals as CSV, with a final "all" row. Lines end in
    "\\n", as in the Julia implementation, so the two files are identical.
    """
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["class", "buildings_affected", "flooded_footprint_m2",
                         f"damage_eur_{summary['price_year']}"])
        for name in CLASSES:
            row = summary["by_class"][name]
            writer.writerow([name, row["buildings"], f"{row['footprint_m2']:.2f}",
                             f"{row['damage_eur']:.2f}"])
        writer.writerow(["all", summary["buildings_affected"],
                         f"{summary['flooded_footprint_m2']:.2f}",
                         f"{summary['damage_eur']:.2f}"])


def print_exposure_summary(summary):
    print(f"BUILDINGS on the depth raster: {summary['buildings_considered']}, "
          f"affected: {summary['buildings_affected']}")
    for name in CLASSES:
        row = summary["by_class"][name]
        print(f"  {name:>11}: {row['buildings']:6d} buildings, "
              f"{row['footprint_m2']:12.1f} m² flooded, "
              f"EUR {row['damage_eur']:14,.0f}")
    print(f"  DAMAGE (static depth, an upper bound): EUR {summary['damage_eur']:,.0f} "
          f"at {summary['price_year']} prices")
