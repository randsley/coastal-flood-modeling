# GeoTIFF and HTML map output.


"""
    save_flood_geotiff(mask, geotransform, metadata, output_file; compress=true)

Save the classified flood mask as a GeoTIFF.

Band values: 0 dry land, 1 newly inundated land, 2 baseline water. The CRS, the
thresholds and the areas come from `metadata`.
"""
function save_flood_geotiff(mask::AbstractMatrix{UInt8}, geotransform::Vector{Float64},
                            metadata::Dict, output_file::String; compress::Bool=true)
    nx, ny = size(mask)
    tags = (
        "CLASS_0" => "dry land",
        "CLASS_1" => "newly inundated land",
        "CLASS_2" => "baseline water",
        "FLOOD_THRESHOLD_NMM" => @sprintf("%.3f", metadata["flood_threshold"]),
        "BASELINE_THRESHOLD_NMM" => @sprintf("%.3f", metadata["baseline_threshold"]),
        "AREA_NEW_KM2" => @sprintf("%.6f", metadata["flooded_area_new_km2"]),
        "AREA_BASELINE_KM2" => @sprintf("%.6f", metadata["baseline_area_km2"]),
        "AREA_GROSS_KM2" => @sprintf("%.6f", metadata["flooded_area_gross_km2"]),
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
    flood_overlay_png(mask)

Encode the classified mask as a base64 PNG data URL.
"""
function flood_overlay_png(mask::AbstractMatrix{UInt8})
    # Newly inundated land is the subject of the map, so it gets the strong
    # colour; baseline water is context.
    colour(r, g, b, a) = RGBA{N0f8}(r / 255, g / 255, b / 255, a / 255)
    clear = colour(0, 0, 0, 0)
    new_land = colour(227, 26, 28, 215)
    water = colour(0, 90, 200, 110)

    # mask is (x, y); the PNG wants (row, column) with the first row in the
    # north, which is the first y because the latitude step is negative.
    image = [v == CLASS_NEW ? new_land : v == CLASS_BASELINE ? water : clear
             for v in permutedims(mask)]

    buffer = IOBuffer()
    PNGFiles.save(buffer, image)
    return "data:image/png;base64," * base64encode(take!(buffer))
end


"""
    save_html_map(mask, metadata, output_file; map_center=nothing, zoom=12)

Write an interactive Leaflet map of the flood classes.

The overlay is placed on `metadata["bounds"]`, the extent actually read, which
is what keeps it registered with the basemap when the requested bounds ran past
the edge of the DEM.
"""
function save_html_map(mask::AbstractMatrix{UInt8}, metadata::Dict, output_file::String;
                       map_center=nothing, zoom::Int=12)
    min_lon, min_lat, max_lon, max_lat = metadata["bounds"]

    if map_center === nothing
        center_lat = (min_lat + max_lat) / 2
        center_lon = (min_lon + max_lon) / 2
    else
        center_lat, center_lon = map_center
    end

    flood_overlay_url = flood_overlay_png(mask)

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
                    '<b>Scenario TWL:</b> $(round(metadata["total_water_level"], digits=2)) m (ZH) → $(round(metadata["flood_threshold"], digits=2)) m (NMM)<br>' +
                    '<b>Baseline TWL:</b> $(round(metadata["baseline_water_level"], digits=2)) m (ZH) → $(round(metadata["baseline_threshold"], digits=2)) m (NMM)<br>' +
                    '<b>New / baseline pixels:</b> $(metadata["pixels_new"]) / $(metadata["pixels_baseline"])<br>' +
                    '<small>Pixel size: $(pixel_w)m × $(pixel_h)m' +
                    ' (downsample $(metadata["downsample"]))</small>' +
                    '</div>';
            };
            info.addTo(map);

            // Add legend
            var legend = L.control({position: 'bottomright'});
            legend.onAdd = function (map) {
                var div = L.DomUtil.create('div', 'legend');
                div.innerHTML =
                    '<i style="background: rgba(227, 26, 28, 0.85)"></i> Newly inundated land<br>' +
                    '<i style="background: rgba(0, 90, 200, 0.45)"></i> Already water today<br>';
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
            Generated with CoastalFlood.jl | Tide: $(metadata["tide_zh"])m + Surge: $(metadata["surge"])m + SLR: $(metadata["slr"])m
            | Baseline: $(metadata["baseline_tide_zh"])m (ZH), $(metadata["baseline_source"])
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
