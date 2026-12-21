# Quick Start: Tiling for Large Areas

## Use Case: Northern Portugal Coast (Caminha to Aveiro)

### Step 1: Run the Tiled Simulation

```bash
uv run coastal-flood run --config scenarios/caminha_aveiro.toml
# or
julia --project=. bin/coastal_flood.jl run --config scenarios/caminha_aveiro.toml
```

The results go to `output/caminha_aveiro/`. The command will:
- ✅ Split the region into manageable tiles (18 at the default 0.15°)
- ✅ Run one coarse whole-region connectivity pass, so tile borders only admit water where water really reaches
- ✅ Process each tile with flood simulation, then crop it to its non-overlapping core
- ✅ Save classified GeoTIFFs (0 dry, 1 newly inundated land, 2 baseline water) and HTML maps
- ✅ Create a merged VRT for QGIS
- ✅ Report totals with every pixel counted once

The headline number is **newly inundated land**: the scenario extent minus the
water that is already there today. The gross extent includes the Atlantic and
the Ria de Aveiro and is not land at risk.

### Step 2: View Results

**Option A: Individual HTML Maps**
```bash
# Open in browser - great for presentations
open output/caminha_aveiro/tile_001.html   # `start` on Windows
open output/caminha_aveiro/tile_002.html
# etc.
```

**Option B: Tile Index Map**
```bash
# See where each tile is located
open output/caminha_aveiro/tile_index.html
```

**Option C: Merged View in QGIS**
```
1. Open QGIS
2. Layer → Add Layer → Add Raster Layer
3. Select: output/caminha_aveiro/merged.vrt
4. View entire coast as one seamless layer
```

### Step 3: Customize for Your Region

Copy `scenarios/caminha_aveiro.toml` and change what differs:

```toml
dem = "../portugal_coast_wgs84.vrt"
output = "../output/my_region"
bounds = [-9.40, 39.35, -8.60, 41.90]   # min_lon, min_lat, max_lon, max_lat
downsample = 4                          # ~2 m from the 50 cm VRT

[scenario]
tide_zh = 4.2
surge = 0.8
slr = 1.5
datum_offset = 2.0    # check this for your region

[baseline]
tide_zh = 3.8         # defaults to the scenario tide

[tiles]
size = 0.15           # about 16.5 km
overlap = 0.005
```

The headline figure is printed at the end as "NEWLY INUNDATED LAND (total)".

## Quick Reference Table

At `downsample=4` (~2 m from the 50 cm VRT):

| Region Size | Tile Size | Number of Tiles | Memory/Tile | Total Time |
|-------------|-----------|-----------------|-------------|------------|
| 50 km coast | 0.15° | ~6 tiles | ~1 GB | ~6 min |
| 100 km coast | 0.15° | ~12 tiles | ~1 GB | ~12 min |
| 150 km coast | 0.15° | 18 tiles | ~1 GB | ~17 min |
| 200 km coast | 0.15° | ~24 tiles | ~1 GB | ~25 min |

Add a few minutes for the one-off coarse whole-region connectivity pass. At
native 50 cm (`downsample=1`) a 0.15° tile is ~1.1 × 10⁹ pixels and needs well
over 10 GB, so plan on a coarser grid or smaller tiles.

## Common Regions (Pre-configured)

Bounding boxes for the `bounds` setting:

```julia
# Northern Portugal Coast (Caminha to Aveiro) - ~150 km
caminha_to_aveiro = (-8.90, 40.55, -8.60, 41.87)

# Central Coast (Aveiro to Figueira da Foz) - ~70 km
aveiro_to_figueira = (-8.90, 40.10, -8.75, 40.70)

# Porto Metropolitan Area - ~40 km
porto_metro = (-8.75, 41.00, -8.60, 41.25)

# Entire Northwest Coast (Viana do Castelo to Peniche) - ~250 km
northwest_coast = (-9.40, 39.35, -8.60, 41.90)
```

## Troubleshooting

All of these are settings in the scenario file.

| Problem | Setting |
|---|---|
| Out of memory | Smaller tiles (`size = 0.10`), or a coarser grid (`downsample = 4` needs 1/16 of the memory) |
| Linear artefacts at tile boundaries | More overlap: `overlap = 0.01` (1 km) |
| Rectangular patches of "flood" inland | Tile borders seeding closed basins. Keep the coarse pass on, or make it finer: `global_seed_downsample = 8` |
| Takes too long | `html_maps = false` writes only GeoTIFFs |

## Output Files

```
output/caminha_aveiro/
├── tile_index.html     # Tile grid
├── merged.vrt          # Mosaic, no overlapping pixels
├── merged_depth.vrt    # Mosaic of the flood depth
├── tile_001.tif        # GeoTIFF, cropped to its core
├── tile_001_depth.tif  # Flood depth in metres
├── tile_001.html       # Interactive map, new land coloured by depth
└── ...
```

Tiles are numbered from the south-west corner of the bounding box, west to east
within a row, then south to north.

## Performance Tips

1. **Start small**: Test with 1-2 tiles first before processing all
2. **Monitor memory**: Watch it during the first tile
3. **Use SSD**: Store DEMs and outputs on fast storage
4. **Close applications**: Free up RAM before large runs

## When NOT to Use Tiling

✅ **Use tiling for:**
- Caminha to Aveiro (150 km)
- Porto to Lisbon (250 km)
- Entire coastline (>500 km)

❌ **Don't use tiling for:**
- Single municipality (Espinho, Matosinhos)
- Small bays (Ria de Aveiro only)
- Test runs (<20 km coast)

For small areas, leave the `[tiles]` table out of the scenario file.
