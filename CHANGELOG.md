# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Planned
- Example Jupyter/Pluto notebooks with sample data
- Performance benchmarks documentation
- Additional vertical datum conversions for other Portuguese regions
- Docker container for reproducible environment

## [4.0.0] - 2026-12-27

Major because a run outside Portugal without a region file, which used to go
ahead with Portugal's values, is now refused.

### Added
- **Region files: the geography is configurable.** What depends on the country
  (names of the vertical datums, damage curves, maximum damage and price index,
  the fields of the census and land-use layers, municipality names, and the
  languages and credits of the report) moved from the code to a TOML file. The
  package comes with `portugal.toml`, still the default; a scenario names
  another with `region = "FILE"`, and the functions take a `region` argument
  (`load_region`, `Region`, `PORTUGAL`). Leaving out a table is allowed; using
  what it would have held is an error. Results for Portugal are unchanged.
- **Julia API manual**, built with Documenter from the docstrings of every
  exported name, at https://randsley.github.io/coastal-flood-modeling/julia/.
- **Test coverage** of both implementations is measured in CI and sent to
  Codecov.
- **A water level that varies along the coast.** `[[scenario.level_point]]`
  entries (`name`, `lat`, `level_zh`, `source`, and `reference = true` on one)
  give the level at sites; between them it is interpolated linearly by
  latitude, and beyond them held at the nearest. The ground is shifted by the
  local level's rise above the reference, `z' = z - (L(p) - L0)`, and flooded
  at the reference level, so flooding stays connected to the sea and depth is
  the local level minus the ground. Equal levels at every point give exactly
  the run with one level, and tiled runs equal a single pass. `[baseline]`
  takes level points the same way. The GeoTIFFs carry `LEVEL_POINTS`,
  `BASELINE_LEVEL_POINTS` and `LEVEL_INTERPOLATION`; the maps and the report
  list the points, say that levels between them are interpolated, and that
  figures inside lagoons and estuaries such as the Ria de Aveiro are upper
  bounds. The critical level follows the scenario's slope.
- **Critical-level raster.** With `critical_level = true`, a run also writes
  `critical_level.tif` (or `tile_NNN_critical.tif` and `merged_critical.vrt`):
  the lowest water level at which each pixel floods, in metres above the
  Cascais 1938 datum. Thresholding it at any level gives the same extent as a
  run at that level, so one pass serves every scenario. Values are cut off at
  `critical_level_max` (default 10 m), a storage choice. Tiles are computed
  again until the levels they share stop falling, and give the same raster as
  a single pass while holding one tile in memory. Python computes it with
  scikit-image, which is a dependency again; Julia with a priority queue. A
  single pass is limited to 50 million pixels; larger regions need `[tiles]`.
- **Published total water levels.** `[scenario]` takes `level_zh`, a total
  level above Hydrographic Zero, with `level_source`, instead of `tide_zh`,
  `surge` and `slr`. Giving both forms is an error, and with `level_zh`,
  `baseline.tide_zh` is required. A total gives the same raster as the parts
  that add up to it.
- **Sources of the levels.** The optional text keys `tide_source`,
  `surge_source` and `slr_reference` say where each part comes from. They are
  written to the GeoTIFF tags (`TIDE_SOURCE`, `SURGE_SOURCE`, `SLR_REFERENCE`,
  or `LEVEL_SOURCE` and `WATER_LEVEL_ZH` for a total) and shown on the report
  and the maps; they do not change the result. Both files in `scenarios/` now
  record what is known of their values.
- **Reference levels** page on the website: today's mean sea level, the
  highest tide at Leixões, storm surges, IPCC AR6 projections converted to the
  datum, and the extreme total water levels of Antunes & Lemos (2025), with
  sources and limits, and how the published scenario compares with them.
- **Example scenarios** for Espinho at the published 100-year total levels for
  2071–2100 under RCP8.5 at Aveiro and Viana do Castelo (the two ends of a
  range), and with the AR6 SSP2-4.5 and SSP5-8.5 rises, all with today's water
  raised to today's mean sea level.

### Changed
- **Portugal's values are refused elsewhere.** A run, or a buildings
  assessment, centred outside the region's bounds is now an error. Before, it
  silently used Portugal's datum names, prices and census fields; to model
  another country, give its region file.
- **The Caminha→Aveiro scenario uses published levels.** `scenarios/caminha_aveiro.toml`
  now gives the 100-year extreme total water level for 2071–2100 under RCP8.5
  of Antunes & Lemos (2025): 3.55 m above the datum at the Viana do Castelo
  tide gauge and 3.22 m at Aveiro (5.55 and 5.22 m ZH), interpolated between
  them, instead of one level of 3.53 m with no recorded source for its tide and
  surge. Today's water is the highest tide at Leixões plus the 2024 mean sea
  level, 2.18 m above the datum, instead of 1.80 m. The gauges' positions come
  from the PSMSL station list.
- **The datum is called by its name.** The report, README and website said
  "above mean sea level" for heights above the Cascais 1938 datum, which lies
  0.233 m below the mean sea level of 2024. They now say "above the Cascais
  1938 datum" ("acima do datum Cascais 1938"); the method page explains the
  datum, NMM and Hydrographic Zero, and how to raise today's water with
  `baseline.slr` without counting the rise to 2000 twice. The 3.8 m tide of the
  published scenario is no longer called the highest astronomical tide: its
  origin was not recorded, and the highest tide at Leixões is 3.95 m. The
  published figures are unchanged; they will be recomputed once, with the
  levels changed together.

### Fixed
- **Corvo was missing from the municipality names**, so a report covering it
  would have shown its code, 4901. All 308 municipalities are now listed.
- **`process_critical_tiles` failed on a new output folder.** It now creates
  the folder, as `process_tiles` does.
- **Reads of the mosaic depended on where they started.** The WGS84 mosaic is
  a warped VRT. GDAL warps each of its blocks the same way every time, but it
  warps a large read in one piece, approximating the reprojection over the
  whole read, so the source pixel chosen for a place could differ between a
  read that starts there and one that starts kilometres away: about 1% of the
  pixels in a test at Espinho. Tiles therefore saw slightly different ground
  from a single pass over the same place. Both languages now read the mosaic
  one block at a time, which keeps the heights the same whatever the window;
  decimated reads still keep every n-th pixel from the raster's corner. Reads
  at full resolution take about 1.6 times as long, and at `downsample = 4`
  about as long as before. Figures on the real DEM change slightly, and the
  published ones will be recomputed with the other changes to the levels. A read clipped at the raster's far
  edge now also ends on a whole output pixel.
- **The mosaic's grid moved whenever tiles were added.** `build-vrt` let GDAL
  choose the pixel size and corner of `portugal_coast_wgs84.vrt` from the
  extent of the tiles, so with `downsample > 1` runs on different sets of tiles
  read different source pixels. The pixel size is now fixed at 4.5e-6 degrees
  and the corners fall on whole blocks of 64 pixels, so the same place is read
  from the same pixels whichever tiles are present. The native mosaic is also
  kept on the tiles' 50 cm grid: some DGT tiles have corners off it, and a
  mosaic that started at one of them was resampled half a pixel off. Rebuild
  the mosaic with `coastal-flood build-vrt`; figures change slightly. On the
  December 2026 tiles, Caminha→Aveiro is now 93.747 km² newly inundated
  (93.315 km² before), 90.4 km² of it in Portugal: four basins at Gafanha, near
  Ílhavo, 0.58 km² together, that the old grid counted as today's water are
  newly inundated at 50 cm as on the new grid. Espinho is 1.296 km² at 50 cm.
- **The residents cut off from cars are now marked as the least certain
  figure**, on the impact map and in the documentation. Many roads lie close to
  the 0.3 m limit for cars: in Caminha→Aveiro the grid change alone moved the
  figure by 13% (16,786 to 14,795), and the emergency figure by less than 0.1%.
- **Residents were rounded twice** on the impact map and in the scenario report:
  once to a tenth in the page data, then again on the page, so 23.48 residents
  showed as 24 instead of 23, and in the report 24.96 would have shown as 30
  instead of 20. The page data now carries residents unrounded and the page
  rounds them once. The Espinho demo now shows 23.

## [3.0.1] - 2026-12-22

### Changed
- **The Julia package is in `julia/`** so that it can be registered in Julia's
  General registry: `Pkg.add("CoastalFlood")`. Run it from the repository root
  with `julia --project=julia`, for example
  `julia --project=julia julia/bin/coastal_flood.jl run --config FILE`.
  `julia/assets/` holds copies of the page templates and municipality names that
  it shares with the Python package, and a test checks that they match. The code
  and results are unchanged.
- 3.0.1 has no GitHub release or Zenodo record, so `CITATION.cff`,
  `.zenodo.json` and the README cite 3.0.0.

## [3.0.0] - 2026-12-22

From flooded area to impact: buildings, damage, residents, critical sites and
emergency access, a two-page scenario report in Portuguese and English, and a
documentation site. The scripts are now a Python package and a Julia package
that give identical results.

### Changed
- The Caminha→Aveiro scenario reaches 8.42° W, 40.45° N and 42.03° N, because the
  old box cut the flood near Estarreja, Cacia, Vagos and Caminha. Newly inundated
  land is now 93.315 km² (68.963 km² before), 3.3 km² of it on the Spanish bank of
  the Minho.
- **Breaking: the scripts are now packages**, `coastal_flood` for Python and
  `CoastalFlood` for Julia, with the same function names as before.

  | Before | Now |
  |---|---|
  | `from Simul_corrected import ...` | `from coastal_flood import ...` |
  | `include("simul_flood_tiled.jl")` | `using CoastalFlood` |
  | Editing and running `Simul_corrected.py`, `Simul_tiled.py`, `simul_flood.jl`, `simul_flood_tiled.jl` | `coastal-flood run --config FILE`, `bin/coastal_flood.jl run --config FILE` |
  | `makeVRT.py` | `coastal-flood build-vrt FOLDER` |
  | `check_dem_coverage.py` | `coastal-flood coverage --config FILE` |
  | `regenerate_html_maps.jl` | run the scenario again |

- **Breaking:** `process_tiles` returns `(mask_core, depth_core, metadata_core,
  tile)` per tile, with the depth added second.
- **Breaking, Julia:** `run_simulation_on_vrt` returns a plain `Matrix{UInt8}`
  instead of a Rasters.jl `Raster`. `save_flood_geotiff(mask, geotransform,
  metadata, file)` and `save_html_map(mask, metadata, file)` now take their
  arguments in the same order as in Python.
- Flooding is computed by spreading from the water sources instead of by
  morphological reconstruction. The output is identical and the step is many
  times faster.
- Python 3.12 is the oldest supported version. scikit-image is no longer needed,
  and Pillow is now always installed.
- Julia no longer needs Rasters, ImageMorphology, FileIO or ImageIO.
- `plot_results` is a package extension that works with any Makie backend.

### Added
- **Documentation site**, built with MkDocs from `website/`, with a live map of
  Espinho, published at https://randsley.github.io/coastal-flood-modeling/ on
  every push to `main`. It takes over most of the README and both tiling guides.
- **Scenario report.** `report.html` sums a run up on one A4 page in Portuguese
  and one in English: area, depth, damage, residents, critical sites and a table
  of municipalities, with the limits of the figures. New function: `save_report`.
- **Impact map.** `impact_map.html` shows depth, damage, access, flooded roads
  and critical sites as layers of one map, for tiled runs too. New function:
  `save_impact_map`. It also draws the water
  already there at today's highest tide, given the classified raster as
  `mask_path`.
- **Access and isolation.** An `[access]` table finds the buildings, residents
  and critical sites that emergency vehicles and cars can no longer reach, or
  only by a long detour, and writes `access.gpkg`, `sites.csv` and
  `sections_access.csv`. `coastal-flood build-network` extracts the roads and
  sites from OpenStreetMap; a CSV can replace the sites. New functions:
  `build_network` (Python), `assess_access`, `save_access_gpkg`,
  `save_site_table` and `save_section_access_table`.
- **Land use for untagged buildings.** `landuse` in the `[exposure]` table names
  a layer of DGT's land-use map (COS, series 2). A building whose OSM tags give
  no class takes it from the land use where it stands, recorded in
  `class_source` as `cos:` and the code; untagged buildings in wetland or water
  hold no residents. `building_class` and
  `assess_buildings` gain land-use arguments.
- **Residents by census section.** `census` in the `[exposure]` table names an
  INE BGRI 2021 layer. Runs then write `sections.csv`: per census subsection the
  affected buildings, the estimated residents and residents aged 65 or more in
  affected dwellings, the damage, and the mapped buildings against the census
  count, since OpenStreetMap is incomplete. New functions: `assess_sections`,
  `save_section_table`; `assess_buildings` gains `include_dry`.
- **Buildings and damage.** An `[exposure]` table in a scenario file names a
  building layer (normally an OpenStreetMap extract). Each building gets the
  depth pixels whose centres fall inside it, a class from its OSM tags, its
  flooded share, maximum and mean depth, and a damage estimate from the JRC
  European depth-damage curves with the JRC maximum-damage values for Portugal
  (Huizinga et al. 2017), brought from 2010 to 2025 prices with INE's
  construction cost index for new housing. Runs write `buildings.gpkg` and
  `buildings_by_class.csv`. New functions: `assess_buildings`,
  `read_buildings`, `building_class`, `damage_fraction`, `max_damage_eur_m2`,
  `save_buildings_gpkg`, `save_class_table`. Python now depends on `pyogrio`,
  which reads and writes the vector files with its own GDAL. The parity check
  covers 640 random buildings, matched by ID.
- **Flood depth.** On newly inundated land the depth is the scenario water
  level minus the ground. Runs write it as `depth.tif` (float32, NaN elsewhere),
  or `tile_NNN_depth.tif` and `merged_depth.vrt` for tiled runs, and report the
  area in four hazard bands (0–0.3, 0.3–1, 1–2 and more than 2 m) with the mean
  and maximum depth. The maps colour new land by band. Baseline water gets no
  depth, since the survey measured its surface. The depth is static, an upper
  bound. Set `depth = false` to skip it. New functions: `static_depth`,
  `depth_statistics`, `depth_band_index` (Python) or `depth_band` (Julia), and
  `save_depth_geotiff`; `run_simulation_on_vrt` takes `return_depth`.
- The parity check compares the depth rasters too, to within 1 micrometre.
- Scenario files in TOML, read by both languages; examples in `scenarios/`.
- Julia GeoTIFFs carry the thresholds and areas as tags, as Python's already did.
- Continuous integration: both test suites, and a parity check (`parity/`) that
  runs Python and Julia on the same synthetic DEMs and requires identical
  pixels, CRS and georeferencing.

### Removed
- `Simul.py`, the original prototype.
- The rectangle drawn in place of the flood overlay when the image packages were
  missing, and the Tyler.jl background of `plot_results`, which did not work.
- `INSTALL_PACKAGES.md` and `PYTHON_UPDATE_SUMMARY.md`; the README and this file
  cover their contents.

### Fixed
- `CITATION.cff` did not pass validation: two of its references had no authors.
- **Water crossed tile borders where it should not.** A coarse pass over the
  region, reading every 16th pixel, decided where a tile's border let water in,
  and could step over a dyke. North of Aveiro 0.35 km² of newly flooded land was
  counted as existing water, with no depth. `tile_borders` now joins the water of
  neighbouring tiles at the resolution of the run, so a tiled run always matches
  a single pass. **Breaking:** the `global_seed_downsample` setting,
  `GlobalSeedMask` and `build_global_seed_mask` are gone; delete the setting from
  scenario files.
- **Building the mosaic could silently leave tiles out.** DGT names the same
  coordinate system differently in different tiles, and GDAL skipped those that
  did not match the first. `coastal-flood build-vrt` now uses them all, and fails
  if the systems really differ or a tile is missing from the result.
- `plot_results` failed for any region that was not square.
- **Tiled runs with `downsample > 1` were not on a common grid.** Each tile was
  decimated from its own corner, so neighbouring tiles sampled different source
  pixels, and tile edges falling inside an output pixel could be counted twice
  or not at all, differently in Python and Julia. The decimated grid is now
  anchored at the raster's origin and edges are rounded by one rule in both
  languages. Figures from runs at `downsample=4`, including the README's
  Caminha→Aveiro totals, predate this fix and may change slightly when re-run.

## [2.0.1] - 2026-10-27

### Fixed
- **The DOI badge and citation pointed at v1.0.0.**
  `10.5281/zenodo.18186745` is v1.0.0's *version* DOI, not the concept DOI, so
  the badge and `CITATION.cff` sent readers to the 1.0.0 snapshot and its
  superseded gross-extent figures — and would have gone stale again at every
  release. The badge, `CITATION.cff` and the README's BibTeX now all use the
  concept DOI `10.5281/zenodo.18186744`, which always resolves to the newest
  release. Version DOIs are documented for anyone who needs to pin one.
- **The README's Example Results images were dead links.** `docs/` was removed
  from version control and gitignored, and the images also predated 2.0.0, so
  they showed the old binary flood mask. Replaced with a current screenshot of
  the classified output; `docs/images/*.png` is now tracked.
- **Basemaps in the HTML maps showed "Access blocked" tiles.** The maps
  requested `{s}.tile.openstreetmap.org`, a deprecated form that OpenStreetMap's
  volunteer-run servers treat as non-compliant with their tile usage policy.
  They answer such a client with HTTP 200 and an "Access blocked" graphic
  rendered *into the tile*, so the map filled with identical warning squares
  rather than failing visibly. The street basemap is now Esri World Street Map
  and the satellite basemap Esri World Imagery, both keyless and published for
  this use. (CARTO's basemaps now require an API key, so they are not an
  alternative.) The satellite layer previously used an undocumented Google
  `mt1.google.com/vt` endpoint that is not licensed for this; the legacy
  `Simul.py` used it too and has been changed as well.

## [2.0.0] - 2026-10-27

### Breaking
- The headline area figure changed meaning. `flooded_area_km2` is gone;
  use `flooded_area_new_km2` (newly inundated land), with
  `baseline_area_km2` and `flooded_area_gross_km2` alongside it. Figures
  published from 1.0.0 are gross extents and are not comparable.
- Output GeoTIFFs are classified, not binary: `0` dry land, `1` newly
  inundated land, `2` baseline water. Code that treated any non-zero pixel
  as "flooded" now counts existing water as well.
- `process_tiles` returns `(results, totals)` rather than `results`. Use
  `totals`; summing the per-tile figures double-counts the overlaps.

### Fixed
- **Flooded area counted water that was already water.** The DGT DEM includes
  the sea surface, so edge-seeded reconstruction classified the Atlantic and the
  Ria de Aveiro as "flooded". A second pass at the present-day highest
  astronomical tide now establishes a baseline water mask, and the headline
  figure is `newly inundated land = scenario AND NOT baseline`. Both
  implementations report `flooded_area_new_km2`, `baseline_area_km2` and
  `flooded_area_gross_km2`; the ambiguous `flooded_area_km2` key is gone.
  Previously published totals for the Caminha–Aveiro region were gross figures
  and overstated land at risk by roughly a factor of seven.
- **Double counting in tiled totals.** Tiles are padded by `overlap` on each
  interior side, so neighbours shared a strip twice the overlap wide, and
  `process_tiles` summed the padded tiles. Tiles now carry a non-overlapping
  `core`; outputs are cropped to it and totals are computed from it, so each
  pixel is counted exactly once. `process_tiles` returns `(results, totals)`.
- **False flooding from tile edges.** A tile border is not coastline, but it
  was seeded as though it were, flooding closed basins it happened to cut
  through. A coarse whole-region connectivity pass
  (`global_seed_downsample`, default 16) now decides where a tile border may
  admit water. A tiled run reproduces a single-pass run pixel for pixel.
- **Nothing flooded where the sea does not reach the edge of the window.**
  Water was only ever seeded from the border ring of the array, but the DGT
  mosaic is a coastal strip whose seaward limit is a stair-step of 1 km tiles,
  so over most of the region the sea lies *inside* the window and simply stops
  where the survey stops. Seventeen of the eighteen regional tiles came back
  empty. Low ground meeting the outside of the DEM coverage is now a water
  source as well (`seed_from_nodata`, on by default). NoData enclosed by
  coverage — a missing tile — is still not a source, since nothing is known to
  connect through it.
- **HTML written in the platform encoding.** Python opened the map files
  without `encoding='utf-8'`, which on Windows is cp1252, so `km²` and `×`
  were mangled in documents declaring UTF-8.
- **Zero-width trailing tiles.** Rounding in `create_tiles` could ask for one
  row or column more than the extent needed; such slivers are now dropped.
- **Image overlays misplaced when the window ran past the DEM.** The HTML map
  was positioned on the requested bounds rather than the extent actually read.

### Added
- `downsample` parameter on the read path, issuing the same windowed,
  decimated GDAL call in both languages, so Python and Julia read identical
  pixels (verified byte-identical on Espinho at 50 cm).
- Optional land/water polygon baseline via `water_mask_path` (GeoPackage or
  shapefile); never required.
- Classified output: GeoTIFF band values `0` dry land, `1` newly inundated
  land, `2` baseline water, with the areas written as raster tags. HTML maps
  draw the two classes separately with a matching legend.
- Test suites on a synthetic DEM: `test_flood_simulation.py` and
  `test_flood_simulation.jl`.
- `check_dem_coverage.py`, which shows that the rectangular blocks along the
  coast are the limit of DGT tile coverage rather than a NoData-handling bug.
- `merge_tiles_to_vrt` now writes the mosaic VRT itself when the GDAL Python
  bindings are unavailable; the Julia side uses ArchGDAL rather than requiring
  `gdalbuildvrt` on PATH.

## [1.0.0] - 2026-01-06

### Initial Release

#### Added
- **Core Flood Simulation Algorithm**
  - Connected morphological flooding using erosion-based reconstruction
  - Hydrologically-connected flood propagation from boundaries
  - Support for tide, storm surge, and sea level rise scenarios
  - Proper vertical datum conversion (Cascais 1938 to Hydrographic Zero)

- **Julia Implementation** (`simul_flood.jl`)
  - High-performance flood modeling using Rasters.jl and ArchGDAL
  - Morphological reconstruction via ImageMorphology.jl
  - GeoTIFF output for GIS software integration
  - Interactive HTML maps with pixel-perfect flood overlays
  - Optional GLMakie visualization with map tile backgrounds

- **Julia Tiled Processing** (`simul_flood_tiled.jl`)
  - Automatic region subdivision for large coastal areas (>150 km)
  - Configurable tile size and overlap for hydrological connectivity
  - Parallel-ready tile processing
  - Merged VRT creation for unified viewing in QGIS
  - Tile index HTML map generation
  - Total flooded area calculation across all tiles

- **Python Implementation** (`Simul_corrected.py`)
  - Flood modeling using rasterio and scikit-image
  - Morphological reconstruction for connected flooding
  - Folium-based interactive HTML maps
  - Google Satellite basemap integration

- **Data Processing** (`makeVRT.py`)
  - Virtual raster (VRT) mosaic creation from DGT DEM tiles
  - Automatic reprojection to WGS84 for web visualization
  - Support for 50cm and 2m resolution DEMs

- **Utilities** (`regenerate_html_maps.jl`)
  - Batch regeneration of HTML maps from existing GeoTIFF outputs
  - Preserves simulation metadata and statistics

- **Documentation**
  - Comprehensive README with installation and usage examples
  - CLAUDE.md for AI assistant integration
  - INSTALL_PACKAGES.md for dependency installation
  - TILING_GUIDE.md for large region processing
  - QUICK_START_TILING.md for rapid reference
  - CONTRIBUTING.md with code style and PR guidelines
  - CITATION.cff for academic citation
  - MIT License

- **Area Calculation**
  - Real-world area computation in m² and km²
  - Latitude-dependent longitude scaling
  - Automatic pixel dimension conversion from degrees to meters

- **Visualization Features**
  - Interactive Leaflet.js maps with OpenStreetMap/Satellite basemaps
  - Pixel-accurate flood extent overlays (PNG embedded as base64)
  - Layer control and legend
  - Simulation metadata display panel
  - GeoTIFF outputs compatible with QGIS/ArcGIS

#### Performance
- Memory-efficient lazy loading for large rasters
- Automatic memory constraint handling
- Typical processing: ~2-4 minutes for 50 km coastline at 50cm resolution
- Tiled approach: ~30-60 minutes for 150 km coastline (12 tiles)

#### Validated Regions
- Espinho coastal zone
- Ria de Aveiro
- Northern Portugal (Caminha to Aveiro, ~150 km)

#### Scientific Basis
- Morphological erosion-based flood reconstruction
- Prevents isolated depression false positives
- Ocean boundary seeding for realistic propagation
- Datum offset: 2.00m for Viana/Aveiro coastal zone (Cascais 1938 to ZH)

### Technical Details
- **Languages**: Julia 1.10+, Python 3.8+
- **Key Dependencies**:
  - Julia: Rasters.jl, ArchGDAL.jl, ImageMorphology.jl
  - Python: rasterio, scikit-image, folium
- **Input**: DGT 50cm resolution DEM tiles (MDT format)
- **Output**: GeoTIFF (EPSG:4326), interactive HTML maps, VRT mosaics
- **Coordinate System**: WGS84 (EPSG:4326) for outputs
- **DEM Datum**: Cascais 1938 (Mean Sea Level)

---

**Note**: This changelog will be updated with each release. See [GitHub Releases](https://github.com/randsley/coastal-flood-modeling/releases) for downloadable versions.
