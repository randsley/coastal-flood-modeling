# Large regions

A region longer than about 50 km does not fit in memory at once, so it is run in tiles. The result is the same as that of a single run, pixel for pixel; [the method page](method.md#tiling-counting-each-pixel-once) explains how. For a single municipality, leave the `[tiles]` table out.

## Run it

```bash
uv run coastal-flood run --config scenarios/caminha_aveiro.toml
# or
julia --project=julia julia/bin/coastal_flood.jl run --config scenarios/caminha_aveiro.toml
```

For your own region, copy that file and change what differs:

```toml
dem = "../portugal_coast_wgs84.vrt"
output = "../output/my_region"
bounds = [-8.90, 40.10, -8.75, 40.70]   # min_lon, min_lat, max_lon, max_lat
downsample = 4                          # ~2 m from the 50 cm mosaic

[scenario]
tide_zh = 3.8
surge = 0.6
slr = 1.13
datum_offset = 2.0    # check this for your region

[tiles]
size = 0.15           # degrees, about 16.5 km
overlap = 0.005       # degrees, about 500 m
```

Give the box some margin, then check all four edges of the result. Flooding that ends in a straight line at an edge has been cut off, and the area is too low.

## Choosing the settings

| Setting | Recommended | Why |
|---|---|---|
| `size` | 0.15 | Smaller tiles (0.10 or 0.05) need less memory and take longer |
| `overlap` | 0.005 | The strip each tile shares with its neighbours |
| `downsample` | 4 | At 50 cm a 0.15° tile is about 1.1 × 10⁹ pixels and needs well over 10 GB; 4 divides the pixels by 16 |
| `html_maps` | true | `false` leaves out the maps and the report, and saves time |

Every tile is read twice: once to follow the water across tile borders, and once to compute the flood. In December 2026 the 44 tiles of Caminha→Aveiro took about 16 minutes for the flood on a laptop, and the buildings, residents and access took longer.

## What you get

```
output/caminha_aveiro/
├── tile_index.html     # the grid of tiles
├── merged.vrt          # the whole region, for QGIS
├── merged_depth.vrt    # its flood depth
├── tile_001.tif        # one tile, cropped so that no pixel is in two tiles
├── tile_001_depth.tif
├── tile_001.html
└── ...
```

Tiles are numbered from the south-west corner, west to east and then south to north. Tiles over open sea or far inland report no new flooding.

The figure to quote is printed at the end as "NEWLY INUNDATED LAND (total)". The gross figure includes the sea and the estuaries.

## Critical level

With `critical_level = true` a tiled run also writes `tile_NNN_critical.tif` and `merged_critical.vrt`, the lowest water level at which each pixel floods (see [Method](method.md#critical-level-every-water-level-at-once)). Tiles are computed again until the levels they share stop falling (three to five rounds in the runs below), and the result equals a single pass over the region.

Python's version needs about 100 bytes a pixel of the largest tile and Julia's less. Most of the time goes to reading the mosaic, which is read again each time a tile is recomputed, so fewer, larger tiles are not always faster. A single pass is limited to 50 million pixels; above that, add a `[tiles]` table.

Measured in December 2026 on a laptop (Apple silicon, 8 cores, 16 GB):

| Region | Tiles | Pixels | Rounds, tile runs | Python | Julia |
|---|---|---|---|---|---|
| Espinho, 50 cm | 0.02° (20 tiles) | 3.95 × 10⁸ | 3, 43 | 4.7 min, 4.8 GB | 2.9 min, 2.1 GB |
| Caminha→Aveiro, 2 m | 0.15° (44 tiles) | 2.28 × 10⁹ | 5, 102 | 74 min, 6.7 GB | 56 min, 5.8 GB |

The Espinho raster gives the same 6,844,674 newly inundated pixels at 3.53 m and 1.80 m as the classified raster of a single run, pixel for pixel. A single run of the flood itself took 46 seconds and 4.5 GB.

## From code

```julia
using CoastalFlood

tiles = create_tiles((-8.90, 40.45, -8.42, 42.03), 0.15, overlap=0.005)
create_index_map(tiles, "tile_index.html")
results, totals = process_tiles("portugal_coast_wgs84.vrt", tiles, 3.8, 0.6, 1.13;
                                output_dir="tiles_output", downsample=4)
totals["new_km2"]          # newly inundated land, each pixel counted once
totals["depth_band_km2"]   # 0–0.3, 0.3–1, 1–2 and over 2 m
```

Each entry of `results` is `(mask_core, depth_core, metadata_core, tile)`.

- **Use `totals`.** Adding up the padded tiles counts every shared strip twice. `totals["naive_gross_km2"]` is there only to show the size of that error.
- **Use `process_tiles`**, not `run_simulation_on_vrt` on each tile. Without `tile_borders`, every tile border lets water in, which floods closed basins that the border cuts through.
