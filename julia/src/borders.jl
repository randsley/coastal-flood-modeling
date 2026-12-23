# Where the borders of a tile may let water in, from the whole region.

"""
    TileBorders

What reaches the border of one tile.

A tile's border is mostly an artefact of tiling, not coastline. Letting water in
along all of it floods every closed basin the border cuts through. `scenario`
and `baseline` say, for each border pixel in `pixels`, whether the sea reaches
it in the whole region, and `nodata` whether it is NoData outside the DEM's
coverage and not a hole in it.
"""
struct TileBorders
    pixels::Vector{CartesianIndex{2}}
    nodata::Vector{Bool}
    scenario::Vector{Bool}
    baseline::Vector{Bool}
end


"""
    border_mask(borders, which, size)

Bool array of `size`, true on the border pixels that `which` (`:nodata`,
`:scenario` or `:baseline`) reaches.
"""
function border_mask(borders::TileBorders, which::Symbol, sz::Tuple{Int,Int})
    out = zeros(Bool, sz)
    out[borders.pixels] .= getfield(borders, which)
    return out
end


"""
    label_pieces(passable, neighbours)

Number the connected pieces of `passable` from 1, with 0 elsewhere. Returns the
numbers and how many there are.
"""
function label_pieces(passable::AbstractMatrix{Bool},
                      neighbours::NTuple{N,Tuple{Int,Int}}) where {N}
    nx, ny = size(passable)
    labels = zeros(Int32, nx, ny)
    n = Int32(0)
    stack = Tuple{Int32,Int32}[]
    for start in CartesianIndices(passable)
        (passable[start] && labels[start] == 0) || continue
        n += Int32(1)
        labels[start] = n
        push!(stack, (Int32(start[1]), Int32(start[2])))
        while !isempty(stack)
            x, y = pop!(stack)
            for (dx, dy) in neighbours
                i, j = x + dx, y + dy
                if 1 <= i <= nx && 1 <= j <= ny && passable[i, j] && labels[i, j] == 0
                    labels[i, j] = n
                    push!(stack, (Int32(i), Int32(j)))
                end
            end
        end
    end
    return labels, Int(n)
end


# The outermost pixels of a window (x0, y0, x1, y1), ends exclusive, 0-based.
function ring((x0, y0, x1, y1)::NTuple{4,Int})
    xs, ys = x0:(x1 - 1), y0:(y1 - 1)
    return vcat([(x, y0) for x in xs], [(x, y1 - 1) for x in xs],
                [(x0, y) for y in ys], [(x1 - 1, y) for y in ys])
end


# The distinct (water piece, NoData piece) pairs of neighbouring pixels.
function touching_pieces(water::Matrix{Int32}, nodata::Matrix{Int32})
    nx, ny = size(water)
    pairs = Set{Tuple{Int,Int}}()
    for y in 1:ny, x in 1:nx
        water[x, y] > 0 || continue
        for (dx, dy) in EDGES_AND_CORNERS
            i, j = x + dx, y + dy
            if 1 <= i <= nx && 1 <= j <= ny && nodata[i, j] > 0
                push!(pairs, (Int(water[x, y]), Int(nodata[i, j])))
            end
        end
    end
    return pairs
end


# Which of the pieces 1..n are joined to a source, through `links`.
function reached_pieces(n::Int, links, sources)
    parent = collect(1:n)
    function root(i)
        while parent[i] != i
            parent[i] = parent[parent[i]]
            i = parent[i]
        end
        return i
    end
    for (a, b) in links
        parent[root(a)] = root(b)
    end
    wet = falses(n)
    for s in sources
        wet[root(s)] = true
    end
    return Bool[wet[root(i)] for i in 1:n]
end


"""
    tile_borders(vrt_path, tiles, flood_threshold, baseline_threshold; downsample=1)

Work out where the borders of each tile may let water in: a vector with one
[`TileBorders`](@ref) per tile, or `nothing` for a tile outside the raster.

Every tile's low ground is split into connected pieces, at the resolution of the
run, and pieces of different tiles that share a pixel are joined. Those joined
to the sea are wet, whichever tiles the water crosses on the way, so the tiles
together flood exactly what a single pass over the whole region would. Only one
tile is in memory at a time.

The tiles should cover their common bounding box, whose edge counts as open
water where it is low. The thresholds are in the DEM datum (Cascais 1938, "NMM").

`level_points` and `baseline_points` give a level that varies along the coast, as
in [`run_simulation_on_vrt`](@ref), with `level_zh` and `baseline_level_zh` the
levels (ZH) of their reference points, those of the thresholds.
"""
function tile_borders(vrt_path::String, tiles::AbstractVector,
                      flood_threshold::Real, baseline_threshold::Real;
                      downsample::Integer=1, level_points=nothing,
                      baseline_points=nothing, level_zh=nothing,
                      baseline_level_zh=nothing)
    out = Vector{Union{Nothing,TileBorders}}(nothing, length(tiles))
    windows = [output_window(vrt_path, t.bounds; downsample=downsample) for t in tiles]
    used = findall(!isnothing, windows)
    isempty(used) && return out

    window_of = Dict(k => windows[k].pixels for k in used)
    region = (minimum(w[1] for w in values(window_of)),
              minimum(w[2] for w in values(window_of)),
              maximum(w[3] for w in values(window_of)),
              maximum(w[4] for w in values(window_of)))
    # One pixel more on every side, so that any two neighbouring pixels are
    # together in some tile even if the tiles do not overlap.
    grown = Dict(k => (max(w[1] - 1, region[1]), max(w[2] - 1, region[2]),
                       min(w[3] + 1, region[3]), min(w[4] + 1, region[4]))
                 for (k, w) in window_of)
    rings = Dict(k => ring(g) for (k, g) in grown)
    at_edge((x, y)) = x == region[1] || y == region[2] ||
                      x == region[3] - 1 || y == region[4] - 1

    names = (:nodata, :scenario, :baseline)
    total = Dict(name => 0 for name in names)
    # Per layer: piece numbers on each ring, the same pixels as other tiles
    # number them, those on the region's edge, and those on the tile's border.
    on_ring = Dict(name => Dict{Int,Vector{Int}}() for name in names)
    seen = Dict(name => Tuple{Int,Vector{Int},Vector{Int}}[] for name in names)
    sources = Dict(name => Set{Int}() for name in names)
    on_border = Dict(name => Dict{Int,Vector{Int}}() for name in names)
    touching = Dict(name => Tuple{Int,Int}[] for name in names)

    for k in used
        g = grown[k]
        gt = windows[k].geotransform
        read_bounds = (gt[1] + g[1] * gt[2], gt[4] + g[4] * gt[6],
                       gt[1] + g[3] * gt[2], gt[4] + g[2] * gt[6])
        window = read_dem_window(vrt_path, read_bounds; downsample=downsample)
        scenario_dem = shift_dem(window.dem, window.nodata_mask, shift_for_rows(
            vrt_path, read_bounds, downsample, level_points, level_zh))
        baseline_dem = shift_dem(window.dem, window.nodata_mask, shift_for_rows(
            vrt_path, read_bounds, downsample, baseline_points, baseline_level_zh))
        size(window.dem) == (g[3] - g[1], g[4] - g[2]) ||
            error("tile $(tiles[k].index): read $(size(window.dem)), " *
                  "expected $((g[3] - g[1], g[4] - g[2]))")

        nodata_labels, n_nodata = label_pieces(window.nodata_mask, EDGES)
        has_nodata = n_nodata > 0
        nodata_offset = total[:nodata]
        for name in names
            labels, n = name === :nodata ? (nodata_labels, n_nodata) :
                name === :scenario ?
                label_pieces(scenario_dem .< Float32(flood_threshold), EDGES_AND_CORNERS) :
                label_pieces(baseline_dem .< Float32(baseline_threshold), EDGES_AND_CORNERS)
            offset = total[name]
            total[name] += n
            function piece((x, y))
                found = Int(labels[x - g[1] + 1, y - g[2] + 1])
                return found > 0 ? found + offset : 0
            end

            on_ring[name][k] = piece.(rings[k])
            for (pixel, number) in zip(rings[k], on_ring[name][k])
                number > 0 && at_edge(pixel) && push!(sources[name], number)
            end
            on_border[name][k] = piece.(ring(window_of[k]))
            for j in used
                j == k && continue
                here = findall(((x, y),) -> g[1] <= x < g[3] && g[2] <= y < g[4],
                               rings[j])
                isempty(here) || push!(seen[name], (j, here, piece.(rings[j][here])))
            end
            if name !== :nodata && has_nodata
                for (a, b) in touching_pieces(labels, nodata_labels)
                    push!(touching[name], (a + offset, b + nodata_offset))
                end
            end
        end
    end

    reached = Dict{Symbol,Vector{Bool}}()
    for name in names
        links = Set{Tuple{Int,Int}}()
        for (j, here, theirs) in seen[name], (a, b) in zip(on_ring[name][j][here], theirs)
            a > 0 && b > 0 && push!(links, (a, b))
        end
        for (water, outside) in touching[name]
            reached[:nodata][outside] && push!(sources[name], water)
        end
        reached[name] = reached_pieces(total[name], links, sources[name])
    end

    for k in used
        w = window_of[k]
        wet(name) = Bool[p > 0 && reached[name][p] for p in on_border[name][k]]
        out[k] = TileBorders(
            [CartesianIndex(x - w[1] + 1, y - w[2] + 1) for (x, y) in ring(w)],
            wet(:nodata), wet(:scenario), wet(:baseline))
    end
    return out
end
