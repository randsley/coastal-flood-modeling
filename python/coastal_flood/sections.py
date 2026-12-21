"""
Exposure per census subsection: residents, buildings and damage.

The sections are INE's BGRI 2021 (Censos 2021, CC BY 4.0), the smallest areas
for which the census is published. Each building belongs to the section that
contains the mean vertex of its exterior ring. The residents of a section are
shared among its dwellings in proportion to footprint area, since the census
does not say which building they live in; those in affected dwellings count as
affected.

The Julia package implements the same rules; see parity/.
"""

import csv

import numpy as np
import rasterio
from rasterio.crs import CRS

from .exposure import PRICE_YEAR, parse_wkb_polygons

#: Fields read from the BGRI layer: code, buildings, residents, aged 65 or more.
CENSUS_FIELDS = ("BGRI2021", "N_EDIFICIOS_CLASSICOS", "N_INDIVIDUOS",
                 "N_INDIVIDUOS_65_OU_MAIS")

CENSUS_SOURCE = "INE, Censos 2021, BGRI 2021 (CC BY 4.0)"


def _inside(polygons, x, y):
    """Which points lie inside, by the even-odd rule over all the rings."""
    inside = np.zeros(len(x), dtype=bool)
    for rings in polygons:
        for ring in rings:
            for (x0, y0), (x1, y1) in zip(ring[:-1].tolist(), ring[1:].tolist()):
                if y0 == y1:
                    continue
                crossing = (y0 > y) != (y1 > y)
                inside ^= crossing & (x < x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    return inside


def assess_sections(records, depth_path, census_path, layer=None):
    """
    Aggregate buildings to census sections.

    Parameters
    ----------
    records : list of dict
        Every building on the depth raster, dry ones included: the records of
        `assess_buildings(..., include_dry=True)`.
    depth_path : str or Path
        The depth raster the buildings were assessed on.
    census_path : str or Path
        BGRI 2021 polygons in the raster's CRS, with the CENSUS_FIELDS.
    layer : str, optional

    Returns
    -------
    sections : list of dict
        One per section that touches the raster, in order of its code:
        section_id; whole (False when the raster's edge cuts it, so that some
        of its buildings may be missing); buildings_census and buildings_osm;
        buildings_affected; residents and residents_65; residents_affected and
        residents_65_affected (estimates); damage_eur.
    summary : dict
        Their totals; residents_unplaced, who live in sections without a mapped
        dwelling and so cannot be counted as affected; buildings_outside, in no
        section; and the building counts of whole sections, OSM against census.
    """
    import pyogrio
    import pyogrio.raw

    with rasterio.open(depth_path) as src:
        bounds, raster_crs = tuple(src.bounds), src.crs
    names = set(pyogrio.read_info(str(census_path), layer=layer)["fields"])
    missing = [name for name in CENSUS_FIELDS if name not in names]
    if missing:
        raise ValueError(f"{census_path} is not a BGRI 2021 layer: no field "
                         + ", ".join(missing))
    meta, _, geometry, data = pyogrio.raw.read(
        str(census_path), layer=layer, columns=list(CENSUS_FIELDS), bbox=bounds,
        force_2d=True)
    if meta["crs"] is None or CRS.from_user_input(meta["crs"]) != raster_crs:
        raise ValueError(
            f"{census_path} is not in the depth raster's CRS ({raster_crs}); "
            "reproject it first, e.g. with ogr2ogr -t_srs")
    fields = dict(zip(meta["fields"], data))

    order = sorted(range(len(records)), key=lambda i: records[i]["anchor"][0])
    xs = np.array([records[i]["anchor"][0] for i in order], dtype=np.float64)
    ys = np.array([records[i]["anchor"][1] for i in order], dtype=np.float64)
    free = np.ones(len(order), dtype=bool)

    def count(name, i):
        value = float(fields[name][i])
        return 0 if np.isnan(value) else int(value)

    sections = []
    codes = [str(code) for code in fields["BGRI2021"]]
    for i in sorted(range(len(codes)), key=lambda i: codes[i]):
        if geometry[i] is None:
            continue
        polygons = parse_wkb_polygons(bytes(geometry[i]))
        points = np.concatenate([ring for rings in polygons for ring in rings])
        (west, south), (east, north) = points.min(axis=0), points.max(axis=0)
        near = slice(np.searchsorted(xs, west, side="left"),
                     np.searchsorted(xs, east, side="right"))
        # A building on a shared edge goes to the first section only.
        found = free[near] & _inside(polygons, xs[near], ys[near])
        free[near] &= ~found
        members = sorted(order[near.start + k] for k in np.flatnonzero(found))
        whole = bool(west >= bounds[0] and south >= bounds[1]
                     and east <= bounds[2] and north <= bounds[3])
        sections.append(_section_record(
            codes[i], whole, [count(name, i) for name in CENSUS_FIELDS[1:]],
            [records[m] for m in members]))
    return sections, _summarize_sections(sections, int(free.sum()))


def _section_record(code, whole, census, buildings):
    census_buildings, residents, residents_65 = census
    dwellings = affected_dwellings = damage = 0.0
    affected = mapped = 0
    for b in buildings:
        # Roofs, ruins and building sites are not buildings to the census.
        mapped += b["class"] != "none"
        wet = b["flooded_pixels"] > 0
        affected += wet
        damage += b["damage_eur"]
        if b["dwelling"]:
            dwellings += b["footprint_m2"]
            if wet:
                affected_dwellings += b["footprint_m2"]
    share = affected_dwellings / dwellings if dwellings > 0 else 0.0
    return {
        "section_id": code,
        "whole": whole,
        "buildings_census": census_buildings,
        "buildings_osm": int(mapped),
        "buildings_affected": int(affected),
        "residents": residents,
        "residents_65": residents_65,
        "residents_affected": residents * share,
        "residents_65_affected": residents_65 * share,
        "damage_eur": damage,
        "has_dwellings": dwellings > 0,
    }


def _summarize_sections(sections, outside):
    def total(name, rows=sections):
        value = 0
        for s in rows:
            value += s[name]
        return value

    whole = [s for s in sections if s["whole"]]
    affected = [s for s in sections if s["buildings_affected"] > 0]
    return {
        "sections": len(sections),
        "sections_affected": len(affected),
        "sections_affected_cut": sum(not s["whole"] for s in affected),
        "residents_affected": total("residents_affected"),
        "residents_65_affected": total("residents_65_affected"),
        "residents_unplaced": total(
            "residents", [s for s in sections if not s["has_dwellings"]]),
        "buildings_outside": outside,
        "whole_sections": len(whole),
        "whole_buildings_census": total("buildings_census", whole),
        "whole_buildings_osm": total("buildings_osm", whole),
        "census_source": CENSUS_SOURCE,
    }


def save_section_table(sections, path):
    """
    Write one row per census section as CSV. Join it to the BGRI polygons on
    section_id = BGRI2021 to map it.
    """
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow([
            "section_id", "whole", "buildings_census", "buildings_osm",
            "buildings_affected", "residents", "residents_65",
            "residents_affected_est", "residents_65_affected_est",
            f"damage_eur_{PRICE_YEAR}"])
        for s in sections:
            writer.writerow([
                s["section_id"], int(s["whole"]), s["buildings_census"],
                s["buildings_osm"], s["buildings_affected"], s["residents"],
                s["residents_65"], f"{s['residents_affected']:.2f}",
                f"{s['residents_65_affected']:.2f}", f"{s['damage_eur']:.2f}"])


def print_section_summary(summary):
    print(f"CENSUS SECTIONS on the depth raster: {summary['sections']}, with "
          f"affected buildings: {summary['sections_affected']} "
          f"({summary['sections_affected_cut']} cut by the raster's edge)")
    print(f"  residents in affected dwellings (estimate): "
          f"{summary['residents_affected']:.0f}, aged 65 or more: "
          f"{summary['residents_65_affected']:.0f}")
    print(f"  residents of sections with no mapped dwelling, not counted: "
          f"{summary['residents_unplaced']}")
    census, osm = summary["whole_buildings_census"], summary["whole_buildings_osm"]
    share = f" ({100 * osm / census:.0f}%)" if census else ""
    print(f"  mapped buildings in the {summary['whole_sections']} whole sections: "
          f"{osm} of {census} in the census{share}")
    print(f"  buildings in no census section: {summary['buildings_outside']}")
