# Results

![Espinho flood map](images/espinho_flood_map.png)
*The Espinho scenario's `flood.html` at native 50 cm, from a mosaic of the 53
Espinho tiles available in December 2026: **red** is newly inundated land, **blue** is water already there
today. The blue strip ends a few hundred metres offshore, with rounded bulges,
because that is where the survey stops, not where the water does; see
[Rectangular blocks along the coast](troubleshooting.md#rectangular-blocks-along-the-coast).*

The same run also writes `flood.tif`, a classified GeoTIFF
(`0` dry, `1` newly inundated land, `2` baseline water) for QGIS or ArcGIS.

**Scenario**: tide 3.8 m ZH + surge 0.6 m + sea-level rise 1.13 m
= 5.53 m ZH, i.e. a threshold of **3.53 m above the Cascais 1938 datum** (NMM) after the 2.00 m datum offset.

**Baseline**: the same tide, 3.8 m ZH, with no surge and no rise
= a threshold of **1.80 m above the datum**.

The origin of the 3.8 m tide and the 0.6 m surge was not recorded. The tide is not the highest astronomical tide, which is 3.95 m ZH at Leixões, and the surge is close to the 50-year value at Cascais (0.62 m) rather than at Viana do Castelo (0.75 m). The rise is Antunes (2019)'s for 2100, counted from the datum. Against published levels ([Reference levels](reference-levels.md)):

- the total, 3.53 m above the datum, is close to the 100-year level for 2071–2100 under RCP8.5 at Viana do Castelo (3.55 m) but 0.31 m above the same event at Aveiro (3.22 m), so the figure for Caminha→Aveiro probably overstates the flooding around the Ria;
- the baseline, 1.80 m, leaves out today's mean sea level. With the highest tide and the 2024 level it would be 2.18 m, which would make the newly inundated area smaller.

These figures will be recomputed once, with the levels changed together, rather than piecemeal. The Caminha→Aveiro flood has been recomputed with published levels; see [Caminha→Aveiro with published levels](#caminhaaveiro-with-published-levels). The other figures on this page and on [Impact](impact.md) are still for the earlier scenario.

**Definition used**

```
newly inundated land = (connected below 3.53 m) AND NOT (connected below 1.80 m)
gross                = (connected below 3.53 m)          <- includes the sea
baseline water       = (connected below 1.80 m)
                       (heights above the Cascais 1938 datum)
```

Both passes follow the water from the sea, so neither includes closed
depressions. Areas are computed in m²/km² with a
latitude-dependent longitude scale.

| Region | Resolution | Newly inundated land | Baseline water | Gross |
|---|---|---|---|---|
| Espinho `(-8.70, 40.95, -8.60, 41.03)` | 0.38 m × 0.50 m (native 50 cm) | **1.296 km²** | 2.811 km² | 4.108 km² |
| Espinho, same box | 1.51 m × 2.00 m (`downsample=4`) | **1.297 km²** | 2.812 km² | 4.109 km² |
| Caminha→Aveiro `(-8.90, 40.45, -8.42, 42.03)`, 44 tiles | 1.51 m × 2.00 m (`downsample=4`) | **93.747 km²** | 244.968 km² | 338.715 km² |

All rows use the DGT tiles available in December 2026, in one mosaic of the
2,906 Caminha→Aveiro tiles. `build-vrt` puts every mosaic on one fixed grid
(4.5e-6°, with corners on whole blocks of 64 pixels), so the grid does not
depend on which tiles are in it: a mosaic of the 53 Espinho tiles alone gives
1,296,489 m² against 1,296,492 m², the small difference coming from neighbouring
tiles that it lacks. Figures from before this grid was fixed, including those of
release 3.0.0, came from grids that moved with each download, so they differ
slightly from these. Baseline water and gross also depend on how much open sea
the tiles cover, so compare them only between runs on the same tiles.

Python and Julia agree throughout. For Espinho they produce **pixel-identical**
output: the same 395,080,494-pixel raster, the same transform and CRS, and the
same class counts (6,844,672 newly inundated pixels), and bit-identical depth
rasters. The regional run is pixel-identical too, flood classes and depths, on
every one of its 44 tiles.

Espinho is quoted at both resolutions as a sensitivity check: at this scenario
the ~2 m grid reproduces the 50 cm net figure to within 851 m² (1,297,343 m²
against 1,296,492 m², 0.07%), which is why the regional run uses it.

**Depth over newly inundated land** (static, an upper bound; see
[Flood depth](method.md#flood-depth)):

| Region | Resolution | 0–0.3 m | 0.3–1 m | 1–2 m | > 2 m | Mean | Max |
|---|---|---|---|---|---|---|---|
| Espinho | native 50 cm | 0.144 km² | 0.630 km² | 0.492 km² | 0.031 km² | 0.93 m | 3.75 m |
| Espinho | `downsample=4` | 0.145 km² | 0.630 km² | 0.492 km² | 0.030 km² | 0.93 m | 3.10 m |
| Caminha→Aveiro | `downsample=4` | 10.719 km² | 31.435 km² | 44.878 km² | 6.714 km² | 1.12 m | 13.54 m |

The band areas barely change with resolution; the maximum does. The Caminha→Aveiro
maximum is not flooding of land: every depth over 5 m lies in about 1 ha of
dredged harbour basins at the mouth of the Lima, at Viana do Castelo, and near
the Douro mouth, below today's water level but not connected to the sea in the
DEM, so the model counts them as new land. They are too small to change the
band areas.

**How firm the regional figure is.** At about 2 m, a narrow opening in a dyke may
or may not be sampled. Before the mosaic's grid was fixed it shifted slightly
whenever the mosaic was rebuilt with other tiles, and basins changed class with
it: two near Cacia (40.70° N), 1.7 km² together, and four in the port and lagoon
of Gafanha near Ílhavo (40.66° N), 0.58 km² together, the largest 35 ha. Each came
out as existing water on one grid and as newly inundated land on another. At
50 cm none of them is connected to today's water, so this run has them right;
the Gafanha basins more than account for the rise from 3.0.0's 93.315 km², and
elsewhere small pieces moved both ways. Expect differences of 1–2% at this
resolution, and more for the figures for cars (see
[Access](impact.md#access-isolation-and-critical-sites)). Earlier boxes cut the flood short: one that ended at 8.60° W and
40.55° N, near Estarreja, Cacia and Vagos, gave 68.963 km², and one that ended at
41.87° N, across the Coura estuary at Caminha, gave 87.350 km².

**The Minho.** The survey covers a strip of the Spanish bank, so 3.3 km² of the
newly inundated land is in Spain and 90.4 km² in Portugal. The strip is narrow,
and the flood goes on beyond it. The box ends at 42.03° N, below Valença, because
the river surface upstream was surveyed above today's tide level: the model would
count that stretch of river as new land.

**Tiled total, corrected for overlap.** Tiles are padded by 500 m on each
interior side, so neighbours share a strip twice that wide. Summing the padded
tiles gives 105.182 km² net and 371.282 km² gross — an over-count of 12.2% and
9.6% respectively. The figures in the table are computed from tiles cropped to
their non-overlapping cores, so every pixel is counted exactly once.

Twenty-one of the 44 tiles report 0.000 km², not in error: they lie outside the DGT
coverage strip (open Atlantic or inland) or hold only ground the sea does not
reach. See
[Rectangular blocks along the coast](troubleshooting.md#rectangular-blocks-along-the-coast).

> **Superseded figure.** Earlier releases quoted 363.854 km² for
> Caminha→Aveiro, and 203.108 km² for a combined Espinho–Aveiro box. Those were
> *gross* extents from a single pass with no baseline subtraction, summed over
> overlapping tiles. They counted the Atlantic and the Ria de Aveiro as flooded
> and double-counted the tile overlaps, so they are not land at risk and should
> not be cited. The land-at-risk figure for Caminha→Aveiro under the same
> scenario is **93.747 km²** with the December 2026 tiles, over a larger box;
> 90.4 km² of it is in Portugal.

The net figure can depend on resolution, since a finer grid resolves narrow
channels and small low-lying parcels that a coarser one misses. At Espinho the
difference between 50 cm and 2 m turned out to be negligible, but that is a
result for this site and scenario, not a guarantee. Always quote the resolution
alongside the area.

## Caminha→Aveiro with published levels

`scenarios/caminha_aveiro.toml` now uses published levels instead of the single 3.53 m:

- **Scenario:** the 100-year extreme total water level for 2071–2100 under RCP8.5 of Antunes & Lemos (2025), 3.55 m above the datum at the Viana do Castelo tide gauge (41.683° N) and 3.22 m at the Aveiro gauge (40.65° N), interpolated by latitude between them and held beyond them (see [Method](method.md#a-level-that-varies-along-the-coast)). Viana do Castelo is the reference.
- **Today's water:** the highest astronomical tide at Leixões plus the 2024 mean sea level, 2.18 m above the datum along the whole coast, instead of 1.80 m.

| Run, `downsample=4`, 44 tiles | Newly inundated land | Baseline water | Gross |
|---|---|---|---|
| One level, 3.53 m; today's water 1.80 m (the table above) | 93.747 km² | 244.968 km² | 338.715 km² |
| Sloping level; today's water 1.80 m | 83.554 km² | 244.968 km² | 328.522 km² |
| **Sloping level; today's water 2.18 m** | **60.351 km²** | 268.171 km² | 328.522 km² |

Python and Julia give identical flood and depth rasters, and identical tags, on all 44 tiles. Each run took about half an hour.

The two changes account for the whole drop of 33.4 km²:

- **The slope, −10.2 km².** Against the single 3.53 m, the water is lower from just south of Viana do Castelo, by up to 0.31 m at Aveiro and to its south. Almost all of the loss is around the Ria de Aveiro: in the tiles between 40.45° N and 40.90° N the newly inundated land falls from 71.0 km² to 60.9 km². North of Viana do Castelo the level is 3.55 m instead of 3.53 m, and the area there rises slightly.
- **Today's water, −23.2 km².** Land between 1.80 m and 2.18 m that the sea reaches is now counted as today's water, not as new flooding. The gross area does not change.

Depth over the newly inundated land, static and an upper bound: 11.692 km² at 0–0.3 m, 31.266 km² at 0.3–1 m, 16.293 km² at 1–2 m and 1.101 km² above 2 m; mean 0.77 m. The maximum, 13.39 m, is in the dredged harbour basins described above.

**What these figures leave out.** Between the two gauges the level is an interpolation, not a published value. Both levels are for the open coast: inside the Ria de Aveiro the tide and surge arrive damped (Lopes et al. 2022), so the newly inundated land in the tiles between 40.45° N and 40.90° N, 44.7 km² or about three quarters of the total, is an upper bound until a dynamic model replaces the static level. As before, there are no waves, and low land that sluices or pumps keep dry today may be counted as existing water.

