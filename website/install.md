# Installation and data

**Python 3.12 or later.** `uv run` and `uv sync` create an isolated environment in `.venv/`. Without uv, use `python -m pip install .` in an environment of your own.

**Julia 1.10 or later.** `Pkg.instantiate()`, as in [Quick start](index.md#quick-start), installs the dependencies. For `plot_results`, also load a Makie backend such as GLMakie.

A GeoPackage or shapefile water-mask polygon additionally needs `geopandas` or `fiona` in Python; GeoJSON needs nothing extra.

## Data setup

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
