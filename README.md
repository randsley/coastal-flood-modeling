# Coastal Flood Simulation System

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Julia](https://img.shields.io/badge/Julia-1.10+-purple.svg)](https://julialang.org/)
[![Python](https://img.shields.io/badge/Python-3.12+-blue.svg)](https://www.python.org/)
[![GitHub Stars](https://img.shields.io/github/stars/randsley/coastal-flood-modeling?style=social)](https://github.com/randsley/coastal-flood-modeling/stargazers)
[![GitHub Issues](https://img.shields.io/github/issues/randsley/coastal-flood-modeling)](https://github.com/randsley/coastal-flood-modeling/issues)
[![Coverage](https://codecov.io/gh/randsley/coastal-flood-modeling/branch/main/graph/badge.svg)](https://codecov.io/gh/randsley/coastal-flood-modeling)
[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.18186744-blue)](https://doi.org/10.5281/zenodo.18186744)

**Documentation:** https://randsley.github.io/coastal-flood-modeling/ · **Julia API:** https://randsley.github.io/coastal-flood-modeling/julia/

High-resolution coastal flood modeling for Portuguese coastal zones using 50cm Digital Elevation Models (DEMs) from DGT (Direção-Geral do Território). What depends on the country (datums, damage values, census, land use, municipalities) is in a region file, so other coasts can be modelled too: see [Other countries](https://randsley.github.io/coastal-flood-modeling/regions/).

---

**Documentation:** [installation and data](website/install.md) · [usage](website/usage.md) · [large regions](website/tiling.md) · [method](website/method.md) · [buildings, residents and access](website/impact.md) · [output files](website/outputs.md) · [results](website/results.md) · [troubleshooting](website/troubleshooting.md)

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

A run is described by a scenario file, which both languages read. Two examples are in `scenarios/`: `espinho.toml`, a single region at 50 cm, and `caminha_aveiro.toml`, about 150 km of coast in tiles. Once the [input VRT](website/install.md#data-setup) is in place:

**Python** (with [uv](https://docs.astral.sh/uv/), which installs everything needed on first use):
```bash
uv run coastal-flood run --config scenarios/espinho.toml
```

**Julia:**
```bash
julia --project=julia -e 'using Pkg; Pkg.instantiate()'   # first time only
julia --project=julia julia/bin/coastal_flood.jl run --config scenarios/espinho.toml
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

Every setting is explained in `scenarios/espinho.toml`. The functions can also be called directly; see [Usage](website/usage.md).

## Installation

Python 3.12 or later, or Julia 1.10 or later. The terrain data are not included: download the tiles from DGT and build the mosaic as described in [Installation and data](website/install.md).

## Results

![Espinho flood map](website/images/espinho_flood_map.png)
*Espinho at 50 cm: **red** is newly inundated land, **blue** is water already there today. The blue ends where the survey stops.*

A tide of 3.8 m above Hydrographic Zero, a storm surge of 0.6 m and sea-level rise for 2100 of 1.13 m, or 3.53 m above the Cascais 1938 datum, the zero of DGT's terrain heights (not today's mean sea level, which stood 0.233 m above it at Cascais in 2024). The origin of the tide and surge values was not recorded; the rise is Antunes (2019)'s for 2100. The [reference levels](https://randsley.github.io/coastal-flood-modeling/reference-levels/) page compares this level with published ones:

| Region | Resolution | Newly inundated land | Baseline water | Gross |
|---|---|---|---|---|
| Espinho `(-8.70, 40.95, -8.60, 41.03)` | 0.38 m × 0.50 m (native 50 cm) | **1.296 km²** | 2.811 km² | 4.108 km² |
| Espinho, same box | 1.51 m × 2.00 m (`downsample=4`) | **1.297 km²** | 2.812 km² | 4.109 km² |
| Caminha→Aveiro `(-8.90, 40.45, -8.42, 42.03)`, 44 tiles | 1.51 m × 2.00 m (`downsample=4`) | **93.747 km²** | 244.968 km² | 338.715 km² |


Of the 93.747 km², 90.4 km² is in Portugal; the survey covers a strip of the Spanish bank of the Minho. The figures are upper bounds for this water level, since the water is assumed to stay at its peak. [Results](website/results.md) has the depths, the definitions and how firm the figures are.

## Repository Layout

```
.
├── python/
│   ├── coastal_flood/    # Python package
│   └── tests/
├── julia/                # Julia package (CoastalFlood)
│   ├── src/
│   ├── ext/              # plot_results, loaded together with Makie
│   ├── test/
│   ├── assets/           # copies of the Python package's page templates
│   ├── bin/coastal_flood.jl  # Julia command line
│   └── Project.toml
├── scenarios/            # Example scenario files
├── website/              # Documentation (MkDocs)
├── parity/               # Check that both languages give identical output
└── pyproject.toml        # Python package metadata
```

Run the tests with:

```bash
uv run pytest
julia --project=julia -e 'using Pkg; Pkg.test()'
```

Preview the documentation with `uv run --only-group docs mkdocs serve`.

DEM directories and all generated rasters, HTML and VRT files are gitignored.

## Citation

If using this system for research, please cite:

```bibtex
@software{randsley2026coastal,
  author       = {Randsley, Nigel},
  title        = {Coastal Flood Simulation System for Portuguese Coastal Zones},
  year         = 2026,
  publisher    = {Zenodo},
  version      = {3.0.0},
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
