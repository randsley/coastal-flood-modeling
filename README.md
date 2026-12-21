# Coastal Flood Simulation System

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Julia](https://img.shields.io/badge/Julia-1.10+-purple.svg)](https://julialang.org/)
[![Python](https://img.shields.io/badge/Python-3.12+-blue.svg)](https://www.python.org/)
[![GitHub Stars](https://img.shields.io/github/stars/randsley/coastal-flood-modeling?style=social)](https://github.com/randsley/coastal-flood-modeling/stargazers)
[![GitHub Issues](https://img.shields.io/github/issues/randsley/coastal-flood-modeling)](https://github.com/randsley/coastal-flood-modeling/issues)
[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.18186744-blue)](https://doi.org/10.5281/zenodo.18186744)

High-resolution coastal flood modeling for Portuguese coastal zones using 50cm Digital Elevation Models (DEMs) from DGT (Direção-Geral do Território).

---

## Table of Contents
- [Overview](#overview)
- [Key Features](#key-features)
- [Parity Between Python and Julia](#parity-between-python-and-julia)
- [Quick Start](#quick-start)
- [Installation](#installation)
- [Data Setup](#data-setup)
- [Usage](#usage)
- [Vertical Datum & Area Calculation](#vertical-datum--area-calculation)
- [Algorithm Details](#algorithm-details)
- [Baseline water, and what "flooded area" means](#baseline-water-and-what-flooded-area-means)
- [Flood depth](#flood-depth)
- [Output Files](#output-files)
- [Example Results](#example-results)
- [Repository Layout](#repository-layout)
- [Performance Tips](#performance-tips)
- [Troubleshooting](#troubleshooting)
- [Tiling Guide](#tiling-guide)
- [Citation](#citation)
- [License](#license)
- [Contact](#contact)
- [Acknowledgments](#acknowledgments)
- [Contributing](#contributing)

## Overview

This system implements **connected morphological flooding algorithms** to simulate coastal inundation under various sea level scenarios. Unlike simple "bathtub" models, it follows the water from the sea to ensure only **hydrologically-connected** areas are identified as flooded.

The headline figure is **newly inundated land**: the scenario extent minus the water that is already there today. The DGT DEM covers the sea surface as well as the land, so an unsubtracted extent counts the Atlantic and the Ria de Aveiro as "flooded" and overstates the land at risk, more than threefold for Caminha→Aveiro.

### Key Features

- **High Resolution**: 50cm DEM resolution for detailed flood mapping
- **Hydrologically Connected**: Isolated depressions below the water level stay dry
- **Net vs. gross**: a present-day baseline water mask separates new inundation from existing water, and both figures are reported
- **Flood depth**: how deep the water stands on newly inundated land, as a raster and in four hazard bands
- **Large Area Support**: Tiled processing for regions >150 km coastline, with each pixel counted exactly once
- **Multiple Outputs**: Classified GeoTIFF for GIS analysis, interactive HTML maps for visualization
- **Dual Implementation**: Python and Julia versions, reading the same pixels through the same GDAL calls
- **Tested**: synthetic-DEM test suites in both languages, and a check that their outputs are identical, on every change

---

## Parity Between Python and Julia

The Python package `coastal_flood` and the Julia package `CoastalFlood` have the same functions and read the same scenario files:
- Identical flood algorithms, baseline definition, tiling and outputs (GeoTIFF, HTML maps, statistics)
- Both read the DEM through the same windowed, decimated GDAL call, so they see exactly the same pixels; the two differ only in array layout (Python is row-major `(lat, lon)`, Julia is `(lon, lat)`)
- Continuous integration runs both on the same DEMs (`parity/`) and requires identical pixels, georeferencing and areas
- Python also has the data-preparation commands; Julia also has `plot_results`, for use with Makie
- Choose either language based on your workflow or performance needs

## Quick Start

A run is described by a scenario file, which both languages read. Two examples are in `scenarios/`: `espinho.toml`, a single region at 50 cm, and `caminha_aveiro.toml`, about 150 km of coast in tiles. Once the [input VRT](#data-setup) is in place:

**Python** (with [uv](https://docs.astral.sh/uv/), which installs everything needed on first use):
```bash
uv run coastal-flood run --config scenarios/espinho.toml
```

**Julia:**
```bash
julia --project=. -e 'using Pkg; Pkg.instantiate()'   # first time only
julia --project=. bin/coastal_flood.jl run --config scenarios/espinho.toml
```

A single region writes `flood.tif` and `flood.html`. For a region longer than about 50 km, use a scenario with a `[tiles]` table. It then:
- Divides the region into manageable tiles (~16.5 km cores)
- Follows the water across tile borders, so they only admit water where water really reaches
- Processes each tile with 500 m of overlap for flood connectivity, then crops it to its non-overlapping core
- Writes `tile_NNN.tif` and `tile_NNN.html` per tile, and `tile_index.html` showing the grid
- Reports regional totals with every pixel counted once
- Writes `merged.vrt`, the whole region as one layer for QGIS

`--output DIR` overrides the output directory named in the file, for example to keep the two languages' results apart.

The Caminha→Aveiro scenario runs at `downsample=4` (~2 m), because the 50 cm VRT over this region is 3.5 × 10¹⁰ pixels.

## Installation

**Python 3.12 or later.** `uv run` and `uv sync` create an isolated environment in `.venv/`. Without uv, use `python -m pip install .` in an environment of your own.

**Julia 1.10 or later.** `Pkg.instantiate()`, as above, installs the dependencies. For `plot_results`, also load a Makie backend such as GLMakie.

A GeoPackage or shapefile water-mask polygon additionally needs `geopandas` or `fiona` in Python; GeoJSON needs nothing extra.

### Data Setup

**Note**: DEM data files are not included in this repository due to size constraints.

1. **Download the DEM tiles** from DGT's [Centro de Dados](https://cdd.dgterritorio.gov.pt/), collection `MDT-50cm`. Searching is open, but downloading needs a free account. The website handles small areas; for larger ones, the community tool [dgtcd_downer](https://github.com/qgispt/dgtcd_downer) (not affiliated with DGT or this project) downloads every tile in a bounding box:
   ```bash
   curl -LO https://raw.githubusercontent.com/qgispt/dgtcd_downer/main/dgtcd_downer.py
   uv run --no-project --with requests python dgtcd_downer.py \
     --bbox "-8.70 40.95 -8.60 41.03" --username YOUR_EMAIL \
     -c MDT-50cm --output-dir DEM
   ```
   It asks for the password, and skips files it already has, so an interrupted download can be resumed. The bounding box is the scenario's `bounds`. In December 2026 the Espinho scenario needed 53 tiles (0.8 GB). Caminha→Aveiro used 2,906 tiles (48.0 GB) from five boxes, since the wider limits only matter around the Ria de Aveiro and the Minho: `"-8.90 40.55 -8.60 41.87"`, `"-8.61 40.62 -8.50 40.80"`, `"-8.82 40.45 -8.64 40.56"`, `"-8.61 40.50 -8.42 40.63"` and `"-8.90 41.86 -8.60 42.05"`.

   DGT revises tiles, and the tool keeps the old file next to the new one. Delete superseded versions (`_v01`, `_v02`, ...) before building the mosaic, and note the download date with your results.

2. **Build VRT files**:
   ```bash
   uv run --with "gdal==$(gdal-config --version)" coastal-flood build-vrt DEM/MDT-50cm
   ```
   This needs an installed GDAL library, because its Python bindings are built against it.
   This creates:
   - `portugal_coast_mosaic.vrt` - Native projection
   - `portugal_coast_wgs84.vrt` - WGS84 for web visualization

## Usage

### Scenario Files

`scenarios/espinho.toml` documents every setting. Relative paths are relative to the file, and a misspelt setting is an error. Copy it to describe your own region; `datum_offset` in particular depends on the place.

### Basic Simulation

The functions behind the command can also be called directly:

```julia
using CoastalFlood

# Define region and scenario
bounds = (-8.70, 40.95, -8.60, 41.03)  # (min_lon, min_lat, max_lon, max_lat)
tide_zh = 3.8    # Highest Astronomical Tide (m, relative to ZH)
surge = 0.6      # Storm surge (m)
slr = 1.13       # Sea level rise (m)

# Run simulation. The baseline defaults to today's HAT with no surge and no
# SLR; pass baseline_tide_zh to change it.
mask, geotransform, metadata = run_simulation_on_vrt(
    "portugal_coast_wgs84.vrt",
    tide_zh, surge, slr, bounds
)

metadata["flooded_area_new_km2"]     # headline: land dry today that floods
metadata["baseline_area_km2"]        # water that is already there
metadata["flooded_area_gross_km2"]   # new + baseline

# Save outputs (0 = dry, 1 = newly inundated land, 2 = baseline water)
save_flood_geotiff(mask, geotransform, metadata, "flood_output.tif")
save_html_map(mask, metadata, "flood_map.html")

# With return_depth=true the depth comes back too, and the map is coloured by
# hazard band
mask, depth, geotransform, metadata = run_simulation_on_vrt(
    "portugal_coast_wgs84.vrt", tide_zh, surge, slr, bounds; return_depth=true)
metadata["depth_band_km2"]           # area in each band, shallowest first
save_depth_geotiff(depth, geotransform, metadata, "depth.tif")
save_html_map(mask, metadata, "flood_map.html"; depth=depth)
```

The Python equivalent is the same call with keyword syntax:

```python
from coastal_flood import run_simulation_on_vrt, save_flood_geotiff, save_html_map

flood_mask, transform, metadata = run_simulation_on_vrt(
    "portugal_coast_wgs84.vrt", 3.8, 0.6, 1.13,
    (-8.70, 40.95, -8.60, 41.03),
)
print(metadata["flooded_area_new_km2"])
save_flood_geotiff(flood_mask, transform, metadata, "flood_output.tif")
save_html_map(flood_mask, metadata, "flood_map.html")
```

### Choosing the baseline

The baseline is a parameter, not a constant:

```julia
# Mean high water instead of HAT
run_simulation_on_vrt(vrt, 3.8, 0.6, 1.13, bounds; baseline_tide_zh=3.2)

# Or supply a land/water polygon instead. Entirely optional - no polygon is
# required, and without one the baseline comes from the DEM.
run_simulation_on_vrt(vrt, 3.8, 0.6, 1.13, bounds;
                      water_mask_path="water_bodies.gpkg")

# If the polygon delineates land rather than water:
run_simulation_on_vrt(vrt, 3.8, 0.6, 1.13, bounds;
                      water_mask_path="land.geojson", water_polygon_is_land=true)
```

GeoJSON works out of the box in both languages. GeoPackage and shapefile work in Julia through ArchGDAL; in Python they need one of `geopandas`, `fiona` or `osgeo` (the error message says so and suggests converting to GeoJSON).

### Tiled Processing for Large Regions

```julia
using CoastalFlood

# Define large region
bounds = (-8.90, 40.45, -8.42, 42.03)  # Caminha to Aveiro

# Each tile carries a padded `bounds` (computed on) and a `core` (counted on)
tiles = create_tiles(bounds, 0.15, overlap=0.005)

# Process all tiles. `downsample=4` reads a ~2 m grid from the 50 cm VRT,
# which is what makes a 150 km region fit in RAM.
results, totals = process_tiles(
    "portugal_coast_wgs84.vrt",
    tiles,
    3.8,   # HAT
    0.6,   # 50-year surge
    1.13;  # 2100 SLR
    output_dir="tiles_output_julia",
    downsample=4,
)

totals["new_km2"]        # regional total, each pixel counted once
totals["naive_new_km2"]  # what summing the padded tiles would have given
```

Use `totals`. Do not sum the per-tile figures of the padded extents: with a 500 m overlap on each interior side, neighbouring tiles share a 1 km strip and every such strip would be counted twice.

## Vertical Datum & Area Calculation

> **⚠️ Critical Domain Knowledge**
>
> - **Vertical Datum:** DGT DEMs use Cascais 1938 datum (NMM - Mean Sea Level); tidal data uses Hydrographic Zero (ZH).
> - **DATUM_OFFSET:** 2.00m for Viana/Aveiro coastal zone.
> - **Formula:**
>   ```
>   flood_threshold    = (tide_zh + surge + slr) - DATUM_OFFSET
>   baseline_threshold = baseline_tide_zh        - DATUM_OFFSET
>   ```
> - **Area Calculation:** All areas are reported in real-world units (m², km²), not degrees. Longitude conversion is latitude-dependent.
> - **Net, not gross:** the headline area is `scenario AND NOT baseline`. The gross extent includes the sea.

See [TILING_GUIDE.md](TILING_GUIDE.md) for more on tiling and datum handling.

## Algorithm Details

### Connected Morphological Flooding

1. **Sources**: water enters at the edge of the window, and where low ground meets the outside of the DEM coverage
2. **Spreading**: from there it reaches every pixel below the threshold that is connected through other such pixels, including across corners
3. **Result**: Boolean mask of the connected area below the threshold

The result is the same as that of a thresholded morphological reconstruction by erosion, which earlier versions computed, and takes a fraction of the time. When the window is a tile of a larger region, `border_allowed` restricts which boundary pixels may act as a source — see [Tiling](#tiling-counting-each-pixel-once).

Two such passes, scenario and baseline, are combined into the classified output described next.

### Baseline water, and what "flooded area" means

The flooding above answers "what is below the water level and connected to the sea". Applied to a DGT DEM that includes the water surface, the answer contains the Atlantic and the Ria de Aveiro, which are not land at risk. So two passes are run over the same DEM:

| Pass | Threshold (NMM) | Meaning |
|------|-----------------|---------|
| scenario | `(tide_zh + surge + slr) - DATUM_OFFSET` | everything the scenario water reaches |
| baseline | `baseline_tide_zh - DATUM_OFFSET` | water already present at today's highest astronomical tide, no surge, no SLR |

and the output is classified:

```
newly inundated land = scenario AND NOT baseline     <- the headline figure
baseline water       = baseline
gross                = newly inundated land + baseline water
```

`baseline_tide_zh` defaults to `tide_zh` (today's HAT) and is a parameter. A land/water polygon can be supplied with `water_mask_path` instead, but none is required.

Reported as `flooded_area_new_km2`, `baseline_area_km2` and `flooded_area_gross_km2`. **The gross figure is not land at risk** and should not be quoted as such.

### Flood depth

On newly inundated land the depth is the scenario water level minus the ground:

```
depth = flood_threshold - DEM        (metres, newly inundated land only)
```

It is written to `depth.tif` (float32, NaN elsewhere) and summarised in four hazard bands, each including its upper limit:

| Band | Depth |
|------|-------|
| 1 | 0–0.3 m |
| 2 | 0.3–1 m |
| 3 | 1–2 m |
| 4 | more than 2 m |

The figures are `depth_band_km2` and `depth_band_pixels` (one entry per band), `depth_mean_m` and `depth_max_m`, all over newly inundated land.

- **It is an upper bound.** The sea is assumed to hold its peak level for as long as it takes to fill every connected low area. A real storm surge lasts hours, and water takes time to spread inland, so real depths, especially far from the sea, are lower. Treat the bands as the worst case for this water level, not a forecast.
- **Baseline water has no depth.** The DGT survey measured the water surface of the sea and the Ria, not the bed, so `flood_threshold - DEM` there would not be the water depth. Those pixels are NaN in `depth.tif` and are left out of every depth figure, so they cannot inflate the land figures. Over them the water simply rises by the scenario's increase above the baseline, `flood_threshold - baseline_threshold`.
- **The maximum depends on resolution.** Decimation skips most of the deepest pixels, which are often small pits, so `depth_max_m` falls as the grid coarsens. The band areas are much more stable.
- **Any depth source.** `depth_statistics`, `save_depth_geotiff` and `save_html_map` take depth as a plain array, so a time-dependent flood model can replace `static_depth` later without changing them.

Set `depth = false` in a scenario file to skip the depth outputs.

### Buildings and damage

With an `[exposure]` table, a run also assesses every building on the depth raster:

```toml
[exposure]
buildings = "espinho_buildings.gpkg"   # polygons in the DEM's CRS (EPSG:4326)
# layer = "multipolygons"              # optional; the default for .osm.pbf
landuse = "espinho_cos2025.gpkg"       # optional: DGT COS, also in EPSG:4326
census = "espinho_bgri.gpkg"           # optional: INE BGRI 2021, also in EPSG:4326
```

The buildings are normally OpenStreetMap footprints (ODbL, © OpenStreetMap contributors). GDAL reads a whole `.osm.pbf` before filtering it, so cut an extract for the region first:

```bash
ogr2ogr -spat -8.70 40.95 -8.60 41.03 -where "building IS NOT NULL" \
    espinho_buildings.gpkg portugal-latest.osm.pbf multipolygons
```

- **Pixels.** A building takes the depth pixels whose centres fall inside it; one too small to contain a centre takes the pixel under it. It is *affected* if any of them is wet. Baseline water has no depth, so a building standing in it is not counted.
- **Class.** From the OSM `building` tag (house, apartments → residential; retail, school, church → commercial; warehouse, shed → industrial; roof, ruins → counted but not damaged), else from `shop`, `office`, `tourism` or `amenity` (commercial) or `craft` or `man_made` (industrial). If no tag decides, as for a plain `building=yes`, the class comes from the land use where the building stands (below), and failing that is residential, as most buildings in Portugal are. `class_source` records the tag, the land-use code (`cos:1.2.1.2`) or `default`.
- **Land use.** With `landuse` set, from DGT's *Carta de Uso e Ocupação do Solo* (COS, series 2): residential areas (1.1) → residential; commerce, tourism and public facilities (1.2.1.2, 1.2.2, 1.3) → commercial; industry, farm installations, utilities, ports, airports and quarries (1.2.1.1, 1.2.3, 1.4, 1.5.2, 1.5.3, 1.6) → industrial. Roads, green space, farmland and forest say little about a building and change nothing. An untagged building in wetland or water (8, 9) is not counted as a dwelling.
- **Damage.** The JRC European depth–damage curve of the class gives the share of the maximum damage at each pixel's depth (0 where dry); the building's damage is the mean share × footprint area × the JRC maximum damage for Portugal (structure plus contents): 617.68 €/m² residential, 870.86 commercial and 720.11 industrial, in 2010 euros ([Huizinga et al. 2017](https://doi.org/10.2760/16510)). These are brought to **2025 prices** with INE's construction cost index for new housing (ICCHN, via Eurostat `sts_copi_a`: 81.0 in 2010, 125.2 in 2025, a factor of 1.546).
- **An upper bound, and an estimate.** The depth is static, and the JRC values are national averages from construction costs; the figures compare scenarios and places, they do not price a particular building.

Outputs are `buildings.gpkg` (affected buildings, with `class`, `footprint_m2`, `flooded_share`, `depth_max_m`, `depth_mean_m`, `damage_fraction` and `damage_eur`; the sources are in the layer metadata) and `buildings_by_class.csv`.

The COS 2025 GeoPackage (876 MB, CC BY 4.0, "Fonte: Direção-Geral do Território (DGT)") is a public download; cut and reproject the region:

```bash
curl -O https://geo2.dgterritorio.gov.pt/cos/S2/COS2025/COS2025v1-S2-gpkg.zip
unzip COS2025v1-S2-gpkg.zip
ogr2ogr -t_srs EPSG:4326 -spat -8.70 40.95 -8.60 41.03 -spat_srs EPSG:4326 \
    -nln cos -nlt MULTIPOLYGON espinho_cos2025.gpkg cos2025v1.gpkg cos2025v1
```

### Residents, by census section

With `census` set, the run also totals the buildings per census subsection of INE's BGRI 2021 (Censos 2021, CC BY 4.0) and writes `sections.csv`. INE offers one GeoPackage per municipality at [mapas.ine.pt](https://mapas.ine.pt/), in the national projection; reproject and join those the region touches:

```bash
for code in 0107 0109 0115 1317; do   # Espinho, Santa Maria da Feira, Ovar, Gaia
    curl -O https://mapas.ine.pt/download/filesGPG/2021/municipios/BGRI2021_$code.zip
    unzip BGRI2021_$code.zip '*.gpkg'
    ogr2ogr -append -t_srs EPSG:4326 -spat -8.70 40.95 -8.60 41.03 \
        -spat_srs EPSG:4326 -nln bgri -nlt MULTIPOLYGON \
        espinho_bgri.gpkg BGRI2021_$code.gpkg
done
```

- **Residents are an estimate.** The census does not say which building people live in, so a section's residents are shared among its dwellings (residential buildings other than garages, and other than untagged ones in wetland or water) by footprint area, whatever their height. Those of every affected dwelling count, even if only a corner is wet.
- **Unmapped buildings are not counted.** OpenStreetMap is incomplete. The run prints how many buildings it has against the census count, over the sections wholly inside the raster, and how many residents live in sections without a mapped dwelling; `sections.csv` has both counts per section. OSM may draw a terrace as one building, or count sheds the census leaves out, so the ratio is a guide.
- **Edges.** `whole` is 0 for a section the raster's edge cuts, some of whose buildings may be missing.

### Access, isolation and critical sites

An `[access]` table, which needs an `[exposure]` table, works out who can no longer be reached by road:

```toml
[access]
network = "ca_network.gpkg"      # roads and critical sites
# sites = "sites.csv"            # optional: your own list, instead of OSM's
# emergency_depth = 0.5          # deepest water an emergency vehicle can cross, m
# car_depth = 0.3                # and a car
# detour = 2000                  # extra distance that makes a long detour, m
```

One command extracts the network from an [OpenStreetMap extract](https://download.geofabrik.de/europe/portugal.html), and both languages read the result. Take in more than the flood map, since detours and the nearest fire station may lie outside it:

```bash
uv run coastal-flood build-network portugal-latest.osm.pbf \
    --bounds -9.0 40.4 -8.3 42.0 --output ca_network.gpkg
```

- **Roads** are those open to motor vehicles, without tracks and pedestrian streets. One-way streets are respected. A stretch of at most 50 m closes to a vehicle when the depth anywhere along it exceeds the vehicle's limit. Bridges and tunnels never close themselves, since the DEM shows the ground and not the road, but the roads leading to them can.
- **Depth limits** are the still-water limits for a small passenger car (0.3 m) and a large 4WD (0.5 m) in Smith, Modra, Tucker & Cox (2017), *Vehicle Stability Testing for Flood Flows*, [WRL Technical Report 2017/07](https://www.unsw.edu.au/content/dam/pdfs/engineering/civil-environmental/water-research-laboratory/publications/WRL-TR2017-07-Vehicle-Stability-Testing-for-Flood-Flows.pdf), Table ES-1. Moving water makes lower depths dangerous.
- **Access** is the shortest route from any fire or ambulance station to the road vertex nearest to the building, compared with the route on dry roads: `reachable`, `detour` (over 2 km longer), `cut_off`, or `unknown` (no road within 250 m, or no route even when dry). A flooded station sends no vehicles.
- **Sites** are schools, kindergartens, hospitals, health centres, care homes, and fire and ambulance stations. Each is `flooded` (its building, or failing that its position, has any depth), `cut_off` from emergency vehicles, or `operational`.
- **Your own sites** go in a CSV with the columns `name`, `category`, `lon`, `lat` and optionally `site_id`. The categories are `school`, `kindergarten`, `hospital`, `health_centre`, `care_home`, `fire_station` and `ambulance_station`. The list replaces OSM's, so it must include the stations.

OSM does not say which fire stations are private brigades (factories, the airport), so these count as stations too. The roads are © OpenStreetMap contributors, ODbL.

### Tiling: counting each pixel once

Two things go wrong if a region is simply chopped into tiles:

1. **Overlap double counting.** Tiles are padded by `overlap` on each interior side so flooding can cross their boundaries, which means neighbours share a strip twice the overlap wide. Each tile is therefore cropped to its non-overlapping `core` before anything is saved or counted. Cores partition the region exactly, so the total is exact.
2. **False seeding from tile edges.** A tile's border is an artefact of tiling, not coastline. Seeding water from all of it floods every closed basin the border happens to cut through — around Aveiro, salt pans and drainage basins. Before the tiles are processed, the low ground of every tile is therefore split into connected pieces, at the resolution of the run, and pieces of different tiles that share a pixel are joined. A tile's border then only admits water where its piece is joined to the sea, whichever tiles the water crosses on the way.

A tiled run thus reproduces a single-pass run pixel for pixel; this is asserted by the test suites. It reads every tile twice, but holds only one in memory at a time.

### Resolution

`downsample=n` reads every n-th pixel through GDAL's nearest-neighbour decimation, exactly the same call in both languages. The full Caminha→Aveiro region is 3.5 × 10¹⁰ pixels at 50 cm, which does not fit in memory, so it is run at `downsample=4` (~2 m). Single regions such as Espinho run at native 50 cm. Resolution affects the figures: finer grids resolve narrow channels and small low-lying parcels, so the net area is not resolution-independent — always quote the resolution with the number.

### Area Calculation

Areas are calculated in **real-world units** (m² and km²), not degrees:

At Portugal's latitude (~40-41°N):
- **1° latitude** ≈ 111,320 m (constant)
- **1° longitude** ≈ 111,320 × cos(latitude) m (varies with latitude)

The system automatically converts pixel dimensions from degrees to meters for accurate area reporting.

## Output Files

### GeoTIFF Files
- **`flood.tif`**: single-band classified raster — `0` = dry land, `1` = newly inundated land, `2` = baseline water. NoData is `255`.
- **`depth.tif`**: single-band float32 depth in metres over newly inundated land; NoData (NaN) elsewhere, baseline water included.
- **Projection**: WGS84 (EPSG:4326)
- **Tags**: thresholds and areas, and in `depth.tif` the mean and maximum depth and the area of each band (`AREA_KM2_BAND_1` to `_4`)
- **Tiled runs**: `tile_NNN.tif` and `tile_NNN_depth.tif` per tile
- **Use**: Professional GIS analysis in QGIS/ArcGIS

### Interactive HTML Maps
- **Features**:
  - Pixel-accurate flood overlay: newly inundated land coloured by hazard band, from yellow (0–0.3 m) to dark red (more than 2 m), and blue for present-day water
  - OpenStreetMap/Satellite basemap
  - Interactive zoom/pan
  - Layer control
  - Statistics panel leading with the net figure, with the area of each depth band
- **Technology**: Leaflet.js with embedded PNG overlay
- **Encoding**: written as UTF-8, matching the charset the document declares. (Earlier versions used Python's platform default, which on Windows is cp1252 and turned `km²` into `km�`.)
- **Use**: Presentations, web sharing, quick visualization

### Buildings
- **`buildings.gpkg`**: affected buildings (layer `buildings`), one row each, with their depth and damage; see [Buildings and damage](#buildings-and-damage)
- **`buildings_by_class.csv`**: buildings affected, flooded footprint and damage (2025 euros) per class, and in all

- **`sections.csv`**: buildings, estimated affected residents (and those aged 65 or more) and damage per census subsection; join it to the BGRI polygons on `section_id` = `BGRI2021`

### Access

With an `[access]` table:

- `access.gpkg`: layer `buildings`, those reached only by a long detour or not at all, with the access and route lengths by emergency vehicle and by car; and layer `roads`, the flooded stretches, with their depth and `closed_to` (`all`, `car` or `none`).
- `sites.csv`: each critical site's status, depth and access.
- `sections_access.csv` (with a census): per section, the buildings and estimated residents cut off, those aged 65 or more, those cut off in dry homes, and those left with a long detour.

### Impact map

`impact_map.html`, written with an `[exposure]` table unless `html_maps = false`, puts everything on one map for the whole region, tiled or not:

- flood depth in the four hazard bands. Rasters over 40 million pixels are reduced by blocks that show their greatest depth, so flooding looks up to a block wider than it is; use `depth.tif` for measurements;
- the ground today's highest tide already reaches in the model, in blue, so the beach it covers does not look like dry land. It ends offshore where the survey does, and can include fields that sluices or pumps keep dry;
- buildings, coloured by damage, by access for emergency vehicles or by access for cars;
- flooded roads, by which vehicles they are closed to;
- critical sites, with a list of those flooded or cut off.

Click a building, road or site for its figures. The page needs a connection for Leaflet and the basemap; the data are inside the file.

### Scenario report

`report.html`, written alongside the impact map, sums the run up on one A4 page in Portuguese and one in English, for municipalities and civil protection: the area and depth of the flood, damage, residents in flooded homes or out of reach of emergency vehicles, critical sites, and the ten most affected municipalities. It states what the figures leave out. Open it in a browser and print it to get a PDF; it needs no internet connection.

The table of municipalities needs a census layer. Buildings outside every census section are counted under "All others". Municipality names come from OpenStreetMap (ODbL).

### VRT Mosaics
- **Merged tiles**: `merged.vrt` and `merged_depth.vrt`, single virtual datasets from all tiles
- **Efficient**: No data duplication, instant access
- **No overlaps**: tiles are cropped to their cores first, so areas can be counted straight off the mosaic
- **Use**: View entire simulation region in QGIS

## Example Results

![Espinho flood map](docs/images/espinho_flood_map.png)
*The Espinho scenario's `flood.html` at native 50 cm, from a mosaic of the 53
Espinho tiles available in December 2026: **red** is newly inundated land, **blue** is water already there
today. The blue strip ends a few hundred metres offshore, with rounded bulges,
because that is where the survey stops, not where the water does; see
[Rectangular blocks along the coast](#rectangular-blocks-along-the-coast).*

The same run also writes `flood.tif`, a classified GeoTIFF
(`0` dry, `1` newly inundated land, `2` baseline water) for QGIS or ArcGIS.

**Scenario**: HAT (3.8 m ZH) + 50-year surge (0.6 m) + 2100 SLR (1.13 m)
= 5.53 m ZH, i.e. a threshold of **3.53 m NMM** after the 2.00 m datum offset.

**Baseline**: present-day HAT (3.8 m ZH), no surge, no SLR
= a threshold of **1.80 m NMM**.

**Definition used**

```
newly inundated land = (connected below 3.53 m NMM) AND NOT (connected below 1.80 m NMM)
gross                = (connected below 3.53 m NMM)          <- includes the sea
baseline water       = (connected below 1.80 m NMM)
```

Both passes follow the water from the sea, so neither includes closed
depressions. Areas are computed in m²/km² with a
latitude-dependent longitude scale.

| Region | Resolution | Newly inundated land | Baseline water | Gross |
|---|---|---|---|---|
| Espinho `(-8.70, 40.95, -8.60, 41.03)` | 0.38 m × 0.51 m (native 50 cm) | **1.297 km²** | 2.811 km² | 4.108 km² |
| Espinho, same box | 1.54 m × 2.04 m (`downsample=4`) | **1.297 km²** | 2.812 km² | 4.109 km² |
| Caminha→Aveiro `(-8.90, 40.45, -8.42, 42.03)`, 44 tiles | 1.53 m × 2.04 m (`downsample=4`) | **93.315 km²** | 245.403 km² | 338.718 km² |

All rows use the DGT tiles available in December 2026, in one mosaic of the
2,906 Caminha→Aveiro tiles. `build-vrt` sets the mosaic's WGS84 pixel size from
the tiles it is given, so a mosaic of the 53 Espinho tiles alone is slightly
coarser (0.41 m × 0.54 m) and gives 1.296 km², as in the map above. Earlier
figures came from downloads with fewer tiles, so they cannot be compared with
these. Baseline water and gross also depend on how much
open sea the tiles cover, so compare them only between runs on the same tiles.

Python and Julia agree throughout. For Espinho they produce **pixel-identical**
output: the same 381,317,712-pixel raster, the same transform and CRS, and the
same class counts (6,606,489 newly inundated pixels), and bit-identical depth
rasters. The regional run is pixel-identical too, flood classes and depths, on
every one of its 44 tiles.

Espinho is quoted at both resolutions as a sensitivity check: at this scenario
the ~2 m grid reproduces the 50 cm net figure to within 183 m² (1,296,804 m²
against 1,296,621 m², 0.01%), which is why the regional run uses it.

**Depth over newly inundated land** (static, an upper bound; see
[Flood depth](#flood-depth)):

| Region | Resolution | 0–0.3 m | 0.3–1 m | 1–2 m | > 2 m | Mean | Max |
|---|---|---|---|---|---|---|---|
| Espinho | native 50 cm | 0.144 km² | 0.630 km² | 0.492 km² | 0.031 km² | 0.93 m | 3.75 m |
| Espinho | `downsample=4` | 0.144 km² | 0.630 km² | 0.492 km² | 0.031 km² | 0.93 m | 3.25 m |
| Caminha→Aveiro | `downsample=4` | 10.718 km² | 31.442 km² | 44.965 km² | 6.190 km² | 1.11 m | 13.55 m |

The band areas barely change with resolution; the maximum does. The Caminha→Aveiro
maximum is not flooding of land: every depth over 5 m lies in about 1 ha of
dredged harbour basins at the mouth of the Lima, at Viana do Castelo, and near
the Douro mouth, below today's water level but not connected to the sea in the
DEM, so the model counts them as new land. They are too small to change the
band areas.

**How firm the regional figure is.** At about 2 m, a narrow opening in a dyke may
or may not be sampled, and the pixel grid shifts slightly whenever the mosaic is
rebuilt with other tiles. Two basins near Cacia (40.70° N), 1.7 km² together,
came out as existing water on an earlier grid and as newly inundated land on this
one. At 50 cm they are not connected to today's water, so this run has them
right, but differences of 1–2% between runs on different mosaics are to be
expected. Earlier boxes cut the flood short: one that ended at 8.60° W and
40.55° N, near Estarreja, Cacia and Vagos, gave 68.963 km², and one that ended at
41.87° N, across the Coura estuary at Caminha, gave 87.350 km².

**The Minho.** The survey covers a strip of the Spanish bank, so 3.3 km² of the
newly inundated land is in Spain and 90.0 km² in Portugal. The strip is narrow,
and the flood goes on beyond it. The box ends at 42.03° N, below Valença, because
the river surface upstream was surveyed above today's tide level: the model would
count that stretch of river as new land.

**Tiled total, corrected for overlap.** Tiles are padded by 500 m on each
interior side, so neighbours share a strip twice that wide. Summing the padded
tiles gives 104.707 km² net and 371.291 km² gross — an over-count of 12.2% and
9.6% respectively. The figures in the table are computed from tiles cropped to
their non-overlapping cores, so every pixel is counted exactly once.

Twenty-one of the 44 tiles report 0.000 km², not in error: they lie outside the DGT
coverage strip (open Atlantic or inland) or hold only ground the sea does not
reach. See
[Rectangular blocks along the coast](#rectangular-blocks-along-the-coast).

> **Superseded figure.** Earlier releases quoted 363.854 km² for
> Caminha→Aveiro, and 203.108 km² for a combined Espinho–Aveiro box. Those were
> *gross* extents from a single pass with no baseline subtraction, summed over
> overlapping tiles. They counted the Atlantic and the Ria de Aveiro as flooded
> and double-counted the tile overlaps, so they are not land at risk and should
> not be cited. The land-at-risk figure for Caminha→Aveiro under the same
> scenario is **93.315 km²** with the December 2026 tiles, over a larger box;
> 90.0 km² of it is in Portugal.

The net figure can depend on resolution, since a finer grid resolves narrow
channels and small low-lying parcels that a coarser one misses. At Espinho the
difference between 50 cm and 2 m turned out to be negligible, but that is a
result for this site and scenario, not a guarantee. Always quote the resolution
alongside the area.

## Repository Layout

```
.
├── python/
│   ├── coastal_flood/    # Python package
│   └── tests/
├── src/                  # Julia package (CoastalFlood)
├── ext/                  # plot_results, loaded together with Makie
├── test/                 # Julia tests
├── bin/coastal_flood.jl  # Julia command line
├── scenarios/            # Example scenario files
├── parity/               # Check that both languages give identical output
├── pyproject.toml        # Python package metadata
└── Project.toml          # Julia package metadata
```

Run the tests with:

```bash
uv run pytest
julia --project=. -e 'using Pkg; Pkg.test()'
```

DEM directories and all generated rasters, HTML and VRT files are gitignored.

## Performance Tips

### Memory Management
- **Small regions** (<50 km): Load entire region at once
- **Large regions** (>50 km): Use tiled approach
- **Tile size**: 0.15° (~16.5 km) is recommended
- **Overlap**: 500m minimum for hydrological connectivity
- **Resolution**: at 50 cm a 0.15° tile is ~1.1 × 10⁹ pixels and needs well over 10 GB. Use `downsample` to trade resolution for memory: `downsample=4` (~2 m) cuts the pixel count by 16.

Budget at least `pixels × 12 bytes` per window: the DEM and the working arrays of the flooding pass.

### Recommended Tile Sizes
- **Standard**: 0.15° (~16.5 km) - good balance
- **High detail**: 0.10° (~11 km) - more tiles, slower
- **Low RAM**: 0.05° (~5.5 km) - smallest tiles

## Tiling Guide

See [TILING_GUIDE.md](TILING_GUIDE.md) for:
- When and why to use tiling
- Tile size/overlap recommendations
- Memory optimization tips
- Example workflows and troubleshooting

## Troubleshooting

### Memory Errors
Raise `downsample`, or split the region into tiles, or use smaller tiles.

### Missing Data Handling
- DGT DEMs use -9999 or metadata nodata values (the WGS84 VRT built here reports -999)
- Replaced with 9999 (high elevation) to prevent false flooding
- Values < -100m treated as nodata (Portugal has no such elevations)

### Rectangular blocks along the coast

The flooded extent has straight, stair-stepped edges offshore and the occasional rectangular hole. These are **the limit of DEM coverage, not a NoData-handling bug**.

The DGT tiles are 1 km squares and the mosaic covers only a coastal strip, so the data simply stops offshore on the tile grid; individual tiles can also be missing from a download. Outside coverage the VRT returns NoData, which is mapped to 9999 m and therefore never floods — correct behaviour, with an artificial-looking straight edge where the flooded sea meets the uncovered sea.

Run `uv run coastal-flood coverage --config scenarios/caminha_aveiro.toml --mosaic portugal_coast_mosaic.vrt` to print the tile footprint and a breakdown of what the flood perimeter borders on. With the December 2026 tiles, over the Caminha→Aveiro region it reports 2,906 DGT tiles present out of the 6,981 that would fill the bounding rectangle (41.6%), six missing tiles enclosed by coverage (a gap between two of the download boxes that the flood does not reach), and a gross flood perimeter of which **9.1% abuts NoData** and 90.9% abuts dry land. The NoData share is nearly all the straight offshore edge, with some along the Minho, where the survey ends a little way into Spain; the rest is real shoreline.

The fix, if the edges matter for your map, is to download the missing DGT tiles or to clip the output to a coastline polygon.

The same coverage limit is why water is seeded from the edge of coverage and not only from the edge of the window: the mosaic is a diagonal strip, so for most of the region the sea lies *inside* the window and simply stops where the survey stops. With an earlier, smaller download, seeding only from the window border found 0.3% of the region connected, and seeding from the coverage boundary as well found 8.3%.

### Flooded area looks far too large
Check which figure you are reading. `flooded_area_gross_km2` includes the sea and the estuaries. The land-at-risk figure is `flooded_area_new_km2`.

## Citation

If using this system for research, please cite:

```bibtex
@software{randsley2026coastal,
  author       = {Randsley, Nigel},
  title        = {Coastal Flood Simulation System for Portuguese Coastal Zones},
  year         = 2026,
  publisher    = {Zenodo},
  version      = {2.0.1},
  doi          = {10.5281/zenodo.18186744},
  url          = {https://doi.org/10.5281/zenodo.18186744}
}
```

This is the **concept DOI**, which always resolves to the newest release. To
cite a specific version instead, use that version's own DOI from the
[Zenodo record](https://doi.org/10.5281/zenodo.18186744) — for example
`10.5281/zenodo.23707016` for 2.0.0. Note that figures from 1.0.0 are gross
extents and are not comparable with later releases.

### Additional Citations

- **DEM data**: Fonte: Direção-Geral do Território (DGT), [Dados LiDAR de Portugal continental](https://snig.dgterritorio.gov.pt/rndg/srv/api/records/077a8c94-8b46-4a8a-8796-0d7fc4662f0c/formatters/xml), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The flood maps and figures here are derived from these data: the tiles were mosaicked, reprojected to WGS84 and classified by flood level. Keep this attribution when you share results made with them.

## License

MIT License

Copyright (c) 2026 Nigel Randsley

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines, coding standards, and how to submit bug reports or feature requests.

## Contact

**Nigel Randsley, PhD**
Email: nigel.randsley@protonmail.com

## Acknowledgments

- DGT for providing high-resolution DEM data
- Portuguese coastal authorities for tidal datum information
- The GDAL, Rasterio, SciPy and ArchGDAL.jl communities

---

**Tested with**: Julia 1.10+, Python 3.12+
