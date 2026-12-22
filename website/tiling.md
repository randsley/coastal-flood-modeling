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
