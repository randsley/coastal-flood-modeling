"""Scenario files: TOML, shared with the Julia implementation."""

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .access import DETOUR_M, VEHICLE_DEPTH_M
from .dem import NODATA_FILL
from .flood import CRITICAL_LEVEL_MAX_M
from .levels import check_points, check_scenario_above_baseline, reference_level
from .region import PORTUGAL, Region, load_region

# Every key a scenario file may contain, by table. Anything else is an error,
# so that a misspelt setting cannot silently fall back to its default.
KEYS = {
    "": {"dem", "bounds", "output", "html_maps", "depth", "downsample",
         "critical_level", "critical_level_max", "region"},
    "scenario": {"tide_zh", "surge", "slr", "datum_offset", "level_zh", "level_source",
                 "tide_source", "surge_source", "slr_reference", "level_point"},
    "baseline": {"tide_zh", "surge", "slr", "water_mask", "water_mask_is_land",
                 "level_point"},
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

    A level that varies along the coast is given as level points
    (`[[scenario.level_point]]`, and the same for the baseline). Then `tide_zh`
    (or `baseline_tide_zh`) is the level of the reference point, surge and rise
    are 0, and `level_points` holds the points from south to north, each with
    its own source.

    `region` holds what depends on the country; see `load_region`.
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
    level_points: tuple | None = None
    baseline_points: tuple | None = None
    region: Region = PORTUGAL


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

    named = top.get("region", "portugal")
    region = load_region(named if named == "portugal" else path.parent / named)
    try:
        region.check(bounds)
        for key, table in (("buildings", "damage"), ("census", "census"),
                           ("landuse", "landuse")):
            if key in exposure:
                region.require(table)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from None

    tide = baseline.get("tide_zh")
    mask = baseline.get("water_mask")
    scenario = tables["scenario"]
    parts = [k for k in ("tide_zh", "surge", "slr") if k in scenario]
    level = scenario.get("level_zh")
    for key, value in scenario.items():
        if key in SOURCE_KEYS and not isinstance(value, str):
            raise ValueError(f"{path}: scenario.{key} must be text")

    baseline_points = None
    if "level_point" in baseline:
        clash = sorted({"tide_zh", "surge", "slr", "water_mask"} & set(baseline))
        if clash:
            raise ValueError(f"{path}: give either baseline.level_point or "
                             + ", ".join(clash) + ", not both")
        baseline_points = tuple(check_points(baseline["level_point"],
                                             f"{path}: [baseline]"))
        tide = reference_level(baseline_points)
    points = None
    if "level_point" in scenario:
        clash = sorted(set(scenario) - {"level_point", "datum_offset"})
        if clash:
            raise ValueError(f"{path}: with scenario.level_point, the level and "
                             "its source are given by the points; remove "
                             + ", ".join(clash))
        points = tuple(check_points(scenario["level_point"], f"{path}: [scenario]"))
        if tide is None:
            raise ValueError(f"{path}: with scenario.level_point, baseline.tide_zh "
                             "or baseline.level_point is required")
        tide_zh, surge, slr = reference_level(points), 0.0, 0.0
    elif level is not None:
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
    baseline_surge = 0.0 if baseline_points else float(baseline.get("surge", 0.0))
    baseline_slr = 0.0 if baseline_points else float(baseline.get("slr", 0.0))
    if points or baseline_points:
        check_scenario_above_baseline(
            list(points or []), tide_zh + surge + slr, list(baseline_points or []),
            (tide_zh if tide is None else tide) + baseline_surge + baseline_slr)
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
        baseline_surge=baseline_surge,
        baseline_slr=baseline_slr,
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
        level_points=points,
        baseline_points=baseline_points,
        region=region,
    )
