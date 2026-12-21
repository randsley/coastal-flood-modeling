"""Scenario files: TOML, shared with the Julia implementation."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .access import DETOUR_M, VEHICLE_DEPTH_M

# Every key a scenario file may contain, by table. Anything else is an error,
# so that a misspelt setting cannot silently fall back to its default.
KEYS = {
    "": {"dem", "bounds", "output", "html_maps", "depth", "downsample"},
    "scenario": {"tide_zh", "surge", "slr", "datum_offset"},
    "baseline": {"tide_zh", "surge", "slr", "water_mask", "water_mask_is_land"},
    "tiles": {"size", "overlap", "global_seed_downsample"},
    "exposure": {"buildings", "layer", "census", "census_layer",
                 "landuse", "landuse_layer"},
    "access": {"network", "sites", "emergency_depth", "car_depth", "detour"},
}


@dataclass(frozen=True)
class Config:
    """The settings of a run; see scenarios/ for commented examples."""

    dem: Path
    bounds: tuple
    output: Path
    tide_zh: float
    surge: float
    slr: float
    datum_offset: float
    html_maps: bool = True
    depth: bool = True
    downsample: int = 1
    baseline_tide_zh: float | None = None
    baseline_surge: float = 0.0
    baseline_slr: float = 0.0
    water_mask: Path | None = None
    water_mask_is_land: bool = False
    tile_size: float | None = None
    overlap: float = 0.005
    global_seed_downsample: int | None = 16
    buildings: Path | None = None
    buildings_layer: str | None = None
    census: Path | None = None
    census_layer: str | None = None
    landuse: Path | None = None
    landuse_layer: str | None = None
    network: Path | None = None
    sites: Path | None = None
    emergency_depth: float = VEHICLE_DEPTH_M["emergency"]
    car_depth: float = VEHICLE_DEPTH_M["car"]
    detour: float = DETOUR_M


def load_config(path):
    """
    Read a scenario file. Relative paths in it are relative to the file itself.

    Returns
    -------
    Config
    """
    path = Path(path)
    with open(path, "rb") as f:
        data = tomllib.load(f)

    tables = {name: data.pop(name, {}) for name in KEYS if name}
    tables[""] = data
    for name, table in tables.items():
        unknown = sorted(set(table) - KEYS[name])
        if unknown:
            where = f"[{name}]" if name else "the top level"
            raise ValueError(f"{path}: unknown setting(s) in {where}: "
                             + ", ".join(unknown))

    def required(name, key):
        if key not in tables[name]:
            raise ValueError(f"{path}: missing setting "
                             + (f"{name}.{key}" if name else key))
        return tables[name][key]

    top, baseline, tiles = tables[""], tables["baseline"], tables["tiles"]
    exposure = tables["exposure"]
    if exposure and not top.get("depth", True):
        raise ValueError(f"{path}: [exposure] needs depth = true")
    access = tables["access"]
    if access and not exposure:
        raise ValueError(f"{path}: [access] needs an [exposure] table")
    bounds = tuple(float(v) for v in required("", "bounds"))
    if len(bounds) != 4 or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise ValueError(f"{path}: bounds must be "
                         "[min_lon, min_lat, max_lon, max_lat]")

    tide = baseline.get("tide_zh")
    mask = baseline.get("water_mask")
    # 0 switches the coarse pass off.
    seed = int(tiles.get("global_seed_downsample", 16)) or None

    return Config(
        dem=path.parent / required("", "dem"),
        bounds=bounds,
        output=path.parent / required("", "output"),
        tide_zh=float(required("scenario", "tide_zh")),
        surge=float(required("scenario", "surge")),
        slr=float(required("scenario", "slr")),
        datum_offset=float(required("scenario", "datum_offset")),
        html_maps=bool(top.get("html_maps", True)),
        depth=bool(top.get("depth", True)),
        downsample=int(top.get("downsample", 1)),
        baseline_tide_zh=None if tide is None else float(tide),
        baseline_surge=float(baseline.get("surge", 0.0)),
        baseline_slr=float(baseline.get("slr", 0.0)),
        water_mask=None if mask is None else path.parent / mask,
        water_mask_is_land=bool(baseline.get("water_mask_is_land", False)),
        tile_size=float(required("tiles", "size")) if tiles else None,
        overlap=float(tiles.get("overlap", 0.005)),
        global_seed_downsample=seed,
        buildings=(path.parent / required("exposure", "buildings")
                   if exposure else None),
        buildings_layer=exposure.get("layer"),
        census=(path.parent / exposure["census"] if "census" in exposure else None),
        census_layer=exposure.get("census_layer"),
        landuse=(path.parent / exposure["landuse"] if "landuse" in exposure else None),
        landuse_layer=exposure.get("landuse_layer"),
        network=path.parent / required("access", "network") if access else None,
        sites=path.parent / access["sites"] if "sites" in access else None,
        emergency_depth=float(access.get("emergency_depth",
                                         VEHICLE_DEPTH_M["emergency"])),
        car_depth=float(access.get("car_depth", VEHICLE_DEPTH_M["car"])),
        detour=float(access.get("detour", DETOUR_M)),
    )
