# Buildings, residents and access

The damage values, census, land use and municipalities described here are Portugal's. For another country they come from its region file: see [Other countries](regions.md).

## Buildings and damage

With an `[exposure]` table, a run also assesses every building on the depth raster:

```toml
[exposure]
buildings = "espinho_buildings.gpkg"   # polygons in the DEM's CRS (EPSG:4326)
# layer = "multipolygons"              # optional; the default for .osm.pbf
landuse = "espinho_cos2025.gpkg"       # optional: DGT COS, also in EPSG:4326
census = "espinho_bgri.gpkg"           # optional: INE BGRI 2021, also in EPSG:4326
```

The buildings are normally OpenStreetMap footprints (ODbL, © OpenStreetMap contributors). GDAL reads a whole `.osm.pbf` before filtering it, so cut an extract for the region first:

```bash
ogr2ogr -spat -8.70 40.95 -8.60 41.03 -where "building IS NOT NULL" \
    espinho_buildings.gpkg portugal-latest.osm.pbf multipolygons
```

- **Pixels.** A building takes the depth pixels whose centres fall inside it; one too small to contain a centre takes the pixel under it. It is *affected* if any of them is wet. Baseline water has no depth, so a building standing in it is not counted.
- **Class.** From the OSM `building` tag (house, apartments → residential; retail, school, church → commercial; warehouse, shed → industrial; roof, ruins → counted but not damaged), else from `shop`, `office`, `tourism` or `amenity` (commercial) or `craft` or `man_made` (industrial). If no tag decides, as for a plain `building=yes`, the class comes from the land use where the building stands (below), and failing that is residential, as most buildings in Portugal are. `class_source` records the tag, the land-use code (`cos:1.2.1.2`) or `default`.
- **Land use.** With `landuse` set, from DGT's *Carta de Uso e Ocupação do Solo* (COS, series 2): residential areas (1.1) → residential; commerce, tourism and public facilities (1.2.1.2, 1.2.2, 1.3) → commercial; industry, farm installations, utilities, ports, airports and quarries (1.2.1.1, 1.2.3, 1.4, 1.5.2, 1.5.3, 1.6) → industrial. Roads, green space, farmland and forest say little about a building and change nothing. An untagged building in wetland or water (8, 9) is not counted as a dwelling.
- **Damage.** The JRC European depth–damage curve of the class gives the share of the maximum damage at each pixel's depth (0 where dry); the building's damage is the mean share × footprint area × the JRC maximum damage for Portugal (structure plus contents): 617.68 €/m² residential, 870.86 commercial and 720.11 industrial, in 2010 euros ([Huizinga et al. 2017](https://doi.org/10.2760/16510)). These are brought to **2025 prices** with INE's construction cost index for new housing (ICCHN, via Eurostat `sts_copi_a`: 81.0 in 2010, 125.2 in 2025, a factor of 1.546).
- **An upper bound, and an estimate.** The depth is static, and the JRC values are national averages from construction costs; the figures compare scenarios and places, they do not price a particular building.

Outputs are `buildings.gpkg` (affected buildings, with `class`, `footprint_m2`, `flooded_share`, `depth_max_m`, `depth_mean_m`, `damage_fraction` and `damage_eur`; the sources are in the layer metadata) and `buildings_by_class.csv`.

The COS 2025 GeoPackage (876 MB, CC BY 4.0, "Fonte: Direção-Geral do Território (DGT)") is a public download; cut and reproject the region:

```bash
curl -O https://geo2.dgterritorio.gov.pt/cos/S2/COS2025/COS2025v1-S2-gpkg.zip
unzip COS2025v1-S2-gpkg.zip
ogr2ogr -t_srs EPSG:4326 -spat -8.70 40.95 -8.60 41.03 -spat_srs EPSG:4326 \
    -nln cos -nlt MULTIPOLYGON espinho_cos2025.gpkg cos2025v1.gpkg cos2025v1
```

## Residents, by census section

With `census` set, the run also totals the buildings per census subsection of INE's BGRI 2021 (Censos 2021, CC BY 4.0) and writes `sections.csv`. INE offers one GeoPackage per municipality at [mapas.ine.pt](https://mapas.ine.pt/), in the national projection; reproject and join those the region touches:

```bash
for code in 0107 0109 0115 1317; do   # Espinho, Santa Maria da Feira, Ovar, Gaia
    curl -O https://mapas.ine.pt/download/filesGPG/2021/municipios/BGRI2021_$code.zip
    unzip BGRI2021_$code.zip '*.gpkg'
    ogr2ogr -append -t_srs EPSG:4326 -spat -8.70 40.95 -8.60 41.03 \
        -spat_srs EPSG:4326 -nln bgri -nlt MULTIPOLYGON \
        espinho_bgri.gpkg BGRI2021_$code.gpkg
done
```

- **Residents are an estimate.** The census does not say which building people live in, so a section's residents are shared among its dwellings (residential buildings other than garages, and other than untagged ones in wetland or water) by footprint area, whatever their height. Those of every affected dwelling count, even if only a corner is wet.
- **Unmapped buildings are not counted.** OpenStreetMap is incomplete. The run prints how many buildings it has against the census count, over the sections wholly inside the raster, and how many residents live in sections without a mapped dwelling; `sections.csv` has both counts per section. OSM may draw a terrace as one building, or count sheds the census leaves out, so the ratio is a guide.
- **Edges.** `whole` is 0 for a section the raster's edge cuts, some of whose buildings may be missing.

## Access, isolation and critical sites

An `[access]` table, which needs an `[exposure]` table, works out who can no longer be reached by road:

```toml
[access]
network = "ca_network.gpkg"      # roads and critical sites
# sites = "sites.csv"            # optional: your own list, instead of OSM's
# emergency_depth = 0.5          # deepest water an emergency vehicle can cross, m
# car_depth = 0.3                # and a car
# detour = 2000                  # extra distance that makes a long detour, m
```

One command extracts the network from an [OpenStreetMap extract](https://download.geofabrik.de/europe/portugal.html), and both languages read the result. Take in more than the flood map, since detours and the nearest fire station may lie outside it:

```bash
uv run coastal-flood build-network portugal-latest.osm.pbf \
    --bounds -9.0 40.4 -8.3 42.0 --output ca_network.gpkg
```

- **Roads** are those open to motor vehicles, without tracks and pedestrian streets. One-way streets are respected. A stretch of at most 50 m closes to a vehicle when the depth anywhere along it exceeds the vehicle's limit. Bridges and tunnels never close themselves, since the DEM shows the ground and not the road, but the roads leading to them can.
- **The figures for cars are the least certain.** Many roads lie close to the 0.3 m limit for cars, so a few centimetres of terrain open or close them, and where such a road is the only way in, a whole neighbourhood changes with it. In Caminha→Aveiro, reading the same terrain on a slightly different grid (pixels 0.6% larger, before the mosaic's grid was fixed) changed the residents cut off from cars by 13%, from 16,786 to 14,795, while those cut off from emergency vehicles changed by less than 0.1%. Treat the figures for cars as an indication, and the emergency figures as the main result.
- **Depth limits** are the still-water limits for a small passenger car (0.3 m) and a large 4WD (0.5 m) in Smith, Modra, Tucker & Cox (2017), *Vehicle Stability Testing for Flood Flows*, [WRL Technical Report 2017/07](https://www.unsw.edu.au/content/dam/pdfs/engineering/civil-environmental/water-research-laboratory/publications/WRL-TR2017-07-Vehicle-Stability-Testing-for-Flood-Flows.pdf), Table ES-1. Moving water makes lower depths dangerous.
- **Access** is the shortest route from any fire or ambulance station to the road vertex nearest to the building, compared with the route on dry roads: `reachable`, `detour` (over 2 km longer), `cut_off`, or `unknown` (no road within 250 m, or no route even when dry). A flooded station sends no vehicles.
- **Sites** are schools, kindergartens, hospitals, health centres, care homes, and fire and ambulance stations. Each is `flooded` (its building, or failing that its position, has any depth), `cut_off` from emergency vehicles, or `operational`.
- **Your own sites** go in a CSV with the columns `name`, `category`, `lon`, `lat` and optionally `site_id`. The categories are `school`, `kindergarten`, `hospital`, `health_centre`, `care_home`, `fire_station` and `ambulance_station`. The list replaces OSM's, so it must include the stations.

OSM does not say which fire stations are private brigades (factories, the airport), so these count as stations too. The roads are © OpenStreetMap contributors, ODbL.
