"""
Exposure and damage: flood depth under each building, and the damage it does.

Buildings are polygons, normally OpenStreetMap footprints. Each building gets
the pixels of the depth raster whose centres fall inside it, and from them its
flooded share, its maximum and mean depth, and a damage estimate from the JRC
European depth-damage curves with the JRC maximum-damage values for Portugal.

The Julia package implements the same rules, so both give the same buildings,
pixels and figures; see parity/.

Sources
-------
Damage curves and maximum damage: Huizinga, J., de Moel, H. and Szewczyk, W.
(2017). Global flood depth-damage functions: Methodology and the database with
guidelines. EUR 28552 EN, Publications Office of the European Union.
doi:10.2760/16510. Values from the database workbook
copy_of_global_flood_depth-damage_functions__30102017.xlsx (SHA-256
5b944b59167e6cf5215885cccd99fae762c40a2e6c9f8d5b5d2afdad2cf5ddad): sheet
"Damage functions", column EUROPE; sheets "MaxDamage-Residential",
"-Commercial" and "-Industrial", row Portugal, building-based totals
(structure plus contents) in 2010 euros per m2 of footprint.

Price year: the 2010 values are brought to 2025 prices with INE's construction
cost index for new housing (ICCHN), as published by Eurostat (dataset
sts_copi_a, Portugal, new residential buildings, costs, 2021 = 100): 81.0 in
2010 and 125.2 in 2025.
"""

import csv
import math
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.windows import Window

from .dem import pixel_dimensions_m

#: Classes with a JRC curve and maximum damage. "none" marks structures that
#: are counted but not damaged (roofs without walls, ruins, sites).
DAMAGE_CLASSES = ("residential", "commercial", "industrial")
CLASSES = DAMAGE_CLASSES + ("none",)

#: Water depths of the JRC curves, in metres.
CURVE_DEPTHS_M = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0)

#: JRC European depth-damage curves: fraction of the maximum damage.
DAMAGE_CURVES = {
    "residential": (0.0, 0.25, 0.4, 0.5, 0.6, 0.75, 0.85, 0.95, 1.0),
    "commercial": (0.0, 0.15, 0.3, 0.45, 0.55, 0.75, 0.9, 1.0, 1.0),
    "industrial": (0.0, 0.15, 0.27, 0.4, 0.52, 0.7, 0.85, 1.0, 1.0),
}

#: JRC maximum damage for Portugal, structure plus contents, 2010 EUR per m2.
MAX_DAMAGE_EUR_M2_2010 = {
    "residential": 617.67784904323048,
    "commercial": 870.86485088413065,
    "industrial": 720.10828154909541,
}

#: Construction cost index for new housing (2021 = 100).
PRICE_INDEX = {2010: 81.0, 2025: 125.2}
PRICE_YEAR = 2025
PRICE_FACTOR = PRICE_INDEX[PRICE_YEAR] / PRICE_INDEX[2010]

DAMAGE_SOURCE = ("JRC global flood depth-damage functions (Huizinga et al. 2017, "
                 "doi:10.2760/16510), European curves, Portugal maximum damage")
PRICE_SOURCE = ("INE construction cost index for new housing (ICCHN), via Eurostat "
                "sts_copi_a: 2010 = 81.0, 2025 = 125.2 (2021 = 100)")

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


def building_class(tags):
    """
    Damage class of a building from its OSM tags.

    Parameters
    ----------
    tags : dict
        Tag values by key; missing or empty values are ignored.

    Returns
    -------
    (str, str)
        The class, one of CLASSES, and the tag that decided it ("building",
        "shop", ...), or "default" for an untagged building, which is taken to
        be residential, as most buildings in Portugal are.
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
    return "residential", "default"


def damage_fraction(depth_m, damage_class):
    """
    Fraction of the maximum damage at the given depths, by linear
    interpolation of the JRC curve, 0 at or below 0 m and the last value
    beyond 6 m. NaN (no water) gives 0.

    The arithmetic is spelt out, rather than left to numpy.interp, so that the
    Julia implementation can repeat it operation for operation.
    """
    depths = np.asarray(CURVE_DEPTHS_M)
    fractions = np.asarray(DAMAGE_CURVES[damage_class])
    d = np.asarray(depth_m, dtype=np.float64)
    wet = ~np.isnan(d)
    d = np.clip(np.where(wet, d, 0.0), depths[0], depths[-1])
    j = np.clip(np.searchsorted(depths, d, side="right") - 1, 0, len(depths) - 2)
    slope = (fractions[j + 1] - fractions[j]) / (depths[j + 1] - depths[j])
    return np.where(wet, fractions[j] + (d - depths[j]) * slope, 0.0)


def max_damage_eur_m2(damage_class):
    """Maximum damage at PRICE_YEAR prices, EUR per m2 of footprint."""
    if damage_class not in MAX_DAMAGE_EUR_M2_2010:
        return 0.0
    return MAX_DAMAGE_EUR_M2_2010[damage_class] * PRICE_FACTOR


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


def assess_buildings(depth_path, buildings_path, layer=None, include_dry=False):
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

    Returns
    -------
    records : list of dict
        One per affected building (at least one flooded pixel), with the keys
        of FIELDS plus "wkb", "anchor" (its mean exterior vertex, in the
        raster's CRS) and "dwelling" (residential, and not a garage), in the
        order the buildings were read.
    summary : dict
        buildings_considered (with at least one pixel on the raster),
        buildings_affected, and per class in CLASSES the affected count,
        flooded footprint and damage, plus totals and the price basis.
    """
    with rasterio.open(depth_path) as src:
        transform, height, width = src.transform, src.height, src.width
        raster_crs, geographic = src.crs, src.crs.is_geographic
        ids, wkbs, tags, crs = read_buildings(buildings_path, tuple(src.bounds), layer)
        if crs is None or CRS.from_user_input(crs) != raster_crs:
            raise ValueError(
                f"{buildings_path} is not in the depth raster's CRS "
                f"({raster_crs}); reproject it first, e.g. with ogr2ogr -t_srs")

        footprints = [to_pixels(parse_wkb_polygons(w), transform) for w in wkbs]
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
                    ids[i], tags[i], fp, depths, wet, transform, geographic)

    records = []
    for i in sorted(results):
        record = results[i]
        record["wkb"] = wkbs[i]
        records.append(record)
    return records, _summarize(records, considered)


def _building_record(ident, tags, footprint, depths, wet, transform, geographic):
    damage_class, source = building_class(tags)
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
    if damage_class in DAMAGE_CURVES:
        fraction = 0.0
        for v in damage_fraction(depths, damage_class).tolist():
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
        "damage_eur": max_damage_eur_m2(damage_class) * footprint_m2 * fraction,
        "anchor": (transform.c + footprint.anchor[0] * transform.a,
                   transform.f + footprint.anchor[1] * transform.e),
        "dwelling": (damage_class == "residential"
                     and tags.get("building") not in NOT_DWELLINGS),
    }


def _summarize(records, considered):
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
        "price_year": PRICE_YEAR,
        "price_factor": PRICE_FACTOR,
    }


def save_buildings_gpkg(records, crs, path):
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
        layer_metadata=exposure_tags())


def exposure_tags():
    """Metadata recording the damage basis, written with every output."""
    return {
        "DAMAGE_SOURCE": DAMAGE_SOURCE,
        "PRICE_SOURCE": PRICE_SOURCE,
        "PRICE_YEAR": str(PRICE_YEAR),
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
                         f"damage_eur_{PRICE_YEAR}"])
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
