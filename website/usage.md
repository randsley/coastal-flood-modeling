# Usage

## Scenario files

`scenarios/espinho.toml` documents every setting. Relative paths are relative to the file, and a misspelt setting is an error. Copy it to describe your own region; `datum_offset` in particular depends on the place.

## Calling the functions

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

## Choosing the baseline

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

## Large regions, in tiles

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
