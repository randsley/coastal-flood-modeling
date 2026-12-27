"""
A one-page summary of a run for municipalities and civil protection, in the
languages of the region: Portuguese, English or both.

The pages are the template report.html, which the Julia package uses too, with
the figures in it as JSON.
"""

from pathlib import Path

from .impact import depth_images, number, unrounded, water_images, write_page
from .levels import point_rows
from .region import PORTUGAL, region_page_data

TEMPLATE = Path(__file__).with_name("report.html")

#: Most pixels in the report's map.
MAX_REPORT_PIXELS = 1_500_000


def municipality_rows(records, sections, access=None, region=PORTUGAL):
    """
    The affected municipalities, most residents in flooded homes first. A
    section's code begins with that of its municipality.
    """
    names = region.require("municipalities")
    found = {}
    for i, section in enumerate(sections):
        code = section["section_id"][:region.code_length]
        row = found.setdefault(code, {
            "buildings_affected": 0, "residents_affected": 0.0,
            "damage_eur": 0.0, "residents_cut_off": 0.0, "points": []})
        for name in ("buildings_affected", "residents_affected", "damage_eur"):
            row[name] += section[name]
        if access:
            row["residents_cut_off"] += (
                access["sections"][i]["residents_cut_off_emergency"])
        row["points"] += [records[m]["anchor"] for m in section["members"]
                          if records[m]["flooded_pixels"] > 0]
    rows = []
    for code, row in found.items():
        points = row["points"]
        if not points and row["residents_cut_off"] < 0.5:
            continue
        rows.append({
            "code": code, "name": names.get(code, code),
            "buildings_affected": row["buildings_affected"],
            "residents_affected": unrounded(row["residents_affected"]),
            "residents_cut_off": (unrounded(row["residents_cut_off"])
                                  if access else None),
            "damage_eur": number(row["damage_eur"], 0),
            "lon": number(sum(p[0] for p in points) / len(points), 6)
                   if points else None,
            "lat": number(sum(p[1] for p in points) / len(points), 6)
                   if points else None})
    return sorted(rows, key=lambda r: (-number(r["residents_affected"]),
                                       -r["buildings_affected"], r["code"]))


def report_data(result, levels, records, depth_path, mask_path=None, sections=None,
                access=None, region=PORTUGAL):
    """The figures of the report; see `save_report`."""
    depth, bounds = depth_images(depth_path, MAX_REPORT_PIXELS)
    exposure, census = result["exposure"], result.get("sections")
    area = result["new_km2" if "new_km2" in result else "flooded_area_new_km2"]
    data = {
        "region": region_page_data(region),
        "bounds": bounds,
        "depth": depth,
        "water": (None if mask_path is None
                  else water_images(mask_path, MAX_REPORT_PIXELS)),
        "scenario": {"tide_zh": float(levels["tide_zh"]),
                     "surge": float(levels["surge"]), "slr": float(levels["slr"]),
                     "level_m": number(levels["flood_threshold"], 3),
                     "level_zh": levels.get("level_zh"),
                     "sources": dict(levels.get("sources") or {}),
                     "points": point_rows(levels.get("level_points"))},
        "totals": {
            "new_km2": number(area, 3),
            "depth_mean_m": number(result["depth_mean_m"], 2),
            "buildings_affected": exposure["buildings_affected"],
            "damage_eur": number(exposure["damage_eur"], 0),
            "price_year": exposure["price_year"],
            "residents_affected": unrounded(census["residents_affected"])
                                  if census else None,
            "buildings_census": census["whole_buildings_census"] if census else None,
            "buildings_osm": census["whole_buildings_osm"] if census else None,
        },
        "municipalities": (None if sections is None or region.municipalities is None
                           else municipality_rows(records, sections, access, region)),
        "access": None, "sites": None,
    }
    if access:
        summary = access["summary"]
        data["access"] = {
            "depth_limit_emergency_m": summary["depth_limits_m"]["emergency"],
            "road_km_closed": number(summary["road_km_closed_emergency"]),
            "residents_cut_off": (unrounded(summary["residents_cut_off_emergency"])
                                  if census else None),
            "residents_cut_off_dry": (
                unrounded(summary["residents_cut_off_dry_emergency"])
                if census else None)}
        data["sites"] = [
            {"category": category, "flooded": counts["flooded"],
             "cut_off": counts["cut_off"]}
            for category, counts in sorted(summary["sites"].items())]
    return data


def save_report(result, levels, records, depth_path, path, mask_path=None,
                sections=None, access=None, region=PORTUGAL):
    """
    Write the summary of a run as one A4 page per language of the region, to
    read in a browser or print to PDF. It needs no internet connection.

    Parameters
    ----------
    result : dict
        What `run_config` returns: the areas and depths, with "exposure" and,
        if there is a census, "sections".
    levels : dict
        The water levels, from `compute_thresholds`; optionally with level_zh,
        for a published total water level, level_points, for a level that
        varies along the coast, and sources (see
        `run_simulation_on_vrt`).
    records : list of dict
        The records of `assess_buildings` that `sections` and `access` used.
    depth_path : str or Path
        The depth raster, in EPSG:4326.
    path : str or Path
        HTML file to write.
    mask_path : str or Path, optional
        The classified raster of the same run, for today's water.
    sections : list of dict, optional
        The sections of `assess_sections`, for the table of municipalities.
    access : dict, optional
        The result of `assess_access` for the same records and sections.
    region : Region, optional
        Its languages, credits and municipalities; see `load_region`.
    """
    write_page(TEMPLATE, report_data(result, levels, records, depth_path, mask_path,
                                     sections, access, region), path)
    print(f"✓ Report saved to: {path}")
