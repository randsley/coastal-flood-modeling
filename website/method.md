# How the flood is computed

## Vertical datum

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

## Connected flooding

1. **Sources**: water enters at the edge of the window, and where low ground meets the outside of the DEM coverage
2. **Spreading**: from there it reaches every pixel below the threshold that is connected through other such pixels, including across corners
3. **Result**: Boolean mask of the connected area below the threshold

The result is the same as that of a thresholded morphological reconstruction by erosion, which earlier versions computed, and takes a fraction of the time. When the window is a tile of a larger region, `border_allowed` restricts which boundary pixels may act as a source — see [Tiling](#tiling-counting-each-pixel-once).

Two such passes, scenario and baseline, are combined into the classified output described next.

## Baseline water, and what "flooded area" means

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

## Resolution

`downsample=n` reads every n-th pixel through GDAL's nearest-neighbour decimation, exactly the same call in both languages. The full Caminha→Aveiro region is 3.5 × 10¹⁰ pixels at 50 cm, which does not fit in memory, so it is run at `downsample=4` (~2 m). Single regions such as Espinho run at native 50 cm. Resolution affects the figures: finer grids resolve narrow channels and small low-lying parcels, so the net area is not resolution-independent — always quote the resolution with the number.

## Areas

Areas are calculated in **real-world units** (m² and km²), not degrees:

At Portugal's latitude (~40-41°N):
- **1° latitude** ≈ 111,320 m (constant)
- **1° longitude** ≈ 111,320 × cos(latitude) m (varies with latitude)

The system automatically converts pixel dimensions from degrees to meters for accurate area reporting.
