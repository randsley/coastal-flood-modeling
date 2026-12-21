# Scenario files: TOML, shared with the Python implementation.

# Every key a scenario file may contain, by table. Anything else is an error,
# so that a misspelt setting cannot silently fall back to its default.
const CONFIG_KEYS = Dict(
    "" => ["dem", "bounds", "output", "html_maps", "depth", "downsample"],
    "scenario" => ["tide_zh", "surge", "slr", "datum_offset"],
    "baseline" => ["tide_zh", "surge", "slr", "water_mask", "water_mask_is_land"],
    "tiles" => ["size", "overlap", "global_seed_downsample"],
    "exposure" => ["buildings", "layer", "census", "census_layer",
                   "landuse", "landuse_layer"],
    "access" => ["network", "sites", "emergency_depth", "car_depth", "detour"],
)


"""
    Config

The settings of a run; see `scenarios/` for commented examples.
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
    global_seed_downsample::Union{Nothing,Int}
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
    water_mask = get(baseline, "water_mask", nothing)
    # 0 switches the coarse pass off.
    seed = get(tiles, "global_seed_downsample", 16)

    return Config(
        joinpath(folder, required("", "dem")),
        Tuple(bounds),
        joinpath(folder, required("", "output")),
        get(top, "html_maps", true),
        get(top, "depth", true),
        get(top, "downsample", 1),
        required("scenario", "tide_zh"),
        required("scenario", "surge"),
        required("scenario", "slr"),
        required("scenario", "datum_offset"),
        get(baseline, "tide_zh", nothing),
        get(baseline, "surge", 0.0),
        get(baseline, "slr", 0.0),
        water_mask === nothing ? nothing : joinpath(folder, water_mask),
        get(baseline, "water_mask_is_land", false),
        isempty(tiles) ? nothing : required("tiles", "size"),
        get(tiles, "overlap", 0.005),
        seed == 0 ? nothing : seed,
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
    )
end
