# Scenario files: TOML, shared with the Python implementation.

# Every key a scenario file may contain, by table. Anything else is an error,
# so that a misspelt setting cannot silently fall back to its default.
const CONFIG_KEYS = Dict(
    "" => ["dem", "bounds", "output", "html_maps", "depth", "downsample",
           "critical_level", "critical_level_max", "region"],
    "scenario" => ["tide_zh", "surge", "slr", "datum_offset", "level_zh", "level_source",
                   "tide_source", "surge_source", "slr_reference", "level_point"],
    "baseline" => ["tide_zh", "surge", "slr", "water_mask", "water_mask_is_land",
                   "level_point"],
    "tiles" => ["size", "overlap"],
    "exposure" => ["buildings", "layer", "census", "census_layer",
                   "landuse", "landuse_layer"],
    "access" => ["network", "sites", "emergency_depth", "car_depth", "detour"],
)


# The optional text that says where each part of the scenario's level comes
# from, by key in [scenario], and the part it describes.
const SOURCE_KEYS = ("tide_source" => "tide", "surge_source" => "surge",
                     "slr_reference" => "slr", "level_source" => "level")


"""
    Config

The settings of a run; see `scenarios/` for commented examples.

A scenario gives its level either as `tide_zh + surge + slr` or, for a published
total water level, as `level_zh`. With `level_zh`, `tide_zh` holds that total and
`surge` and `slr` are 0, so the level is the same number. `sources` maps "tide",
"surge", "slr" or "level" to the text that says where the value comes from.

A level that varies along the coast is given as level points
(`[[scenario.level_point]]`, and the same for the baseline). Then `tide_zh` (or
`baseline_tide_zh`) is the level of the reference point, surge and rise are 0, and
`level_points` holds the points from south to north, each with its own source.

`region` holds what depends on the country; see [`load_region`](@ref).
"""
struct Config
    dem::String
    bounds::NTuple{4,Float64}
    output::String
    html_maps::Bool
    depth::Bool
    downsample::Int
    tide_zh::Float64
    surge::Float64
    slr::Float64
    datum_offset::Float64
    baseline_tide_zh::Union{Nothing,Float64}
    baseline_surge::Float64
    baseline_slr::Float64
    water_mask::Union{Nothing,String}
    water_mask_is_land::Bool
    tile_size::Union{Nothing,Float64}
    overlap::Float64
    buildings::Union{Nothing,String}
    buildings_layer::Union{Nothing,String}
    census::Union{Nothing,String}
    census_layer::Union{Nothing,String}
    landuse::Union{Nothing,String}
    landuse_layer::Union{Nothing,String}
    network::Union{Nothing,String}
    sites::Union{Nothing,String}
    emergency_depth::Float64
    car_depth::Float64
    detour::Float64
    level_zh::Union{Nothing,Float64}
    sources::Dict{String,String}
    critical_level::Bool
    critical_level_max::Float64
    level_points::Union{Nothing,Vector{LevelPoint}}
    baseline_points::Union{Nothing,Vector{LevelPoint}}
    region::Region
end


"""
    load_config(path)

Read a scenario file into a [`Config`](@ref). Relative paths in it are relative
to the file itself.
"""
function load_config(path::AbstractString)
    data = TOML.parsefile(path)
    folder = dirname(abspath(path))

    tables = Dict{String,Dict{String,Any}}(
        name => pop!(data, name, Dict{String,Any}())
        for name in keys(CONFIG_KEYS) if !isempty(name))
    tables[""] = data
    for (name, table) in tables
        unknown = sort!(collect(setdiff(keys(table), CONFIG_KEYS[name])))
        isempty(unknown) || throw(ArgumentError(
            "$path: unknown setting(s) in " *
            (isempty(name) ? "the top level" : "[$name]") * ": " *
            join(unknown, ", ")))
    end

    function required(name, key)
        haskey(tables[name], key) || throw(ArgumentError(
            "$path: missing setting " * (isempty(name) ? key : "$name.$key")))
        return tables[name][key]
    end

    bounds = Float64.(required("", "bounds"))
    if length(bounds) != 4 || bounds[1] >= bounds[3] || bounds[2] >= bounds[4]
        throw(ArgumentError(
            "$path: bounds must be [min_lon, min_lat, max_lon, max_lat]"))
    end

    top, baseline, tiles = tables[""], tables["baseline"], tables["tiles"]
    exposure = tables["exposure"]
    isempty(exposure) || get(top, "depth", true) ||
        throw(ArgumentError("$path: [exposure] needs depth = true"))
    access = tables["access"]
    isempty(access) || !isempty(exposure) ||
        throw(ArgumentError("$path: [access] needs an [exposure] table"))
    named = get(top, "region", "portugal")
    region = load_region(named == "portugal" ? named : joinpath(folder, named))
    try
        check_region(region, bounds)
        for (key, table) in (("buildings", :damage), ("census", :census),
                             ("landuse", :landuse))
            haskey(exposure, key) && require(region, table)
        end
    catch e
        e isa ArgumentError || rethrow()
        throw(ArgumentError("$path: $(e.msg)"))
    end
    water_mask = get(baseline, "water_mask", nothing)
    scenario = tables["scenario"]
    parts = [k for k in ("tide_zh", "surge", "slr") if haskey(scenario, k)]
    level = get(scenario, "level_zh", nothing)
    for (key, _) in SOURCE_KEYS
        haskey(scenario, key) && !(scenario[key] isa AbstractString) &&
            throw(ArgumentError("$path: scenario.$key must be text"))
    end

    tide = get(baseline, "tide_zh", nothing)
    baseline_points = nothing
    if haskey(baseline, "level_point")
        clash = sort!([k for k in ("tide_zh", "surge", "slr", "water_mask")
                       if haskey(baseline, k)])
        isempty(clash) || throw(ArgumentError(
            "$path: give either baseline.level_point or $(join(clash, ", ")), not both"))
        baseline_points = check_points(baseline["level_point"], "$path: [baseline]")
        tide = reference_level(baseline_points)
    end
    points = nothing
    if haskey(scenario, "level_point")
        clash = sort!(collect(setdiff(keys(scenario), ("level_point", "datum_offset"))))
        isempty(clash) || throw(ArgumentError(
            "$path: with scenario.level_point, the level and its source are given by " *
            "the points; remove $(join(clash, ", "))"))
        points = check_points(scenario["level_point"], "$path: [scenario]")
        tide === nothing && throw(ArgumentError(
            "$path: with scenario.level_point, baseline.tide_zh or " *
            "baseline.level_point is required"))
        tide_zh, surge, slr = reference_level(points), 0.0, 0.0
    elseif level !== nothing
        isempty(parts) || throw(ArgumentError(
            "$path: give either scenario.level_zh or tide_zh, surge and slr, not both"))
        described = sort!([k for (k, _) in SOURCE_KEYS
                           if haskey(scenario, k) && k != "level_source"])
        isempty(described) || throw(ArgumentError(
            "$path: $(join(described, ", ")) describe tide_zh, surge and slr; " *
            "with level_zh use level_source"))
        required("scenario", "level_source")
        # Today's water can no longer default to the scenario's tide.
        tide === nothing && throw(ArgumentError(
            "$path: with scenario.level_zh, baseline.tide_zh is required"))
        tide_zh, surge, slr = Float64(level), 0.0, 0.0
    else
        haskey(scenario, "level_source") && throw(ArgumentError(
            "$path: scenario.level_source needs level_zh"))
        tide_zh = Float64(required("scenario", "tide_zh"))
        surge = Float64(required("scenario", "surge"))
        slr = Float64(required("scenario", "slr"))
    end
    sources = Dict{String,String}(part => scenario[key]
                                  for (key, part) in SOURCE_KEYS if haskey(scenario, key))
    baseline_surge = baseline_points === nothing ? Float64(get(baseline, "surge", 0.0)) : 0.0
    baseline_slr = baseline_points === nothing ? Float64(get(baseline, "slr", 0.0)) : 0.0
    if points !== nothing || baseline_points !== nothing
        check_scenario_above_baseline(
            points, tide_zh + surge + slr, baseline_points,
            something(tide, tide_zh) + baseline_surge + baseline_slr)
    end
    level_max = Float64(get(top, "critical_level_max", CRITICAL_LEVEL_MAX_M))
    isfinite(level_max) && level_max < NODATA_FILL || throw(ArgumentError(
        "$path: critical_level_max must be finite and below $NODATA_FILL"))

    return Config(
        joinpath(folder, required("", "dem")),
        Tuple(bounds),
        joinpath(folder, required("", "output")),
        get(top, "html_maps", true),
        get(top, "depth", true),
        get(top, "downsample", 1),
        tide_zh,
        surge,
        slr,
        required("scenario", "datum_offset"),
        tide === nothing ? nothing : Float64(tide),
        baseline_surge,
        baseline_slr,
        water_mask === nothing ? nothing : joinpath(folder, water_mask),
        get(baseline, "water_mask_is_land", false),
        isempty(tiles) ? nothing : required("tiles", "size"),
        get(tiles, "overlap", 0.005),
        isempty(exposure) ? nothing : joinpath(folder, required("exposure", "buildings")),
        get(exposure, "layer", nothing),
        haskey(exposure, "census") ? joinpath(folder, exposure["census"]) : nothing,
        get(exposure, "census_layer", nothing),
        haskey(exposure, "landuse") ? joinpath(folder, exposure["landuse"]) : nothing,
        get(exposure, "landuse_layer", nothing),
        isempty(access) ? nothing : joinpath(folder, required("access", "network")),
        haskey(access, "sites") ? joinpath(folder, access["sites"]) : nothing,
        get(access, "emergency_depth", VEHICLE_DEPTH_M.emergency),
        get(access, "car_depth", VEHICLE_DEPTH_M.car),
        get(access, "detour", DETOUR_M),
        level === nothing ? nothing : Float64(level),
        sources,
        get(top, "critical_level", false),
        level_max,
        points,
        baseline_points,
        region,
    )
end
