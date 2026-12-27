# The critical-level raster: the lowest water level at which each pixel floods.

"""
Default cut-off of the critical-level raster, in metres above the DEM datum. A
storage choice, not a physical value: ground that floods only at this level or
higher is written as this level, so that high ground compresses well. It is over
twice the highest published total water level on the reference-levels page
(3.55 m), and thresholds up to it are exact.
"""
const CRITICAL_LEVEL_MAX_M = 10.0

"""
Largest window [`critical_level_on_vrt`](@ref) takes in one pass. A software
limit, not a physical one: it keeps the Python version, which needs about 100
bytes a pixel, near 5 GB. Larger regions run in tiles, which give the same raster.
"""
const CRITICAL_LEVEL_MAX_PIXELS = 50_000_000

# Throw before any work if the window is too large for one pass.
function check_window(vrt_path::String, bounds::Tuple; downsample::Integer=1)
    w = output_window(vrt_path, bounds; downsample=downsample)
    w === nothing && return
    pixels = (w.pixels[3] - w.pixels[1]) * (w.pixels[4] - w.pixels[2])
    pixels > CRITICAL_LEVEL_MAX_PIXELS && throw(ArgumentError(
        "critical_level over $pixels pixels in one pass needs too much memory " *
        "(the limit is $CRITICAL_LEVEL_MAX_PIXELS): add a [tiles] table, which " *
        "gives the same raster"))
    return
end

function check_maximum(maximum::Real)
    isfinite(maximum) && maximum < NODATA_FILL ||
        throw(ArgumentError("critical_level_max must be finite and below $NODATA_FILL"))
end


"""
    save_critical_geotiff(level, nodata_mask, geotransform, crs, output_file;
                          maximum=CRITICAL_LEVEL_MAX_M, region=PORTUGAL)

Write a critical-level raster as `Float32`, NaN where the DEM has no data.

Values at `maximum` mean "floods at this level or higher". A pixel floods at
water level `L`, in the DEM datum, when its value is below `L`, for any `L` up to
`maximum`.
"""
function save_critical_geotiff(level::AbstractMatrix{Float32}, nodata_mask::AbstractMatrix{Bool},
                               geotransform::Vector{Float64}, crs::AbstractString,
                               output_file::String; maximum::Real=CRITICAL_LEVEL_MAX_M,
                               region::Region=PORTUGAL)
    check_maximum(maximum)
    datum = region.dem_datum_name *
            (region.terrain === nothing ? "" : " for $(region.terrain) data")
    out = min.(level, Float32(maximum))
    out[nodata_mask] .= NaN32
    nx, ny = size(out)
    tags = (
        "CRITICAL_LEVEL" => "lowest water level at which the pixel floods, " *
                            "m above the DEM datum ($datum)",
        "CRITICAL_LEVEL_MAX_M" => @sprintf("%.3f", maximum),
        "CRITICAL_LEVEL_USE" => "a pixel floods at level L when its value is below " *
                                "L, for L up to CRITICAL_LEVEL_MAX_M; values at the " *
                                "maximum flood at that level or higher",
    )
    ArchGDAL.create(output_file; driver=ArchGDAL.getdriver("GTiff"),
                    width=nx, height=ny, nbands=1, dtype=Float32,
                    options=["COMPRESS=LZW", "PREDICTOR=3"]) do ds
        # See save_flood_geotiff for why the geotransform is preserved.
        GC.@preserve geotransform ArchGDAL.setgeotransform!(ds, geotransform)
        isempty(crs) || ArchGDAL.setproj!(ds, crs)
        for (key, value) in tags
            GDAL.gdalsetmetadataitem(ds, key, value, C_NULL)
        end
        band = ArchGDAL.getband(ds, 1)
        GDAL.gdalsetdescription(band, "critical level")
        ArchGDAL.setnodatavalue!(band, NaN)
        ArchGDAL.write!(band, out)
    end
    return output_file
end


"""
    critical_level_on_vrt(vrt_path, bounds; downsample=1, level_points=nothing,
                          level_zh=nothing)

The critical level of one region, in memory. Returns `(level, nodata_mask,
geotransform, crs)`; `level` is unclipped, with values also on NoData pixels,
and [`save_critical_geotiff`](@ref) clips and masks it.

With `level_points` (see [`LevelPoint`](@ref)) the level varies along the coast,
and the raster holds the level at the reference point, `level_zh` metres above ZH
in the scenario, at which each pixel floods.
"""
function critical_level_on_vrt(vrt_path::String, bounds::Tuple; downsample::Integer=1,
                               level_points=nothing, level_zh=nothing)
    check_window(vrt_path, bounds; downsample=downsample)
    w = read_dem_window(vrt_path, bounds; downsample=downsample)
    dem = shift_dem(w.dem, w.nodata_mask, shift_for_rows(
        vrt_path, bounds, downsample, level_points, level_zh))
    return critical_level(dem; nodata_mask=w.nodata_mask), w.nodata_mask,
           w.geotransform, w.crs
end


# Each tile's core on the whole raster's grid, the region, and the raster's
# geotransform at this resolution.
function critical_windows(vrt_path::String, tiles::AbstractVector, downsample::Integer)
    cores = Vector{Union{Nothing,NTuple{4,Int}}}(nothing, length(tiles))
    padded = NTuple{4,Int}[]
    gt = Float64[]
    for (k, tile) in enumerate(tiles)
        w = output_window(vrt_path, tile.bounds; downsample=downsample)
        w === nothing && continue
        x0, y0, x1, y1 = w.pixels
        push!(padded, w.pixels)
        gt = w.geotransform
        local_gt = [gt[1] + x0 * gt[2], gt[2], 0.0, gt[4] + y0 * gt[6], 0.0, gt[6]]
        c0, r0, c1, r1 = core_offsets((x1 - x0, y1 - y0), local_gt, tile.core)
        cores[k] = (x0 + c0, y0 + r0, x0 + c1, y0 + r1)
    end
    # The region is the padded windows' extent, as in `tile_borders`. The cores
    # round its outer edge to the nearest pixel, so they may leave out its
    # outermost pixels.
    isempty(padded) && error("no tile overlaps the raster")
    region = (minimum(w[1] for w in padded), minimum(w[2] for w in padded),
              maximum(w[3] for w in padded), maximum(w[4] for w in padded))
    return cores, region, gt
end

overlap_window(a, b) =
    (w = (max(a[1], b[1]), max(a[2], b[2]), min(a[3], b[3]), min(a[4], b[4]));
     w[1] < w[3] && w[2] < w[4] ? w : nothing)

# Index ranges of `part` within the array of `window`, both (col0, row0, col1, row1).
local_ranges(window, part) =
    ((part[1] - window[1] + 1):(part[3] - window[1]),
     (part[2] - window[2] + 1):(part[4] - window[2]))


"""
    process_critical_tiles(vrt_path, tiles, output_dir; downsample=1,
                           maximum=CRITICAL_LEVEL_MAX_M, verbose=true,
                           level_points=nothing, level_zh=nothing)

Write the critical level of a tiled region, one GeoTIFF per tile core,
`tile_NNN_critical.tif`.

Each tile is computed on its core grown by one pixel, so that any two
neighbouring pixels are together in some tile, and out to the region's edge
where the core stops short of it. The pixels a tile shares with its
neighbours are seeded with the lowest level any of them has found there, and
tiles are computed again until no shared level falls. The result is that of a
single pass over the whole region, while only one tile and the shared strips are
in memory. Whether NoData lies outside the DEM's coverage is decided for the
whole region, as [`tile_borders`](@ref) does.

`level_points` and `level_zh` give a level that varies along the coast, as in
[`critical_level_on_vrt`](@ref).

Returns a named tuple: `files` (the GeoTIFFs written, by tile), `rounds` and
`tile_runs`.
"""
function process_critical_tiles(vrt_path::String, tiles::AbstractVector, output_dir::String;
                                downsample::Integer=1, maximum::Real=CRITICAL_LEVEL_MAX_M,
                                verbose::Bool=true, level_points=nothing,
                                level_zh=nothing, region::Region=PORTUGAL)
    check_maximum(maximum)
    mkpath(output_dir)
    start = now()
    cores, extent, gt = critical_windows(vrt_path, tiles, downsample)
    # One pixel, or to the region's edge if the core is at most one short.
    grow(c) = ntuple(i -> abs(c[i] - extent[i]) <= 1 ? extent[i] :
                          c[i] + (i <= 2 ? -1 : 1), 4)
    grown = Union{Nothing,NTuple{4,Int}}[c === nothing ? nothing : grow(c) for c in cores]

    bounds_of(w) = (gt[1] + w[1] * gt[2], gt[4] + w[4] * gt[6],
                    gt[1] + w[3] * gt[2], gt[4] + w[2] * gt[6])

    # Whether NoData on each window's border lies outside the coverage.
    present = findall(!isnothing, grown)
    windows = [Tile(tiles[k].index, bounds_of(grown[k]), tiles[k].core) for k in present]
    found = tile_borders(vrt_path, windows, -Inf, -Inf; downsample=downsample)
    borders = Dict(k => b for (k, b) in zip(present, found))

    # The shared strips, once per pair of tiles, with the lowest level found.
    shared = Dict{Tuple{Int,Int},Tuple{NTuple{4,Int},Matrix{Float32}}}()
    for k in eachindex(grown), j in (k + 1):length(grown)
        (grown[k] === nothing || grown[j] === nothing) && continue
        part = overlap_window(grown[k], grown[j])
        part === nothing && continue
        shared[(k, j)] = (part, fill(Inf32, part[3] - part[1], part[4] - part[2]))
    end
    pairs = Dict(k => sort!([p for p in keys(shared) if k in p]) for k in eachindex(tiles))
    used = Dict{Int,Dict{Tuple{Int,Int},Matrix{Float32}}}()
    dirty = [g !== nothing for g in grown]
    files = Dict{Int,String}()
    rounds = runs = 0

    while any(dirty)
        rounds += 1
        for (k, g) in enumerate(grown)
            dirty[k] || continue
            dirty[k] = false
            seeds = fill(Inf32, g[3] - g[1], g[4] - g[2])
            for p in pairs[k]
                part, est = shared[p]
                view = @view seeds[local_ranges(g, part)...]
                view .= min.(view, est)
            end

            w = read_dem_window(vrt_path, bounds_of(g); downsample=downsample)
            dem = shift_dem(w.dem, w.nodata_mask, shift_for_rows(
                vrt_path, bounds_of(g), downsample, level_points, level_zh))
            size(w.dem) == size(seeds) ||
                error("tile $(tiles[k].index): read $(size(w.dem)), expected $(size(seeds))")
            edge = falses(size(w.dem))
            g[1] == extent[1] && (edge[1, :] .= true)
            g[3] == extent[3] && (edge[end, :] .= true)
            g[2] == extent[2] && (edge[:, 1] .= true)
            g[4] == extent[4] && (edge[:, end] .= true)
            level = critical_level(
                dem; nodata_mask=w.nodata_mask, border_allowed=edge,
                nodata_border_allowed=border_mask(borders[k], :nodata, size(w.dem)),
                seed_levels=seeds)
            runs += 1

            # Its own results, seeded again, would not change it.
            used[k] = Dict{Tuple{Int,Int},Matrix{Float32}}()
            for p in pairs[k]
                part, est = shared[p]
                est .= min.(est, @view level[local_ranges(g, part)...])
                used[k][p] = copy(est)
            end
            for p in pairs[k]
                other = p[1] == k ? p[2] : p[1]
                if !haskey(used, other) || any(shared[p][2] .< used[other][p])
                    dirty[other] = true
                end
            end

            core = cores[k]
            r = local_ranges(g, core)
            core_gt = [gt[1] + core[1] * gt[2], gt[2], 0.0,
                       gt[4] + core[2] * gt[6], 0.0, gt[6]]
            path = joinpath(output_dir, @sprintf("tile_%03d_critical.tif", tiles[k].index))
            save_critical_geotiff(level[r...], w.nodata_mask[r...], core_gt, w.crs, path;
                                  maximum=maximum, region=region)
            files[tiles[k].index] = path
            verbose && println("  critical level, round $rounds: tile $(tiles[k].index)")
        end
    end

    verbose && println("Critical level: $runs tile runs in $rounds rounds, $(now() - start)")
    missing_tiles = [t.index for (t, g) in zip(tiles, grown)
                     if g !== nothing && !haskey(files, t.index)]
    isempty(missing_tiles) || error("no water reaches tiles $missing_tiles")
    return (files=[files[t.index] for t in tiles if haskey(files, t.index)],
            rounds=rounds, tile_runs=runs)
end
