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
    exterior_nodata_mask(nodata_mask; border_allowed=nothing)

The NoData that lies *outside* the DEM's coverage, as opposed to enclosed holes
within it.

NoData touching the edge of the array is taken to be outside the surveyed area.
NoData that does not touch the edge is an enclosed hole — a missing DGT tile
surrounded by present ones — and is not outside anything.
With `border_allowed`, only NoData at the edge of the array where it is true is
outside: a tile's edge can cut through an enclosed hole.
"""
function exterior_nodata_mask(nodata_mask::AbstractMatrix{Bool};
                              border_allowed=nothing)
    sources = falses(size(nodata_mask))
    for edge in (CartesianIndices(nodata_mask)[[1, end], :],
                 CartesianIndices(nodata_mask)[:, [1, end]])
        sources[edge] .= nodata_mask[edge]
    end
    border_allowed === nothing || (sources .&= border_allowed)
    return connected_to(nodata_mask, sources, EDGES)
end


"""
    flood_sources(dem, threshold; nodata_mask=nothing, border_allowed=nothing,
                  seed_from_nodata=true, nodata_border_allowed=nothing)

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
sources are physical and are not restricted by it; for
`nodata_border_allowed` see [`exterior_nodata_mask`](@ref).
"""
function flood_sources(dem::AbstractMatrix{Float32}, threshold::Real;
                       nodata_mask=nothing,
                       border_allowed=nothing,
                       seed_from_nodata::Bool=true,
                       nodata_border_allowed=nothing)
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
        exterior = exterior_nodata_mask(nodata_mask;
                                        border_allowed=nodata_border_allowed)
        if any(exterior)
            sources .|= below .& dilate_one_pixel(exterior) .& .!nodata_mask
        end
    end

    return sources
end


"""
    connected_flood(dem, threshold; nodata_mask=nothing, border_allowed=nothing,
                    seed_from_nodata=true, nodata_border_allowed=nothing)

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
cut through. `nodata_border_allowed` does the same for the NoData at the edge of
the array that lies outside the DEM's coverage.
"""
function connected_flood(dem::AbstractMatrix{Float32}, threshold::Real;
                         nodata_mask=nothing,
                         border_allowed=nothing,
                         seed_from_nodata::Bool=true,
                         nodata_border_allowed=nothing)
    if ndims(dem) != 2 || minimum(size(dem)) < 3
        error("DEM must be 2D and at least 3x3 pixels, got $(size(dem))")
    end

    thr = Float32(threshold)
    sources = flood_sources(dem, thr; nodata_mask=nodata_mask,
                            border_allowed=border_allowed,
                            seed_from_nodata=seed_from_nodata,
                            nodata_border_allowed=nodata_border_allowed)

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
    critical_level(dem; nodata_mask=nothing, border_allowed=nothing,
                   nodata_border_allowed=nothing, seed_levels=nothing)

The lowest water level at which each pixel floods.

For every pixel this is the lowest, over all paths from a water source, of the
highest ground on the path: a morphological reconstruction by erosion, computed
here with a priority queue. Thresholding it gives [`connected_flood`](@ref) for
any level: `critical_level(dem; nodata_mask=m) .< Float32(L)` equals
`connected_flood(dem, L; nodata_mask=m)`. The sources are those of
[`flood_sources`](@ref), whatever their height.

`seed_levels`, when given, holds known upper bounds of the result, `Inf` where
there is none: a tile's pixels shared with its neighbours, from their results.
They act as sources at that level.

Returns a `Matrix{Float32}` in the datum of `dem`, `Inf` everywhere if there is
no source at all. NoData pixels get a value too: mask them afterwards.
"""
function critical_level(dem::AbstractMatrix{Float32};
                        nodata_mask=nothing,
                        border_allowed=nothing,
                        nodata_border_allowed=nothing,
                        seed_levels=nothing)
    if ndims(dem) != 2 || minimum(size(dem)) < 3
        error("DEM must be 2D and at least 3x3 pixels, got $(size(dem))")
    end
    sources = flood_sources(dem, Inf32; nodata_mask, border_allowed,
                            nodata_border_allowed)
    level = fill(Inf32, size(dem))
    heap = Tuple{Float32,Int}[]
    for i in eachindex(dem)
        s = sources[i] ? dem[i] : Inf32
        if seed_levels !== nothing
            s = min(s, max(Float32(seed_levels[i]), dem[i]))
        end
        if isfinite(s)
            level[i] = s
            heap_push!(heap, (s, i))
        end
    end
    flood_levels!(level, heap, dem)
    return level
end

# Lower `level` from the pixels in `heap` outwards: each neighbour floods at the
# higher of the level that reaches it and its own ground.
function flood_levels!(level::Matrix{Float32}, heap::Vector{Tuple{Float32,Int}},
                       dem::AbstractMatrix{Float32})
    nx, ny = size(dem)
    linear = LinearIndices(dem)
    while !isempty(heap)
        v, i = heap_pop!(heap)
        v > level[i] && continue        # superseded by a lower level
        x, y = Tuple(CartesianIndices(dem)[i])
        for (dx, dy) in EDGES_AND_CORNERS
            a, b = x + dx, y + dy
            (1 <= a <= nx && 1 <= b <= ny) || continue
            j = linear[a, b]
            w = max(v, dem[j])
            if w < level[j]
                level[j] = w
                heap_push!(heap, (w, j))
            end
        end
    end
    return level
end
