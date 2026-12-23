"""
Compare the two implementations' rasters: compare.py PYTHON_DIR JULIA_DIR

Pixels, CRS, dtype, NoData value and the tags with the thresholds and areas
must be identical, and the geotransforms
must agree to 1e-12 degrees (about 0.1 micrometre), which allows only for
floating-point rounding. File bytes are not compared: compression and layout
may legitimately differ between writers.

Depth rasters (float32) must have NoData in the same pixels and agree to
DEPTH_TOLERANCE_M elsewhere. Both implementations compute
float32(threshold - float64(ground)), so they are expected to be identical; the
tolerance, 1 micrometre, is there so that a legitimate last-bit difference
would not fail the check, while any real difference in the method would.

Building layers (buildings.gpkg) are matched by building_id: the same
buildings, geometries, classes and pixel counts, and the same layer metadata;
figures may differ by BUILDING_RTOL, relative, which allows for the order in
which sums are taken. Each case must have at least MIN_BUILDINGS affected
buildings in every class. The class tables (buildings_by_class.csv) must agree
to 0.01 as written, and so must the census tables (sections.csv), which must
place some residents in affected dwellings. The access outputs (access.gpkg,
sites.csv, sections_access.csv) must have the same access classes and statuses,
and distances within the same tolerances. The impact maps (impact_map.html)
and reports (report.html) must
hold the same data and the same depth pixels.
"""

import base64
import csv
import json
import sys
from io import BytesIO
from pathlib import Path

import numpy as np
import pyogrio
import pyogrio.raw
import rasterio
from PIL import Image

TRANSFORM_TOLERANCE_DEG = 1e-12
DEPTH_TOLERANCE_M = 1e-6
BUILDING_RTOL = 1e-9
MIN_BUILDINGS = 5
MIN_LEVELS = 50
TEXT_FIELDS = ("building_id", "class", "class_source")
COUNT_FIELDS = ("pixels", "flooded_pixels")


def is_nan(value):
    return isinstance(value, float) and value != value


def differences(python_file, julia_file):
    with rasterio.open(python_file) as a, rasterio.open(julia_file) as b:
        found = []
        for name in ("shape", "count", "dtypes", "nodata", "crs"):
            va, vb = getattr(a, name), getattr(b, name)
            if va != vb and not (is_nan(va) and is_nan(vb)):
                found.append(f"{name}: {va} != {vb}")
        tags_a, tags_b = a.tags(), b.tags()
        for key in sorted(tags_a.keys() | tags_b.keys()):
            if tags_a.get(key) != tags_b.get(key):
                found.append(f"tag {key}: {tags_a.get(key)} != {tags_b.get(key)}")
        offset = np.abs(np.subtract(a.transform[:6], b.transform[:6])).max()
        if not offset <= TRANSFORM_TOLERANCE_DEG:
            found.append(f"transform differs by up to {offset:g} degrees")
        pixels_a, pixels_b = a.read(), b.read()
        if pixels_a.shape != pixels_b.shape:
            return found, None
        if a.dtypes[0] == "float32":
            empty_a, empty_b = np.isnan(pixels_a), np.isnan(pixels_b)
            n = np.count_nonzero(empty_a != empty_b)
            if n:
                found.append(f"NoData differs in {n} of {pixels_a.size} pixels")
            both = ~empty_a & ~empty_b
            exact = "critical" in Path(python_file).name
            tolerance = 0.0 if exact else DEPTH_TOLERANCE_M
            if both.any():
                worst = float(np.abs(pixels_a[both] - pixels_b[both]).max())
                if not worst <= tolerance:
                    found.append(f"values differ by up to {worst:g} m")
            else:
                found.append("no depth anywhere: the check would pass trivially")
            return found, None
        n = np.count_nonzero(pixels_a != pixels_b)
        if n:
            found.append(f"{n} of {pixels_a.size} pixels differ")
        return found, set(np.unique(pixels_a).tolist())


def read_layer(path):
    meta, _, geometry, data = pyogrio.raw.read(str(path), layer="buildings")
    fields = dict(zip(meta["fields"], data))
    rows = {}
    for i, ident in enumerate(fields["building_id"]):
        rows[ident] = {name: values[i] for name, values in fields.items()}
        rows[ident]["geometry"] = bytes(geometry[i])
    info = pyogrio.read_info(str(path), layer="buildings")
    return rows, info["layer_metadata"], info["crs"]


def building_differences(python_file, julia_file):
    a, meta_a, crs_a = read_layer(python_file)
    b, meta_b, crs_b = read_layer(julia_file)
    found = []
    if meta_a != meta_b:
        found.append(f"layer metadata: {meta_a} != {meta_b}")
    if crs_a != crs_b:
        found.append(f"crs: {crs_a} != {crs_b}")
    for ident in sorted(a.keys() ^ b.keys()):
        found.append(f"building {ident} in one output only")
    worst = 0.0
    for ident in sorted(a.keys() & b.keys()):
        ra, rb = a[ident], b[ident]
        for name in ra:
            va, vb = ra[name], rb[name]
            if name in TEXT_FIELDS + COUNT_FIELDS + ("geometry",):
                if va != vb:
                    found.append(f"building {ident} {name}: {va!r} != {vb!r}")
            else:
                scale = max(abs(va), abs(vb), 1e-300)
                worst = max(worst, abs(va - vb) / scale)
    if not worst <= BUILDING_RTOL:
        found.append(f"building figures differ by up to {worst:g}, relative")
    for name in ("residential", "commercial", "industrial", "none"):
        n = sum(r["class"] == name for r in a.values())
        if n < MIN_BUILDINGS:
            found.append(f"only {n} affected {name} buildings: too few to test")
    return found


def table_differences(python_file, julia_file):
    def read(path):
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.reader(f))
    a, b = read(python_file), read(julia_file)
    if len(a) != len(b) or a[0] != b[0]:
        return [f"layout differs: {a[0]} != {b[0]}"]
    found = []
    for ra, rb in zip(a[1:], b[1:]):
        if ra[:2] != rb[:2] or any(abs(float(x) - float(y)) > 0.0100001
                                   for x, y in zip(ra[2:], rb[2:])):
            found.append(f"{ra} != {rb}")
    return found


def section_differences(python_file, julia_file):
    found = table_differences(python_file, julia_file)
    with open(python_file, newline="", encoding="utf-8") as f:
        if not any(float(row["residents_affected_est"]) > 0
                   for row in csv.DictReader(f)):
            found.append("no affected residents: the check would pass trivially")
    return found


def access_table_differences(python_file, julia_file):
    """Text as written; numbers to 0.01. Every value of the class must occur."""
    def read(path):
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def same(x, y):
        try:
            return x == y or abs(float(x) - float(y)) <= 0.0100001
        except ValueError:
            return False

    a, b = read(python_file), read(julia_file)
    if not a or len(a) != len(b) or a[0].keys() != b[0].keys():
        return ["layout differs"]
    found = [f"{ra} != {rb}" for ra, rb in zip(a, b)
             if not all(same(ra[k], rb[k]) for k in ra)]
    column, expected = (
        ("status", {"operational", "cut_off", "flooded"}) if "status" in a[0]
        else ("access", {"reachable", "partly_cut_off"}))
    missing = expected - {row[column] for row in a}
    if missing:
        found.append(f"no {column} {sorted(missing)}: too little to test")
    return found


def access_layer_differences(python_file, julia_file):
    found = []
    for layer in ("buildings", "roads"):
        (ma, _, ga, da), (mb, _, gb, db) = (
            pyogrio.raw.read(str(p), layer=layer) for p in (python_file, julia_file))
        ia, ib = (pyogrio.read_info(str(p), layer=layer)
                  for p in (python_file, julia_file))
        for name in ("crs", "layer_metadata"):
            if ia[name] != ib[name]:
                found.append(f"{layer} {name}: {ia[name]} != {ib[name]}")
        if list(ma["fields"]) != list(mb["fields"]) or len(ga) != len(gb):
            found.append(f"{layer}: layout differs")
            continue
        if any(bytes(x) != bytes(y) for x, y in zip(ga, gb)):
            found.append(f"{layer}: geometry differs")
        for name, va, vb in zip(ma["fields"], da, db):
            if va.dtype.kind == "f":
                same = np.allclose(va, vb, rtol=BUILDING_RTOL, atol=0, equal_nan=True)
            else:
                same = list(va) == list(vb)
            if not same:
                found.append(f"{layer}: {name} differs")
        if layer == "buildings":
            seen = set(da[list(ma["fields"]).index("access_car")])
            if not {"cut_off", "detour"} <= seen:
                found.append(f"only access {sorted(seen)}: too little to test")
        elif len(ga) == 0:
            found.append("no flooded roads: the check would pass trivially")
    return found


def map_data(path):
    """The data of an impact map or a report, with its images decoded to pixels."""
    page = Path(path).read_text(encoding="utf-8")
    text = page.split('<script id="data" type="application/json">')[1]
    data = json.loads(text.split("</script>")[0])
    for image in data["depth"] + data["water"]:
        png = base64.b64decode(image["png"].split(",")[1])
        image["png"] = np.asarray(Image.open(BytesIO(png)).convert("RGBA"))
    return data


def first_difference(a, b, where="data"):
    """Where two JSON values differ by more than the last digit written."""
    if isinstance(a, np.ndarray):
        return None if np.array_equal(a, b) else f"{where}: pixels differ"
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return f"{where}: keys differ"
        pairs = [(a[k], b[k], f"{where}.{k}") for k in a]
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return f"{where}: {len(a)} != {len(b)} items"
        pairs = [(x, y, f"{where}[{i}]") for i, (x, y) in enumerate(zip(a, b))]
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        # Degrees have six decimals, below 180; other figures one or two.
        tolerance = 1.1e-6 if where.endswith((".lon", ".lat", "]")) else 0.11
        return None if abs(a - b) <= tolerance else f"{where}: {a} != {b}"
    else:
        return None if a == b else f"{where}: {a!r} != {b!r}"
    return next((d for d in (first_difference(*p) for p in pairs) if d), None)


def report_differences(python_file, julia_file):
    a, b = map_data(python_file), map_data(julia_file)
    found = first_difference(a, b)
    if found:
        return [found]
    if not (a["depth"] and a["water"] and a["sites"] and a["municipalities"]):
        return ["a part is empty: the check would pass trivially"]
    return []


def map_differences(python_file, julia_file):
    a, b = map_data(python_file), map_data(julia_file)
    found = first_difference(a, b)
    if found:
        return [found]
    if not (a["depth"] and a["water"] and a["buildings"] and a["roads"] and a["sites"]):
        return ["a layer is empty: the check would pass trivially"]
    return []


def critical_checks(output_dir):
    """
    Check the critical-level rasters of one implementation: thresholds give
    connected_flood at MIN_LEVELS levels or more, ground heights among them,
    and the run's flood classes; a tiled raster equals the single region's.
    """
    import tomllib

    from coastal_flood import compute_thresholds, connected_flood, load_config
    from coastal_flood.critical import critical_level_on_vrt
    from coastal_flood.dem import read_dem_window
    from coastal_flood.flood import CRITICAL_LEVEL_MAX_M
    from coastal_flood.levels import shift_dem, shift_for_rows

    lines = []
    cases = Path(__file__).parent / "cases"
    for name, mask_name in (("critical_level.tif", "flood.tif"),
                            ("merged_critical.vrt", "merged.vrt")):
        for path in sorted(output_dir.rglob(name)):
            case = path.parent.name
            with open(cases / f"{case}.toml", "rb") as f:
                config = tomllib.load(f)
            maximum = config.get("critical_level_max", CRITICAL_LEVEL_MAX_M)
            with rasterio.open(path) as src:
                level, transform = src.read(1), src.transform
            with rasterio.open(path.parent / mask_name) as src:
                mask = src.read(1)
            c = load_config(cases / f"{case}.toml")
            levels = compute_thresholds(c.tide_zh, c.surge, c.slr, c.datum_offset,
                                        c.baseline_tide_zh, c.baseline_surge,
                                        c.baseline_slr)
            found = []
            valid = ~np.isnan(level)
            # The raster follows the scenario's surface; with level points the
            # baseline's surface differs, so only the scenario can be checked.
            sloping = bool(c.level_points or c.baseline_points)
            level_zh = c.tide_zh + c.surge + c.slr
            checks = [("flood_threshold", (1, 2))]
            if not sloping:
                checks.append(("baseline_threshold", (2,)))
            for threshold, classes in checks:
                wet = level < float(levels[threshold])
                n = np.count_nonzero((wet != np.isin(mask, classes)) & valid)
                if n:
                    found.append(f"{n} pixels disagree with {mask_name} at {threshold}")
            if name == "critical_level.tif":
                dem, nodata, *_ = read_dem_window(
                    cases / config["dem"], config["bounds"],
                    config.get("downsample", 1))
                dem = shift_dem(dem, nodata, shift_for_rows(
                    cases / config["dem"], config["bounds"],
                    config.get("downsample", 1), c.level_points, level_zh))
                heights = np.unique(dem[~nodata & (dem < maximum)])
                levels = np.unique(np.concatenate([
                    heights[np.linspace(0, heights.size - 1, MIN_LEVELS).astype(int)],
                    np.linspace(dem[~nodata].min() - 0.1, maximum, MIN_LEVELS)]))
                bad = [float(x) for x in levels
                       if not np.array_equal((level < x) & valid,
                                             connected_flood(dem, float(x), nodata)
                                             & valid)]
                if bad:
                    found.append(f"thresholds differ from connected_flood at {bad[:3]}")
                lines.append(f"{'FAIL' if found else 'ok  '} {case}/{name} against "
                             f"connected_flood at {levels.size} levels "
                             f"{'; '.join(found)}".rstrip())
            else:
                single, nodata, single_transform, _ = critical_level_on_vrt(
                    cases / config["dem"], config["bounds"],
                    config.get("downsample", 1), c.level_points, level_zh)
                single = np.minimum(single, np.float32(maximum))
                single[nodata] = np.nan
                if not (single_transform == transform
                        and np.array_equal(single, level, equal_nan=True)):
                    found.append("differs from a single pass over the region")
                lines.append(f"{'FAIL' if found else 'ok  '} {case}/{name} against "
                             f"{mask_name} and a single pass "
                             f"{'; '.join(found)}".rstrip())
    return lines


def main(python_dir, julia_dir):
    python_dir, julia_dir = Path(python_dir), Path(julia_dir)
    files = {d: {p.relative_to(d) for p in d.rglob("*.tif")}
             for d in (python_dir, julia_dir)}
    failed = not files[python_dir]
    if failed:
        print("FAIL no Python output found")

    for name in sorted(files[python_dir] ^ files[julia_dir]):
        print(f"FAIL {name}: written by one implementation only")
        failed = True

    classes = {}
    for name in sorted(files[python_dir] & files[julia_dir]):
        found, seen = differences(python_dir / name, julia_dir / name)
        if seen is not None:
            classes.setdefault(name.parent, set()).update(seen)
        failed = failed or bool(found)
        print(f"{'FAIL' if found else 'ok  '} {name} {'; '.join(found)}".rstrip())

    for pattern, compare in (("buildings.gpkg", building_differences),
                             ("buildings_by_class.csv", table_differences),
                             ("sections.csv", section_differences),
                             ("sections_access.csv", access_table_differences),
                             ("sites.csv", access_table_differences),
                             ("access.gpkg", access_layer_differences),
                             ("impact_map.html", map_differences),
                             ("report.html", report_differences)):
        names = {d: {p.relative_to(d) for p in d.rglob(pattern)}
                 for d in (python_dir, julia_dir)}
        for name in sorted(names[python_dir] ^ names[julia_dir]):
            print(f"FAIL {name}: written by one implementation only")
            failed = True
        for name in sorted(names[python_dir] & names[julia_dir]):
            found = compare(python_dir / name, julia_dir / name)
            failed = failed or bool(found)
            print(f"{'FAIL' if found else 'ok  '} {name} {'; '.join(found)}".rstrip())

    for line in critical_checks(python_dir):
        failed = failed or line.startswith("FAIL")
        print(line)

    # An all-dry result would match trivially.
    for case, seen in classes.items():
        if not {0, 1, 2} <= seen:
            print(f"FAIL {case}: only classes {sorted(seen)} occur")
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
