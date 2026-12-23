# How the flood is computed

## Vertical datum

Two zeros are in play:

- **The DEM datum, Cascais 1938.** DGT's terrain heights are above the mean sea level measured at Cascais in 1938, called "NMM" (*nível médio do mar*) in Portuguese sources and in the code's tags and messages. It is a fixed zero, not today's mean sea level: by 2024 the yearly mean at Cascais stood 0.233 m above it (see [Reference levels](reference-levels.md)).
- **Hydrographic Zero (ZH),** the chart datum of tide tables, 2.00 m below the Cascais 1938 datum on most of the Portuguese coast. `datum_offset` converts from one to the other; check it for your region.

A scenario's water level is given in ZH, either in parts or as a published total:

```
flood_threshold    = (tide_zh + surge + slr) - datum_offset     or   level_zh - datum_offset
baseline_threshold = (baseline.tide_zh + baseline.surge + baseline.slr) - datum_offset
```

Both thresholds are heights above the Cascais 1938 datum. A pixel is under water when its ground is strictly below the threshold, compared in float32, so a total and the parts that add up to it give the same raster even when the two sums differ in the last bit.

- **Areas** are in real-world units (m², km²), not degrees; the conversion of longitude depends on the latitude.
- **Net, not gross:** the headline area is `scenario AND NOT baseline`. The gross extent includes the sea.

### Parts or a total

`tide_zh + surge + slr` adds a tide, a surge and a rise in mean sea level. Adding the highest tide to a rare surge describes an event much rarer than either: Antunes & Lemos (2025) put the return period of the highest tide plus a 100-year surge at more than 400 years. Published extreme total water levels avoid this, since they come from the joint statistics of tide and surge. Give one with `level_zh`, and say where it comes from with `level_source`:

```toml
[scenario]
level_zh = 5.22          # 3.22 m above the datum + 2.00
level_source = "Antunes & Lemos (2025), Table 4: Aveiro, 100-year, 2071-2100, RCP8.5"
datum_offset = 2.0

[baseline]
tide_zh = 3.95           # required with level_zh
slr = 0.233
```

`level_zh` cannot be combined with `tide_zh`, `surge` or `slr`. Without a scenario tide, today's water has no default, so `baseline.tide_zh` is required. The parts take `tide_source`, `surge_source` and `slr_reference` instead. All four keys are free text, written to the GeoTIFF tags and shown on the report and the maps; they do not change the result.

### A level that varies along the coast

One level for a long stretch of coast is wrong at one end or the other: the 100-year level for 2071–2100 under RCP8.5 is 3.55 m above the datum at Viana do Castelo and 3.22 m at Aveiro ([Reference levels](reference-levels.md#extreme-total-water-levels)). Give the level at a few sites instead, each with its own source, and mark one as the reference:

```toml
[scenario]
datum_offset = 2.0

[[scenario.level_point]]
name = "Viana do Castelo"
lat = 41.683333          # the harbour tide gauge, PSMSL station 1482
level_zh = 5.55          # 3.55 m above the datum + 2.00
source = "Antunes & Lemos (2025), Table 4: Viana do Castelo, 100-year, 2071-2100, RCP8.5"
reference = true

[[scenario.level_point]]
name = "Aveiro"
lat = 40.65              # PSMSL station 1402
level_zh = 5.22
source = "Antunes & Lemos (2025), Table 4: Aveiro, 100-year, 2071-2100, RCP8.5"

[baseline]
tide_zh = 3.95           # required with level points
slr = 0.233
```

- Between the points the level is interpolated linearly by latitude, from the latitude of each row's centre. North of the northernmost point and south of the southernmost it is held at that point's level.
- Interpolated levels are not published values. Wherever the coast lies between two sites, the level there is an assumption that the sea surface varies smoothly between them.
- The flood follows the sloping surface by shifting the ground instead of the water: each pixel's height is lowered by the local level's rise above the reference level, `z' = z − (L(p) − L0)`, and the shifted ground is flooded at `L0` exactly as with one level. Connectivity is therefore that of the sloping surface, and the depth, `L0 − z'`, is the local level minus the ground. Flooding at one level and then comparing each pixel with its own level would not work: it can leave wet pixels with no connection to the sea.
- The thresholds in the tags, the summary and the maps are those of the reference point. With every point at the same level the result is identical, pixel for pixel, to a run with that one level.
- The shift is computed from each row's place in the whole mosaic, so tiles agree exactly along their borders, and a tiled run equals a single pass.
- `[baseline]` takes `[[baseline.level_point]]` the same way, instead of `tide_zh`, `surge` and `slr`. The scenario must be at least as high as today's water at every latitude.
- `level_point` cannot be combined with `tide_zh`, `surge`, `slr`, `level_zh` or the source keys in the same table.
- The levels are open-coast values. Inside lagoons and estuaries, such as the Ria de Aveiro, the tide and surge arrive damped (Lopes et al. 2022), so the area, depth and damage there are upper bounds. The report and the impact map say so whenever level points are used.

## Connected flooding

1. **Sources**: water enters at the edge of the window, and where low ground meets the outside of the DEM coverage
2. **Spreading**: from there it reaches every pixel below the threshold that is connected through other such pixels, including across corners
3. **Result**: Boolean mask of the connected area below the threshold

The result is the same as that of a thresholded morphological reconstruction by erosion, which earlier versions computed, and takes a fraction of the time. When the window is a tile of a larger region, `border_allowed` restricts which boundary pixels may act as a source — see [Tiling](#tiling-counting-each-pixel-once).

Two such passes, scenario and baseline, are combined into the classified output described next.

## Baseline water, and what "flooded area" means

The flooding above answers "what is below the water level and connected to the sea". Applied to a DGT DEM that includes the water surface, the answer contains the Atlantic and the Ria de Aveiro, which are not land at risk. So two passes are run over the same DEM:

| Pass | Threshold (above the Cascais 1938 datum) | Meaning |
|------|-----------------|---------|
| scenario | `(tide_zh + surge + slr) - datum_offset` | everything the scenario water reaches |
| baseline | `(baseline.tide_zh + baseline.surge + baseline.slr) - datum_offset` | water already present today at high tide, with no surge |

and the output is classified:

```
newly inundated land = scenario AND NOT baseline     <- the headline figure
baseline water       = baseline
gross                = newly inundated land + baseline water
```

`baseline.tide_zh` defaults to the scenario's `tide_zh`, and `baseline.surge` and `baseline.slr` to 0. A land/water polygon can be supplied with `water_mask` instead, but none is required.

### Today's water and today's sea level

Tide predictions are referred to a mean sea level adopted decades ago; for Leixões, Luís et al. (2022) advise adding about 0.1 m to them for the rise since. A baseline of the highest tide alone therefore puts today's water too low, and counts as "newly inundated" land that today's highest tides already reach. Raise it with `baseline.slr`:

```toml
[baseline]
tide_zh = 3.95    # highest astronomical tide at Leixões, ZH
slr = 0.233       # mean sea level at Cascais in 2024, above the Cascais 1938 datum
```

which puts today's water at 3.95 + 0.233 − 2.00 = 2.18 m above the datum. A higher baseline makes the newly inundated area smaller.

**Do not count the rise to 2000 twice.** Mean sea level was already about 0.13 m above the datum by 2000 (Antunes 2019). A scenario rise counted from the datum, such as Antunes's 1.14 m for 2100, already includes it: use it as `slr` as it is. A rise counted from a later period, such as IPCC AR6's from 1995–2014, does not: add the 0.13 m once, as the example scenarios do (0.52 + 0.13 = 0.65 m). In both cases the baseline's `slr` and the scenario's `slr` are then measured from the same zero, and the difference between them is the rise still to come.

Reported as `flooded_area_new_km2`, `baseline_area_km2` and `flooded_area_gross_km2`. **The gross figure is not land at risk** and should not be quoted as such.

## Flood depth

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

## Tiling: counting each pixel once

Two things go wrong if a region is simply chopped into tiles:

1. **Overlap double counting.** Tiles are padded by `overlap` on each interior side so flooding can cross their boundaries, which means neighbours share a strip twice the overlap wide. Each tile is therefore cropped to its non-overlapping `core` before anything is saved or counted. Cores partition the region exactly, so the total is exact.
2. **False seeding from tile edges.** A tile's border is an artefact of tiling, not coastline. Seeding water from all of it floods every closed basin the border happens to cut through — around Aveiro, salt pans and drainage basins. Before the tiles are processed, the low ground of every tile is therefore split into connected pieces, at the resolution of the run, and pieces of different tiles that share a pixel are joined. A tile's border then only admits water where its piece is joined to the sea, whichever tiles the water crosses on the way.

A tiled run thus reproduces a single-pass run pixel for pixel; this is asserted by the test suites. It reads every tile twice, but holds only one in memory at a time.

## Critical level: every water level at once

The flood above answers one water level at a time. The **critical level** of a pixel is the lowest water level at which it floods: over every path from a water source to the pixel, take the highest ground on the path, and keep the lowest of these. It is a morphological reconstruction by erosion, computed with scikit-image in Python and with a priority queue in Julia, which give identical rasters. The sources are those of the flood above: the edge of the region, and ground next to NoData outside the DEM's coverage.

A pixel floods at water level `L`, above the datum, exactly when its critical level is below `L`, so one raster gives the extent for any level:

```
flooded at L     = critical_level < L        (L above the Cascais 1938 datum)
newly inundated  = critical_level < L_scenario  AND NOT  critical_level < L_baseline
```

which is what `connected_flood` and the classified raster give, pixel for pixel. Set `critical_level = true` in a scenario file to write it (see [Output files](outputs.md#geotiff-files)).

- **The cut-off.** Ground that floods only at `critical_level_max` (default 10 m above the datum) or higher is written as that value, so that high ground compresses well. It is a storage choice, not a physical value: thresholds up to it are exact, and 10 m is over twice the highest published total water level on [Reference levels](reference-levels.md). Above it the raster says only "this level or higher".
- **A sloping level.** With [level points](#a-level-that-varies-along-the-coast), the raster is computed on the shifted ground, so it holds the level *at the reference point* at which each pixel floods, for the scenario's slope. Thresholding it at the reference level gives the scenario's flood. The difference between sites changes with the event (0.20 m for the 4-year level of 2071–2100 under RCP8.5, 0.33 m for the 100-year level), so each slope needs its own raster. With level points, today's water usually follows another surface, so the baseline is not a threshold of the same raster.
- **What it leaves out.** It is the extent of a level held still: no waves and no flow over time. It follows the DEM only, so a `water_mask` polygon for today's water is not part of it.
- **Tiles.** Each tile is computed on its core grown by one pixel, so that any two neighbouring pixels are together in some tile. The pixels a tile shares with its neighbours start at the lowest level any of them has found there, and tiles are computed again until no shared level falls. The result equals a single pass over the region, pixel for pixel; the test suites and the parity check assert it. Only one tile and the shared strips are in memory.
- **Memory.** scikit-image needs about 100 bytes a pixel, so the Python version is for windows of a few tens of millions of pixels: run large regions in tiles. See [Large regions](tiling.md#critical-level).

## Resolution

`downsample=n` reads every n-th pixel through GDAL's nearest-neighbour decimation, exactly the same call in both languages. The full Caminha→Aveiro region is 3.5 × 10¹⁰ pixels at 50 cm, which does not fit in memory, so it is run at `downsample=4` (~2 m). Single regions such as Espinho run at native 50 cm. Resolution affects the figures: finer grids resolve narrow channels and small low-lying parcels, so the net area is not resolution-independent — always quote the resolution with the number.

## Areas

Areas are calculated in **real-world units** (m² and km²), not degrees:

At Portugal's latitude (~40-41°N):
- **1° latitude** ≈ 111,320 m (constant)
- **1° longitude** ≈ 111,320 × cos(latitude) m (varies with latitude)

The system automatically converts pixel dimensions from degrees to meters for accurate area reporting.
