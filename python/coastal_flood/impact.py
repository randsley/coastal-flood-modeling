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
from .output import DEPTH_BAND_RGBA

TEMPLATE = Path(__file__).with_name("impact_map.html")

#: Most pixels in the depth layer; a larger raster is reduced by blocks.
MAX_MAP_PIXELS = 40_000_000

#: Side of the images the depth layer is cut into. Dry ones are left out.
IMAGE_SIDE = 1024


def depth_images(depth_path, max_pixels=MAX_MAP_PIXELS):
    """
    The depth raster as coloured PNG images: a list of {"bounds", "png"}. Each
    pixel shows the greatest depth in its block, so narrow flooding stays visible.
    """
    colours = np.zeros((len(DEPTH_BAND_RGBA) + 1, 4), dtype=np.uint8)
    colours[1:, :3] = np.array(DEPTH_BAND_RGBA)[:, :3]
    colours[1:, 3] = 255
    images = []
    with rasterio.open(depth_path) as src:
        k = max(1, math.ceil(math.sqrt(src.height * src.width / max_pixels)))
        side, t = IMAGE_SIDE * k, src.transform
        for top in range(0, src.height, side):
            for left in range(0, src.width, side):
                height = min(side, src.height - top)
                width = min(side, src.width - left)
                depth = src.read(1, window=Window(left, top, width, height))
                if np.isnan(depth).all():
                    continue
                rows, cols = math.ceil(height / k), math.ceil(width / k)
                blocks = np.zeros((rows * k, cols * k), dtype=np.float32)
                blocks[:height, :width] = np.nan_to_num(depth, nan=0.0)
                blocks = blocks.reshape(rows, k, cols, k).max(axis=(1, 3))
                bands = np.where(blocks > 0, depth_band_index(blocks) + 1, 0)
                buffer = BytesIO()
                Image.fromarray(colours[bands]).save(buffer, format="PNG")
                west, north = t.c + left * t.a, t.f + top * t.e
                images.append({
                    "bounds": [[north + rows * k * t.e, west],
                               [north, west + cols * k * t.a]],
                    "png": "data:image/png;base64,"
                           + base64.b64encode(buffer.getvalue()).decode("ascii")})
        bounds = [[src.bounds.bottom, src.bounds.left],
                  [src.bounds.top, src.bounds.right]]
    return images, bounds


def _number(value, digits=1):
    return round(float(value), digits) if math.isfinite(value) else None


def _road_lines(roads):
    """Join consecutive steps closed to the same vehicles into one line."""
    lines = []
    for step in roads:
        start, end = ([round(y, 6), round(x, 6)] for x, y in step["line"].tolist())
        depth = _number(step["depth_m"], 2)
        if (lines and lines[-1]["closed_to"] == step["closed_to"]
                and lines[-1]["line"][-1] == start):
            lines[-1]["line"].append(end)
            lines[-1]["depth_m"] = max(lines[-1]["depth_m"], depth)
        else:
            lines.append({"closed_to": step["closed_to"], "line": [start, end],
                          "depth_m": depth})
    return lines


def impact_data(records, depth_path, exposure, scenario, sections=None, access=None):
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
            "depth_m": _number(r["depth_max_m"], 2),
            "damage_eur": _number(r["damage_eur"], 0),
            **{c: found[c] for c in classes if access},
            **{d: _number(found[d]) for d in routes if access}})

    data = {
        "bounds": bounds,
        "scenario": {k: float(scenario[k]) for k in ("tide_zh", "surge", "slr")},
        "totals": {
            "buildings_affected": exposure["buildings_affected"],
            "damage_eur": _number(exposure["damage_eur"], 0),
            "price_year": exposure["price_year"],
            "residents_affected": (
                None if sections is None else _number(sections["residents_affected"])),
        },
        "depth": images, "buildings": buildings,
        "access": None, "roads": None, "sites": None,
    }
    if access:
        summary = access["summary"]
        data["access"] = {
            "depth_limits_m": summary["depth_limits_m"],
            "detour_m": summary["detour_m"],
            **{name: _number(summary[name]) for name in (
                "residents_cut_off_emergency", "residents_cut_off_dry_emergency",
                "residents_cut_off_car", "road_km_closed_emergency",
                "road_km_closed_car")}}
        data["roads"] = _road_lines(access["roads"])
        data["sites"] = [{
            "name": s["name"], "category": s["category"], "status": s["status"],
            "lon": _number(s["lon"], 6), "lat": _number(s["lat"], 6),
            "depth_m": _number(s["depth_m"], 2),
            **{c: s[c] for c in classes}, **{d: _number(s[d]) for d in routes},
        } for s in access["sites"]]
    return data


def save_impact_map(records, depth_path, exposure, scenario, path, sections=None,
                    access=None):
    """
    Write an interactive map with layers for depth, buildings (coloured by
    damage or by access), flooded roads and critical sites.

    Parameters
    ----------
    records : list of dict
        The records of `assess_buildings`; with `access`, those it was given.
    depth_path : str or Path
        The depth raster, in EPSG:4326.
    exposure : dict
        The summary of `assess_buildings`.
    scenario : dict
        tide_zh, surge and slr, in metres.
    path : str or Path
        HTML file to write. It loads Leaflet and the basemap from the web.
    sections : dict, optional
        The summary of `assess_sections`, for the residents.
    access : dict, optional
        The result of `assess_access`.
    """
    data = impact_data(records, depth_path, exposure, scenario, sections, access)
    # "<" cannot appear raw: a name containing "</script>" would end the data.
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).replace("<", "\\u003c")
    page = TEMPLATE.read_text(encoding="utf-8").replace("@@DATA@@", text)
    Path(path).write_text(page, encoding="utf-8")
    print(f"✓ Impact map saved to: {path}")
