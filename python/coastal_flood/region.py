"""
Region files: what the model needs to know about a country.

Datum names, damage values and prices, the fields of the census and land-use
layers, the names of the municipalities and the wording of the report are data,
in a TOML file. portugal.toml is the one that comes with the package, and the
default; a scenario names another with `region = "FILE"`.

The Julia package reads the same files by the same rules.
"""

import csv
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

#: Classes with a damage curve and a maximum damage.
DAMAGE_CLASSES = ("residential", "commercial", "industrial")

#: Languages the report's template is written in.
REPORT_LANGUAGES = ("pt", "en")

# The keys of each table, and which of them must be there if the table is.
KEYS = {
    "": ({"name", "bounds"}, {"terrain"}),
    "datum": ({"chart", "dem", "dem_name"}, {"offset"}),
    "damage": ({"source", "value_year", "price_year", "depths_m", "max_eur_m2",
                "curves"}, {"price_index", "price_source"}),
    "census": ({"name", "source", "id", "buildings", "residents", "residents_65"},
               set()),
    "municipalities": ({"names", "code_length"}, set()),
    "landuse": ({"name", "tag", "field", "classes"}, {"uninhabited"}),
    "report": ({"languages"}, set(REPORT_LANGUAGES)),
}
REPORT_KEYS = {"terrain", "census", "census_unit", "damage", "price_index", "lagoon",
               "note"}


@dataclass(frozen=True)
class Damage:
    """Damage curves and maximum damage, in euros per m2 of footprint."""

    source: str
    price_source: str | None
    value_year: int
    price_year: int
    price_factor: float
    depths_m: tuple
    max_eur_m2: dict
    curves: dict


@dataclass(frozen=True)
class Census:
    """The census layer: its name, credit and fields."""

    name: str
    source: str
    fields: tuple


@dataclass(frozen=True)
class Landuse:
    """The land-use layer: the field of its codes, and what they say."""

    name: str
    tag: str
    field: str
    classes: tuple
    uninhabited: tuple


@dataclass(frozen=True)
class Region:
    """
    A country or region, as `load_region` reads it.

    `damage`, `census`, `landuse` and `municipalities` (names by code) are None
    when the file has no such table; what needs them then raises an error.
    """

    name: str
    bounds: tuple
    terrain: str | None
    chart_datum: str
    dem_datum: str
    dem_datum_name: str
    datum_offset: float | None
    damage: Damage | None = None
    census: Census | None = None
    landuse: Landuse | None = None
    municipalities: dict | None = None
    code_length: int = 0
    languages: tuple = ("en",)
    text: dict = field(default_factory=dict)

    def require(self, name):
        """The table `name` of the region, or an error if it has none."""
        value = getattr(self, name)
        if value is None:
            raise ValueError(f"the region file of {self.name} has no [{name}] table")
        return value

    def check(self, bounds):
        """Raise unless the middle of `bounds` is in the region."""
        lon, lat = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
        west, south, east, north = self.bounds
        if not (west <= lon <= east and south <= lat <= north):
            raise ValueError(
                f"{lon:.3f}, {lat:.3f} is outside {self.name}, whose datum, prices "
                "and census would be used; give the region file of the place")

    def offset(self, given=None):
        """`given`, or the region's chart datum to terrain datum, in metres."""
        value = self.datum_offset if given is None else given
        if value is None:
            raise ValueError(f"the region file of {self.name} has no datum.offset: "
                             "give datum_offset")
        return value


def load_region(path):
    """
    Read a region file into a `Region`.

    Parameters
    ----------
    path : str or Path
        A TOML file, or "portugal" for the one in the package.
    """
    path = (Path(__file__).with_name("portugal.toml") if path == "portugal"
            else Path(path))
    if not path.is_file():
        raise FileNotFoundError(f"region file not found: {path}")
    with open(path, "rb") as f:
        data = tomllib.load(f)
    tables = {name: data.pop(name) for name in KEYS if name and name in data}
    tables[""] = data

    def fail(message):
        raise ValueError(f"{path}: {message}")

    if "datum" not in tables:
        fail("missing table [datum]")
    for name, table in tables.items():
        needed, optional = KEYS[name]
        where = f"[{name}]" if name else "the top level"
        unknown = sorted(set(table) - needed - optional)
        if unknown:
            fail(f"unknown setting(s) in {where}: {', '.join(unknown)}")
        missing = sorted(needed - set(table))
        if missing:
            fail(f"missing setting(s) in {where}: {', '.join(missing)}")

    bounds = tuple(float(v) for v in data["bounds"])
    if len(bounds) != 4 or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        fail("bounds must be [min_lon, min_lat, max_lon, max_lat]")
    datum = tables["datum"]
    for key in ("chart", "dem"):
        # They become part of the names of GeoTIFF tags.
        if not re.fullmatch("[A-Z0-9_]+", datum[key]):
            fail(f"datum.{key} must be an abbreviation of capitals and digits")

    names, code_length = None, 0
    if "municipalities" in tables:
        table = tables["municipalities"]
        code_length = int(table["code_length"])
        if code_length < 1:
            fail("municipalities.code_length must be at least 1")
        with open(path.parent / table["names"], newline="", encoding="utf-8") as f:
            names = {row["code"]: row["name"] for row in csv.DictReader(f)}

    report = tables.get("report", {"languages": ["en"]})
    languages = tuple(report["languages"])
    if not languages or not set(languages) <= set(REPORT_LANGUAGES):
        fail("report.languages must be one or more of " + ", ".join(REPORT_LANGUAGES))
    text = {k: dict(report[k]) for k in REPORT_LANGUAGES if k in report}
    for language, words in text.items():
        unknown = sorted(set(words) - REPORT_KEYS)
        if unknown:
            fail(f"unknown setting(s) in [report.{language}]: {', '.join(unknown)}")

    offset = datum.get("offset")
    return Region(
        name=data["name"],
        bounds=bounds,
        terrain=data.get("terrain"),
        chart_datum=datum["chart"],
        dem_datum=datum["dem"],
        dem_datum_name=datum["dem_name"],
        datum_offset=None if offset is None else float(offset),
        damage=_damage(tables["damage"], fail) if "damage" in tables else None,
        census=_census(tables["census"]) if "census" in tables else None,
        landuse=_landuse(tables["landuse"], fail) if "landuse" in tables else None,
        municipalities=names,
        code_length=code_length,
        languages=languages,
        text=text,
    )


def _damage(table, fail):
    depths = tuple(float(d) for d in table["depths_m"])
    if len(depths) < 2 or depths[0] != 0 or any(
            a >= b for a, b in zip(depths, depths[1:])):
        fail("damage.depths_m must rise from 0")
    for key in ("max_eur_m2", "curves"):
        if set(table[key]) != set(DAMAGE_CLASSES):
            fail(f"damage.{key} must have exactly " + ", ".join(DAMAGE_CLASSES))
    curves = {name: tuple(float(v) for v in table["curves"][name])
              for name in DAMAGE_CLASSES}
    for name, curve in curves.items():
        if len(curve) != len(depths) or not all(0 <= v <= 1 for v in curve):
            fail(f"damage.curves.{name} must have a share from 0 to 1 for each depth")

    # Without an index the values are used as they are, so the years must agree.
    index = table.get("price_index")
    if index is None:
        if table["value_year"] != table["price_year"]:
            fail("damage.price_index is needed to go from value_year to price_year")
        factor = 1.0
    else:
        if len(index) != 2 or not all(v > 0 for v in index):
            fail("damage.price_index must be "
                 "[index in value_year, index in price_year]")
        if "price_source" not in table:
            fail("damage.price_index needs damage.price_source")
        factor = float(index[1]) / float(index[0])
    return Damage(table["source"], table.get("price_source"), int(table["value_year"]),
                  int(table["price_year"]), factor, depths,
                  {name: float(table["max_eur_m2"][name]) for name in DAMAGE_CLASSES},
                  curves)


def _census(table):
    return Census(table["name"], table["source"], tuple(
        table[key] for key in ("id", "buildings", "residents", "residents_65")))


def _landuse(table, fail):
    classes = tuple((str(prefix), name) for prefix, name in table["classes"])
    wrong = sorted({name for _, name in classes} - {*DAMAGE_CLASSES, "none"})
    if wrong:
        fail(f"unknown class(es) in landuse.classes: {', '.join(wrong)}")
    return Landuse(table["name"], table["tag"], table["field"], classes,
                   tuple(table.get("uninhabited", ())))


def region_page_data(region):
    """What the HTML pages need of a region, as plain data."""
    return {
        "name": region.name, "terrain": region.terrain,
        "chart_datum": region.chart_datum, "dem_datum_name": region.dem_datum_name,
        "damage_source": region.damage.source if region.damage else None,
        "price_source": region.damage.price_source if region.damage else None,
        "census_source": region.census.source if region.census else None,
        "languages": list(region.languages), "text": region.text,
    }


#: The region of a scenario that names none.
PORTUGAL = load_region("portugal")
