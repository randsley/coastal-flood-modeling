"""Scenario files: TOML, shared with the Julia implementation."""

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .access import DETOUR_M, VEHICLE_DEPTH_M
from .dem import NODATA_FILL
from .flood import CRITICAL_LEVEL_MAX_M

# Every key a scenario file may contain, by table. Anything else is an error,
# so that a misspelt setting cannot silently fall back to its default.
KEYS = {
    "": {"dem", "bounds", "output", "html_maps", "depth", "downsample",
         "critical_level", "critical_level_max"},
    "scenario": {"tide_zh", "surge", "slr", "datum_offset", "level_zh", "level_source",
                 "tide_source", "surge_source", "slr_reference"},
    "baseline": {"tide_zh", "surge", "slr", "water_mask", "water_mask_is_land"},
    "tiles": {"size", "overlap"},
    "exposure": {"buildings", "layer", "census", "census_layer",
                 "landuse", "landuse_layer"},
    "access": {"network", "sites", "emergency_depth", "car_depth", "detour"},
}


#: The optional text that says where each part of the scenario's level comes
#: from, by key in [scenario], and the part it describes.
SOURCE_KEYS = {"tide_source": "tide", "surge_source": "surge",
               "slr_reference": "slr", "level_source": "level"}


@dataclass(frozen=True)
class Config:
    """
    The settings of a run; see scenarios/ for commented examples.

    A scenario gives its level either as tide_zh + surge + slr or, for a
    published total water level, as level_zh. With level_zh, `tide_zh` holds
    that total and `surge` and `slr` are 0, so the level is the same number.
    `sources` maps "tide", "surge", "slr" or "level" to the text that says
    where the value comes from.
    """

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
    level_zh: float | None = None
    sources: dict = field(default_factory=dict)
    critical_level: bool = False
    critical_level_max: float = CRITICAL_LEVEL_MAX_M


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
    scenario = tables["scenario"]
    parts = [k for k in ("tide_zh", "surge", "slr") if k in scenario]
    level = scenario.get("level_zh")
    for key, value in scenario.items():
        if key in SOURCE_KEYS and not isinstance(value, str):
            raise ValueError(f"{path}: scenario.{key} must be text")
    if level is not None:
        if parts:
            raise ValueError(f"{path}: give either scenario.level_zh or "
                             "tide_zh, surge and slr, not both")
        described = sorted(k for k in SOURCE_KEYS if k in scenario
                           and k != "level_source")
        if described:
            raise ValueError(f"{path}: {', '.join(described)} describe tide_zh, "
                             "surge and slr; with level_zh use level_source")
        required("scenario", "level_source")
        if tide is None:
            # Today's water can no longer default to the scenario's tide.
            raise ValueError(f"{path}: with scenario.level_zh, baseline.tide_zh "
                             "is required")
        tide_zh, surge, slr = float(level), 0.0, 0.0
    else:
        if "level_source" in scenario:
            raise ValueError(f"{path}: scenario.level_source needs level_zh")
        tide_zh = float(required("scenario", "tide_zh"))
        surge = float(required("scenario", "surge"))
        slr = float(required("scenario", "slr"))
    sources = {part: scenario[key] for key, part in SOURCE_KEYS.items()
               if key in scenario}
    maximum = float(top.get("critical_level_max", CRITICAL_LEVEL_MAX_M))
    if not (math.isfinite(maximum) and maximum < NODATA_FILL):
        raise ValueError(f"{path}: critical_level_max must be finite and below "
                         f"{NODATA_FILL}")

    return Config(
        dem=path.parent / required("", "dem"),
        bounds=bounds,
        output=path.parent / required("", "output"),
        tide_zh=tide_zh,
        surge=surge,
        slr=slr,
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
        level_zh=None if level is None else float(level),
        sources=sources,
        critical_level=bool(top.get("critical_level", False)),
        critical_level_max=maximum,
    )
