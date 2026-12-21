"""The `coastal-flood` command."""

import argparse
import sys

from .config import load_config
from .coverage import report_flood_perimeter, report_tile_footprint
from .network import build_network
from .run import run_config
from .simulation import compute_thresholds
from .vrt import build_vrt


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="coastal-flood", description="Coastal flood simulation")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a scenario file")
    run.add_argument("--config", required=True, help="TOML scenario file")
    run.add_argument("--output", help="output directory, overriding the file's")

    vrt = commands.add_parser(
        "build-vrt", help="mosaic a folder of DEM tiles into the input VRT")
    vrt.add_argument("folder", help="folder of .tif tiles")
    vrt.add_argument("--output", default=".", help="where to write the VRTs")

    network = commands.add_parser(
        "build-network", help="extract roads and critical sites from an OSM file")
    network.add_argument("osm", help=".osm.pbf extract")
    network.add_argument("--bounds", required=True, nargs=4, type=float,
                         metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"))
    network.add_argument("--output", required=True, help="GeoPackage to write")

    coverage = commands.add_parser(
        "coverage", help="report where the DEM coverage limits the flood extent")
    coverage.add_argument("--config", required=True, help="TOML scenario file")
    coverage.add_argument("--mosaic", help="native-projection mosaic VRT, "
                          "for a map of the DGT tiles present")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            run_config(args.config, args.output)
        elif args.command == "build-network":
            roads, sites = build_network(args.osm, args.output, args.bounds)
            print(f"{args.output}: {roads} roads, {sites} critical sites")
        elif args.command == "build-vrt":
            build_vrt(args.folder, args.output)
        else:
            config = load_config(args.config)
            levels = compute_thresholds(
                config.tide_zh, config.surge, config.slr, config.datum_offset,
                config.baseline_tide_zh, config.baseline_surge, config.baseline_slr)
            if args.mosaic:
                report_tile_footprint(args.mosaic)
            report_flood_perimeter(
                config.dem, config.bounds, levels["flood_threshold"])
    except (OSError, ValueError, RuntimeError, ImportError) as e:
        print(f"coastal-flood: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
