"""GeoTIFF and HTML map output."""

import base64
from html import escape
from io import BytesIO

import numpy as np
import rasterio
from PIL import Image

from .depth import DEPTH_BAND_LABELS, depth_band_index
from .levels import INTERPOLATION, points_tag
from .region import PORTUGAL
from .simulation import CLASS_BASELINE, CLASS_NEW

# Newly inundated land by hazard band, shallow to deep, and baseline water, as
# RGBA. The same colours are used in the Julia implementation.
DEPTH_BAND_RGBA = ((254, 204, 92, 215), (253, 141, 60, 215),
                   (227, 26, 28, 215), (128, 0, 38, 215))
NEW_LAND_RGBA = (227, 26, 28, 215)
BASELINE_RGBA = (0, 90, 200, 110)


def save_flood_geotiff(flood_mask, transform, metadata, output_file, compress=True):
    """
    Save the classified flood mask as a GeoTIFF.

    Band values: 0 dry land, 1 newly inundated land, 2 baseline water.

    Parameters
    ----------
    flood_mask : numpy.ndarray
    transform : rasterio.Affine
    metadata : dict
        Simulation metadata (used for the CRS and for raster tags).
    output_file : str
    compress : bool, optional
    """
    save_array = flood_mask.astype(np.uint8)
    datum = metadata.get("region", PORTUGAL).dem_datum

    profile = {
        'driver': 'GTiff',
        'height': save_array.shape[0],
        'width': save_array.shape[1],
        'count': 1,
        'dtype': save_array.dtype,
        'crs': metadata['crs'],
        'transform': transform,
        'nodata': 255,
    }

    if compress:
        profile['compress'] = 'lzw'

    with rasterio.open(output_file, 'w', **profile) as dst:
        dst.write(save_array, 1)
        dst.update_tags(
            CLASS_0='dry land',
            CLASS_1='newly inundated land',
            CLASS_2='baseline water',
            **{f"FLOOD_THRESHOLD_{datum}": f"{metadata['flood_threshold']:.3f}",
               f"BASELINE_THRESHOLD_{datum}": f"{metadata['baseline_threshold']:.3f}"},
            AREA_NEW_KM2=f"{metadata['flooded_area_new_km2']:.6f}",
            AREA_BASELINE_KM2=f"{metadata['baseline_area_km2']:.6f}",
            AREA_GROSS_KM2=f"{metadata['flooded_area_gross_km2']:.6f}",
            **source_tags(metadata),
        )
        dst.set_band_description(1, 'flood class')
    print(f"✓ Saved to: {output_file}")


#: GeoTIFF tag for the source of each part of the level.
SOURCE_TAGS = {"tide": "TIDE_SOURCE", "surge": "SURGE_SOURCE",
               "slr": "SLR_REFERENCE", "level": "LEVEL_SOURCE"}


def source_tags(metadata):
    """
    Tags for the sources of the levels, if the scenario gives any. A published
    total water level also gets WATER_LEVEL_ZH, since the tags then have no tide,
    surge and rise to add up. A level that varies along the coast gets
    LEVEL_POINTS (or BASELINE_LEVEL_POINTS) and LEVEL_INTERPOLATION; its
    WATER_LEVEL_ZH and thresholds are those of the reference point. Heights are in metres. The names of the tags
    end in the region's abbreviations of its chart datum and of the DEM's datum:
    ZH and NMM (Cascais 1938) for Portugal.
    """
    region = metadata.get("region", PORTUGAL)
    total = f"WATER_LEVEL_{region.chart_datum}"
    sources = metadata.get("sources") or {}
    tags = {SOURCE_TAGS[part]: text for part, text in sources.items()}
    if "level" in sources:
        tags[total] = f"{metadata['total_water_level']:.3f}"
    for key, name in (("level_points", "LEVEL_POINTS"),
                      ("baseline_points", "BASELINE_LEVEL_POINTS")):
        if metadata.get(key):
            tags[name] = points_tag(metadata[key], region.chart_datum)
            tags["LEVEL_INTERPOLATION"] = INTERPOLATION
    if metadata.get("level_points"):
        tags[total] = f"{metadata['total_water_level']:.3f}"
    return tags


def save_depth_geotiff(depth, transform, metadata, output_file, compress=True):
    """
    Save flood depth over newly inundated land as a float32 GeoTIFF.

    Values are metres of water above the ground; NoData (NaN) is everything
    else, baseline water included. The depth may come from any source.

    Parameters
    ----------
    depth : numpy.ndarray
        Depth in metres, NaN where there is none.
    transform : rasterio.Affine
    metadata : dict
        Simulation metadata, with the statistics of `depth_statistics`.
    output_file : str
    compress : bool, optional
    """
    profile = {
        'driver': 'GTiff',
        'height': depth.shape[0],
        'width': depth.shape[1],
        'count': 1,
        'dtype': 'float32',
        'crs': metadata['crs'],
        'transform': transform,
        'nodata': float('nan'),
    }
    if compress:
        profile.update(compress='lzw', predictor=3)

    datum = metadata.get("region", PORTUGAL).dem_datum
    tags = {
        "DEPTH": "static: the scenario water level held indefinitely, an upper bound",
        f"FLOOD_THRESHOLD_{datum}": f"{metadata['flood_threshold']:.3f}",
        "DEPTH_MAX_M": f"{metadata['depth_max_m']:.3f}",
        "DEPTH_MEAN_M": f"{metadata['depth_mean_m']:.3f}",
        "DEPTH_BANDS_M": "0-0.3, 0.3-1, 1-2, >2 (each includes its upper limit)",
    }
    for i, km2 in enumerate(metadata["depth_band_km2"], start=1):
        tags[f"AREA_KM2_BAND_{i}"] = f"{km2:.6f}"
    tags.update(source_tags(metadata))

    with rasterio.open(output_file, 'w', **profile) as dst:
        dst.write(depth.astype(np.float32), 1)
        dst.update_tags(**tags)
        dst.set_band_description(1, 'flood depth (m)')
    print(f"✓ Saved to: {output_file}")


def _flood_overlay_png(flood_mask, depth=None):
    """Encode the classified mask as a base64 PNG data URL."""
    height, width = flood_mask.shape
    img_data = np.zeros((height, width, 4), dtype=np.uint8)

    # Newly inundated land is the subject of the map, so it gets the strong
    # colours; baseline water is context.
    img_data[flood_mask == CLASS_BASELINE] = BASELINE_RGBA
    new = flood_mask == CLASS_NEW
    if depth is None:
        img_data[new] = NEW_LAND_RGBA
    else:
        bands = depth_band_index(depth[new])
        img_data[new] = np.asarray(DEPTH_BAND_RGBA, dtype=np.uint8)[bands]

    buffer = BytesIO()
    Image.fromarray(img_data).save(buffer, format='PNG')
    return ("data:image/png;base64,"
            + base64.b64encode(buffer.getvalue()).decode('ascii'))


def save_html_map(flood_mask, metadata, output_file, map_center=None, zoom=12,
                  depth=None):
    """
    Write an interactive Leaflet map of the flood classes.

    The overlay is placed on `metadata["bounds"]`, the extent actually read,
    which is what keeps it registered with the basemap when the requested
    bounds ran past the edge of the DEM.

    Parameters
    ----------
    flood_mask : numpy.ndarray
        Classified mask.
    metadata : dict
    output_file : str
    map_center : tuple, optional
        (lat, lon); derived from the bounds if omitted.
    zoom : int, optional
    depth : numpy.ndarray, optional
        Depth in metres. Colours newly inundated land by hazard band, and the
        statistics panel then lists the area of each band.
    """
    min_lon, min_lat, max_lon, max_lat = metadata["bounds"]

    if map_center is None:
        center_lat = (min_lat + max_lat) / 2
        center_lon = (min_lon + max_lon) / 2
    else:
        center_lat, center_lon = map_center

    flood_overlay_url = _flood_overlay_png(flood_mask, depth)

    def css(rgba):
        return f"rgba({rgba[0]}, {rgba[1]}, {rgba[2]}, {rgba[3] / 255:.2f})"

    points = metadata.get("level_points") or []
    reference = next((p["name"] for p in points if p["reference"]), None)
    # The text sits inside a single-quoted JavaScript string.
    slope_note = "" if not points else (
        f" at {reference}; the level varies along the coast ("
        + ", ".join(f"{p['name']} {p['level_zh']:.2f} m" for p in reversed(points))
        + ") and is interpolated by latitude between these points"
    ).replace("\\", "\\\\").replace("'", "\\'")
    if depth is None:
        legend_new = (f"'<i style=\"background: {css(NEW_LAND_RGBA)}\"></i> "
                      "Newly inundated land<br>' +")
        depth_panel = ""
    else:
        legend_new = "'<b>Newly inundated land, depth</b><br>' +\n" + "\n".join(
            f"                '<i style=\"background: {css(rgba)}\"></i> {label}<br>' +"
            for rgba, label in zip(DEPTH_BAND_RGBA, DEPTH_BAND_LABELS))
        rows = "".join(
            f"{label}: {km2:.3f} km²<br>"
            for label, km2 in zip(DEPTH_BAND_LABELS, metadata["depth_band_km2"]))
        depth_panel = (
            "'<hr>' +\n"
            f"                '<b>Depth over new land</b> (static, an upper bound): "
            f"mean {metadata['depth_mean_m']:.2f} m, max {metadata['depth_max_m']:.2f} m<br>' +\n"
            f"                '{rows}' +")

    popup = (f"<b>Newly inundated land</b><br>"
             f"{metadata['flooded_area_new_km2']:.3f} km²")

    overlay_code = f"""
            // Pixel-perfect flood overlay from embedded PNG
            var floodBounds = [[{min_lat}, {min_lon}], [{max_lat}, {max_lon}]];
            var floodOverlay = L.imageOverlay(
                '{flood_overlay_url}',
                floodBounds,
                {{opacity: 1.0, interactive: true}}
            ).addTo(map);

            floodOverlay.bindPopup("{popup}");
        """

    region = metadata.get("region", PORTUGAL)
    levels_text = (f'Total water level: {metadata["total_water_level"]}m '
                   f'({region.chart_datum})'
                   if "level" in (metadata.get("sources") or {}) else
                   f'Tide: {metadata["tide_zh"]}m + Surge: {metadata["surge"]}m '
                   f'+ SLR: {metadata["slr"]}m')
    html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Coastal Flood Simulation - Python</title>
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <style>
        body {{ margin: 0; padding: 0; }}
        #map {{ height: 100vh; width: 100vw; }}
        .info {{
            padding: 10px;
            background: white;
            border-radius: 5px;
            box-shadow: 0 0 15px rgba(0,0,0,0.2);
            max-width: 320px;
            font: 13px/1.4 system-ui, sans-serif;
        }}
        .info h4 {{ margin: 0 0 5px; color: #777; }}
        .info .headline {{ font-size: 16px; color: #b2171a; font-weight: 700; }}
        .info .secondary {{ color: #555; }}
        .legend {{
            line-height: 18px;
            color: #555;
            background: white;
            padding: 10px;
            border-radius: 5px;
            box-shadow: 0 0 15px rgba(0,0,0,0.2);
            font: 13px/1.5 system-ui, sans-serif;
        }}
        .legend i {{
            width: 18px;
            height: 18px;
            float: left;
            margin-right: 8px;
        }}
    </style>
</head>
<body>
    <div id="map"></div>
    <script>
        // Initialize map
        var map = L.map('map').setView([{center_lat}, {center_lon}], {zoom});

        // Street basemap (default). Esri's World Street Map is used rather
        // than tile.openstreetmap.org, whose volunteer-run servers enforce a
        // tile usage policy: to a client they consider non-compliant they
        // return HTTP 200 with an "Access blocked" image rendered into the
        // tile itself, so the map silently fills with warning squares. Esri
        // publishes these endpoints for general use and needs no API key.
        // (CARTO's basemaps now require one, so they are not an option.)
        var streets = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, &copy; OpenStreetMap contributors',
            maxZoom: 19
        }}).addTo(map);

        // Satellite basemap: Esri World Imagery, which publishes this endpoint
        // for exactly this use.
        var satellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            attribution: 'Imagery &copy; Esri, Maxar, Earthstar Geographics',
            maxZoom: 19
        }});

        {overlay_code}

        // Add info box
        var info = L.control({{position: 'topright'}});
        info.onAdd = function (map) {{
            this._div = L.DomUtil.create('div', 'info');
            this.update();
            return this._div;
        }};
        info.update = function (props) {{
            this._div.innerHTML = '<h4>Flood Simulation Results</h4>' +
                '<div class="headline">Newly inundated land: {metadata["flooded_area_new_km2"]:.3f} km²</div>' +
                '<div class="secondary">land dry today that floods under this scenario</div>' +
                '<hr>' +
                '<div class="secondary">' +
                '<b>Baseline water today:</b> {metadata["baseline_area_km2"]:.3f} km²<br>' +
                '<b>Gross below water level:</b> {metadata["flooded_area_gross_km2"]:.3f} km²<br>' +
                '<i>(gross = new + baseline; it includes the sea and estuaries, so it is not land at risk)</i><br>' +
                '<hr>' +
                '<b>Scenario TWL:</b> {metadata["total_water_level"]:.2f} m ({region.chart_datum}) → {metadata["flood_threshold"]:.2f} m ({region.dem_datum}, the {escape(region.dem_datum_name)} datum){slope_note}<br>' +
                '<b>Baseline TWL:</b> {metadata["baseline_water_level"]:.2f} m ({region.chart_datum}) → {metadata["baseline_threshold"]:.2f} m ({region.dem_datum})<br>' +
                '<b>New / baseline pixels:</b> {metadata["pixels_new"]:,} / {metadata["pixels_baseline"]:,}<br>' +
                '<small>Pixel size: {metadata["pixel_size_m"][0]:.2f}m × {metadata["pixel_size_m"][1]:.2f}m' +
                ' (downsample {metadata["downsample"]})</small>' +
                {depth_panel}
                '</div>';
        }};
        info.addTo(map);

        // Add legend
        var legend = L.control({{position: 'bottomright'}});
        legend.onAdd = function (map) {{
            var div = L.DomUtil.create('div', 'legend');
            div.innerHTML =
                {legend_new}
                '<i style="background: {css(BASELINE_RGBA)}"></i> Already water today<br>';
            return div;
        }};
        legend.addTo(map);

        // Layer control
        var baseMaps = {{
            "Streets": streets,
            "Satellite": satellite
        }};
        var overlayMaps = {{
            "Flood Extent": floodOverlay
        }};
        L.control.layers(baseMaps, overlayMaps).addTo(map);

        // Fit map to flood bounds
        map.fitBounds(floodBounds);
    </script>
    <div style="position: absolute; bottom: 10px; left: 50%; transform: translateX(-50%); z-index: 1000; background: white; padding: 5px; border-radius: 3px; font-size: 10px;">
        Generated with Python + Rasterio | {levels_text}
        | Baseline: {metadata["baseline_tide_zh"]}m ({region.chart_datum}), {metadata["baseline_source"]}
    </div>
</body>
</html>
"""

    # UTF-8 explicitly: the document declares UTF-8, and Python would otherwise
    # use the Windows ANSI code page and mangle "km²" and "×".
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(html_content)

    print(f"✓ HTML map saved to: {output_file}")
    return output_file
