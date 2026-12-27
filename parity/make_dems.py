"""Write the synthetic DEMs and buildings of the parity check to parity/dems/."""

import csv
import json
import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from scipy import ndimage

PIXEL_DEG = 0.0001
NODATA = -9999.0


def layout():
    """The synthetic DEM of the two test suites."""
    dem = np.full((120, 160), 10.0, dtype=np.float32)
    dem[:, :40] = -5.0
    dem[:, 40:60] = 1.0
    dem[70:90, 100:130] = -3.0
    return dem


def rough():
    """Noisy ground rising eastwards, with gaps in the coverage."""
    height, width = 300, 400
    rng = np.random.default_rng(20250101)

    def noise(sigma):
        field = ndimage.gaussian_filter(rng.standard_normal((height, width)), sigma)
        return field / field.std()

    ramp = np.linspace(-3.0, 7.0, width)
    dem = ramp + 1.5 * noise(12) + 1.0 * noise(1.5) + 0.3 * rng.standard_normal(
        (height, width))

    # Centimetre steps put many cells exactly on the 1.80 m and 3.53 m
    # thresholds, where a float32/float64 mismatch would show.
    dem = np.round(dem, 2)

    # A one-pixel diagonal channel through a wall, ending in a basin: wet only
    # if flooding crosses pixel corners.
    dem[100:160, 200:290] = 9.0
    dem[125:150, 245:280] = 0.0
    for i in range(46):
        dem[100 + i, 199 + i] = 0.5
    # The same basin without a channel must stay dry.
    dem[200:260, 250:330] = 9.0
    dem[215:245, 270:310] = 0.0

    # Stair-stepped seaward limit of the coverage, and enclosed holes.
    for k, edge in enumerate((20, 45, 10, 60, 30, 15)):
        dem[k * 50:(k + 1) * 50, :edge] = NODATA
    dem[225:235, 285:295] = NODATA
    dem[50:62, 120:135] = NODATA
    return dem.astype(np.float32)


def buildings():
    """
    Random buildings over the rough DEM, as a GeoJSON FeatureCollection.

    Rotated boxes of 0.3 to 12 pixels, some with a hole, some in two parts, and
    tags covering every class. Coordinates are rounded to 1e-7 degrees, as in
    OSM, which puts some vertices exactly on rows of pixel centres; the
    "aligned" buildings do so on purpose.
    """
    rng = np.random.default_rng(20261221)
    tag_choices = [
        {"building": "house"}, {"building": "apartments"}, {"building": "yes"},
        {"building": "yes", "shop": "bakery"}, {"building": "yes", "amenity": "cafe"},
        {"building": "retail"}, {"building": "warehouse"}, {"building": "shed"},
        {"building": "yes", "craft": "carpenter"}, {"building": "roof"},
        {"building": "school"}, {"building": "no"},
    ]

    def lonlat(col, row):
        return [round(-8.70 + col * PIXEL_DEG, 7), round(41.00 - row * PIXEL_DEG, 7)]

    def box(col, row, w, h, angle):
        c, s = math.cos(angle), math.sin(angle)
        corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
        ring = [lonlat(col + x * c - y * s, row + x * s + y * c) for x, y in corners]
        return ring + [ring[0]]

    features = []
    for i in range(600):
        col, row = rng.uniform(-5, 405), rng.uniform(-5, 305)
        w, h = rng.uniform(0.3, 12), rng.uniform(0.3, 12)
        angle = rng.uniform(0, math.pi)
        rings = [box(col, row, w, h, angle)]
        if w > 4 and h > 4 and rng.random() < 0.3:
            rings.append(box(col, row, w / 3, h / 3, angle))
        geometry = {"type": "Polygon", "coordinates": rings}
        if rng.random() < 0.1:
            other = box(col + w + 2, row, w / 2, h / 2, angle)
            geometry = {"type": "MultiPolygon", "coordinates": [rings, [other]]}
        tags = tag_choices[int(rng.integers(len(tag_choices)))]
        features.append({"type": "Feature", "properties": {"id": f"b{i}", **tags},
                         "geometry": geometry})
    for i in range(40):
        # Axis-aligned, with edges on pixel-centre rows and columns.
        col, row = int(rng.integers(30, 380)), int(rng.integers(10, 290))
        w, h = int(rng.integers(1, 8)), int(rng.integers(1, 8))
        ring = [lonlat(col + 0.5, row + 0.5), lonlat(col + w + 0.5, row + 0.5),
                lonlat(col + w + 0.5, row + h + 0.5), lonlat(col + 0.5, row + h + 0.5)]
        features.append({"type": "Feature",
                         "properties": {"id": f"aligned{i}", "building": "house"},
                         "geometry": {"type": "Polygon",
                                      "coordinates": [ring + [ring[0]]]}})
    return {"type": "FeatureCollection", "features": features}


def sections():
    """
    Census sections over the rough DEM: a grid of 9 x 7 cells with displaced
    corners, reaching past the raster, with random counts. One cell in ten is
    left out, so some buildings are in no section.
    """
    rng = np.random.default_rng(20261222)
    cols = np.linspace(-10, 410, 10)[None, :] + rng.uniform(-15, 15, (8, 10))
    rows = np.linspace(-10, 310, 8)[:, None] + rng.uniform(-15, 15, (8, 10))

    def corner(i, j):
        return [round(-8.70 + cols[i, j] * PIXEL_DEG, 9),
                round(41.00 - rows[i, j] * PIXEL_DEG, 9)]

    features = []
    for i in range(7):
        for j in range(9):
            residents = int(rng.integers(0, 300))
            if rng.random() < 0.1:
                continue
            ring = [corner(i, j), corner(i, j + 1), corner(i + 1, j + 1),
                    corner(i + 1, j), corner(i, j)]
            features.append({
                "type": "Feature",
                "properties": {
                    "BGRI2021": f"0107{i:03d}{j:04d}",
                    "N_EDIFICIOS_CLASSICOS": float(rng.integers(0, 30)),
                    "N_INDIVIDUOS": float(residents),
                    "N_INDIVIDUOS_65_OU_MAIS": float(rng.integers(0, residents + 1)),
                },
                "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return {"type": "FeatureCollection", "features": features}


def landuse():
    """
    A COS land-use layer over the rough DEM: 22 x 16 tilted cells sharing their
    edges, with codes that give each class, or none.
    """
    rng = np.random.default_rng(20261223)
    codes = ["1.1.2.1", "1.2.1.1", "1.2.1.2", "1.3.1.1", "1.5.1.1", "2.1.1.1",
             "8.1.2.1"]

    def corner(i, j):
        return [round(-8.70 + (21 * j + 3 * i - 30) * PIXEL_DEG, 9),
                round(41.00 - (21 * i + 2 * j - 20) * PIXEL_DEG, 9)]

    features = []
    for i in range(16):
        for j in range(22):
            ring = [corner(i, j), corner(i, j + 1), corner(i + 1, j + 1),
                    corner(i + 1, j), corner(i, j)]
            features.append({
                "type": "Feature",
                "properties": {"cos25v1_n4_c": codes[int(rng.integers(len(codes)))]},
                "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return {"type": "FeatureCollection", "features": features}


def roads():
    """
    Roads over and around the rough DEM: a displaced 14 x 11 grid with a vertex
    every pixel or two, some streets missing, one way or on bridges.
    """
    rng = np.random.default_rng(20261224)
    cols = np.linspace(-30, 430, 14)[None, :] + rng.uniform(-9, 9, (11, 14))
    rows = np.linspace(-30, 330, 11)[:, None] + rng.uniform(-9, 9, (11, 14))

    def street(a, b):
        n = int(rng.integers(8, 25))
        c = np.linspace(cols[a], cols[b], n)
        r = np.linspace(rows[a], rows[b], n)
        c[1:-1] += rng.uniform(-1, 1, n - 2)
        return [[round(-8.70 + x * PIXEL_DEG, 7), round(41.00 - y * PIXEL_DEG, 7)]
                for x, y in zip(c, r)]

    features = []
    for i in range(11):
        for j in range(14):
            for other in ((i, j + 1), (i + 1, j)):
                if other[0] > 10 or other[1] > 13 or rng.random() < 0.15:
                    continue
                features.append({
                    "type": "Feature",
                    "properties": {
                        "oneway": int(rng.choice([0, 0, 0, 0, 1, -1])),
                        "off_ground": int(rng.random() < 0.1)},
                    "geometry": {"type": "LineString",
                                 "coordinates": street((i, j), other)}})
    return {"type": "FeatureCollection", "features": features}


def sites():
    """Critical sites as CSV rows, some off the raster or far from a road."""
    rng = np.random.default_rng(20261225)
    kinds = ["school", "kindergarten", "hospital", "health_centre", "care_home"]
    rows = [["name", "category", "lon", "lat"]]
    for i in range(80):
        kind = kinds[i % 5] if i >= 6 else ("fire_station", "ambulance_station")[i % 2]
        # Stations on the high ground in the east, but the first in the west.
        col = rng.uniform(-20, 420) if i >= 6 else (150 if i == 0 else 330 + 10 * i)
        rows.append([f'Sítio {i}, "{kind}"', kind,
                     round(-8.70 + col * PIXEL_DEG, 7),
                     round(41.00 - rng.uniform(-20, 320) * PIXEL_DEG, 7)])
    rows.append(["Ilha", "school", -8.6605, 41.02])
    return rows


def renamed(collection, names):
    """The same features with other field names, as another country would have."""
    return {**collection, "features": [
        {**f, "properties": {names[k]: v for k, v in f["properties"].items()}}
        for f in collection["features"]]}


def write(path, dem):
    with rasterio.open(
        path, 'w', driver='GTiff', height=dem.shape[0], width=dem.shape[1],
        count=1, dtype='float32', crs='EPSG:4326', nodata=NODATA,
        transform=from_origin(-8.70, 41.00, PIXEL_DEG, PIXEL_DEG),
    ) as dst:
        dst.write(dem, 1)


if __name__ == "__main__":
    out = Path(__file__).parent / "dems"
    out.mkdir(exist_ok=True)
    write(out / "layout.tif", layout())
    write(out / "rough.tif", rough())
    (out / "rough_buildings.geojson").write_text(json.dumps(buildings()),
                                                 encoding="utf-8")
    (out / "rough_roads.geojson").write_text(json.dumps(roads()), encoding="utf-8")
    with open(out / "rough_sites.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerows(sites())
    (out / "rough_landuse.geojson").write_text(json.dumps(landuse()),
                                               encoding="utf-8")
    (out / "rough_sections.geojson").write_text(json.dumps(sections()),
                                                encoding="utf-8")
    # The same layers under the field names of regions/testland.toml.
    (out / "testland_landuse.geojson").write_text(
        json.dumps(renamed(landuse(), {"cos25v1_n4_c": "use_code"})), encoding="utf-8")
    (out / "testland_sections.geojson").write_text(json.dumps(renamed(sections(), {
        "BGRI2021": "area", "N_EDIFICIOS_CLASSICOS": "houses",
        "N_INDIVIDUOS": "people", "N_INDIVIDUOS_65_OU_MAIS": "older"})),
        encoding="utf-8")
