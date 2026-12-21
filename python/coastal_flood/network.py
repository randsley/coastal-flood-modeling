"""
The road network and critical sites, extracted once from OpenStreetMap.

Both implementations of the access analysis read the GeoPackage written here,
so they work on the same graph. OpenStreetMap data is © OpenStreetMap
contributors, available under the Open Database License (ODbL).
"""

import math
import re
import struct
from pathlib import Path

import numpy as np

from .dem import METERS_PER_DEG_LAT
from .exposure import parse_wkb_polygons

#: highway=* values a car or an emergency vehicle can use. Tracks, pedestrian
#: streets and paths are left out.
ROAD_TYPES = tuple(
    kind + suffix for kind in ("motorway", "trunk", "primary", "secondary", "tertiary")
    for suffix in ("", "_link")
) + ("unclassified", "residential", "living_street", "service", "road")

#: Longest step between two vertices of a road, in metres.
MAX_STEP_M = 50.0

#: Two sites of one category with the same name are one if closer than this.
SAME_SITE_M = 100.0

OSM_SOURCE = "OpenStreetMap contributors (ODbL)"


def parse_tags(text):
    """The other_tags column of GDAL's OSM driver ("key"=>"value",...)."""
    pairs = re.findall(r'"((?:[^"\\]|\\.)*)"=>"((?:[^"\\]|\\.)*)"', text or "")
    return dict(pairs)


def road_direction(highway, tags):
    """1 for one way along the line, -1 for one way against it, 0 for both."""
    oneway = tags.get("oneway")
    if oneway in ("yes", "true", "1"):
        return 1
    if oneway in ("-1", "reverse"):
        return -1
    if oneway is None and (highway == "motorway"
                           or tags.get("junction") in ("roundabout", "circular")):
        return 1
    return 0


def off_ground(tags):
    """
    Whether a road is on a bridge or in a tunnel, where the ground elevation
    says nothing about the road. Passages through buildings are at ground level.
    """
    return (tags.get("bridge", "no") != "no"
            or tags.get("tunnel", "no") not in ("no", "building_passage"))


def is_open(tags):
    """Whether motor vehicles are allowed at all; private roads count as open."""
    for key in ("motor_vehicle", "vehicle", "access"):  # the most specific decides
        if key in tags:
            return tags[key] != "no"
    return True


def site_category(tags):
    """Category of a critical site from its OSM tags, or None."""
    amenity, healthcare = tags.get("amenity"), tags.get("healthcare")
    if amenity == "fire_station":
        return "fire_station"
    if tags.get("emergency") == "ambulance_station":
        return "ambulance_station"
    if amenity in ("school", "kindergarten"):
        return amenity
    if amenity == "hospital" or healthcare == "hospital":
        return "hospital"
    if amenity in ("clinic", "doctors") or healthcare in ("centre", "clinic"):
        return "health_centre"
    if amenity == "nursing_home" or (
            amenity == "social_facility" and tags.get("social_facility") in
            ("nursing_home", "group_home", "assisted_living")):
        return "care_home"
    return None


def densify(line, step_m=MAX_STEP_M):
    """
    Add vertices to an n x 2 lon/lat line so that no step exceeds `step_m`, and
    drop repeated ones. The original vertices keep their exact coordinates,
    since roads are joined where they share one.
    """
    points = [tuple(line[0])]
    for x1, y1 in line[1:].tolist():
        x0, y0 = points[-1]
        if (x0, y0) == (x1, y1):
            continue
        dx = (x1 - x0) * METERS_PER_DEG_LAT * math.cos(math.radians((y0 + y1) / 2))
        dy = (y1 - y0) * METERS_PER_DEG_LAT
        n = max(math.ceil(math.hypot(dx, dy) / step_m), 1)
        points.extend((x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)
                      for k in range(1, n))
        points.append((x1, y1))
    return np.array(points, dtype=np.float64)


def _line_wkb(points):
    return struct.pack("<BII", 1, 2, len(points)) + points.astype("<f8").tobytes()


def build_network(osm_path, output, bounds):
    """
    Write the roads and critical sites of a region to a GeoPackage.

    Parameters
    ----------
    osm_path : str or Path
        OpenStreetMap extract (.osm.pbf), for example Geofabrik's Portugal.
    output : str or Path
        GeoPackage to write, in EPSG:4326. Layer "roads" has osm_id, highway,
        name, oneway (see `road_direction`) and off_ground (0 or 1); layer
        "sites" has site_id, category, name, lon and lat.
    bounds : tuple
        (min_lon, min_lat, max_lon, max_lat). Take in more than the flood map:
        a detour may leave it, and so may the nearest fire station.

    Returns
    -------
    (int, int)
        Number of roads and of sites.
    """
    import pyogrio.raw

    def read(layer, where):
        meta, _, geometry, data = pyogrio.raw.read(
            str(osm_path), layer=layer, where=where, bbox=tuple(bounds),
            force_2d=True)
        return dict(zip(meta["fields"], data)), geometry

    kinds = ", ".join(f"'{k}'" for k in ROAD_TYPES)
    fields, geometry = read("lines", f"highway IN ({kinds})")
    roads = []
    for i, wkb in enumerate(geometry):
        tags = parse_tags(fields["other_tags"][i])
        if wkb is None or not is_open(tags):
            continue
        line = densify(parse_wkb_line(bytes(wkb)))
        if len(line) > 1:
            highway = fields["highway"][i]
            roads.append((_line_wkb(line), fields["osm_id"][i], highway,
                          fields["name"][i], road_direction(highway, tags),
                          int(off_ground(tags))))

    sites = _read_sites(read)
    output = Path(output)
    output.unlink(missing_ok=True)
    metadata = {"SOURCE": OSM_SOURCE}

    def write(layer, rows, names, types, geometry_type, append):
        columns = list(zip(*rows)) or [()] * (len(names) + 1)
        data = [np.array(c, dtype=t) for c, t in zip(columns[1:], types)]
        shapes = np.empty(len(rows), dtype=object)
        shapes[:] = columns[0]
        pyogrio.raw.write(str(output), shapes, data, names, layer=layer,
                          driver="GPKG", geometry_type=geometry_type,
                          crs="EPSG:4326", append=append, layer_metadata=metadata)

    write("roads", roads, ["osm_id", "highway", "name", "oneway", "off_ground"],
          [object, object, object, np.int32, np.int32], "LineString", False)
    write("sites", [(struct.pack("<BIdd", 1, 1, s[3], s[4]), *s) for s in sites],
          ["site_id", "category", "name", "lon", "lat"],
          [object, object, object, np.float64, np.float64], "Point", False)
    return len(roads), len(sites)


def _read_sites(read):
    """(site_id, category, name, lon, lat) of each site, in order of its id."""
    wanted = ("amenity IN ('school', 'kindergarten', 'hospital', 'clinic', "
              "'doctors', 'nursing_home', 'social_facility', 'fire_station')")
    tagged = " OR ".join(f"other_tags LIKE '%\"{k}\"=>%'"
                         for k in ("healthcare", "emergency"))

    found = []
    fields, geometry = read("multipolygons", f"{wanted} OR {tagged}")
    for i, wkb in enumerate(geometry):
        tags = parse_tags(fields["other_tags"][i])
        if fields["amenity"][i]:
            tags["amenity"] = fields["amenity"][i]
        category = site_category(tags)
        if category is None or wkb is None:
            continue
        way = fields["osm_way_id"][i]
        exterior = parse_wkb_polygons(bytes(wkb))[0][0][:-1]
        lon, lat = exterior.mean(axis=0).tolist()
        found.append((f"w{way}" if way else f"r{fields['osm_id'][i]}", category,
                      fields["name"][i], lon, lat, exterior))
    fields, geometry = read(
        "points", "other_tags LIKE '%\"amenity\"=>%' OR " + tagged)
    for i, wkb in enumerate(geometry):
        category = site_category(parse_tags(fields["other_tags"][i]))
        if category is not None and wkb is not None:
            lon, lat = struct.unpack_from("<dd", bytes(wkb), 5)
            found.append((f"n{fields['osm_id'][i]}", category, fields["name"][i],
                          lon, lat, None))
    return sorted(_without_duplicates(found))


def _without_duplicates(found):
    """
    Drop a site mapped twice: a point within the outline of a site of the same
    category, or a second one of the same category and name close by.
    """
    kept = []
    for site in found:  # outlines come first
        _, category, name, lon, lat, _ = site
        scale = METERS_PER_DEG_LAT * math.cos(math.radians(lat))
        for other in kept:
            if other[1] != category or abs(other[4] - lat) > 0.02:
                continue
            apart = math.hypot((other[3] - lon) * scale,
                               (other[4] - lat) * METERS_PER_DEG_LAT)
            if (name and name == other[2] and apart < SAME_SITE_M) or (
                    other[5] is not None and _contains(other[5], lon, lat)):
                break
        else:
            kept.append(site)
    return [site[:5] for site in kept]


def _contains(ring, x, y):
    x0, y0 = ring[:, 0], ring[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    level = (y0 > y) != (y1 > y)
    x0, y0, x1, y1 = x0[level], y0[level], x1[level], y1[level]
    return bool(np.count_nonzero(x < x0 + (y - y0) * (x1 - x0) / (y1 - y0)) % 2)


def parse_wkb_line(wkb):
    """Vertices of a 2D WKB LineString, n x 2."""
    order = "<" if wkb[0] == 1 else ">"
    kind, n = struct.unpack_from(order + "II", wkb, 1)
    if kind % 1000 != 2:
        raise ValueError(f"roads must be lines; found WKB type {kind}")
    return np.frombuffer(wkb, order + "f8", 2 * n, 9).reshape(n, 2).astype(np.float64)
