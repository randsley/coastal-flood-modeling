"""
Who is cut off when roads flood, and which critical sites keep working.

Emergency vehicles start from fire and ambulance stations. Each building and
site takes the road vertex nearest to it, and its access is the shortest route
there from any station: on dry roads, and again without the stations and the
stretches of road that the flood closes.

The Julia package implements the same rules; see parity/.
"""

import csv
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.windows import Window

from .dem import METERS_PER_DEG_LAT
from .exposure import locate, parse_wkb_polygons
from .network import OSM_SOURCE, parse_wkb_line

#: Deepest water each vehicle can drive through, in metres: the limits in still
#: water for a small passenger car and a large 4WD in Smith, Modra, Tucker and
#: Cox (2017), WRL Technical Report 2017/07, Table ES-1.
VEHICLE_DEPTH_M = {"emergency": 0.5, "car": 0.3}
VEHICLES = tuple(VEHICLE_DEPTH_M)

#: A route this much longer than on dry roads is a long detour, in metres.
DETOUR_M = 2000.0

#: Farthest a building or site may be from a road, in metres.
MAX_SNAP_M = 250.0

#: Categories of site that emergency vehicles start from.
BASES = ("fire_station", "ambulance_station")

SITE_CATEGORIES = ("school", "kindergarten", "hospital", "health_centre",
                   "care_home", *BASES)

#: "unknown": no road within MAX_SNAP_M, or no route even on dry roads.
ACCESS_CLASSES = ("reachable", "detour", "cut_off", "unknown")

SITE_STATUSES = ("operational", "cut_off", "flooded", "unknown")

ROWS_PER_READ = 2048


class RoadGraph:
    """
    Road vertices (x, y in the layer's CRS, sorted) and the steps between them:
    start and end vertex, direction, whether off the ground, length in metres.
    """

    def __init__(self, lines, oneway, off_ground):
        start = np.concatenate([line[:-1] for line in lines])
        end = np.concatenate([line[1:] for line in lines])
        steps = [len(line) - 1 for line in lines]
        points = np.concatenate([start, end])
        keys, index = np.unique(points[:, 0] + 1j * points[:, 1], return_inverse=True)
        index = index.reshape(-1)
        self.x, self.y = keys.real.copy(), keys.imag.copy()
        self.start, self.end = index[:len(start)], index[len(start):]
        self.oneway = np.repeat(np.asarray(oneway, dtype=np.int64), steps)
        self.off_ground = np.repeat(np.asarray(off_ground, dtype=np.int64), steps) != 0
        x0, y0, x1, y1 = start[:, 0], start[:, 1], end[:, 0], end[:, 1]
        dx = (x1 - x0) * METERS_PER_DEG_LAT * np.cos(np.radians((y0 + y1) / 2))
        dy = (y1 - y0) * METERS_PER_DEG_LAT
        self.length_m = np.sqrt(dx * dx + dy * dy)

    def _matrix(self, usable):
        from scipy.sparse import csr_array

        forward, backward = usable & (self.oneway >= 0), usable & (self.oneway <= 0)
        a = np.concatenate([self.start[forward], self.end[backward]])
        b = np.concatenate([self.end[forward], self.start[backward]])
        w = np.concatenate([self.length_m[forward], self.length_m[backward]])
        # Of parallel steps keep the shortest: a sparse matrix would add them.
        order = np.lexsort((w, b, a))
        # SciPy 1.14 takes only 32-bit indices here.
        a, b, w = a[order].astype(np.int32), b[order].astype(np.int32), w[order]
        first = np.ones(len(a), dtype=bool)
        first[1:] = (a[1:] != a[:-1]) | (b[1:] != b[:-1])
        n = len(self.x)
        return csr_array((w[first], (a[first], b[first])), shape=(n, n))

    def main_part(self):
        """Mask of the vertices in the largest connected part of the network."""
        from scipy.sparse.csgraph import connected_components

        _, label = connected_components(
            self._matrix(np.ones(len(self.start), dtype=bool)), directed=False)
        _, first, size = np.unique(label, return_index=True, return_counts=True)
        largest = min(range(len(size)), key=lambda k: (-size[k], first[k]))
        return label == largest

    def distances(self, sources, usable):
        """Shortest distance from any of `sources` to every vertex, inf if none."""
        from scipy.sparse.csgraph import dijkstra

        if len(sources) == 0:
            return np.full(len(self.x), np.inf)
        return dijkstra(self._matrix(usable), directed=True,
                        indices=np.unique(sources), min_only=True)

    def nearest(self, xs, ys, among):
        """The vertex of mask `among` nearest to each point; -1 if none is near."""
        from scipy.spatial import cKDTree

        candidates = np.flatnonzero(among)
        found = np.full(len(xs), -1, dtype=np.int64)
        if len(xs) == 0:
            return found
        # One scale for the whole tree, that of the middle of the network.
        middle = METERS_PER_DEG_LAT * np.cos(
            np.radians((self.y.min() + self.y.max()) / 2))
        tree = cKDTree(np.column_stack([self.x[candidates] * middle,
                                        self.y[candidates] * METERS_PER_DEG_LAT]))
        distance, k = tree.query(
            np.column_stack([np.asarray(xs) * middle,
                             np.asarray(ys) * METERS_PER_DEG_LAT]),
            distance_upper_bound=MAX_SNAP_M)
        near = np.isfinite(distance)
        found[near] = candidates[k[near]]
        return found


def read_network(path, raster_crs):
    """Read the "roads" layer (or the only one) of a file by `build_network`."""
    import pyogrio
    import pyogrio.raw

    layers = [name for name, _ in pyogrio.list_layers(str(path))]
    layer = "roads" if "roads" in layers else layers[0]
    missing = {"oneway", "off_ground"} - set(
        pyogrio.read_info(str(path), layer=layer)["fields"])
    if missing:
        raise ValueError(f"{path} is not a road network by `coastal-flood "
                         f"build-network`: no field {', '.join(sorted(missing))}")
    meta, _, geometry, data = pyogrio.raw.read(
        str(path), layer=layer, columns=["oneway", "off_ground"], force_2d=True)
    if meta["crs"] is None or CRS.from_user_input(meta["crs"]) != raster_crs:
        raise ValueError(f"{path} is not in the depth raster's CRS ({raster_crs})")
    if len(geometry) == 0:
        raise ValueError(f"{path} has no roads")
    fields = dict(zip(meta["fields"], data))
    return RoadGraph([parse_wkb_line(bytes(w)) for w in geometry],
                     fields["oneway"], fields["off_ground"])


def read_sites(path):
    """
    Read critical sites: the "sites" layer of a file by `build_network`, or a
    CSV with the columns name, category, lon and lat, and optionally site_id
    (by default the row number).
    """
    import pyogrio
    import pyogrio.raw

    layers = [name for name, _ in pyogrio.list_layers(str(path))]
    layer = "sites" if "sites" in layers else layers[0]
    names = list(pyogrio.read_info(str(path), layer=layer)["fields"])
    missing = [n for n in ("name", "category", "lon", "lat") if n not in names]
    if missing:
        raise ValueError(f"{path}: no column {', '.join(missing)}")
    meta, _, _, data = pyogrio.raw.read(str(path), layer=layer, read_geometry=False)
    fields = dict(zip(meta["fields"], data))
    sites = []
    for i in range(len(fields["name"])):
        category = str(fields["category"][i])
        if category not in SITE_CATEGORIES:
            raise ValueError(f"{path}: unknown category {category!r}; use one of "
                             + ", ".join(SITE_CATEGORIES))
        sites.append({
            "site_id": str(fields["site_id"][i]) if "site_id" in fields else str(i + 1),
            "category": category,
            "name": str(fields["name"][i] or ""),
            "lon": float(fields["lon"][i]),
            "lat": float(fields["lat"][i]),
        })
    return sites


def road_depths(graph, src):
    """
    Greatest depth along each step, sampled at least once per pixel; 0 where
    dry, outside the raster, and on bridges and in tunnels.
    """
    t = src.transform
    c0, r0 = ((graph.x[graph.start] - t.c) / t.a, (graph.y[graph.start] - t.f) / t.e)
    c1, r1 = ((graph.x[graph.end] - t.c) / t.a, (graph.y[graph.end] - t.f) / t.e)
    depth = np.zeros(len(c0), dtype=np.float64)
    on_raster = np.flatnonzero(
        ~graph.off_ground
        & (np.maximum(c0, c1) >= 0) & (np.minimum(c0, c1) < src.width)
        & (np.maximum(r0, r1) >= 0) & (np.minimum(r0, r1) < src.height))
    c0, r0, c1, r1 = c0[on_raster], r0[on_raster], c1[on_raster], r1[on_raster]
    n = np.ceil(np.maximum(np.abs(c1 - c0), np.abs(r1 - r0))).astype(np.int64)
    n = np.maximum(n, 1)
    step = np.repeat(np.arange(len(n)), n + 1)
    k = np.arange(len(step)) - np.repeat(np.cumsum(n + 1) - (n + 1), n + 1)
    share = k / n[step]
    col = np.floor(c0[step] + (c1 - c0)[step] * share).astype(np.int64)
    row = np.floor(r0[step] + (r1 - r0)[step] * share).astype(np.int64)
    inside = (col >= 0) & (col < src.width) & (row >= 0) & (row < src.height)
    step, col, row = step[inside], col[inside], row[inside]
    order = np.argsort(row, kind="stable")
    step, col, row = step[order], col[order], row[order]
    for top in range(0, src.height, ROWS_PER_READ):
        a, b = np.searchsorted(row, (top, top + ROWS_PER_READ))
        if a == b:
            continue
        left, right = int(col[a:b].min()), int(col[a:b].max())
        pixels = src.read(1, window=Window(
            left, top, right - left + 1, min(ROWS_PER_READ, src.height - top)))
        values = pixels[row[a:b] - top, col[a:b] - left].astype(np.float64)
        wet = ~np.isnan(values)
        np.maximum.at(depth, on_raster[step[a:b][wet]], values[wet])
    return depth


def _site_depths(sites, records, src):
    """
    Depth at each site: the greatest in the building it stands in, or failing
    that the depth at the point.
    """
    xs = np.array([s["lon"] for s in sites], dtype=np.float64)
    ys = np.array([s["lat"] for s in sites], dtype=np.float64)
    t = src.transform
    depths = []
    for x, y in zip(xs.tolist(), ys.tolist()):
        col, row = int(np.floor((x - t.c) / t.a)), int(np.floor((y - t.f) / t.e))
        value = np.nan
        if 0 <= col < src.width and 0 <= row < src.height:
            value = float(src.read(1, window=Window(col, row, 1, 1))[0, 0])
        depths.append(0.0 if np.isnan(value) else value)
    # Only buildings close to a site can contain it: 0.005 degrees, 400 m or more.
    anchors = np.array([r["anchor"] for r in records], dtype=np.float64).reshape(-1, 2)
    close = np.zeros(len(records), dtype=bool)
    for x, y in zip(xs.tolist(), ys.tolist()):
        close |= ((np.abs(anchors[:, 0] - x) < 0.005)
                  & (np.abs(anchors[:, 1] - y) < 0.005))
    near = np.flatnonzero(close)
    shapes = [parse_wkb_polygons(records[i]["wkb"]) for i in near]
    for i, found in zip(near, locate(xs, ys, shapes)):
        for k in found:
            depths[k] = records[i]["depth_max_m"]
    return depths


def access_class(dry_m, flooded_m, detour_m=DETOUR_M):
    """One of ACCESS_CLASSES, from the route lengths without and with the flood."""
    if not np.isfinite(dry_m):
        return "unknown"
    if not np.isfinite(flooded_m):
        return "cut_off"
    return "detour" if flooded_m - dry_m > detour_m else "reachable"


def assess_access(records, depth_path, network_path, sites_path=None, sections=None,
                  emergency_depth=VEHICLE_DEPTH_M["emergency"],
                  car_depth=VEHICLE_DEPTH_M["car"], detour_m=DETOUR_M):
    """
    Access from the emergency bases to every building, site and census section.

    Parameters
    ----------
    records : list of dict
        Every building, dry ones included: the records of
        `assess_buildings(..., include_dry=True)`.
    depth_path : str or Path
        The depth raster the buildings were assessed on, in EPSG:4326.
    network_path : str or Path
        File written by `build_network`.
    sites_path : str or Path, optional
        CSV of sites (see `read_sites`) to use instead of those from OSM.
    sections : list of dict, optional
        The sections of `assess_sections`, for the residents.
    emergency_depth, car_depth : float, optional
        Deepest water each vehicle can drive through, in metres.
    detour_m : float, optional
        How much longer than on dry roads a route must be to be a detour.

    Returns
    -------
    dict
        buildings: per record its access by each vehicle and the route lengths
        (distance_dry_m, distance_emergency_m, distance_car_m; inf if there is
        no route). sites: those on the raster, with their depth, status and
        access. sections: residents cut off and the access of the section.
        roads: the flooded steps. summary: the totals.
    """
    limits = {"emergency": float(emergency_depth), "car": float(car_depth)}
    with rasterio.open(depth_path) as src:
        if not src.crs.is_geographic:
            raise ValueError("the access analysis needs a raster in EPSG:4326")
        bounds = tuple(src.bounds)
        graph = read_network(network_path, src.crs)
        sites = read_sites(network_path if sites_path is None else sites_path)
        depth = road_depths(graph, src)
        site_depths = _site_depths(sites, records, src)

    main = graph.main_part()
    site_vertex = graph.nearest([s["lon"] for s in sites], [s["lat"] for s in sites],
                                main)
    base = np.array([s["category"] in BASES for s in sites], dtype=bool)
    if not (base & (site_vertex >= 0)).any():
        raise ValueError("no fire or ambulance station on the road network")
    working = base & (np.array(site_depths) == 0)
    routes = {"dry": graph.distances(site_vertex[base & (site_vertex >= 0)],
                                     np.ones(len(depth), dtype=bool))}
    for vehicle in VEHICLES:
        routes[vehicle] = graph.distances(site_vertex[working & (site_vertex >= 0)],
                                          depth <= limits[vehicle])

    def access(vertex):
        lengths = {name: float(route[vertex]) if vertex >= 0 else np.inf
                   for name, route in routes.items()}
        row = {f"distance_{name}_m": lengths[name] for name in routes}
        for vehicle in VEHICLES:
            row[f"access_{vehicle}"] = access_class(
                lengths["dry"], lengths[vehicle], detour_m)
        return row

    anchors = np.array([r["anchor"] for r in records], dtype=np.float64).reshape(-1, 2)
    buildings = [access(v) for v in graph.nearest(anchors[:, 0], anchors[:, 1], main)]

    site_rows = []
    for site, vertex, d in zip(sites, site_vertex, site_depths):
        if not (bounds[0] <= site["lon"] < bounds[2]
                and bounds[1] < site["lat"] <= bounds[3]):
            continue
        row = {**site, "depth_m": d, **access(vertex)}
        row["status"] = ("flooded" if d > 0 else
                         {"cut_off": "cut_off", "unknown": "unknown"}.get(
                             row["access_emergency"], "operational"))
        site_rows.append(row)

    section_rows = [_section_access(s, records, buildings) for s in sections or []]
    wet = np.flatnonzero(depth > 0)
    roads = [{
        "line": np.array([[graph.x[graph.start[i]], graph.y[graph.start[i]]],
                          [graph.x[graph.end[i]], graph.y[graph.end[i]]]]),
        "depth_m": float(depth[i]),
        "length_m": float(graph.length_m[i]),
        "closed_to": ("all" if depth[i] > max(limits.values()) else
                      "none" if depth[i] <= min(limits.values()) else
                      min(limits, key=limits.get)),
    } for i in wet]

    summary = {
        "road_km": float(graph.length_m.sum()) / 1000,
        "road_km_flooded": float(graph.length_m[wet].sum()) / 1000,
        "bases": int(np.count_nonzero(base)),
        "bases_flooded": int(np.count_nonzero(base & ~working)),
        "sites": {c: {s: sum(r["category"] == c and r["status"] == s
                             for r in site_rows) for s in SITE_STATUSES}
                  for c in SITE_CATEGORIES},
        "depth_limits_m": limits,
        "detour_m": float(detour_m),
        "osm_source": OSM_SOURCE,
    }
    for vehicle in VEHICLES:
        summary[f"road_km_closed_{vehicle}"] = float(
            graph.length_m[depth > limits[vehicle]].sum()) / 1000
        summary[f"buildings_{vehicle}"] = {
            c: sum(b[f"access_{vehicle}"] == c for b in buildings)
            for c in ACCESS_CLASSES}
        for name in ("residents_cut_off", "residents_65_cut_off",
                     "residents_cut_off_dry", "residents_detour"):
            total = 0.0
            for s in section_rows:
                total += s[f"{name}_{vehicle}"]
            summary[f"{name}_{vehicle}"] = total
    return {"buildings": buildings, "sites": site_rows, "sections": section_rows,
            "roads": roads, "summary": summary}


def _section_access(section, records, buildings):
    """
    Residents of a census section by access, shared among its dwellings by
    footprint area as in `assess_sections`, and the access of the section by
    emergency vehicles: "partly_cut_off" if some of its buildings are cut off.
    """
    members = section["members"]
    row = {"section_id": section["section_id"], "buildings": len(members)}
    dwellings = 0.0
    for i in members:
        if records[i]["dwelling"]:
            dwellings += records[i]["footprint_m2"]
    for vehicle in VEHICLES:
        cut = cut_dry = detour = 0.0
        for i in members:
            if not records[i]["dwelling"]:
                continue
            area, found = records[i]["footprint_m2"], buildings[i][f"access_{vehicle}"]
            if found == "cut_off":
                cut += area
                if records[i]["flooded_pixels"] == 0:
                    cut_dry += area
            elif found == "detour":
                detour += area
        if dwellings > 0:
            cut, cut_dry, detour = (v / dwellings for v in (cut, cut_dry, detour))
        row[f"buildings_cut_off_{vehicle}"] = sum(
            buildings[i][f"access_{vehicle}"] == "cut_off" for i in members)
        row[f"residents_cut_off_{vehicle}"] = section["residents"] * cut
        row[f"residents_65_cut_off_{vehicle}"] = section["residents_65"] * cut
        row[f"residents_cut_off_dry_{vehicle}"] = section["residents"] * cut_dry
        row[f"residents_detour_{vehicle}"] = section["residents"] * detour
    seen = {buildings[i]["access_emergency"] for i in members} - {"unknown"}
    row["access"] = ("unknown" if not seen else
                     "cut_off" if seen == {"cut_off"} else
                     "partly_cut_off" if "cut_off" in seen else
                     "detour" if "detour" in seen else "reachable")
    return row


BUILDING_ACCESS_FIELDS = (
    "building_id", "class", "flooded", "access_emergency", "access_car",
    "distance_dry_m", "distance_emergency_m", "distance_car_m")


def save_access_gpkg(result, records, crs, path):
    """
    Write what the flood changes to a GeoPackage: layer "buildings", those that
    a vehicle reaches only by a detour or not at all, and layer "roads", the
    flooded stretches, with depth_m, length_m and closed_to (all, car or none).
    """
    import struct

    import pyogrio.raw

    path = Path(path)
    path.unlink(missing_ok=True)
    rows = [{"building_id": r["building_id"], "class": r["class"],
             "flooded": int(r["flooded_pixels"] > 0), "wkb": r["wkb"], **b}
            for r, b in zip(records, result["buildings"])
            if any(b[f"access_{v}"] in ("detour", "cut_off") for v in VEHICLES)]

    def column(items, name):
        values = [item[name] for item in items]
        if name == "flooded":
            return np.array(values, dtype=np.int32)
        if name.endswith("_m"):
            values = np.array(values, dtype=np.float64)
            return np.where(np.isfinite(values), values, np.nan)  # NULL
        return np.array(values, dtype=object)

    def write(layer, items, geometry, names, kind):
        shapes = np.empty(len(items), dtype=object)
        shapes[:] = geometry
        pyogrio.raw.write(
            str(path), shapes, [column(items, n) for n in names], list(names),
            layer=layer, driver="GPKG", geometry_type=kind,
            promote_to_multi=kind.startswith("Multi"), crs=crs,
            layer_metadata=access_tags(result["summary"]))

    write("buildings", rows, [r["wkb"] for r in rows], BUILDING_ACCESS_FIELDS,
          "MultiPolygon")
    write("roads", result["roads"],
          [struct.pack("<BII", 1, 2, 2) + r["line"].astype("<f8").tobytes()
           for r in result["roads"]], ("depth_m", "length_m", "closed_to"),
          "LineString")


def access_tags(summary):
    """Metadata recording the basis of the analysis, written with the layers."""
    limits = summary["depth_limits_m"]
    return {"SOURCE": OSM_SOURCE,
            "EMERGENCY_DEPTH_LIMIT_M": f"{limits['emergency']:.2f}",
            "CAR_DEPTH_LIMIT_M": f"{limits['car']:.2f}",
            "DETOUR_M": f"{summary['detour_m']:.0f}"}


def _write_rows(path, names, rows):
    def text(value):
        if isinstance(value, float):
            return f"{value:.2f}" if np.isfinite(value) else ""
        return value

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(names)
        writer.writerows([text(row[name]) for name in names] for row in rows)


SITE_FIELDS = ("site_id", "category", "status", "access_emergency", "access_car",
               "depth_m", "distance_dry_m", "distance_emergency_m",
               "distance_car_m", "lon", "lat", "name")


def save_site_table(sites, path):
    """Write one row per critical site as CSV. No distance means no route."""
    rows = [{**s, "lon": f"{s['lon']:.6f}", "lat": f"{s['lat']:.6f}"} for s in sites]
    _write_rows(path, SITE_FIELDS, rows)


SECTION_ACCESS_FIELDS = ("section_id", "access", "buildings") + tuple(
    f"{name}_{vehicle}" for vehicle in VEHICLES
    for name in ("buildings_cut_off", "residents_cut_off", "residents_65_cut_off",
                 "residents_cut_off_dry", "residents_detour"))


def save_section_access_table(sections, path):
    """Write one row per census section as CSV; the residents are estimates."""
    _write_rows(path, SECTION_ACCESS_FIELDS, sections)


def print_access_summary(summary):
    print(f"ROADS: {summary['road_km']:.0f} km in the network, "
          f"{summary['road_km_flooded']:.1f} km flooded; closed to cars "
          f"{summary['road_km_closed_car']:.1f} km, to emergency vehicles "
          f"{summary['road_km_closed_emergency']:.1f} km")
    print(f"  fire and ambulance stations: {summary['bases']}, "
          f"flooded: {summary['bases_flooded']}")
    for vehicle in VEHICLES:
        found = summary[f"buildings_{vehicle}"]
        print(f"  by {vehicle}: buildings cut off {found['cut_off']}, long detour "
              f"{found['detour']}, unknown {found['unknown']}; residents cut off "
              f"(estimate) {summary[f'residents_cut_off_{vehicle}']:.0f}, aged 65 or "
              f"more {summary[f'residents_65_cut_off_{vehicle}']:.0f}, in dry homes "
              f"{summary[f'residents_cut_off_dry_{vehicle}']:.0f}")
    for category in SITE_CATEGORIES:
        row = summary["sites"][category]
        print(f"  {category:>17}: " + ", ".join(
            f"{row[status]} {status}" for status in SITE_STATUSES))
