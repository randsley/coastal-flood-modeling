# Which ground the sea reaches at a given water level.

# Neighbourhoods for connected_to.
const EDGES = ((-1, 0), (1, 0), (0, -1), (0, 1))
const EDGES_AND_CORNERS = (EDGES..., (-1, -1), (1, -1), (-1, 1), (1, 1))


"""
    connected_to(passable, sources, neighbours)

The passable pixels connected to a source through passable pixels.

`sources` marks the starting pixels, which must be passable themselves.
`neighbours` says which pixels count as connected: `EDGES` or
`EDGES_AND_CORNERS`.
"""
function connected_to(passable::AbstractMatrix{Bool}, sources::AbstractMatrix{Bool},
                      neighbours::NTuple{N,Tuple{Int,Int}}) where {N}
    size(passable) == size(sources) ||
        error("passable and sources must have the same size")
    nx, ny = size(passable)
    reached = Matrix{Bool}(sources)

    # Every pixel is marked as it is pushed, so it enters the stack only once.
    stack = [(Int32(I[1]), Int32(I[2])) for I in findall(reached)]
    while !isempty(stack)
        x, y = pop!(stack)
        for (dx, dy) in neighbours
            i, j = x + dx, y + dy
            if 1 <= i <= nx && 1 <= j <= ny && passable[i, j] && !reached[i, j]
                reached[i, j] = true
                push!(stack, (Int32(i), Int32(j)))
            end
        end
    end
    return reached
end


"""
    exterior_nodata_mask(nodata_mask)

The NoData that lies *outside* the DEM's coverage, as opposed to enclosed holes
within it.

NoData touching the edge of the array is taken to be outside the surveyed area.
NoData that does not touch the edge is an enclosed hole — a missing DGT tile
surrounded by present ones — and is not outside anything.
"""
function exterior_nodata_mask(nodata_mask::AbstractMatrix{Bool})
    sources = falses(size(nodata_mask))
    for edge in (CartesianIndices(nodata_mask)[[1, end], :],
                 CartesianIndices(nodata_mask)[:, [1, end]])
        sources[edge] .= nodata_mask[edge]
    end
    return connected_to(nodata_mask, sources, EDGES)
end


"""
    flood_sources(dem, threshold; nodata_mask=nothing, border_allowed=nothing,
                  seed_from_nodata=true)

Where water may enter the window.

Two kinds of source, both of which must be below `threshold`:

- **the edge of the array** — the usual "ocean is off the side of the map"
  assumption;
- **ground that meets the outside of the DEM coverage** — the DGT mosaic is a
  coastal strip with a stair-stepped seaward limit, so for most of the region
  the sea is *inside* the window and simply stops where the survey stops.
  Without this, a window whose edges happen to miss covered water seeds nothing
  at all and the whole region comes back dry.

Enclosed NoData (a missing tile surrounded by present ones) is not a source:
nothing is known to connect through it.

`border_allowed` restricts the *array edge* sources only. The coverage-boundary
sources are physical and are never restricted, since they do not depend on
where the window was drawn.
"""
function flood_sources(dem::AbstractMatrix{Float32}, threshold::Real;
                       nodata_mask=nothing,
                       border_allowed=nothing,
                       seed_from_nodata::Bool=true)
    thr = Float32(threshold)
    below = dem .< thr
    sources = falses(size(dem))

    # 1. The edge of the array.
    sources[1, :] .= below[1, :]
    sources[end, :] .= below[end, :]
    sources[:, 1] .= below[:, 1]
    sources[:, end] .= below[:, end]

    if border_allowed !== nothing
        size(border_allowed) == size(dem) ||
            error("border_allowed must have the same size as dem")
        sources .&= border_allowed
    end

    # 2. Low ground meeting the outside of the DEM coverage.
    if seed_from_nodata && nodata_mask !== nothing && any(nodata_mask)
        exterior = exterior_nodata_mask(nodata_mask)
        if any(exterior)
            sources .|= below .& dilate_one_pixel(exterior) .& .!nodata_mask
        end
    end

    return sources
end


"""
    connected_flood(dem, threshold; nodata_mask=nothing, border_allowed=nothing,
                    seed_from_nodata=true)

Connected flooding: which pixels below `threshold` are
hydrologically connected to open water. See [`flood_sources`](@ref) for where
water is taken to enter.

Isolated depressions below the threshold stay dry, unlike in a bathtub fill.
Water also passes between pixels that share only a corner. The result is that
of a morphological reconstruction by erosion, thresholded.

`nodata_mask` marks pixels with no DEM value (already replaced by
`NODATA_FILL` in `dem`). Low ground meeting the *outside* of the coverage is
treated as a water source, because the DGT mosaic simply stops partway across
the sea; pass `seed_from_nodata=false` to switch that off.

`border_allowed`, when given, is a Bool array the size of `dem` whose border
ring marks the pixels that may act as a water source. This matters when `dem`
is a tile of a larger region: the tile's interior edges are not really
coastline, and seeding from them floods any closed depression they happen to
cut through.
"""
function connected_flood(dem::AbstractMatrix{Float32}, threshold::Real;
                         nodata_mask=nothing,
                         border_allowed=nothing,
                         seed_from_nodata::Bool=true)
    if ndims(dem) != 2 || minimum(size(dem)) < 3
        error("DEM must be 2D and at least 3x3 pixels, got $(size(dem))")
    end

    thr = Float32(threshold)
    sources = flood_sources(dem, thr; nodata_mask=nodata_mask,
                            border_allowed=border_allowed,
                            seed_from_nodata=seed_from_nodata)

    return connected_to(dem .< thr, sources, EDGES_AND_CORNERS)
end


"""
    dilate_one_pixel(mask)

Grow a boolean mask by one pixel in all 8 directions (3x3 box).
"""
function dilate_one_pixel(mask::AbstractMatrix{Bool})
    out = copy(mask)
    @views out[2:end, :] .|= mask[1:end-1, :]
    @views out[1:end-1, :] .|= mask[2:end, :]
    shifted = copy(out)
    @views out[:, 2:end] .|= shifted[:, 1:end-1]
    @views out[:, 1:end-1] .|= shifted[:, 2:end]
    return out
end


"""
    GlobalSeedMask

Coarse whole-region connectivity, used to decide where a tile's border may let
water in.

A tile's border is mostly an artefact of tiling, not coastline. Seeding from
all of it floods every closed basin the border cuts through — around Aveiro
that means salt pans and drainage basins. One cheap connected-flooding pass
over the *entire* region at a coarse resolution tells us where water really
does reach.

The coarse masks are dilated by one coarse pixel so that a connection narrower
than the coarse grid is not lost.
"""
struct GlobalSeedMask
    scenario::Matrix{Bool}
    baseline::Matrix{Bool}
    geotransform::Vector{Float64}
    bounds::NTuple{4,Float64}
    downsample::Int
end


"""
    border_allowed(gs, which, geotransform, size)

Bool array of `size` whose border ring marks the pixels that may act as a water
source. `which` is `:scenario` or `:baseline`. The interior is left `false`; it
is never read.
"""
function border_allowed(gs::GlobalSeedMask, which::Symbol,
                        geotransform::Vector{Float64}, sz::Tuple{Int,Int})
    coarse = which === :scenario ? gs.scenario : gs.baseline
    nx, ny = sz
    coarse_nx, coarse_ny = size(coarse)

    lons = [geotransform[1] + (i - 0.5) * geotransform[2] for i in 1:nx]
    lats = [geotransform[4] + (j - 0.5) * geotransform[6] for j in 1:ny]

    cols = clamp.(
        round.(Int, (lons .- gs.geotransform[1]) ./ gs.geotransform[2] .- 0.5) .+ 1,
        1, coarse_nx)
    rows = clamp.(
        round.(Int, (lats .- gs.geotransform[4]) ./ gs.geotransform[6] .- 0.5) .+ 1,
        1, coarse_ny)

    allowed = falses(nx, ny)
    allowed[:, 1] .= coarse[cols, rows[1]]
    allowed[:, end] .= coarse[cols, rows[end]]
    allowed[1, :] .= coarse[cols[1], rows]
    allowed[end, :] .= coarse[cols[end], rows]
    return allowed
end


"""
    build_global_seed_mask(vrt_path, bounds, flood_threshold, baseline_threshold;
                           downsample=16, verbose=true)

Run the coarse whole-region connectivity pass behind [`GlobalSeedMask`](@ref).

`bounds` is the whole region, not a tile. `downsample` defaults to 16, which on
50 cm source data is an 8 m grid: seconds of work for a 150 km coastline.
"""
function build_global_seed_mask(vrt_path::String, bounds::Tuple,
                                flood_threshold::Real, baseline_threshold::Real;
                                downsample::Integer=16, verbose::Bool=true)
    verbose && println("Coarse whole-region connectivity pass (downsample=$downsample)...")

    window = read_dem_window(vrt_path, bounds; downsample=downsample)

    verbose && println("  Coarse grid: $(size(window.dem, 1)) x $(size(window.dem, 2)) px, " *
                       "$(round(mean(window.nodata_mask) * 100, digits=1))% NoData")

    scenario = dilate_one_pixel(
        connected_flood(window.dem, flood_threshold;
                        nodata_mask=window.nodata_mask))
    baseline = dilate_one_pixel(
        connected_flood(window.dem, baseline_threshold;
                        nodata_mask=window.nodata_mask))

    if verbose
        println("  Coarse connected fraction: scenario " *
                "$(round(mean(scenario) * 100, digits=1))%, baseline " *
                "$(round(mean(baseline) * 100, digits=1))%")
    end

    return GlobalSeedMask(scenario, baseline, window.geotransform,
                          window.bounds, downsample)
end
