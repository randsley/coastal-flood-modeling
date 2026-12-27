# Region files: what the model needs to know about a country.
#
# The same files as python/coastal_flood/region.py, read by the same rules.
# assets/ keeps copies of the Python package's portugal.toml and
# municipalities.csv.

"Classes with a damage curve and a maximum damage."
const DAMAGE_CLASSES = ("residential", "commercial", "industrial")

"Languages the report's template is written in."
const REPORT_LANGUAGES = ("pt", "en")

# The keys of each table that must be there if the table is, and the optional ones.
const REGION_KEYS = Dict(
    "" => (["name", "bounds"], ["terrain"]),
    "datum" => (["chart", "dem", "dem_name"], ["offset"]),
    "damage" => (["source", "value_year", "price_year", "depths_m", "max_eur_m2",
                  "curves"], ["price_index", "price_source"]),
    "census" => (["name", "source", "id", "buildings", "residents", "residents_65"],
                 String[]),
    "municipalities" => (["names", "code_length"], String[]),
    "landuse" => (["name", "tag", "field", "classes"], ["uninhabited"]),
    "report" => (["languages"], collect(REPORT_LANGUAGES)),
)
const REPORT_KEYS = ("terrain", "census", "census_unit", "damage", "price_index",
                     "lagoon", "note")


# Damage curves and maximum damage, in euros per m² of footprint.
struct Damage
    source::String
    price_source::Union{Nothing,String}
    value_year::Int
    price_year::Int
    price_factor::Float64
    depths_m::Vector{Float64}
    max_eur_m2::Dict{String,Float64}
    curves::Dict{String,Vector{Float64}}
end

# The census layer: its name, credit and fields.
struct Census
    name::String
    source::String
    fields::NTuple{4,String}
end

# The land-use layer: the field of its codes, and what they say.
struct Landuse
    name::String
    tag::String
    field::String
    classes::Vector{Tuple{String,String}}
    uninhabited::Vector{String}
end


"""
    Region

A country or region, as [`load_region`](@ref) reads it from a region file: the
names of its vertical datums, its damage values and prices, the fields of its
census and land-use layers, the names of its municipalities and the wording of
the report. [`PORTUGAL`](@ref) is the one that comes with the package.

`damage`, `census`, `landuse` and `municipalities` are `nothing` when the file
has no such table; what needs them then throws an error.
"""
struct Region
    name::String
    bounds::NTuple{4,Float64}
    terrain::Union{Nothing,String}
    chart_datum::String
    dem_datum::String
    dem_datum_name::String
    datum_offset::Union{Nothing,Float64}
    damage::Union{Nothing,Damage}
    census::Union{Nothing,Census}
    landuse::Union{Nothing,Landuse}
    municipalities::Union{Nothing,Dict{String,String}}
    code_length::Int
    languages::Vector{String}
    text::Dict{String,Dict{String,String}}
end

Base.show(io::IO, region::Region) = print(io, "Region(\"", region.name, "\")")


# The table `name` of the region, or an error if it has none.
function require(region::Region, name::Symbol)
    value = getfield(region, name)
    value === nothing && throw(ArgumentError(
        "the region file of $(region.name) has no [$name] table"))
    return value
end


# Throw unless the middle of `bounds` is in the region.
function check_region(region::Region, bounds)
    lon, lat = (bounds[1] + bounds[3]) / 2, (bounds[2] + bounds[4]) / 2
    west, south, east, north = region.bounds
    west <= lon <= east && south <= lat <= north || throw(ArgumentError(
        @sprintf("%.3f, %.3f", lon, lat) * " is outside $(region.name), whose datum, " *
        "prices and census would be used; give the region file of the place"))
    return
end


# `given`, or the region's chart datum to terrain datum, in metres.
function region_offset(region::Region, given=nothing)
    value = something(given, Some(region.datum_offset))
    value === nothing && throw(ArgumentError(
        "the region file of $(region.name) has no datum.offset: give datum_offset"))
    return value
end


"""
    load_region(path)

Read a region file, in TOML, into a [`Region`](@ref). `"portugal"` stands for the
file that comes with the package, which is also the model to copy for another
country. Relative paths in the file are relative to the file itself. An unknown
or missing setting is an error.
"""
function load_region(path::AbstractString)
    path == "portugal" && (path = joinpath(@__DIR__, "..", "assets", "portugal.toml"))
    isfile(path) || throw(ArgumentError("region file not found: $path"))
    data = TOML.parsefile(path)
    fail(message) = throw(ArgumentError("$path: $message"))

    tables = Dict{String,Dict{String,Any}}(
        name => pop!(data, name) for name in keys(REGION_KEYS) if haskey(data, name))
    tables[""] = data
    haskey(tables, "datum") || fail("missing table [datum]")
    for (name, table) in tables
        needed, optional = REGION_KEYS[name]
        place = isempty(name) ? "the top level" : "[$name]"
        unknown = sort!(setdiff(collect(keys(table)), needed, optional))
        isempty(unknown) || fail("unknown setting(s) in $place: $(join(unknown, ", "))")
        absent = sort!(setdiff(needed, keys(table)))
        isempty(absent) || fail("missing setting(s) in $place: $(join(absent, ", "))")
    end

    bounds = Float64.(data["bounds"])
    length(bounds) == 4 && bounds[1] < bounds[3] && bounds[2] < bounds[4] ||
        fail("bounds must be [min_lon, min_lat, max_lon, max_lat]")
    datum = tables["datum"]
    for key in ("chart", "dem")
        # They become part of the names of GeoTIFF tags.
        occursin(r"\A[A-Z0-9_]+\z", datum[key]) ||
            fail("datum.$key must be an abbreviation of capitals and digits")
    end

    names, code_length = nothing, 0
    if haskey(tables, "municipalities")
        table = tables["municipalities"]
        code_length = Int(table["code_length"])
        code_length >= 1 || fail("municipalities.code_length must be at least 1")
        names = read_names(joinpath(dirname(path), table["names"]))
    end

    report = get(tables, "report", Dict{String,Any}("languages" => ["en"]))
    languages = String.(report["languages"])
    !isempty(languages) && issubset(languages, REPORT_LANGUAGES) ||
        fail("report.languages must be one or more of $(join(REPORT_LANGUAGES, ", "))")
    text = Dict{String,Dict{String,String}}(
        k => report[k] for k in REPORT_LANGUAGES if haskey(report, k))
    for (language, words) in text
        unknown = sort!(setdiff(collect(keys(words)), REPORT_KEYS))
        isempty(unknown) ||
            fail("unknown setting(s) in [report.$language]: $(join(unknown, ", "))")
    end

    offset = get(datum, "offset", nothing)
    return Region(
        data["name"], Tuple(bounds), get(data, "terrain", nothing),
        datum["chart"], datum["dem"], datum["dem_name"],
        offset === nothing ? nothing : Float64(offset),
        haskey(tables, "damage") ? region_damage(tables["damage"], fail) : nothing,
        haskey(tables, "census") ? region_census(tables["census"]) : nothing,
        haskey(tables, "landuse") ? region_landuse(tables["landuse"], fail) : nothing,
        names, code_length, languages, text)
end


# Names by code, from a CSV file with the columns code and name.
function read_names(path)
    lines = readlines(path)
    !isempty(lines) && lines[1] == "code,name" ||
        throw(ArgumentError("$path: the first line must be code,name"))
    return Dict{String,String}(
        code => replace(strip(name, '"'), "\"\"" => "\"")
        for (code, name) in (split(line, ','; limit=2) for line in lines[2:end]
                             if !isempty(line)))
end


function region_damage(table, fail)
    depths = Float64.(table["depths_m"])
    length(depths) >= 2 && depths[1] == 0 && all(diff(depths) .> 0) ||
        fail("damage.depths_m must rise from 0")
    for key in ("max_eur_m2", "curves")
        issetequal(keys(table[key]), DAMAGE_CLASSES) ||
            fail("damage.$key must have exactly $(join(DAMAGE_CLASSES, ", "))")
    end
    curves = Dict{String,Vector{Float64}}(table["curves"])
    for name in DAMAGE_CLASSES
        length(curves[name]) == length(depths) && all(v -> 0 <= v <= 1, curves[name]) ||
            fail("damage.curves.$name must have a share from 0 to 1 for each depth")
    end

    # Without an index the values are used as they are, so the years must agree.
    index = get(table, "price_index", nothing)
    if index === nothing
        table["value_year"] == table["price_year"] ||
            fail("damage.price_index is needed to go from value_year to price_year")
        factor = 1.0
    else
        length(index) == 2 && all(>(0), index) ||
            fail("damage.price_index must be [index in value_year, index in price_year]")
        haskey(table, "price_source") ||
            fail("damage.price_index needs damage.price_source")
        factor = Float64(index[2]) / Float64(index[1])
    end
    return Damage(table["source"], get(table, "price_source", nothing),
                  table["value_year"], table["price_year"], factor, depths,
                  Dict{String,Float64}(table["max_eur_m2"]), curves)
end


region_census(table) = Census(
    table["name"], table["source"],
    Tuple(String(table[key]) for key in ("id", "buildings", "residents", "residents_65")))


function region_landuse(table, fail)
    classes = [(String(prefix), String(name)) for (prefix, name) in table["classes"]]
    wrong = sort!(setdiff(unique(last.(classes)), (DAMAGE_CLASSES..., "none")))
    isempty(wrong) || fail("unknown class(es) in landuse.classes: $(join(wrong, ", "))")
    return Landuse(table["name"], table["tag"], table["field"], classes,
                   String.(get(table, "uninhabited", String[])))
end


# What the HTML pages need of a region, as plain data.
function region_page_data(region::Region)
    damage, census = region.damage, region.census
    return Dict{String,Any}(
        "name" => region.name, "terrain" => region.terrain,
        "chart_datum" => region.chart_datum, "dem_datum_name" => region.dem_datum_name,
        "damage_source" => damage === nothing ? nothing : damage.source,
        "price_source" => damage === nothing ? nothing : damage.price_source,
        "census_source" => census === nothing ? nothing : census.source,
        "languages" => region.languages, "text" => region.text)
end


include_dependency(joinpath(@__DIR__, "..", "assets", "portugal.toml"))
include_dependency(joinpath(@__DIR__, "..", "assets", "municipalities.csv"))

"""
The [`Region`](@ref) for Portugal, and the default: a scenario that names no
region uses it, and is refused if it lies elsewhere.
"""
const PORTUGAL = load_region("portugal")
