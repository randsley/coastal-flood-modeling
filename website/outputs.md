# Output files

## GeoTIFF files
- **`flood.tif`**: single-band classified raster — `0` = dry land, `1` = newly inundated land, `2` = baseline water. NoData is `255`.
- **`depth.tif`**: single-band float32 depth in metres over newly inundated land; NoData (NaN) elsewhere, baseline water included.
- **Projection**: WGS84 (EPSG:4326)
- **Tags**: thresholds and areas, and in `depth.tif` the mean and maximum depth and the area of each band (`AREA_KM2_BAND_1` to `_4`). `FLOOD_THRESHOLD_NMM` and `BASELINE_THRESHOLD_NMM` are heights above the Cascais 1938 datum, the DEM's zero (NMM is its Portuguese name, not today's mean sea level). When the scenario names its sources, both rasters also carry `TIDE_SOURCE`, `SURGE_SOURCE` and `SLR_REFERENCE`, or, for a published total level, `LEVEL_SOURCE` and `WATER_LEVEL_ZH`. A level that varies along the coast adds `LEVEL_POINTS` (and `BASELINE_LEVEL_POINTS` for today's water): each point's name, latitude, level above ZH and source, south to north, with the reference marked; `LEVEL_INTERPOLATION` says how levels between them are found, and `WATER_LEVEL_ZH` and the thresholds are those of the reference point
- **`critical_level.tif`**, with `critical_level = true`: float32, the lowest water level at which each pixel floods, in metres above the Cascais 1938 datum; NaN where the DEM has no data. A pixel floods at level `L` when its value is below `L`, for `L` up to the cut-off in the tag `CRITICAL_LEVEL_MAX_M` (default 10 m); pixels at the cut-off flood at that level or higher. See [Method](method.md#critical-level-every-water-level-at-once). In QGIS, the raster calculator expression `"critical_level@1" < 3.53` gives the flood at 3.53 m.
- **Tiled runs**: `tile_NNN.tif`, `tile_NNN_depth.tif` and, with `critical_level = true`, `tile_NNN_critical.tif` per tile
- **Use**: Professional GIS analysis in QGIS/ArcGIS

## Flood maps
- **Features**:
  - Pixel-accurate flood overlay: newly inundated land coloured by hazard band, from yellow (0–0.3 m) to dark red (more than 2 m), and blue for present-day water
  - OpenStreetMap/Satellite basemap
  - Interactive zoom/pan
  - Layer control
  - Statistics panel leading with the net figure, with the area of each depth band
- **Technology**: Leaflet.js with embedded PNG overlay
- **Encoding**: written as UTF-8, matching the charset the document declares. (Earlier versions used Python's platform default, which on Windows is cp1252 and turned `km²` into `km�`.)
- **Use**: Presentations, web sharing, quick visualization

## Buildings
- **`buildings.gpkg`**: affected buildings (layer `buildings`), one row each, with their depth and damage; see [Buildings and damage](impact.md#buildings-and-damage)
- **`buildings_by_class.csv`**: buildings affected, flooded footprint and damage (2025 euros) per class, and in all

- **`sections.csv`**: buildings, estimated affected residents (and those aged 65 or more) and damage per census subsection; join it to the BGRI polygons on `section_id` = `BGRI2021`

## Access

With an `[access]` table:

- `access.gpkg`: layer `buildings`, those reached only by a long detour or not at all, with the access and route lengths by emergency vehicle and by car; and layer `roads`, the flooded stretches, with their depth and `closed_to` (`all`, `car` or `none`).
- `sites.csv`: each critical site's status, depth and access.
- `sections_access.csv` (with a census): per section, the buildings and estimated residents cut off, those aged 65 or more, those cut off in dry homes, and those left with a long detour.

## Impact map

`impact_map.html`, written with an `[exposure]` table unless `html_maps = false`, puts everything on one map for the whole region, tiled or not:

- flood depth in the four hazard bands. Rasters over 40 million pixels are reduced by blocks that show their greatest depth, so flooding looks up to a block wider than it is; use `depth.tif` for measurements;
- the ground today's highest tide already reaches in the model, in blue, so the beach it covers does not look like dry land. It ends offshore where the survey does, and can include fields that sluices or pumps keep dry;
- buildings, coloured by damage, by access for emergency vehicles or by access for cars;
- flooded roads, by which vehicles they are closed to;
- critical sites, with a list of those flooded or cut off.

Click a building, road or site for its figures. The page needs a connection for Leaflet and the basemap; the data are inside the file.

## Scenario report

`report.html`, written alongside the impact map, sums the run up on one A4 page in Portuguese and one in English, for municipalities and civil protection: the area and depth of the flood, damage, residents in flooded homes or out of reach of emergency vehicles, critical sites, and the ten most affected municipalities. It states what the figures leave out. Open it in a browser and print it to get a PDF; it needs no internet connection.

The table of municipalities needs a census layer. Buildings outside every census section are counted under "All others". Municipality names come from OpenStreetMap (ODbL).

## Mosaics
- **Merged tiles**: `merged.vrt`, `merged_depth.vrt` and `merged_critical.vrt`, single virtual datasets from all tiles
- **Efficient**: No data duplication, instant access
- **No overlaps**: tiles are cropped to their cores first, so areas can be counted straight off the mosaic
- **Use**: View entire simulation region in QGIS
