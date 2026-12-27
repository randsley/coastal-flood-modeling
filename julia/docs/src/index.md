# CoastalFlood.jl

Connected coastal flooding on high-resolution terrain: which land that is dry today floods at a given water level, how deep, and what that does to buildings, residents and road access.

This manual documents the Julia package's functions. The method, the data, the outputs and worked results are on the [project site](https://randsley.github.io/coastal-flood-modeling/); a Python package in the same repository gives the same results.

```julia
using Pkg
Pkg.add("CoastalFlood")
```

## Two ways to run it

A scenario file describes a whole run, and [`run_config`](@ref) writes every output:

```julia
using CoastalFlood
run_config("scenarios/espinho.toml")
```

The functions can also be called one by one. The terrain is any raster GDAL reads, in EPSG:4326, with heights in metres:

```julia
bounds = (-8.70, 40.95, -8.60, 41.03)   # min_lon, min_lat, max_lon, max_lat
mask, depth, geotransform, metadata = run_simulation_on_vrt(
    "portugal_coast_wgs84.vrt", 3.8, 0.6, 1.13, bounds; return_depth=true)
metadata["flooded_area_new_km2"]
save_flood_geotiff(mask, geotransform, metadata, "flood.tif")
```

## Conventions

- Arrays are indexed `(x, y)`, longitude first, as ArchGDAL reads them.
- Water levels are in metres above chart datum; `datum_offset` takes them to the terrain's vertical datum. Names ending in `_zh` date from Hydrographic Zero, Portugal's chart datum, and hold the chart datum of whichever region is used.
- Damage is in euros.
- What depends on the country (datums, damage values, census fields, land-use codes, municipalities) comes from a [`Region`](@ref). The default is Portugal, and it is refused elsewhere: see [Regions](@ref).
