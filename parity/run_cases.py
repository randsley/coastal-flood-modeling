"""Run the parity cases in Python: run_cases.py DEM_DIR OUTPUT_DIR"""

import os
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from Simul_corrected import (  # noqa: E402
    create_tiles,
    process_tiles,
    run_simulation_on_vrt,
    save_flood_geotiff,
)


def run_case(case, dem_dir, out_dir):
    dem = os.path.join(dem_dir, case["dem"])
    bounds = tuple(case["bounds"])
    levels = (case["tide_zh"], case["surge"], case["slr"])
    options = dict(
        datum_offset=case["datum_offset"],
        baseline_tide_zh=case["baseline_tide_zh"],
        downsample=case["downsample"],
    )
    case_dir = os.path.join(out_dir, case["name"])
    os.makedirs(case_dir, exist_ok=True)

    if "tile_size" in case:
        tiles = create_tiles(bounds, case["tile_size"], overlap=case["overlap"])
        _, totals = process_tiles(
            dem, tiles, *levels, output_dir=case_dir,
            save_individual_maps=False,
            global_seed_downsample=case["global_seed_downsample"], **options)
        if totals["tiles_failed"]:
            raise RuntimeError(f"{case['name']}: {totals['tiles_failed']} tile(s) failed")
    else:
        mask, transform, metadata = run_simulation_on_vrt(
            dem, *levels, bounds, verbose=False, **options)
        save_flood_geotiff(mask, transform, metadata,
                           os.path.join(case_dir, "single.tif"))


if __name__ == "__main__":
    with open(os.path.join(HERE, "cases.toml"), "rb") as f:
        cases = tomllib.load(f)["case"]
    for case in cases:
        run_case(case, sys.argv[1], sys.argv[2])
