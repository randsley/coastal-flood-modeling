# Troubleshooting

## Out of memory
Raise `downsample`, split the region into [tiles](tiling.md), or use smaller tiles. Budget at least `pixels × 12 bytes` per window: the DEM and the working arrays of the flooding pass.

## Missing data
- DGT DEMs use -9999 or metadata nodata values (the WGS84 VRT built here reports -999)
- Replaced with 9999 (high elevation) to prevent false flooding
- Values < -100m treated as nodata (Portugal has no such elevations)

## Rectangular blocks along the coast

The flooded extent has straight, stair-stepped edges offshore and the occasional rectangular hole. These are **the limit of DEM coverage, not a NoData-handling bug**.

The DGT tiles are 1 km squares and the mosaic covers only a coastal strip, so the data simply stops offshore on the tile grid; individual tiles can also be missing from a download. Outside coverage the VRT returns NoData, which is mapped to 9999 m and therefore never floods — correct behaviour, with an artificial-looking straight edge where the flooded sea meets the uncovered sea.

Run `uv run coastal-flood coverage --config scenarios/caminha_aveiro.toml --mosaic portugal_coast_mosaic.vrt` to print the tile footprint and a breakdown of what the flood perimeter borders on. With the December 2026 tiles, over the Caminha→Aveiro region it reports 2,906 DGT tiles present out of the 6,981 that would fill the bounding rectangle (41.6%), six missing tiles enclosed by coverage (a gap between two of the download boxes that the flood does not reach), and a gross flood perimeter of which **9.1% abuts NoData** and 90.9% abuts dry land. The NoData share is nearly all the straight offshore edge, with some along the Minho, where the survey ends a little way into Spain; the rest is real shoreline.

The fix, if the edges matter for your map, is to download the missing DGT tiles or to clip the output to a coastline polygon.

The same coverage limit is why water is seeded from the edge of coverage and not only from the edge of the window: the mosaic is a diagonal strip, so for most of the region the sea lies *inside* the window and simply stops where the survey stops. With an earlier, smaller download, seeding only from the window border found 0.3% of the region connected, and seeding from the coverage boundary as well found 8.3%.

## Flooded area looks far too large
Check which figure you are reading. `flooded_area_gross_km2` includes the sea and the estuaries. The land-at-risk figure is `flooded_area_new_km2`.
