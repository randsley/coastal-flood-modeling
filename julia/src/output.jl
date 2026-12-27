# GeoTIFF and HTML map output.


# Text for an HTML page, also safe inside a quoted JavaScript string.
escape_html(text) = replace(text, '&' => "&amp;", '<' => "&lt;", '>' => "&gt;",
                            '"' => "&quot;", '\'' => "&#x27;")


# GeoTIFF tag for the source of each part of the level.
const SOURCE_TAGS = Dict("tide" => "TIDE_SOURCE", "surge" => "SURGE_SOURCE",
                         "slr" => "SLR_REFERENCE", "level" => "LEVEL_SOURCE")

# Tags for the sources of the levels, if the scenario gives any. A published total
# water level also gets WATER_LEVEL_ZH, since the tags then have no tide, surge and
# rise to add up. A level that varies along the coast gets LEVEL_POINTS (or
# BASELINE_LEVEL_POINTS) and LEVEL_INTERPOLATION; its WATER_LEVEL_ZH and thresholds
# are those of the reference point. The names of the tags end in the region's
# abbreviations of its chart datum and of the DEM's datum: ZH and NMM (Cascais
# 1938) for Portugal.
function source_tags(metadata::Dict)
    chart = get(metadata, "region", PORTUGAL).chart_datum
    sources = get(metadata, "sources", Dict{String,String}())
    tags = Pair{String,String}[SOURCE_TAGS[part] => text for (part, text) in sources]
    points = get(metadata, "level_points", LevelPoint[])
    baseline_points = get(metadata, "baseline_points", LevelPoint[])
    (haskey(sources, "level") || !isempty(points)) &&
        push!(tags, "WATER_LEVEL_$chart" => @sprintf("%.3f", metadata["total_water_level"]))
    isempty(points) || push!(tags, "LEVEL_POINTS" => points_tag(points, chart))
    isempty(baseline_points) ||
        push!(tags, "BASELINE_LEVEL_POINTS" => points_tag(baseline_points, chart))
    isempty(points) && isempty(baseline_points) ||
        push!(tags, "LEVEL_INTERPOLATION" => INTERPOLATION)
    return tags
end


"""
    save_flood_geotiff(mask, geotransform, metadata, output_file; compress=true)

Save the classified flood mask as a GeoTIFF.

Band values: 0 dry land, 1 newly inundated land, 2 baseline water. The CRS, the
thresholds and the areas come from `metadata`.
"""
function save_flood_geotiff(mask::AbstractMatrix{UInt8}, geotransform::Vector{Float64},
                            metadata::Dict, output_file::String; compress::Bool=true)
    nx, ny = size(mask)
    datum = get(metadata, "region", PORTUGAL).dem_datum
    tags = (
        "CLASS_0" => "dry land",
        "CLASS_1" => "newly inundated land",
        "CLASS_2" => "baseline water",
        "FLOOD_THRESHOLD_$datum" => @sprintf("%.3f", metadata["flood_threshold"]),
        "BASELINE_THRESHOLD_$datum" => @sprintf("%.3f", metadata["baseline_threshold"]),
        "AREA_NEW_KM2" => @sprintf("%.6f", metadata["flooded_area_new_km2"]),
        "AREA_BASELINE_KM2" => @sprintf("%.6f", metadata["baseline_area_km2"]),
        "AREA_GROSS_KM2" => @sprintf("%.6f", metadata["flooded_area_gross_km2"]),
        source_tags(metadata)...,
    )

    ArchGDAL.create(output_file; driver=ArchGDAL.getdriver("GTiff"),
                    width=nx, height=ny, nbands=1, dtype=UInt8,
                    options=compress ? ["COMPRESS=LZW"] : String[]) do ds
        # ArchGDAL 0.10.12 takes a bare pointer to this array, and Julia 1.13
        # may then discard its contents (ArchGDAL issue 515).
        GC.@preserve geotransform ArchGDAL.setgeotransform!(ds, geotransform)
        isempty(metadata["crs"]) || ArchGDAL.setproj!(ds, metadata["crs"])
        for (key, value) in tags
            GDAL.gdalsetmetadataitem(ds, key, value, C_NULL)
        end
        band = ArchGDAL.getband(ds, 1)
        GDAL.gdalsetdescription(band, "flood class")
        ArchGDAL.setnodatavalue!(band, 255)
        ArchGDAL.write!(band, Matrix(mask))
    end
    println("✓ Saved to: $output_file")
    return output_file
end


"""
    save_depth_geotiff(depth, geotransform, metadata, output_file; compress=true)

Save flood depth over newly inundated land as a `Float32` GeoTIFF.

Values are metres of water above the ground; NoData (NaN) is everything else,
baseline water included. The depth may come from any source; `metadata` must
carry the statistics of [`depth_statistics`](@ref).
"""
function save_depth_geotiff(depth::AbstractMatrix{<:AbstractFloat},
                            geotransform::Vector{Float64}, metadata::Dict,
                            output_file::String; compress::Bool=true)
    nx, ny = size(depth)
    datum = get(metadata, "region", PORTUGAL).dem_datum
    tags = [
        "DEPTH" => "static: the scenario water level held indefinitely, an upper bound",
        "FLOOD_THRESHOLD_$datum" => @sprintf("%.3f", metadata["flood_threshold"]),
        "DEPTH_MAX_M" => @sprintf("%.3f", metadata["depth_max_m"]),
        "DEPTH_MEAN_M" => @sprintf("%.3f", metadata["depth_mean_m"]),
        "DEPTH_BANDS_M" => "0-0.3, 0.3-1, 1-2, >2 (each includes its upper limit)",
    ]
    for (i, km2) in enumerate(metadata["depth_band_km2"])
        push!(tags, "AREA_KM2_BAND_$i" => @sprintf("%.6f", km2))
    end
    append!(tags, source_tags(metadata))

    ArchGDAL.create(output_file; driver=ArchGDAL.getdriver("GTiff"),
                    width=nx, height=ny, nbands=1, dtype=Float32,
                    options=compress ? ["COMPRESS=LZW", "PREDICTOR=3"] : String[]) do ds
        # See save_flood_geotiff for why the geotransform is preserved.
        GC.@preserve geotransform ArchGDAL.setgeotransform!(ds, geotransform)
        isempty(metadata["crs"]) || ArchGDAL.setproj!(ds, metadata["crs"])
        for (key, value) in tags
            GDAL.gdalsetmetadataitem(ds, key, value, C_NULL)
        end
        band = ArchGDAL.getband(ds, 1)
        GDAL.gdalsetdescription(band, "flood depth (m)")
        ArchGDAL.setnodatavalue!(band, NaN)
        ArchGDAL.write!(band, Matrix{Float32}(depth))
    end
    println("✓ Saved to: $output_file")
    return output_file
end


# Newly inundated land by hazard band, shallow to deep, and baseline water, as
# RGBA. The same colours are used in the Python implementation.
const DEPTH_BAND_RGBA = ((254, 204, 92, 215), (253, 141, 60, 215),
                         (227, 26, 28, 215), (128, 0, 38, 215))
const NEW_LAND_RGBA = (227, 26, 28, 215)
const BASELINE_RGBA = (0, 90, 200, 110)

css(c) = @sprintf("rgba(%d, %d, %d, %.2f)", c[1], c[2], c[3], c[4] / 255)


"""
    flood_overlay_png(mask, depth=nothing)

Encode the classified mask as a base64 PNG data URL, colouring newly inundated
land by hazard band when a depth is given.
"""
function flood_overlay_png(mask::AbstractMatrix{UInt8}, depth=nothing)
    # Newly inundated land is the subject of the map, so it gets the strong
    # colours; baseline water is context.
    colour(c) = RGBA{N0f8}(c[1] / 255, c[2] / 255, c[3] / 255, c[4] / 255)
    clear = RGBA{N0f8}(0, 0, 0, 0)
    water = colour(BASELINE_RGBA)
    new_land = colour(NEW_LAND_RGBA)
    bands = map(colour, DEPTH_BAND_RGBA)

    pixel(v, d) = v == CLASS_BASELINE ? water :
                  v != CLASS_NEW ? clear :
                  d === nothing ? new_land : bands[depth_band(d)]

    # mask is (x, y); the PNG wants (row, column) with the first row in the
    # north, which is the first y because the latitude step is negative.
    image = if depth === nothing
        [pixel(v, nothing) for v in permutedims(mask)]
    else
        [pixel(v, d) for (v, d) in zip(permutedims(mask), permutedims(depth))]
    end

    buffer = IOBuffer()
    PNGFiles.save(buffer, image)
    return "data:image/png;base64," * base64encode(take!(buffer))
end


"""
    save_html_map(mask, metadata, output_file; map_center=nothing, zoom=12,
                  depth=nothing)

Write an interactive Leaflet map of the flood classes.

The overlay is placed on `metadata["bounds"]`, the extent actually read, which
is what keeps it registered with the basemap when the requested bounds ran past
the edge of the DEM.

With a `depth` in metres, newly inundated land is coloured by hazard band and the
statistics panel lists the area of each band.
"""
function save_html_map(mask::AbstractMatrix{UInt8}, metadata::Dict, output_file::String;
                       map_center=nothing, zoom::Int=12, depth=nothing)
    min_lon, min_lat, max_lon, max_lat = metadata["bounds"]

    if map_center === nothing
        center_lat = (min_lat + max_lat) / 2
        center_lon = (min_lon + max_lon) / 2
    else
        center_lat, center_lon = map_center
    end

    flood_overlay_url = flood_overlay_png(mask, depth)

    points = get(metadata, "level_points", LevelPoint[])
    # The text sits inside a single-quoted JavaScript string.
    slope_note = isempty(points) ? "" : replace(
        " at $(only(p.name for p in points if p.reference)); the level varies along " *
        "the coast (" * join(["$(p.name) $(@sprintf("%.2f", p.level_zh)) m"
                              for p in reverse(points)], ", ") *
        ") and is interpolated by latitude between these points",
        "\\" => "\\\\", "'" => "\\'")
    if depth === nothing
        legend_new = "'<i style=\"background: $(css(NEW_LAND_RGBA))\"></i> Newly inundated land<br>' +"
        depth_panel = ""
    else
        legend_new = "'<b>Newly inundated land, depth</b><br>' +\n" * join(
            ["                    '<i style=\"background: $(css(c))\"></i> $(label)<br>' +"
             for (c, label) in zip(DEPTH_BAND_RGBA, DEPTH_BAND_LABELS)], "\n")
        rows = join(@sprintf("%s: %.3f km²<br>", label, km2)
                    for (label, km2) in zip(DEPTH_BAND_LABELS, metadata["depth_band_km2"]))
        depth_panel = "'<hr>' +\n" *
            @sprintf("                    '<b>Depth over new land</b> (static, an upper bound): mean %.2f m, max %.2f m<br>' +\n",
                     metadata["depth_mean_m"], metadata["depth_max_m"]) *
            "                    '$(rows)' +"
    end

    area_new = round(metadata["flooded_area_new_km2"], digits=3)
    area_baseline = round(metadata["baseline_area_km2"], digits=3)
    area_gross = round(metadata["flooded_area_gross_km2"], digits=3)
    popup = "<b>Newly inundated land</b><br>$(area_new) km²"

    overlay_code = """
            // Pixel-perfect flood overlay from embedded PNG
            var floodBounds = [[$(min_lat), $(min_lon)], [$(max_lat), $(max_lon)]];
            var floodOverlay = L.imageOverlay(
                '$(flood_overlay_url)',
                floodBounds,
                {opacity: 1.0, interactive: true}
            ).addTo(map);

            floodOverlay.bindPopup("$(popup)");
        """

    pixel_w = round(metadata["pixel_size_m"][1], digits=2)
    pixel_h = round(metadata["pixel_size_m"][2], digits=2)
    region = get(metadata, "region", PORTUGAL)
    chart, datum = region.chart_datum, region.dem_datum
    levels_text = haskey(get(metadata, "sources", Dict{String,String}()), "level") ?
        "Total water level: $(metadata["total_water_level"])m ($chart)" :
        "Tide: $(metadata["tide_zh"])m + Surge: $(metadata["surge"])m + SLR: $(metadata["slr"])m"

    html_content = """
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Coastal Flood Simulation - Julia</title>
        <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
        <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
        <style>
            body { margin: 0; padding: 0; }
            #map { height: 100vh; width: 100vw; }
            .info {
                padding: 10px;
                background: white;
                border-radius: 5px;
                box-shadow: 0 0 15px rgba(0,0,0,0.2);
                max-width: 320px;
                font: 13px/1.4 system-ui, sans-serif;
            }
            .info h4 { margin: 0 0 5px; color: #777; }
            .info .headline { font-size: 16px; color: #b2171a; font-weight: 700; }
            .info .secondary { color: #555; }
            .legend {
                line-height: 18px;
                color: #555;
                background: white;
                padding: 10px;
                border-radius: 5px;
                box-shadow: 0 0 15px rgba(0,0,0,0.2);
                font: 13px/1.5 system-ui, sans-serif;
            }
            .legend i {
                width: 18px;
                height: 18px;
                float: left;
                margin-right: 8px;
            }
        </style>
    </head>
    <body>
        <div id="map"></div>
        <script>
            // Initialize map
            var map = L.map('map').setView([$(center_lat), $(center_lon)], $(zoom));

            // Street basemap (default). Esri's World Street Map is used
            // rather than tile.openstreetmap.org, whose volunteer-run servers
            // enforce a tile usage policy: to a client they consider
            // non-compliant they return HTTP 200 with an "Access blocked"
            // image rendered into the tile itself, so the map silently fills
            // with warning squares. Esri publishes these endpoints for general
            // use and needs no API key. (CARTO's now require one.)
            var streets = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
                attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, &copy; OpenStreetMap contributors',
                maxZoom: 19
            }).addTo(map);

            // Satellite basemap: Esri World Imagery, which publishes this
            // endpoint for exactly this use.
            var satellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
                attribution: 'Imagery &copy; Esri, Maxar, Earthstar Geographics',
                maxZoom: 19
            });

            $(overlay_code)

            // Add info box
            var info = L.control({position: 'topright'});
            info.onAdd = function (map) {
                this._div = L.DomUtil.create('div', 'info');
                this.update();
                return this._div;
            };
            info.update = function (props) {
                this._div.innerHTML = '<h4>Flood Simulation Results</h4>' +
                    '<div class="headline">Newly inundated land: $(area_new) km²</div>' +
                    '<div class="secondary">land dry today that floods under this scenario</div>' +
                    '<hr>' +
                    '<div class="secondary">' +
                    '<b>Baseline water today:</b> $(area_baseline) km²<br>' +
                    '<b>Gross below water level:</b> $(area_gross) km²<br>' +
                    '<i>(gross = new + baseline; it includes the sea and estuaries, so it is not land at risk)</i><br>' +
                    '<hr>' +
                    '<b>Scenario TWL:</b> $(round(metadata["total_water_level"], digits=2)) m ($chart) → $(round(metadata["flood_threshold"], digits=2)) m ($datum, the $(escape_html(region.dem_datum_name)) datum)$(slope_note)<br>' +
                    '<b>Baseline TWL:</b> $(round(metadata["baseline_water_level"], digits=2)) m ($chart) → $(round(metadata["baseline_threshold"], digits=2)) m ($datum)<br>' +
                    '<b>New / baseline pixels:</b> $(metadata["pixels_new"]) / $(metadata["pixels_baseline"])<br>' +
                    '<small>Pixel size: $(pixel_w)m × $(pixel_h)m' +
                    ' (downsample $(metadata["downsample"]))</small>' +
                    $(depth_panel)
                    '</div>';
            };
            info.addTo(map);

            // Add legend
            var legend = L.control({position: 'bottomright'});
            legend.onAdd = function (map) {
                var div = L.DomUtil.create('div', 'legend');
                div.innerHTML =
                    $(legend_new)
                    '<i style="background: $(css(BASELINE_RGBA))"></i> Already water today<br>';
                return div;
            };
            legend.addTo(map);

            // Layer control
            var baseMaps = {
                "Streets": streets,
                "Satellite": satellite
            };
            var overlayMaps = {
                "Flood Extent": floodOverlay
            };
            L.control.layers(baseMaps, overlayMaps).addTo(map);

            // Fit map to flood bounds
            map.fitBounds(floodBounds);
        </script>
        <div style="position: absolute; bottom: 10px; left: 50%; transform: translateX(-50%); z-index: 1000; background: white; padding: 5px; border-radius: 3px; font-size: 10px;">
            Generated with CoastalFlood.jl | $(levels_text)
            | Baseline: $(metadata["baseline_tide_zh"])m ($chart), $(metadata["baseline_source"])
        </div>
    </body>
    </html>
    """

    # Julia strings are UTF-8 and `write` emits their bytes unchanged, so the
    # "km²" and "×" in this document match the charset it declares.
    open(output_file, "w") do f
        write(f, html_content)
    end

    println("✓ HTML map saved to: $output_file")
    return output_file
end
