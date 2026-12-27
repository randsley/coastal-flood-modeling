# A water level that varies along the coast.
#
# The level is given at a few points and interpolated linearly in latitude between
# them, held at the end values beyond them. Each row of the DEM gets one level, from
# the latitude of its centre. Flooding under the sloping surface shifts the ground
# instead of the water: z' = z - (L(p) - L0), flooded at L0 exactly as with one
# level, so that depth L0 - z' is L(p) - z. Flooding at one level and comparing each
# pixel with its own level afterwards could leave wet pixels with no connection to
# the sea.

"""
    LevelPoint(name, lat, level_zh, source, reference)

A site with a published water level, in metres above chart datum (ZH).
`reference` marks the point whose level is the scenario's.
"""
struct LevelPoint
    name::String
    lat::Float64
    level_zh::Float64
    source::String
    reference::Bool
end

const POINT_KEYS = ("name", "lat", "level_zh", "source", "reference")

"""
    check_points(points, where) -> Vector{LevelPoint}

Check the level points of a scenario file and return them sorted from south to
north. Throws an `ArgumentError` naming `where` if a point is incomplete or there
is not exactly one reference among at least two points at distinct latitudes.
"""
function check_points(points, where::AbstractString)
    points isa AbstractVector && length(points) >= 2 ||
        throw(ArgumentError("$where: give at least two level_point entries"))
    checked = LevelPoint[]
    for (i, point) in enumerate(points)
        point isa AbstractDict ||
            throw(ArgumentError("$where: level_point $i must be a table"))
        unknown = sort!(collect(setdiff(keys(point), POINT_KEYS)))
        isempty(unknown) || throw(ArgumentError(
            "$where: unknown setting(s) in level_point $i: " * join(unknown, ", ")))
        missing_keys = sort!([k for k in ("name", "lat", "level_zh", "source")
                              if !haskey(point, k)])
        isempty(missing_keys) || throw(ArgumentError(
            "$where: level_point $i needs " * join(missing_keys, ", ")))
        point["name"] isa AbstractString && point["source"] isa AbstractString ||
            throw(ArgumentError("$where: level_point $i: name and source must be text"))
        lat, level = Float64(point["lat"]), Float64(point["level_zh"])
        isfinite(lat) && -90 <= lat <= 90 && isfinite(level) || throw(ArgumentError(
            "$where: level_point $i: lat and level_zh must be finite, lat between -90 and 90"))
        reference = get(point, "reference", false)
        reference isa Bool || throw(ArgumentError(
            "$where: level_point $i: reference must be true or false"))
        push!(checked, LevelPoint(point["name"], lat, level, point["source"], reference))
    end
    count(p -> p.reference, checked) == 1 || throw(ArgumentError(
        "$where: mark exactly one level_point with reference = true"))
    sort!(checked; by=p -> p.lat)
    any(checked[k].lat == checked[k+1].lat for k in 1:length(checked)-1) &&
        throw(ArgumentError("$where: two level points have the same latitude"))
    return checked
end

"The level, in metres above ZH, of the point marked as the reference."
reference_level(points) = only(p.level_zh for p in points if p.reference)

"""
    level_offsets(lats, points, level_zh) -> Vector{Float64}

The level at each latitude minus `level_zh`: linear in latitude between the points
(sorted from south to north), held at the end values beyond them. Written out
operation for operation as in Python, so that both give the same numbers. With
every point at `level_zh` the offsets are exactly 0.
"""
function level_offsets(lats::AbstractVector{<:Real}, points, level_zh::Real)
    at = [p.lat for p in points]
    off = [p.level_zh - Float64(level_zh) for p in points]
    n = length(at)
    return map(lats) do lat
        lat = Float64(lat)
        i = searchsortedlast(at, lat)          # at[i] <= lat < at[i + 1]
        i == 0 && return off[1]
        i >= n && return off[n]
        off[i] + (lat - at[i]) * (off[i+1] - off[i]) / (at[i+1] - at[i])
    end
end

"""
    row_latitudes(vrt_path, bounds; downsample=1) -> Vector{Float64}

The latitude of the centre of each row `read_dem_window` returns for these bounds,
from the row's place in the whole raster, so that every tile computes the same
latitude for the same row.
"""
function row_latitudes(vrt_path::AbstractString, bounds::Tuple; downsample::Int=1)
    downsample = max(1, downsample)
    ArchGDAL.read(vrt_path) do ds
        window = source_window(ds, bounds, downsample)
        window === nothing && throw(ArgumentError("bounds $bounds are outside $vrt_path"))
        _, row_off, _, height = window
        gt = ArchGDAL.getgeotransform(ds)
        out_h = max(1, height ÷ downsample)
        pixel = height / out_h
        return [gt[4] + (row_off + (j + 0.5) * pixel) * gt[6] for j in 0:out_h-1]
    end
end

"""
    shift_for_rows(vrt_path, bounds, downsample, points, level_zh)

The `Float32` amount to subtract from each row of the DEM read for these bounds, or
`nothing` without points (a level that does not vary).
"""
function shift_for_rows(vrt_path, bounds, downsample, points, level_zh)
    (points === nothing || isempty(points)) && return nothing
    lats = row_latitudes(vrt_path, bounds; downsample=downsample)
    return Float32.(level_offsets(lats, points, level_zh))
end

"""
    shift_dem(dem, nodata_mask, shift)

The ground minus the level's rise above the scenario level, row by row:
`z' = z - (L(p) - L0)`, in `Float32`, with NoData kept at `NODATA_FILL`. Arrays are
indexed `[x, y]`, so `shift` runs along the second index. `shift === nothing`
returns `dem` itself.
"""
shift_dem(dem, nodata_mask, ::Nothing) = dem
function shift_dem(dem::AbstractMatrix{Float32}, nodata_mask, shift::AbstractVector{Float32})
    shifted = dem .- reshape(shift, 1, :)
    shifted[nodata_mask] .= NODATA_FILL
    return shifted
end

"""
    check_scenario_above_baseline(points, level_zh, baseline_points, baseline_level_zh)

Throw if the scenario's level is below the baseline's anywhere along the coast. Both
are piecewise linear in latitude and flat beyond their ends, so checking at every
point of either is enough.
"""
function check_scenario_above_baseline(points, level_zh, baseline_points,
                                       baseline_level_zh)
    points = something(points, LevelPoint[])
    baseline_points = something(baseline_points, LevelPoint[])
    lats = sort!(unique([p.lat for p in vcat(points, baseline_points)]))
    isempty(lats) && return nothing
    scenario = level_zh .+ (isempty(points) ? zeros(length(lats)) :
                            level_offsets(lats, points, level_zh))
    baseline = baseline_level_zh .+ (isempty(baseline_points) ? zeros(length(lats)) :
                                     level_offsets(lats, baseline_points, baseline_level_zh))
    k = findfirst(scenario .< baseline)
    k === nothing && return nothing
    throw(ArgumentError(
        "At latitude $(@sprintf("%.6f", lats[k])) the scenario level " *
        "($(@sprintf("%.2f", scenario[k])) m) is below the baseline " *
        "($(@sprintf("%.2f", baseline[k])) m); the scenario must be at least as " *
        "high as present-day water everywhere."))
end

"The text of the LEVEL_POINTS tag: one entry per point, south to north."
points_tag(points, chart_datum="ZH") = join(
    ["$(p.name), $(@sprintf("%.6f", p.lat)) N, $(@sprintf("%.3f", p.level_zh)) m $chart_datum" *
     (p.reference ? " (reference)" : "") * ": $(p.source)" for p in points], "; ")

"How levels between the points are found, for tags and reports."
const INTERPOLATION = "linear in latitude between the points, held at the end " *
                      "values beyond them; thresholds are those of the reference point"

"The level points as plain dictionaries, for the HTML maps and the report."
point_rows(points) = [Dict("name" => p.name, "lat" => p.lat, "level_zh" => p.level_zh,
                           "reference" => p.reference, "source" => p.source)
                      for p in something(points, LevelPoint[])]
