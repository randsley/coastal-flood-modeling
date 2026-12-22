# Reading DEM windows, and the geometry of their pixels.

"Elevation used to stand in for NoData so it can never be flooded."
const NODATA_FILL = 9999.0f0

"Portugal has no land below this elevation; anything lower is bad data."
const MIN_PLAUSIBLE_ELEVATION = -100.0f0

"Metres per degree of latitude (and of longitude at the equator)."
const METERS_PER_DEG_LAT = 111320.0

"Tolerance, in pixels, when turning coordinates into pixel indices. Larger than
the rounding error of the division, far smaller than a pixel."
const PIXEL_EDGE_TOL = 1e-6


"""
    DemWindow

A DEM subset: cleaned elevations, the NoData mask, the grid's GDAL
geotransform, the extent actually read and the CRS as WKT (empty if none).
"""
struct DemWindow
    dem::Matrix{Float32}
    nodata_mask::Matrix{Bool}
    geotransform::Vector{Float64}
    bounds::NTuple{4,Float64}
    crs::String
end


# The pixels of `ds` that `bounds` covers, in whole output pixels, as
# (column offset, row offset, width, height); `nothing` if there are none.
function source_window(ds, bounds::Tuple, downsample::Int)
    min_lon, min_lat, max_lon, max_lat = bounds
    gt = ArchGDAL.getgeotransform(ds)
    raster_w = ArchGDAL.width(ds)
    raster_h = ArchGDAL.height(ds)
    res_x = gt[2]
    res_y = gt[6]   # negative for a north-up raster

    # Fractional pixel window of the request, snapped outwards to whole
    # output pixels, then clipped. The output grid is anchored at the
    # raster's origin, not the window's, so every tile of a decimated run
    # samples the same source pixels.
    first_px(x) = max(0, fld(floor(Int, x + PIXEL_EDGE_TOL), downsample) * downsample)
    last_px(x, size) =
        min(size, cld(ceil(Int, x - PIXEL_EDGE_TOL), downsample) * downsample)

    col_a = (min_lon - gt[1]) / res_x
    col_b = (max_lon - gt[1]) / res_x
    row_a = (max_lat - gt[4]) / res_y
    row_b = (min_lat - gt[4]) / res_y

    col_off = first_px(min(col_a, col_b))
    col_end = last_px(max(col_a, col_b), raster_w)
    row_off = first_px(min(row_a, row_b))
    row_end = last_px(max(row_a, row_b), raster_h)

    if col_end <= col_off || row_end <= row_off
        return nothing
    end

    # Trim to a whole multiple of `downsample` so the output pixel size is
    # exactly downsample x the source pixel size.
    width = col_end - col_off
    height = row_end - row_off
    if downsample > 1
        width = max(downsample, (width ÷ downsample) * downsample)
        height = max(downsample, (height ÷ downsample) * downsample)
        # Clipped at the raster's far edge: back to whole output pixels.
        whole(n) = (n ÷ downsample) * downsample
        width = min(width, whole(raster_w - col_off) > 0 ? whole(raster_w - col_off) :
                           raster_w - col_off)
        height = min(height, whole(raster_h - row_off) > 0 ? whole(raster_h - row_off) :
                             raster_h - row_off)
    end
    return (col_off, row_off, width, height)
end


"""
    output_window(vrt_path, bounds; downsample=1)

The window [`read_dem_window`](@ref) would return, without reading it: `pixels`
is `(x0, y0, x1, y1)` on the output grid of the whole raster, 0-based and with
the ends exclusive, and `geotransform` is that grid's. Returns `nothing` where
`bounds` lie outside the raster.
"""
function output_window(vrt_path::String, bounds::Tuple; downsample::Integer=1)
    downsample = max(1, Int(downsample))
    ArchGDAL.read(vrt_path) do ds
        source = source_window(ds, bounds, downsample)
        source === nothing && return nothing
        col_off, row_off, width, height = source
        gt = ArchGDAL.getgeotransform(ds)
        x0, y0 = col_off ÷ downsample, row_off ÷ downsample
        return (pixels=(x0, y0, x0 + max(1, width ÷ downsample),
                        y0 + max(1, height ÷ downsample)),
                geotransform=[gt[1], gt[2] * downsample, 0.0,
                              gt[4], 0.0, gt[6] * downsample])
    end
end


"""
    read_in_blocks(band, col_off, row_off, width, height, out_w, out_h)

The window of `band`, decimated to `out_w` × `out_h` by nearest neighbour, read
one block of the raster at a time, as a `Matrix{Float32}`.

The WGS84 mosaic is a warped VRT. GDAL warps each of its blocks the same way
every time, but a large request is warped in one piece with a reprojection
approximated over the whole request, so the heights read for a place would
depend on where the read starts. Reading whole blocks keeps them the same. The
pixels kept are those GDAL's own decimated read keeps: the one at or after the
middle of each block of `downsample` pixels.
"""
function read_in_blocks(band, col_off::Int, row_off::Int, width::Int, height::Int,
                        out_w::Int, out_h::Int)
    # 0-based source columns and rows of the output pixels.
    cols = [col_off + floor(Int, (i + 0.5) * (width / out_w)) for i in 0:(out_w - 1)]
    rows = [row_off + floor(Int, (j + 0.5) * (height / out_h)) for j in 0:(out_h - 1)]
    block_w, block_h = ArchGDAL.blocksize(band)
    raster_w, raster_h = ArchGDAL.width(band), ArchGDAL.height(band)
    out = Matrix{Float32}(undef, out_w, out_h)
    block = Matrix{Float32}(undef, block_w, block_h)
    for row0 in (fld(rows[1], block_h) * block_h):block_h:rows[end]
        in_rows = findall(r -> row0 <= r < row0 + block_h, rows)
        isempty(in_rows) && continue
        for col0 in (fld(cols[1], block_w) * block_w):block_w:cols[end]
            in_cols = findall(c -> col0 <= c < col0 + block_w, cols)
            isempty(in_cols) && continue
            w, h = min(block_w, raster_w - col0), min(block_h, raster_h - row0)
            part = w == block_w && h == block_h ? block : Matrix{Float32}(undef, w, h)
            ArchGDAL.read!(band, part, col0, row0, w, h)
            out[in_cols, in_rows] .= @view part[cols[in_cols] .- (col0 - 1),
                                                rows[in_rows] .- (row0 - 1)]
        end
    end
    return out
end


"""
    read_dem_window(vrt_path, bounds; downsample=1)

Read a DEM subset, optionally decimated, and clean its NoData.

# Arguments
- `vrt_path::String`: path to the VRT (or any GDAL-readable raster).
- `bounds::Tuple`: `(min_lon, min_lat, max_lon, max_lat)`, clipped to the
  raster extent.
- `downsample::Int`: integer decimation factor. 1 reads at native resolution;
  4 reads every 4th pixel (GDAL nearest neighbour), which is how large regions
  are kept within RAM. Python issues the identical GDAL call, so both read
  exactly the same pixels.

# Returns
A [`DemWindow`](@ref). Its `bounds` may be smaller than the request where that
falls outside the raster; use it, not the request, to place image overlays, or
they will be stretched into the wrong position.
"""
function read_dem_window(vrt_path::String, bounds::Tuple; downsample::Integer=1)
    downsample = max(1, Int(downsample))
    local dem, nodata_mask, out_gt, bounds_read, crs

    ArchGDAL.read(vrt_path) do ds
        source = source_window(ds, bounds, downsample)
        source === nothing &&
            error("Requested bounds $bounds do not overlap the raster extent")
        col_off, row_off, width, height = source
        gt = ArchGDAL.getgeotransform(ds)
        res_x, res_y = gt[2], gt[6]

        out_w = max(1, width ÷ downsample)
        out_h = max(1, height ÷ downsample)

        band = ArchGDAL.getband(ds, 1)
        buffer = read_in_blocks(band, col_off, row_off, width, height, out_w, out_h)

        nodata_value = ArchGDAL.getnodatavalue(band)
        if nodata_value === nothing
            nodata_value = -9999.0
        end
        nodata_f32 = Float32(nodata_value)

        out_gt = [
            gt[1] + col_off * res_x,
            res_x * (width / out_w),
            0.0,
            gt[4] + row_off * res_y,
            0.0,
            res_y * (height / out_h),
        ]

        bounds_read = (
            gt[1] + col_off * res_x,
            gt[4] + (row_off + height) * res_y,
            gt[1] + (col_off + width) * res_x,
            gt[4] + row_off * res_y,
        )

        nodata_mask = @. isnan(buffer) | (buffer == nodata_f32) |
                         (buffer < MIN_PLAUSIBLE_ELEVATION)
        dem = @. ifelse(nodata_mask, NODATA_FILL, buffer)

        # Carry the raster's own CRS, as the Python side does. The area maths
        # below assumes geographic coordinates (degrees), which is what the
        # project's WGS84 VRT provides.
        crs = ArchGDAL.getproj(ds)
    end

    return DemWindow(dem, nodata_mask, out_gt, bounds_read, crs)
end


"""
    pixel_dimensions_m(geotransform, center_lat)

Pixel size in metres for a raster in geographic coordinates.

1 degree of latitude is ~111,320 m; 1 degree of longitude is that times
cos(latitude). Returns `(width_m, height_m, area_m2)`.
"""
function pixel_dimensions_m(geotransform::Vector{Float64}, center_lat::Real)
    x_step_deg = abs(geotransform[2])
    y_step_deg = abs(geotransform[6])

    meters_per_deg_lon = METERS_PER_DEG_LAT * cos(deg2rad(center_lat))

    width_m = x_step_deg * meters_per_deg_lon
    height_m = y_step_deg * METERS_PER_DEG_LAT
    return width_m, height_m, width_m * height_m
end


# The pixels of an array of `sz` (columns, rows) that a tile's core covers, as
# (col0, row0, col1, row1) from 0, the ends exclusive; see `crop_to_core`.
function core_offsets(sz::Tuple{Int,Int}, geotransform::Vector{Float64},
                      core_bounds::Tuple)
    nx, ny = sz
    c_min_lon, c_min_lat, c_max_lon, c_max_lat = core_bounds
    col_a = (c_min_lon - geotransform[1]) / geotransform[2]
    col_b = (c_max_lon - geotransform[1]) / geotransform[2]
    row_a = (c_max_lat - geotransform[4]) / geotransform[6]
    row_b = (c_min_lat - geotransform[4]) / geotransform[6]

    # Half pixels always round up. Neighbouring tiles must make the same choice
    # at a shared edge, which round-half-to-even does not guarantee.
    nearest(x) = floor(Int, x + 0.5 + PIXEL_EDGE_TOL)

    col_off = max(0, nearest(min(col_a, col_b)))
    col_end = min(nx, nearest(max(col_a, col_b)))
    row_off = max(0, nearest(min(row_a, row_b)))
    row_end = min(ny, nearest(max(row_a, row_b)))

    if col_end <= col_off || row_end <= row_off
        error("Core bounds $core_bounds fall outside the tile")
    end
    return col_off, row_off, col_end, row_end
end


"""
    crop_to_core(mask, geotransform, core_bounds)

Crop a tile result to its non-overlapping core extent.

Tiles are computed with an overlap so flooding can propagate across their
boundaries; counting the padded result would count the overlap strips twice.
Cropping to the core makes every pixel of the region belong to exactly one
tile.

`mask` may be any matrix on the tile's grid, a depth for instance.

Returns `(mask_core, geotransform_core, bounds_core)`.
"""
function crop_to_core(mask::AbstractMatrix, geotransform::Vector{Float64},
                      core_bounds::Tuple)
    nx, ny = size(mask)
    col_off, row_off, col_end, row_end = core_offsets(size(mask), geotransform,
                                                      core_bounds)
    sliced = mask[(col_off + 1):col_end, (row_off + 1):row_end]


    gt_core = [
        geotransform[1] + col_off * geotransform[2],
        geotransform[2],
        0.0,
        geotransform[4] + row_off * geotransform[6],
        0.0,
        geotransform[6],
    ]

    bounds_core = (
        gt_core[1],
        geotransform[4] + row_end * geotransform[6],
        geotransform[1] + col_end * geotransform[2],
        gt_core[4],
    )

    return sliced, gt_core, bounds_core
end
