# Other countries

The flood calculation works on any coast with terrain in EPSG:4326 and heights in metres. What depends on the country is data, in a **region file**. The package comes with one for Portugal, [`portugal.toml`](https://github.com/randsley/coastal-flood-modeling/blob/main/python/coastal_flood/portugal.toml), and uses it unless the scenario names another:

```toml
# scenario file
dem = "dem.vrt"
region = "my_country.toml"     # relative to the scenario file
```

Portugal's values are not used elsewhere by accident: a scenario centred outside the region's `bounds` is an error. So is a misspelt or missing setting, and so is using something the region file does not have, such as a census layer with no `[census]` table.

From code, load the file and pass it on. Both languages read the same files:

=== "Julia"

    ```julia
    region = load_region("my_country.toml")
    run_simulation_on_vrt("dem.vrt", 2.1, 0.8, 0.5, bounds; region, datum_offset=1.5)
    max_damage_eur_m2("residential"; region)
    ```

=== "Python"

    ```python
    region = load_region("my_country.toml")
    run_simulation_on_vrt("dem.vrt", 2.1, 0.8, 0.5, bounds, region=region,
                          datum_offset=1.5)
    max_damage_eur_m2("residential", region)
    ```

## Writing a region file

For flood extent and depth, this is enough:

```toml
name = "My country"
bounds = [4.0, 57.8, 31.5, 71.5]   # min_lon, min_lat, max_lon, max_lat
terrain = "Mapping agency"         # optional, for the credits

[datum]
chart = "CD"                       # abbreviation of the tides' chart datum
dem = "TVD"                        # abbreviation of the terrain's vertical datum
dem_name = "Terrain datum 1950"    # its name in full
# offset = 1.5                     # chart datum to terrain datum, m; optional
```

The abbreviations appear in the maps and in the names of the GeoTIFF tags (`FLOOD_THRESHOLD_TVD`). The scenario's settings keep their names: `tide_zh` and `level_zh` are heights above the chart datum, whichever it is, and a scenario file always gives its own `datum_offset`.

The other tables are needed only for what they describe:

| Table | Needed for | Settings |
|---|---|---|
| `[damage]` | `[exposure]` | `source`; `value_year` and `price_year`; `price_index` (the index in those two years) with `price_source`, which can be left out if the years are the same; `depths_m`, rising from 0; `[damage.max_eur_m2]` and `[damage.curves]`, each with `residential`, `commercial` and `industrial` |
| `[census]` | `exposure.census` | `name`, `source`, and the names of the layer's fields: `id`, `buildings`, `residents`, `residents_65` |
| `[landuse]` | `exposure.landuse` | `name`; `tag`, written before the code in `class_source`; `field`, a regular expression for the field with the code; `classes`, pairs of code prefix and class, of which the first match counts; `uninhabited`, prefixes where an untagged building is not a home |
| `[municipalities]` | the report's table by municipality | `names`, a CSV file with the columns `code,name`; `code_length`, how many leading characters of a census section's code are the municipality's |
| `[report]` | the report | `languages`, of `pt` and `en` (without the table, English); `[report.pt]` and `[report.en]` can give the wording of `terrain`, `census`, `census_unit`, `damage` and `price_index`, an example `lagoon`, and a `note` |

Copying `portugal.toml` and replacing the values is the easiest start. The [JRC database](https://doi.org/10.2760/16510) its damage values come from covers other countries too, with curves by continent.

## Limits

- Damage is in **euros**. Values in another currency must be converted first.
- The report is written in Portuguese and English only; the maps are in English.
- Buildings are classed by OpenStreetMap tags, the same everywhere, and are taken to be residential when nothing says otherwise.
- Portugal is the only region file that comes with real values. The one the tests use, `parity/regions/testland.toml`, is made up.
