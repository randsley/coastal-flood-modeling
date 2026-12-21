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
"""

import sys
from pathlib import Path

import numpy as np
import rasterio

TRANSFORM_TOLERANCE_DEG = 1e-12
DEPTH_TOLERANCE_M = 1e-6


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

    # An all-dry result would match trivially.
    for case, seen in classes.items():
        if not {0, 1, 2} <= seen:
            print(f"FAIL {case}: only classes {sorted(seen)} occur")
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
