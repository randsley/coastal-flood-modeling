"""Large regions, processed in tiles with every pixel counted once."""

import os
import traceback
from collections import namedtuple
from datetime import datetime
from xml.sax.saxutils import escape

import numpy as np
import rasterio

from .dem import crop_to_core
from .depth import DEPTH_BAND_LABELS, depth_statistics
from .flood import build_global_seed_mask
from .output import save_depth_geotiff, save_flood_geotiff, save_html_map
from .simulation import (
    compute_thresholds,
    print_depth_summary,
    run_simulation_on_vrt,
    summarize_mask,
)

Tile = namedtuple("Tile", "index bounds core")
Tile.__doc__ = """A tile of a large region.

bounds : tuple
    Padded extent the simulation is *computed* on. The padding (overlap with
    the neighbouring tiles) exists so flooding can propagate across tile
    boundaries.
core : tuple
    Nominal, non-overlapping extent. Outputs are cropped to this and areas are
    only counted here, so no pixel is counted twice in the regional total.
"""


def create_tiles(bounds, tile_size_deg, overlap=0.001):
    """
    Divide a large bounding box into tiles.

    Each tile carries two extents: `core`, the nominal non-overlapping extent,
    and `bounds`, the core padded by `overlap` on every interior side. The
    simulation runs on `bounds` so flooding can cross tile boundaries; results
    are cropped to `core` so every pixel belongs to exactly one tile.

    Parameters
    ----------
    bounds : tuple
        (min_lon, min_lat, max_lon, max_lat).
    tile_size_deg : float
        Core tile size in degrees (0.1 ≈ 11 km).
    overlap : float, optional
        Padding in degrees on each side (default 0.001 ≈ 100 m).

    Returns
    -------
    list of Tile

    Example
    -------
    >>> tiles = create_tiles((-8.90, 40.55, -8.60, 41.87), 0.15, overlap=0.005)
    >>> tiles[0].core, tiles[0].bounds            # doctest: +SKIP

    Notes
    -----
    Overlap matters for hydrological connectivity at tile boundaries; 500 m
    (0.005°) is a sensible minimum for coastal zones.
    """
    min_lon, min_lat, max_lon, max_lat = bounds

    n_tiles_x = int(np.ceil((max_lon - min_lon) / tile_size_deg))
    n_tiles_y = int(np.ceil((max_lat - min_lat) / tile_size_deg))

    print("Creating tiling scheme:")
    print(f"  Total area: {(max_lon - min_lon):.3f}° × {(max_lat - min_lat):.3f}°")
    print(f"  Tile size: {tile_size_deg}° (~{tile_size_deg * 111:.1f} km)")
    print(f"  Grid: {n_tiles_x} × {n_tiles_y} = {n_tiles_x * n_tiles_y} tiles")
    print(f"  Overlap: {overlap}° (~{overlap * 111 * 1000:.0f} m) on each interior side")

    # Rounding in the ceil above can ask for one row or column more than the
    # extent needs, which would yield zero-width cores. Drop any sliver.
    sliver = tile_size_deg * 1e-6

    tiles = []

    for j in range(n_tiles_y):
        for i in range(n_tiles_x):
            core_min_lon = min_lon + i * tile_size_deg
            core_max_lon = min(min_lon + (i + 1) * tile_size_deg, max_lon)
            core_min_lat = min_lat + j * tile_size_deg
            core_max_lat = min(min_lat + (j + 1) * tile_size_deg, max_lat)

            if (core_max_lon - core_min_lon <= sliver
                    or core_max_lat - core_min_lat <= sliver):
                continue

            padded = (
                max(core_min_lon - overlap, min_lon),
                max(core_min_lat - overlap, min_lat),
                min(core_max_lon + overlap, max_lon),
                min(core_max_lat + overlap, max_lat),
            )

            tiles.append(Tile(
                index=len(tiles) + 1,
                bounds=padded,
                core=(core_min_lon, core_min_lat, core_max_lon, core_max_lat),
            ))

    if len(tiles) != n_tiles_x * n_tiles_y:
        print(f"  Dropped {n_tiles_x * n_tiles_y - len(tiles)} empty edge "
              f"tile(s); {len(tiles)} tiles to process")

    return tiles


def process_tiles(vrt_path, tiles, tide_zh, surge, slr,
                  output_dir="tiles", datum_offset=2.00,
                  save_individual_maps=True,
                  downsample=1,
                  global_seed_downsample=16,
                  depth=True,
                  **simulation_kwargs):
    """
    Process a list of tiles and total their areas without double counting.

    Each tile is simulated on its padded extent and then cropped to its core
    before anything is saved or counted, so the overlap strips contribute to
    connectivity but not to the total.

    Parameters
    ----------
    vrt_path : str
    tiles : list of Tile
    tide_zh, surge, slr : float
    output_dir : str, optional
    datum_offset : float, optional
    save_individual_maps : bool, optional
    downsample : int, optional
    global_seed_downsample : int or None, optional
        Resolution of the coarse whole-region connectivity pass that stops tile
        borders from seeding closed basins (default 16). Set to None to seed
        from every tile border, which is faster but over-predicts inland
        flooding.
    depth : bool, optional
        Also compute the static flood depth, write it as tile_NNN_depth.tif and
        total its hazard bands (default True).
    **simulation_kwargs
        Forwarded to `run_simulation_on_vrt` (e.g. baseline_tide_zh,
        water_mask_path).

    Returns
    -------
    results : list
        (mask_core, depth_core, metadata_core, tile) per tile, with depth_core
        None when `depth` is False; (None, None, None, tile) on failure.
    totals : dict
        Corrected regional totals plus `naive_*` figures showing what the
        uncropped sum would have been.
    """
    os.makedirs(output_dir, exist_ok=True)

    print("\n" + "=" * 70)
    print("TILED FLOOD SIMULATION")
    print("=" * 70)
    print(f"Number of tiles: {len(tiles)}")
    print(f"Scenario: Tide={tide_zh}m + Surge={surge}m + SLR={slr}m")
    print(f"Downsample: {downsample}")
    print(f"Output directory: {output_dir}")
    print("=" * 70 + "\n")

    global_seed = None
    if global_seed_downsample:
        levels = compute_thresholds(
            tide_zh, surge, slr, datum_offset,
            simulation_kwargs.get("baseline_tide_zh"),
            simulation_kwargs.get("baseline_surge", 0.0),
            simulation_kwargs.get("baseline_slr", 0.0),
        )
        region = (
            min(t.core[0] for t in tiles), min(t.core[1] for t in tiles),
            max(t.core[2] for t in tiles), max(t.core[3] for t in tiles),
        )
        global_seed = build_global_seed_mask(
            vrt_path, region,
            levels["flood_threshold"], levels["baseline_threshold"],
            downsample=global_seed_downsample,
        )
        print("")

    results = []
    totals = {
        "new_km2": 0.0, "baseline_km2": 0.0, "gross_km2": 0.0,
        "pixels_new": 0, "pixels_baseline": 0,
        # What the previous implementation reported: the padded tiles summed,
        # which counts every overlap strip twice.
        "naive_new_km2": 0.0, "naive_baseline_km2": 0.0, "naive_gross_km2": 0.0,
        "tiles_ok": 0, "tiles_failed": 0,
        "downsample": downsample,
        "depth": depth,
        "global_seed_downsample": global_seed_downsample,
    }
    if depth:
        totals.update(depth_band_pixels=[0] * len(DEPTH_BAND_LABELS),
                      depth_band_km2=[0.0] * len(DEPTH_BAND_LABELS),
                      depth_max_m=0.0, depth_mean_m=0.0)

    start_time = datetime.now()

    for tile in tiles:
        idx = tile.index
        print(f"\n[{idx}/{len(tiles)}] Processing tile {idx}...")
        print(f"  Computed on: {tuple(round(v, 4) for v in tile.bounds)}")
        print(f"  Counted on:  {tuple(round(v, 4) for v in tile.core)}")

        try:
            result = run_simulation_on_vrt(
                vrt_path, tide_zh, surge, slr, tile.bounds,
                datum_offset=datum_offset,
                downsample=downsample,
                global_seed=global_seed,
                return_depth=depth,
                verbose=False,
                **simulation_kwargs
            )
            if depth:
                flood_mask, depth_full, transform, metadata = result
            else:
                flood_mask, transform, metadata = result
                depth_core = None

            # The padded figures, for the double-counting comparison only.
            totals["naive_new_km2"] += metadata["flooded_area_new_km2"]
            totals["naive_baseline_km2"] += metadata["baseline_area_km2"]
            totals["naive_gross_km2"] += metadata["flooded_area_gross_km2"]

            # Crop to the core so no pixel is counted twice.
            mask_core, transform_core, bounds_core, _ = crop_to_core(
                flood_mask, transform, tile.core
            )
            meta_core = dict(metadata)
            meta_core.update(summarize_mask(mask_core, transform_core, bounds_core))
            meta_core["transform"] = transform_core
            # This count was for the padded window and no longer matches the
            # cropped array; the fraction stays, as a property of the tile.
            meta_core.pop("nodata_pixels", None)
            meta_core["core_bounds"] = tile.core
            meta_core["padded_bounds"] = tile.bounds
            if depth:
                depth_core, _, _, _ = crop_to_core(depth_full, transform, tile.core)
                meta_core.update(depth_statistics(
                    depth_core, transform_core, bounds_core))

            tif_file = os.path.join(output_dir, f"tile_{idx:03d}.tif")
            save_flood_geotiff(mask_core, transform_core, meta_core, tif_file)
            if depth:
                save_depth_geotiff(
                    depth_core, transform_core, meta_core,
                    os.path.join(output_dir, f"tile_{idx:03d}_depth.tif"))

            if save_individual_maps:
                html_file = os.path.join(output_dir, f"tile_{idx:03d}.html")
                save_html_map(mask_core, meta_core, html_file, depth=depth_core)

            totals["new_km2"] += meta_core["flooded_area_new_km2"]
            totals["baseline_km2"] += meta_core["baseline_area_km2"]
            totals["gross_km2"] += meta_core["flooded_area_gross_km2"]
            totals["pixels_new"] += meta_core["pixels_new"]
            totals["pixels_baseline"] += meta_core["pixels_baseline"]
            totals["tiles_ok"] += 1
            if depth:
                _add_depth(totals, meta_core)

            results.append((mask_core, depth_core, meta_core, tile))

            print(f"  ✓ Tile {idx}: {meta_core['flooded_area_new_km2']:.3f} km² new "
                  f"(gross {meta_core['flooded_area_gross_km2']:.3f} km²)")

        except Exception as e:
            print(f"Warning: Failed to process tile {idx}: {e}")
            traceback.print_exc()
            totals["tiles_failed"] += 1
            results.append((None, None, None, tile))

    elapsed = datetime.now() - start_time
    totals["elapsed"] = str(elapsed)

    print("\n" + "=" * 70)
    print("SIMULATION COMPLETE")
    print("=" * 70)
    print(f"NEWLY INUNDATED LAND (total): {totals['new_km2']:.3f} km²")
    print(f"  baseline water today:       {totals['baseline_km2']:.3f} km²")
    print(f"  gross below water level:    {totals['gross_km2']:.3f} km²")
    if depth:
        print_depth_summary(totals)
    print(f"Tiles: {totals['tiles_ok']} ok, {totals['tiles_failed']} failed")
    print("")
    print("Sum over padded tiles (double counts the overlaps, for comparison):")
    print(f"  new {totals['naive_new_km2']:.3f} km², "
          f"gross {totals['naive_gross_km2']:.3f} km²")
    if totals["gross_km2"] > 0:
        inflation = totals["naive_gross_km2"] / totals["gross_km2"] - 1
        print(f"  overlap inflation of the gross figure: {inflation * 100:.1f}%")
    print(f"Processing time: {elapsed}")
    print(f"Output location: {output_dir}")
    print("=" * 70 + "\n")

    return results, totals


def _add_depth(totals, meta):
    """Add a tile's depth figures to the regional totals."""
    for i in range(len(DEPTH_BAND_LABELS)):
        totals["depth_band_pixels"][i] += meta["depth_band_pixels"][i]
        totals["depth_band_km2"][i] += meta["depth_band_km2"][i]
    totals["depth_max_m"] = max(totals["depth_max_m"], meta["depth_max_m"])
    # The mean over all pixels: each tile weighs by its count of new pixels,
    # which totals["pixels_new"] already includes.
    n = meta["pixels_new"]
    if n:
        totals["depth_mean_m"] += ((meta["depth_mean_m"] - totals["depth_mean_m"])
                                   * n / totals["pixels_new"])


def merge_tiles_to_vrt(tile_files, output_vrt):
    """
    Create a VRT mosaic from the tile GeoTIFFs.

    The tiles are already cropped to their cores, so the mosaic has no
    overlapping pixels and can be counted directly in QGIS.

    Parameters
    ----------
    tile_files : list of str
    output_vrt : str
    """
    infos = []
    for path in tile_files:
        with rasterio.open(path) as src:
            infos.append({
                "path": path,
                "width": src.width,
                "height": src.height,
                "transform": src.transform,
                "bounds": src.bounds,
                "dtype": src.dtypes[0],
                "nodata": src.nodata,
                "crs": src.crs,
            })

    if not infos:
        raise ValueError("No tiles to merge")

    res_x = abs(infos[0]["transform"][0])
    res_y = abs(infos[0]["transform"][4])
    left = min(i["bounds"].left for i in infos)
    right = max(i["bounds"].right for i in infos)
    top = max(i["bounds"].top for i in infos)
    bottom = min(i["bounds"].bottom for i in infos)

    width = int(round((right - left) / res_x))
    height = int(round((top - bottom) / res_y))

    dtype_map = {'uint8': 'Byte', 'uint16': 'UInt16', 'int16': 'Int16',
                 'int32': 'Int32', 'float32': 'Float32', 'float64': 'Float64'}
    gdal_dtype = dtype_map.get(str(infos[0]["dtype"]), 'Float32')

    out_dir = os.path.dirname(os.path.abspath(output_vrt))
    lines = [
        f'<VRTDataset rasterXSize="{width}" rasterYSize="{height}">',
        f'  <SRS>{escape(infos[0]["crs"].to_wkt())}</SRS>',
        f'  <GeoTransform>{left:.17g}, {res_x:.17g}, 0, {top:.17g}, 0, {-res_y:.17g}</GeoTransform>',
        f'  <VRTRasterBand dataType="{gdal_dtype}" band="1">',
    ]
    if infos[0]["nodata"] is not None:
        lines.append(f'    <NoDataValue>{infos[0]["nodata"]:.17g}</NoDataValue>')

    for info in infos:
        col_off = int(round((info["bounds"].left - left) / res_x))
        row_off = int(round((top - info["bounds"].top) / res_y))
        absolute = os.path.abspath(info["path"])
        try:
            source = os.path.relpath(absolute, out_dir)
            relative_to_vrt = 1
        except ValueError:
            # Different drives on Windows: no relative path exists.
            source = absolute
            relative_to_vrt = 0
        lines += [
            '    <SimpleSource>',
            f'      <SourceFilename relativeToVRT="{relative_to_vrt}">'
            f'{escape(source)}</SourceFilename>',
            '      <SourceBand>1</SourceBand>',
            f'      <SrcRect xOff="0" yOff="0" xSize="{info["width"]}" ySize="{info["height"]}" />',
            f'      <DstRect xOff="{col_off}" yOff="{row_off}" xSize="{info["width"]}" ySize="{info["height"]}" />',
        ]
        if info["nodata"] is not None:
            lines.append(f'      <NODATA>{info["nodata"]:.17g}</NODATA>')
        lines.append('    </SimpleSource>')

    lines += ['  </VRTRasterBand>', '</VRTDataset>', '']

    with open(output_vrt, 'w', encoding='utf-8') as f:
        f.write("\n".join(lines))

    print(f"✓ Merged VRT created: {output_vrt}")
    return output_vrt


def create_index_map(tiles, output_file):
    """
    Write an HTML map of the tile grid, showing core and padded extents.

    Parameters
    ----------
    tiles : list of Tile
    output_file : str
    """
    print("Creating tile index map...")

    all_lons = [t.bounds[0] for t in tiles] + [t.bounds[2] for t in tiles]
    all_lats = [t.bounds[1] for t in tiles] + [t.bounds[3] for t in tiles]

    center_lon = (min(all_lons) + max(all_lons)) / 2
    center_lat = (min(all_lats) + max(all_lats)) / 2

    tile_html = ""
    for tile in tiles:
        c_min_lon, c_min_lat, c_max_lon, c_max_lat = tile.core
        p_min_lon, p_min_lat, p_max_lon, p_max_lat = tile.bounds
        tile_html += f"""
            L.rectangle([[{p_min_lat}, {p_min_lon}], [{p_max_lat}, {p_max_lon}]], {{
                color: '#999999', weight: 1, dashArray: '4 3', fill: false
            }}).addTo(map);
            L.rectangle([[{c_min_lat}, {c_min_lon}], [{c_max_lat}, {c_max_lon}]], {{
                color: '#ff7800',
                weight: 2,
                fillColor: '#ffaa00',
                fillOpacity: 0.1
            }}).addTo(map).bindPopup('<b>Tile {tile.index}</b><br>Core: [{c_min_lon:.3f}, {c_min_lat:.3f}, {c_max_lon:.3f}, {c_max_lat:.3f}]<br>Computed: [{p_min_lon:.3f}, {p_min_lat:.3f}, {p_max_lon:.3f}, {p_max_lat:.3f}]');
        """

    html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Tile Index Map</title>
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <style>
        body {{ margin: 0; padding: 0; }}
        #map {{ height: 100vh; width: 100vw; }}
    </style>
</head>
<body>
    <div id="map"></div>
    <script>
        var map = L.map('map').setView([{center_lat}, {center_lon}], 10);
        L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            attribution: 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, &copy; OpenStreetMap contributors',
            maxZoom: 19
        }}).addTo(map);

        {tile_html}
    </script>
    <div style="position: absolute; top: 10px; right: 10px; z-index: 1000; background: white; padding: 10px; border-radius: 5px; font: 13px/1.4 system-ui, sans-serif;">
        <h3>Tile Grid</h3>
        <p>Total tiles: {len(tiles)}</p>
        <p><span style="color:#ff7800">■</span> core (counted once)<br>
           <span style="color:#999">⬚</span> computed extent (with overlap)</p>
    </div>
</body>
</html>
"""

    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(html_content)

    print(f"✓ Tile index map saved: {output_file}")
