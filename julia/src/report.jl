# A one-page summary of a run for municipalities and civil protection, in the
# languages of the region: Portuguese, English or both.
#
# The same figures as python/coastal_flood/report.py, in the same pages: the
# template report.html, which holds the figures as JSON. assets/ keeps a copy of
# the Python package's report.html (see impact.jl).

const REPORT_PATH = joinpath(@__DIR__, "..", "assets", "report.html")
include_dependency(REPORT_PATH)
const REPORT_TEMPLATE = read(REPORT_PATH, String)

"Most pixels in the report's map."
const MAX_REPORT_PIXELS = 1_500_000


# The affected municipalities, most residents in flooded homes first. A
# section's code begins with that of its municipality.
function municipality_rows(records, sections, access=nothing; region::Region=PORTUGAL)
    names = require(region, :municipalities)
    found = Dict{String,Dict{String,Any}}()
    for (i, section) in enumerate(sections)
        row = get!(found, first(section["section_id"], region.code_length)) do
            Dict{String,Any}("buildings_affected" => 0, "residents_affected" => 0.0,
                             "damage_eur" => 0.0, "residents_cut_off" => 0.0,
                             "points" => NTuple{2,Float64}[])
        end
        for name in ("buildings_affected", "residents_affected", "damage_eur")
            row[name] += section[name]
        end
        access === nothing || (row["residents_cut_off"] +=
            access["sections"][i]["residents_cut_off_emergency"])
        append!(row["points"], (Tuple(records[m]["anchor"]) for m in section["members"]
                                if records[m]["flooded_pixels"] > 0))
    end
    rows = Dict{String,Any}[]
    for (code, row) in found
        points = row["points"]
        isempty(points) && row["residents_cut_off"] < 0.5 && continue
        middle(k) = isempty(points) ? nothing :
                    rounded(sum(p[k] for p in points) / length(points), 6)
        push!(rows, Dict{String,Any}(
            "code" => code, "name" => get(names, code, code),
            "buildings_affected" => row["buildings_affected"],
            "residents_affected" => unrounded(row["residents_affected"]),
            "residents_cut_off" => access === nothing ? nothing :
                                   unrounded(row["residents_cut_off"]),
            "damage_eur" => rounded(row["damage_eur"], 0),
            "lon" => middle(1), "lat" => middle(2)))
    end
    return sort!(rows; by=r -> (-rounded(r["residents_affected"]),
                                -r["buildings_affected"], r["code"]))
end


# The figures of the report; see `save_report`.
function report_data(result, levels, records, depth_path; mask_path=nothing,
                     sections=nothing, access=nothing, region::Region=PORTUGAL)
    depth, bounds = depth_images(depth_path; max_pixels=MAX_REPORT_PIXELS)
    exposure, census = result["exposure"], get(result, "sections", nothing)
    area = result[haskey(result, "new_km2") ? "new_km2" : "flooded_area_new_km2"]
    data = Dict{String,Any}(
        "region" => region_page_data(region),
        "bounds" => bounds,
        "depth" => depth,
        "water" => mask_path === nothing ? nothing :
                   water_images(mask_path; max_pixels=MAX_REPORT_PIXELS),
        "scenario" => Dict{String,Any}(
            "tide_zh" => Float64(levels.tide_zh), "surge" => Float64(levels.surge),
            "slr" => Float64(levels.slr), "level_m" => rounded(levels.flood_threshold, 3),
            "level_zh" => get(levels, :level_zh, nothing),
            "sources" => Dict{String,String}(get(levels, :sources, Dict{String,String}())),
            "points" => point_rows(get(levels, :level_points, nothing))),
        "totals" => Dict{String,Any}(
            "new_km2" => rounded(area, 3),
            "depth_mean_m" => rounded(result["depth_mean_m"], 2),
            "buildings_affected" => exposure["buildings_affected"],
            "damage_eur" => rounded(exposure["damage_eur"], 0),
            "price_year" => exposure["price_year"],
            "residents_affected" => census === nothing ? nothing :
                                    unrounded(census["residents_affected"]),
            "buildings_census" => census === nothing ? nothing :
                                  census["whole_buildings_census"],
            "buildings_osm" => census === nothing ? nothing :
                               census["whole_buildings_osm"]),
        "municipalities" => sections === nothing || region.municipalities === nothing ?
                            nothing : municipality_rows(records, sections, access; region),
        "access" => nothing, "sites" => nothing)
    if access !== nothing
        summary = access["summary"]
        residents(name) = census === nothing ? nothing : unrounded(summary[name])
        data["access"] = Dict{String,Any}(
            "depth_limit_emergency_m" => summary["depth_limits_m"]["emergency"],
            "road_km_closed" => rounded(summary["road_km_closed_emergency"]),
            "residents_cut_off" => residents("residents_cut_off_emergency"),
            "residents_cut_off_dry" => residents("residents_cut_off_dry_emergency"))
        data["sites"] = [Dict{String,Any}(
            "category" => category, "flooded" => summary["sites"][category]["flooded"],
            "cut_off" => summary["sites"][category]["cut_off"])
                         for category in sort!(collect(keys(summary["sites"])))]
    end
    return data
end


"""
    save_report(result, levels, records, depth_path, path;
                mask_path=nothing, sections=nothing, access=nothing,
                region=PORTUGAL)

Write the summary of a run as one A4 page per language of the region, to read in a browser or print to PDF. It needs no internet connection.

`result` is what [`run_config`](@ref) returns: the areas and depths, with
`"exposure"` and, if there is a census, `"sections"`. `levels` are the water
levels from [`compute_thresholds`](@ref), and `depth_path` the depth raster in
EPSG:4326. `mask_path` is the classified raster of the same run, for today's
water. `sections` and `access` are the sections of [`assess_sections`](@ref) and
the result of [`assess_access`](@ref) for the same `records`.
"""
function save_report(result::AbstractDict, levels, records, depth_path::AbstractString,
                     path::AbstractString; mask_path=nothing, sections=nothing,
                     access=nothing, region::Region=PORTUGAL)
    write_page(REPORT_TEMPLATE, report_data(result, levels, records, depth_path;
                                            mask_path, sections, access, region), path)
    println("✓ Report saved to: $path")
    return path
end
