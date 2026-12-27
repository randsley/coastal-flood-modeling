# One map of the whole impact: depth, damage, access, roads and critical sites.
#
# The same data as python/coastal_flood/impact.py, in the same page: the
# template impact_map.html, which holds the data as JSON. assets/ keeps a copy of
# the Python package's file, because a registered package is installed without
# the rest of the repository; a test checks that the two are identical.

const TEMPLATE_PATH = joinpath(@__DIR__, "..", "assets", "impact_map.html")
include_dependency(TEMPLATE_PATH)
const IMPACT_TEMPLATE = read(TEMPLATE_PATH, String)

"Most pixels in the depth and water layers; a larger raster is reduced by blocks."
const MAX_MAP_PIXELS = 40_000_000

"Side of the images these layers are cut into. Empty ones are left out."
const IMAGE_SIDE = 1024


"Colour of today's water; the page makes it translucent."
const WATER_COLOUR = RGBA{N0f8}(41 / 255, 121 / 255, 201 / 255, 1)


# A raster as PNG images, and its bounds. `paint(pixels, k)` turns pixels into
# colours, one for each k×k block, or returns `nothing` where there is nothing
# to show.
function raster_images(paint, path::AbstractString, max_pixels::Int)
    ArchGDAL.read(path) do ds
        gt = ArchGDAL.getgeotransform(ds)
        # GDAL gives 32-bit sizes, whose product overflows for a long coast.
        width, height = Int(ArchGDAL.width(ds)), Int(ArchGDAL.height(ds))
        band = ArchGDAL.getband(ds, 1)
        k = max(1, ceil(Int, sqrt(height * width / max_pixels)))
        side = IMAGE_SIDE * k
        images = Dict{String,Any}[]
        for top in 0:side:height - 1, left in 0:side:width - 1
            colours = paint(ArchGDAL.read(band, left, top, min(side, width - left),
                                          min(side, height - top)), k)
            colours === nothing && continue
            cols, rows = size(colours)
            buffer = IOBuffer()
            PNGFiles.save(buffer, permutedims(colours))
            west, north = gt[1] + left * gt[2], gt[4] + top * gt[6]
            push!(images, Dict{String,Any}(
                "bounds" => [[north + rows * k * gt[6], west],
                             [north, west + cols * k * gt[2]]],
                "png" => "data:image/png;base64," * base64encode(take!(buffer))))
        end
        return images, [[gt[4] + height * gt[6], gt[1]], [gt[4], gt[1] + width * gt[2]]]
    end
end


# Greatest depth in each k×k block; 0 where the whole block is dry.
function block_maxima(depth::AbstractMatrix{Float32}, k::Int)
    blocks = zeros(Float32, cld.(size(depth), k))
    for j in axes(depth, 2), i in axes(depth, 1)
        d = depth[i, j]
        if !isnan(d)
            bi, bj = (i - 1) ÷ k + 1, (j - 1) ÷ k + 1
            blocks[bi, bj] = max(blocks[bi, bj], d)
        end
    end
    return blocks
end


# The depth raster as coloured PNG images, and its bounds. Each pixel shows the
# greatest depth in its block, so narrow flooding stays visible.
function depth_images(depth_path::AbstractString; max_pixels::Int=MAX_MAP_PIXELS)
    clear = RGBA{N0f8}(0, 0, 0, 0)
    bands = map(c -> RGBA{N0f8}(c[1] / 255, c[2] / 255, c[3] / 255, 1), DEPTH_BAND_RGBA)
    return raster_images(depth_path, max_pixels) do depth, k
        all(isnan, depth) && return nothing
        return [d > 0 ? bands[depth_band(d)] : clear for d in block_maxima(depth, k)]
    end
end


# Which k×k blocks hold today's water and no newly inundated land.
function water_blocks(mask::AbstractMatrix{UInt8}, k::Int)
    water, new = falses(cld.(size(mask), k)), falses(cld.(size(mask), k))
    for j in axes(mask, 2), i in axes(mask, 1)
        bi, bj = (i - 1) ÷ k + 1, (j - 1) ÷ k + 1
        mask[i, j] == CLASS_BASELINE && (water[bi, bj] = true)
        mask[i, j] == CLASS_NEW && (new[bi, bj] = true)
    end
    return water .& .!new
end


# Today's water in the classified raster, as PNG images. Blocks that also hold
# newly inundated land are left to the depth layer.
function water_images(mask_path::AbstractString; max_pixels::Int=MAX_MAP_PIXELS)
    images, _ = raster_images(mask_path, max_pixels) do mask, k
        any(==(CLASS_BASELINE), mask) || return nothing
        return [w ? WATER_COLOUR : RGBA{N0f8}(0, 0, 0, 0) for w in water_blocks(mask, k)]
    end
    return images
end


# The few kinds of value in the map's data, as JSON. "<" cannot appear raw: a
# name containing "</script>" would end the data.
write_json(io::IO, ::Nothing) = print(io, "null")
write_json(io::IO, v::Union{Bool,Integer}) = print(io, v)
write_json(io::IO, v::AbstractFloat) =
    isfinite(v) ? print(io, v) : throw(ArgumentError("$v cannot be written as JSON"))
function write_json(io::IO, v::AbstractString)
    print(io, '"')
    for c in v
        if c in ('"', '\\')
            print(io, '\\', c)
        elseif c == '<' || c < ' '
            print(io, "\\u", string(UInt32(c); base=16, pad=4))
        else
            print(io, c)
        end
    end
    print(io, '"')
end
function write_json(io::IO, v::Union{AbstractVector,Tuple})
    print(io, '[')
    for (i, item) in enumerate(v)
        i > 1 && print(io, ',')
        write_json(io, item)
    end
    print(io, ']')
end
function write_json(io::IO, v::AbstractDict)
    print(io, '{')
    for (i, key) in enumerate(sort!(collect(keys(v))))
        i > 1 && print(io, ',')
        write_json(io, key)
        print(io, ':')
        write_json(io, v[key])
    end
    print(io, '}')
end


# Write a page: the template, with the data in it as JSON.
function write_page(template::AbstractString, data, path::AbstractString)
    before, after = split(template, "@@DATA@@")
    open(path, "w") do io
        print(io, before)
        write_json(io, data)
        print(io, after)
    end
end


rounded(v::Real, digits::Int=1) = isfinite(v) ? round(Float64(v); digits) : nothing
# A figure the page rounds itself, such as residents. Rounding it here as well
# would round twice: 23.46 would become 23.5 and then 24.
unrounded(v::Real) = isfinite(v) ? Float64(v) : nothing
latlon((x, y)) = [round(y; digits=6), round(x; digits=6)]


# Join consecutive steps closed to the same vehicles into one line.
function road_lines(roads)
    lines = Dict{String,Any}[]
    for step in roads
        from, to = latlon.(step["line"])
        depth = rounded(step["depth_m"], 2)
        if !isempty(lines) && lines[end]["closed_to"] == step["closed_to"] &&
           lines[end]["line"][end] == from
            push!(lines[end]["line"], to)
            lines[end]["depth_m"] = max(lines[end]["depth_m"], depth)
        else
            push!(lines, Dict{String,Any}("closed_to" => step["closed_to"],
                                          "line" => [from, to], "depth_m" => depth))
        end
    end
    return lines
end


# The data of the map; see `save_impact_map`.
function impact_data(records, depth_path, exposure, scenario;
                     sections=nothing, access=nothing, mask_path=nothing,
                     region::Region=PORTUGAL)
    images, bounds = depth_images(depth_path)
    routes = ("distance_dry_m", "distance_emergency_m", "distance_car_m")
    classes = ("access_emergency", "access_car")

    buildings = Dict{String,Any}[]
    for (i, r) in enumerate(records)
        found = access === nothing ? nothing : access["buildings"][i]
        r["flooded_pixels"] > 0 || (found !== nothing &&
            any(found[c] in ("detour", "cut_off") for c in classes)) || continue
        row = Dict{String,Any}(
            "id" => r["building_id"], "class" => r["class"],
            "rings" => [[[latlon((ring[k, 1], ring[k, 2])) for k in 1:size(ring, 1) - 1]
                         for ring in rings] for rings in parse_wkb_polygons(r["wkb"])],
            "depth_m" => rounded(r["depth_max_m"], 2),
            "damage_eur" => rounded(r["damage_eur"], 0))
        if found !== nothing
            foreach(c -> row[c] = found[c], classes)
            foreach(d -> row[d] = rounded(found[d]), routes)
        end
        push!(buildings, row)
    end

    data = Dict{String,Any}(
        "region" => region_page_data(region),
        "bounds" => bounds,
        "scenario" => Dict{String,Any}(
            (k => Float64(scenario[k]) for k in ("tide_zh", "surge", "slr"))...,
            "level_zh" => get(scenario, "level_zh", nothing),
            "sources" => Dict{String,String}(get(scenario, "sources", Dict{String,String}())),
            "points" => point_rows(get(scenario, "level_points", nothing))),
        "totals" => Dict{String,Any}(
            "buildings_affected" => exposure["buildings_affected"],
            "damage_eur" => rounded(exposure["damage_eur"], 0),
            "price_year" => exposure["price_year"],
            "residents_affected" => sections === nothing ? nothing :
                                    unrounded(sections["residents_affected"])),
        "depth" => images, "buildings" => buildings,
        "water" => mask_path === nothing ? nothing : water_images(mask_path),
        "access" => nothing, "roads" => nothing, "sites" => nothing)
    if access !== nothing
        summary = access["summary"]
        data["access"] = Dict{String,Any}(
            "depth_limits_m" => summary["depth_limits_m"], "detour_m" => summary["detour_m"],
            (name => unrounded(summary[name]) for name in (
                "residents_cut_off_emergency", "residents_cut_off_dry_emergency",
                "residents_cut_off_car"))...,
            (name => rounded(summary[name]) for name in (
                "road_km_closed_emergency", "road_km_closed_car"))...)
        data["roads"] = road_lines(access["roads"])
        data["sites"] = [Dict{String,Any}(
            "name" => s["name"], "category" => s["category"], "status" => s["status"],
            "lon" => rounded(s["lon"], 6), "lat" => rounded(s["lat"], 6),
            "depth_m" => rounded(s["depth_m"], 2),
            (c => s[c] for c in classes)..., (d => rounded(s[d]) for d in routes)...)
                         for s in access["sites"]]
    end
    return data
end


"""
    save_impact_map(records, depth_path, exposure, scenario, path;
                    sections=nothing, access=nothing, mask_path=nothing,
                    region=PORTUGAL)

Write an interactive map with layers for depth, today's water, buildings
(coloured by damage or by access), flooded roads and critical sites.

`records` and `exposure` come from [`assess_buildings`](@ref), `depth_path` is
the depth raster in EPSG:4326, and `scenario` is a `Dict` with `"tide_zh"`,
`"surge"` and `"slr"` in metres. `sections` is the summary of
[`assess_sections`](@ref), for the residents, and `access` the result of
[`assess_access`](@ref) for the same records. `mask_path` is the classified
raster of the same run, for today's water. The page loads Leaflet and the
basemap from the web.
"""
function save_impact_map(records, depth_path::AbstractString, exposure::Dict,
                         scenario::AbstractDict, path::AbstractString;
                         sections=nothing, access=nothing, mask_path=nothing,
                         region::Region=PORTUGAL)
    data = impact_data(records, depth_path, exposure, scenario;
                       sections, access, mask_path, region)
    write_page(IMPACT_TEMPLATE, data, path)
    println("✓ Impact map saved to: $path")
    return path
end
