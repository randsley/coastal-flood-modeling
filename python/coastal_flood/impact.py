"""
One map of the whole impact: depth, damage, access, roads and critical sites.

The page is the template impact_map.html, which the Julia package uses too, with
the data in it as JSON.
"""

import base64
import json
import math
from io import BytesIO
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.windows import Window

from .depth import depth_band_index
from .exposure import parse_wkb_polygons
from .levels import point_rows
from .output import DEPTH_BAND_RGBA
from .region import PORTUGAL, region_page_data
from .simulation import CLASS_BASELINE, CLASS_NEW

TEMPLATE = Path(__file__).with_name("impact_map.html")

#: Most pixels in the depth and water layers; a larger raster is reduced by blocks.
MAX_MAP_PIXELS = 40_000_000

#: Side of the images these layers are cut into. Empty ones are left out.
IMAGE_SIDE = 1024


#: Colour of today's water; the page makes it translucent.
WATER_RGBA = (41, 121, 201, 255)


def _images(path, paint, max_pixels):
    """
    A raster as PNG images, a list of {"bounds", "png"}, and its bounds.
    `paint(pixels, k)` turns pixels into colours, one for each k x k block, or
    returns None where there is nothing to show.
    """
    images = []
    with rasterio.open(path) as src:
        k = max(1, math.ceil(math.sqrt(src.height * src.width / max_pixels)))
        side, t = IMAGE_SIDE * k, src.transform
        for top in range(0, src.height, side):
            for left in range(0, src.width, side):
                colours = paint(src.read(1, window=Window(
                    left, top, min(side, src.width - left),
                    min(side, src.height - top))), k)
                if colours is None:
                    continue
                rows, cols = colours.shape[:2]
                buffer = BytesIO()
                Image.fromarray(colours).save(buffer, format="PNG")
                west, north = t.c + left * t.a, t.f + top * t.e
                images.append({
                    "bounds": [[north + rows * k * t.e, west],
                               [north, west + cols * k * t.a]],
                    "png": "data:image/png;base64,"
                           + base64.b64encode(buffer.getvalue()).decode("ascii")})
        bounds = [[src.bounds.bottom, src.bounds.left],
                  [src.bounds.top, src.bounds.right]]
    return images, bounds


def _block_max(pixels, k):
    """The greatest value in each k x k block; the last ones may be cut short."""
    rows, cols = (math.ceil(n / k) for n in pixels.shape)
    blocks = np.zeros((rows * k, cols * k), dtype=pixels.dtype)
    blocks[:pixels.shape[0], :pixels.shape[1]] = pixels
    return blocks.reshape(rows, k, cols, k).max(axis=(1, 3))


def depth_images(depth_path, max_pixels=MAX_MAP_PIXELS):
    """
    The depth raster as coloured PNG images, and its bounds. Each pixel shows
    the greatest depth in its block, so narrow flooding stays visible.
    """
    colours = np.zeros((len(DEPTH_BAND_RGBA) + 1, 4), dtype=np.uint8)
    colours[1:, :3] = np.array(DEPTH_BAND_RGBA)[:, :3]
    colours[1:, 3] = 255

    def paint(depth, k):
        if np.isnan(depth).all():
            return None
        blocks = _block_max(np.nan_to_num(depth, nan=0.0), k)
        return colours[np.where(blocks > 0, depth_band_index(blocks) + 1, 0)]

    return _images(depth_path, paint, max_pixels)


def water_images(mask_path, max_pixels=MAX_MAP_PIXELS):
    """
    Today's water in the classified raster, as PNG images. Blocks that also hold
    newly inundated land are left to the depth layer.
    """
    colours = np.array([(0, 0, 0, 0), WATER_RGBA], dtype=np.uint8)

    def paint(mask, k):
        water = _block_max(mask == CLASS_BASELINE, k)
        if not water.any():
            return None
        return colours[(water & ~_block_max(mask == CLASS_NEW, k)).astype(np.uint8)]

    return _images(mask_path, paint, max_pixels)[0]


def number(value, digits=1):
    """A figure rounded for a page; None if it is not finite."""
    return round(float(value), digits) if math.isfinite(value) else None


def unrounded(value):
    """
    A figure the page rounds itself, such as residents; None if it is not
    finite. Rounding it here as well would round twice: 23.46 would become 23.5
    and then 24.
    """
    return float(value) if math.isfinite(value) else None


def _road_lines(roads):
    """Join consecutive steps closed to the same vehicles into one line."""
    lines = []
    for step in roads:
        start, end = ([round(y, 6), round(x, 6)] for x, y in step["line"].tolist())
        depth = number(step["depth_m"], 2)
        if (lines and lines[-1]["closed_to"] == step["closed_to"]
                and lines[-1]["line"][-1] == start):
            lines[-1]["line"].append(end)
            lines[-1]["depth_m"] = max(lines[-1]["depth_m"], depth)
        else:
            lines.append({"closed_to": step["closed_to"], "line": [start, end],
                          "depth_m": depth})
    return lines


def write_page(template, data, path):
    """Write a page: the template, with the data in it as JSON."""
    # "<" cannot appear raw: a name containing "</script>" would end the data.
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).replace("<", "\\u003c")
    page = template.read_text(encoding="utf-8").replace("@@DATA@@", text)
    Path(path).write_text(page, encoding="utf-8")


def impact_data(records, depth_path, exposure, scenario, sections=None, access=None,
                mask_path=None, region=PORTUGAL):
    """The data of the map; see `save_impact_map`."""
    images, bounds = depth_images(depth_path)
    routes = ("distance_dry_m", "distance_emergency_m", "distance_car_m")
    classes = ("access_emergency", "access_car")

    buildings = []
    for i, r in enumerate(records):
        found = access["buildings"][i] if access else {}
        if r["flooded_pixels"] == 0 and not any(
                found.get(c) in ("detour", "cut_off") for c in classes):
            continue
        rings = [[[[round(y, 6), round(x, 6)] for x, y in ring[:-1].tolist()]
                  for ring in rings] for rings in parse_wkb_polygons(r["wkb"])]
        buildings.append({
            "id": r["building_id"], "class": r["class"], "rings": rings,
            "depth_m": number(r["depth_max_m"], 2),
            "damage_eur": number(r["damage_eur"], 0),
            **{c: found[c] for c in classes if access},
            **{d: number(found[d]) for d in routes if access}})

    data = {
        "region": region_page_data(region),
        "bounds": bounds,
        "scenario": {**{k: float(scenario[k]) for k in ("tide_zh", "surge", "slr")},
                     "level_zh": scenario.get("level_zh"),
                     "sources": dict(scenario.get("sources") or {}),
                     "points": point_rows(scenario.get("level_points"))},
        "totals": {
            "buildings_affected": exposure["buildings_affected"],
            "damage_eur": number(exposure["damage_eur"], 0),
            "price_year": exposure["price_year"],
            "residents_affected": (None if sections is None
                                   else unrounded(sections["residents_affected"])),
        },
        "depth": images, "buildings": buildings,
        "water": None if mask_path is None else water_images(mask_path),
        "access": None, "roads": None, "sites": None,
    }
    if access:
        summary = access["summary"]
        data["access"] = {
            "depth_limits_m": summary["depth_limits_m"],
            "detour_m": summary["detour_m"],
            **{name: unrounded(summary[name]) for name in (
                "residents_cut_off_emergency", "residents_cut_off_dry_emergency",
                "residents_cut_off_car")},
            **{name: number(summary[name]) for name in (
                "road_km_closed_emergency", "road_km_closed_car")}}
        data["roads"] = _road_lines(access["roads"])
        data["sites"] = [{
            "name": s["name"], "category": s["category"], "status": s["status"],
            "lon": number(s["lon"], 6), "lat": number(s["lat"], 6),
            "depth_m": number(s["depth_m"], 2),
            **{c: s[c] for c in classes}, **{d: number(s[d]) for d in routes},
        } for s in access["sites"]]
    return data


def save_impact_map(records, depth_path, exposure, scenario, path, sections=None,
                    access=None, mask_path=None, region=PORTUGAL):
    """
    Write an interactive map with layers for depth, today's water, buildings
    (coloured by damage or by access), flooded roads and critical sites.

    Parameters
    ----------
    records : list of dict
        The records of `assess_buildings`; with `access`, those it was given.
    depth_path : str or Path
        The depth raster, in EPSG:4326.
    exposure : dict
        The summary of `assess_buildings`.
    scenario : dict
        tide_zh, surge and slr, in metres; optionally level_zh, for a published
        total water level, sources (see `run_simulation_on_vrt`) and
        level_points, for a level that varies along the coast.
    path : str or Path
        HTML file to write. It loads Leaflet and the basemap from the web.
    sections : dict, optional
        The summary of `assess_sections`, for the residents.
    access : dict, optional
        The result of `assess_access`.
    mask_path : str or Path, optional
        The classified raster of the same run, for today's water.
    region : Region, optional
        For the credits and the names of the datums; see `load_region`.
    """
    data = impact_data(records, depth_path, exposure, scenario, sections, access,
                       mask_path, region)
    write_page(TEMPLATE, data, path)
    print(f"✓ Impact map saved to: {path}")
