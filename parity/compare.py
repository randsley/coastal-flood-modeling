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
place some residents in affected dwellings.
"""

import csv
import sys
from pathlib import Path

import numpy as np
import pyogrio
import pyogrio.raw
import rasterio

TRANSFORM_TOLERANCE_DEG = 1e-12
DEPTH_TOLERANCE_M = 1e-6
BUILDING_RTOL = 1e-9
MIN_BUILDINGS = 5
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
            if both.any():
                worst = float(np.abs(pixels_a[both] - pixels_b[both]).max())
                if not worst <= DEPTH_TOLERANCE_M:
                    found.append(f"depths differ by up to {worst:g} m")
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
                             ("sections.csv", section_differences)):
        names = {d: {p.relative_to(d) for p in d.rglob(pattern)}
                 for d in (python_dir, julia_dir)}
        for name in sorted(names[python_dir] ^ names[julia_dir]):
            print(f"FAIL {name}: written by one implementation only")
            failed = True
        for name in sorted(names[python_dir] & names[julia_dir]):
            found = compare(python_dir / name, julia_dir / name)
            failed = failed or bool(found)
            print(f"{'FAIL' if found else 'ok  '} {name} {'; '.join(found)}".rstrip())

    # An all-dry result would match trivially.
    for case, seen in classes.items():
        if not {0, 1, 2} <= seen:
            print(f"FAIL {case}: only classes {sorted(seen)} occur")
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
