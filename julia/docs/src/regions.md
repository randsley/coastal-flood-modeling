# Regions

```@meta
DocTestSetup = :(using CoastalFlood)
```

The flood calculation works on any coast. What depends on the country is data, in a region file: a TOML file that [`load_region`](@ref) reads into a [`Region`](@ref). The package comes with one, for Portugal, which is the default.

```jldoctest regions
julia> PORTUGAL
Region("Portugal")

julia> round(max_damage_eur_m2("residential"); digits=2)
954.73

julia> damage_fraction(0.5, "residential")
0.25
```

Every function that uses such values takes a `region` keyword, and a scenario file names its region with `region = "FILE"`:

```julia
norway = load_region("norway.toml")
max_damage_eur_m2("residential"; region=norway)
run_simulation_on_vrt("dem.vrt", 2.1, 0.8, 0.5, bounds; region=norway, datum_offset=1.5)
```

Portugal's values are not used elsewhere by accident. A run centred outside the region's bounds is an error, and so is asking for something the region file does not have:

```jldoctest regions
julia> run_simulation_on_vrt("dem.vrt", 2.1, 0.8, 0.5, (4.7, 52.9, 4.8, 53.0))
ERROR: ArgumentError: 4.750, 52.950 is outside Portugal, whose datum, prices and census would be used; give the region file of the place
[...]
```

The smallest region file has a name, bounds and the names of the two vertical datums, and is enough for flood extent and depth:

```toml
name = "Norway"
bounds = [4.0, 57.8, 31.5, 71.5]

[datum]
chart = "CD"          # abbreviations, used in the names of GeoTIFF tags
dem = "NN2000"
dem_name = "NN2000"
```

The further tables, `[damage]`, `[census]`, `[landuse]`, `[municipalities]` and `[report]`, are described on the [project site](https://randsley.github.io/coastal-flood-modeling/regions/).
