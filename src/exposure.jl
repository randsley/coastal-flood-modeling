# Exposure and damage: flood depth under each building, and the damage it does.
#
# The same rules as python/coastal_flood/exposure.py, operation for operation,
# so both give the same buildings, pixels and figures; see parity/. Pixel
# coordinates here are 0-based (row, col), as in Python, and only become Julia
# indices when the depth raster is read.
#
# Sources: Huizinga, J., de Moel, H. and Szewczyk, W. (2017). Global flood
# depth-damage functions: Methodology and the database with guidelines. EUR
# 28552 EN. doi:10.2760/16510. Values from the database workbook
# copy_of_global_flood_depth-damage_functions__30102017.xlsx (SHA-256
# 5b944b59167e6cf5215885cccd99fae762c40a2e6c9f8d5b5d2afdad2cf5ddad): sheet
# "Damage functions", column EUROPE; sheets "MaxDamage-Residential",
# "-Commercial" and "-Industrial", row Portugal, building-based totals in 2010
# euros per m² of footprint. Price year: INE's construction cost index for new
# housing (ICCHN), via Eurostat sts_copi_a (2021 = 100): 81.0 in 2010, 125.2 in
# 2025.

"Classes with a JRC curve and maximum damage."
const DAMAGE_CLASSES = ("residential", "commercial", "industrial")

"All building classes; `\"none\"` marks structures counted but not damaged."
const CLASSES = (DAMAGE_CLASSES..., "none")

"Water depths of the JRC curves, in metres."
const CURVE_DEPTHS_M = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0)

"JRC European depth-damage curves: fraction of the maximum damage at `CURVE_DEPTHS_M`."
const DAMAGE_CURVES = Dict(
    "residential" => (0.0, 0.25, 0.4, 0.5, 0.6, 0.75, 0.85, 0.95, 1.0),
    "commercial" => (0.0, 0.15, 0.3, 0.45, 0.55, 0.75, 0.9, 1.0, 1.0),
    "industrial" => (0.0, 0.15, 0.27, 0.4, 0.52, 0.7, 0.85, 1.0, 1.0),
)

"JRC maximum damage for Portugal, structure plus contents, 2010 EUR per m²."
const MAX_DAMAGE_EUR_M2_2010 = Dict(
    "residential" => 617.67784904323048,
    "commercial" => 870.86485088413065,
    "industrial" => 720.10828154909541,
)

"Construction cost index for new housing (2021 = 100)."
const PRICE_INDEX = Dict(2010 => 81.0, 2025 => 125.2)
"Price year of the damage figures."
const PRICE_YEAR = 2025
"Factor from 2010 to `PRICE_YEAR` prices."
const PRICE_FACTOR = PRICE_INDEX[PRICE_YEAR] / PRICE_INDEX[2010]

const DAMAGE_SOURCE = "JRC global flood depth-damage functions (Huizinga et al. 2017, " *
                      "doi:10.2760/16510), European curves, Portugal maximum damage"
const PRICE_SOURCE = "INE construction cost index for new housing (ICCHN), via Eurostat " *
                     "sts_copi_a: 2010 = 81.0, 2025 = 125.2 (2021 = 100)"

"OSM tags read from the buildings layer, when it has them."
const TAG_KEYS = ("building", "amenity", "shop", "office", "tourism", "craft", "man_made")

const BUILDING_VALUES = (
    "residential" => Set(["residential", "house", "apartments", "detached",
        "semidetached_house", "terrace", "bungalow", "dormitory", "farm", "cabin",
        "houseboat", "static_caravan", "annexe", "hut", "garage", "garages"]),
    "commercial" => Set(["commercial", "retail", "office", "supermarket", "kiosk",
        "hotel", "school", "university", "college", "kindergarten", "hospital",
        "public", "civic", "government", "church", "chapel", "cathedral", "mosque",
        "synagogue", "temple", "religious", "shrine", "monastery", "train_station",
        "transportation", "sports_hall", "sports_centre", "stadium", "pavilion",
        "fire_station", "toilets", "grandstand", "parking"]),
    "industrial" => Set(["industrial", "warehouse", "factory", "manufacture", "hangar",
        "storage_tank", "service", "barn", "farm_auxiliary", "greenhouse", "cowshed",
        "stable", "sty", "silo", "shed", "boathouse", "digester", "water_tower",
        "transformer_tower"]),
    "none" => Set(["roof", "ruins", "construction", "carport", "bridge", "demolished",
        "proposed", "no"]),
)

"Residential `building=*` values where nobody lives."
const NOT_DWELLINGS = ("garage", "garages")

"Rows of depth raster read at a time."
const STRIP_ROWS = 1024

"Field order of the per-building GeoPackage, shared with Python."
const BUILDING_FIELDS = ("building_id", "class", "class_source", "footprint_m2", "pixels",
                         "flooded_pixels", "flooded_share", "depth_max_m", "depth_mean_m",
                         "damage_fraction", "damage_eur")


"""
    building_class(tags)

Damage class of a building from its OSM tags (a `Dict` of tag values, `nothing`
or empty for absent ones): one of [`CLASSES`](@ref), and the tag that decided it,
or `"default"` for an untagged building, taken to be residential, as most
buildings in Portugal are.
"""
function building_class(tags::AbstractDict)
    tag(key) = (v = get(tags, key, nothing); v === nothing || isempty(v) ? nothing : v)
    value = something(tag("building"), "")
    for (name, values) in BUILDING_VALUES
        value in values && return (name, "building")
    end
    for key in ("shop", "office", "tourism", "amenity")
        tag(key) === nothing || return ("commercial", key)
    end
    for key in ("craft", "man_made")
        tag(key) === nothing || return ("industrial", key)
    end
    return ("residential", "default")
end


"""
    damage_fraction(depth_m, class)

Fraction of the maximum damage at a depth, by linear interpolation of the JRC
curve: 0 at or below 0 m, the last value beyond 6 m, and 0 for NaN (no water).
"""
function damage_fraction(depth_m::Real, class::AbstractString)
    d = Float64(depth_m)
    isnan(d) && return 0.0
    depths, fractions = CURVE_DEPTHS_M, DAMAGE_CURVES[class]
    d = clamp(d, depths[1], depths[end])
    j = clamp(count(<=(d), depths), 1, length(depths) - 1)
    slope = (fractions[j + 1] - fractions[j]) / (depths[j + 1] - depths[j])
    return fractions[j] + (d - depths[j]) * slope
end


"""
    max_damage_eur_m2(class)

Maximum damage at [`PRICE_YEAR`](@ref) prices, EUR per m² of footprint; 0 for
`"none"`.
"""
max_damage_eur_m2(class::AbstractString) =
    haskey(MAX_DAMAGE_EUR_M2_2010, class) ? MAX_DAMAGE_EUR_M2_2010[class] * PRICE_FACTOR : 0.0


"""
    parse_wkb_polygons(wkb)

Rings of a 2D WKB Polygon or MultiPolygon: a vector of polygons, each a vector
of rings (exterior first), each an `n×2` matrix of x, y with the closing point.
"""
function parse_wkb_polygons(wkb::AbstractVector{UInt8})
    function read(T, offset, little)
        v = reinterpret(T, wkb[offset + 1:offset + sizeof(T)])[1]
        return little ? ltoh(v) : ntoh(v)
    end
    function polygon(offset)
        little = wkb[offset + 1] == 0x01
        kind = read(UInt32, offset + 1, little)
        kind % 1000 == 3 || throw(ArgumentError("expected a polygon, found WKB type $kind"))
        nrings = read(UInt32, offset + 5, little)
        offset += 9
        rings = Matrix{Float64}[]
        for _ in 1:nrings
            n = Int(read(UInt32, offset, little))
            ring = Matrix{Float64}(undef, n, 2)
            for i in 1:n
                ring[i, 1] = read(Float64, offset + 4 + 16(i - 1), little)
                ring[i, 2] = read(Float64, offset + 12 + 16(i - 1), little)
            end
            push!(rings, ring)
            offset += 4 + 16n
        end
        return rings, offset
    end

    little = wkb[1] == 0x01
    kind = read(UInt32, 1, little)
    kind % 1000 == 3 && return [polygon(0)[1]]
    if kind % 1000 == 6
        n = read(UInt32, 5, little)
        offset, polygons = 9, Vector{Matrix{Float64}}[]
        for _ in 1:n
            rings, offset = polygon(offset)
            push!(polygons, rings)
        end
        return polygons
    end
    throw(ArgumentError("buildings must be polygons; found WKB type $kind"))
end


"A building in 0-based pixel coordinates (col, row) of the depth raster."
struct Footprint
    polygons::Vector{Vector{Matrix{Float64}}}
    anchor::Tuple{Float64,Float64}
    area_px::Float64
    row_range::Tuple{Int,Int}
    col_range::Tuple{Int,Int}
end


function shoelace(ring::Matrix{Float64})
    total = 0.0
    for i in 1:size(ring, 1) - 1
        total += ring[i, 1] * ring[i + 1, 2] - ring[i + 1, 1] * ring[i, 2]
    end
    return total / 2
end


"""
    to_pixels(polygons, geotransform)

Convert polygons to a [`Footprint`](@ref) in pixel coordinates.
"""
function to_pixels(polygons::Vector{Vector{Matrix{Float64}}}, gt::Vector{Float64})
    pixel_polygons = [[hcat((ring[:, 1] .- gt[1]) ./ gt[2], (ring[:, 2] .- gt[4]) ./ gt[6])
                       for ring in rings] for rings in polygons]
    exterior = pixel_polygons[1][1]
    n = size(exterior, 1) - 1
    sx = sy = 0.0
    for i in 1:n
        sx += exterior[i, 1]
        sy += exterior[i, 2]
    end
    anchor = (sx / n, sy / n)

    area = 0.0
    for rings in pixel_polygons, (k, ring) in enumerate(rings)
        ring_area = abs(shoelace(ring))
        area += k == 1 ? ring_area : -ring_area
    end

    points = reduce(vcat, (ring for rings in pixel_polygons for ring in rings))
    cols, rows = points[:, 1], points[:, 2]
    row_range = (min(floor(Int, minimum(rows)), floor(Int, anchor[2])),
                 max(floor(Int, maximum(rows)), floor(Int, anchor[2])))
    col_range = (min(floor(Int, minimum(cols)), floor(Int, anchor[1])),
                 max(floor(Int, maximum(cols)), floor(Int, anchor[1])))
    return Footprint(pixel_polygons, anchor, area, row_range, col_range)
end


"""
    footprint_pixels(footprint, height, width)

Pixels of a building, as 0-based `(row, col)` in row-major order: those whose
centres fall inside it (even-odd rule over all its rings), clipped to the
raster. A building too small to contain a pixel centre gets the pixel under its
mean exterior vertex instead.
"""
function footprint_pixels(fp::Footprint, height::Integer, width::Integer)
    c0, r0, c1, r1 = Float64[], Float64[], Float64[], Float64[]
    for rings in fp.polygons, ring in rings
        m = size(ring, 1)
        append!(c0, @view ring[1:m - 1, 1])
        append!(r0, @view ring[1:m - 1, 2])
        append!(c1, @view ring[2:m, 1])
        append!(r1, @view ring[2:m, 2])
    end

    pixels = Tuple{Int,Int}[]
    xs = Float64[]
    first, last = fp.row_range
    for row in max(first, 0):min(last, height - 1)
        yc = row + 0.5
        empty!(xs)
        for e in eachindex(c0)
            if (r0[e] > yc) != (r1[e] > yc)
                push!(xs, c0[e] + (yc - r0[e]) * (c1[e] - c0[e]) / (r1[e] - r0[e]))
            end
        end
        sort!(xs)
        for k in 1:2:length(xs) - 1
            start = max(ceil(Int, xs[k] - 0.5), 0)
            stop = min(ceil(Int, xs[k + 1] - 0.5), width)
            for col in start:stop - 1
                push!(pixels, (row, col))
            end
        end
    end

    if isempty(pixels)
        col, row = floor(Int, fp.anchor[1]), floor(Int, fp.anchor[2])
        if 0 <= row < height && 0 <= col < width
            push!(pixels, (row, col))
        end
    end
    return pixels
end


"""
    read_buildings(path; bounds=nothing, layer=nothing)

Read building polygons and their OSM tags from any vector file GDAL reads: a
GeoPackage or GeoJSON extract, or an OSM `.pbf` (its `multipolygons` layer,
read in full, which is slow for a whole country: cut an extract first).
`bounds` is `(min_x, min_y, max_x, max_y)` in the layer's CRS.

Returns `(ids, wkbs, tags, spatialref)`.
"""
function read_buildings(path::AbstractString; bounds=nothing, layer=nothing)
    if layer === nothing && (endswith(path, ".pbf") || endswith(path, ".osm"))
        layer = "multipolygons"
    end
    ids, wkbs, tags = String[], Vector{UInt8}[], Dict{String,Union{Nothing,String}}[]
    wkt = ArchGDAL.read(path) do ds
        lyr = layer === nothing ? ArchGDAL.getlayer(ds, 0) : ArchGDAL.getlayer(ds, layer)
        defn = ArchGDAL.layerdefn(lyr)
        names = [ArchGDAL.getname(ArchGDAL.getfielddefn(defn, i))
                 for i in 0:ArchGDAL.nfield(defn) - 1]
        osm = "osm_id" in names && "osm_way_id" in names
        "building" in names &&
            ArchGDAL.setattributefilter!(lyr, "building IS NOT NULL AND building <> 'no'")
        bounds === nothing || ArchGDAL.setspatialfilter!(lyr, bounds...)

        function value(feature, name)
            name in names || return nothing
            v = ArchGDAL.getfield(feature, name)
            (v === nothing || v === missing) && return nothing
            s = string(v)
            return isempty(s) ? nothing : s
        end

        for feature in lyr
            geom = ArchGDAL.getgeom(feature)
            Ptr{Cvoid}(geom.ptr) == C_NULL && continue
            ArchGDAL.flattento2d!(geom)
            if osm
                way = value(feature, "osm_way_id")
                push!(ids, way === nothing ? "r$(value(feature, "osm_id"))" : "w$way")
            elseif "id" in names
                push!(ids, something(value(feature, "id"), ""))
            else
                push!(ids, string(ArchGDAL.getfid(feature)))
            end
            push!(wkbs, ArchGDAL.toWKB(geom))
            push!(tags, Dict{String,Union{Nothing,String}}(k => value(feature, k)
                                                           for k in TAG_KEYS))
        end
        ref = ArchGDAL.getspatialref(lyr)
        Ptr{Cvoid}(ref.ptr) == C_NULL ? nothing : ArchGDAL.toWKT(ref)
    end
    return ids, wkbs, tags, wkt
end


"""
    assess_buildings(depth_path, buildings_path; layer=nothing, include_dry=false)

Depth and damage for every building on the depth raster (in metres, NaN where
dry: `depth.tif` or `merged_depth.vrt`). The buildings must be in the raster's
CRS; see [`read_buildings`](@ref).

Returns `(records, summary)`: one `Dict` per affected building (at least one
flooded pixel), with the keys of `BUILDING_FIELDS` plus `"wkb"`, `"anchor"` (its
mean exterior vertex, in the raster's CRS) and `"dwelling"` (residential, and
not a garage), in the order the buildings were read; and a summary with the
same keys as in Python. With `include_dry=true` every building on the raster
gets a record, with zero depth and damage for the dry ones; the summary is the
same either way.
"""
function assess_buildings(depth_path::AbstractString, buildings_path::AbstractString;
                          layer=nothing, include_dry::Bool=false)
    results = Dict{Int,Dict{String,Any}}()
    considered = 0
    wkbs = Vector{UInt8}[]
    ArchGDAL.read(depth_path) do ds
        gt = ArchGDAL.getgeotransform(ds)
        width, height = ArchGDAL.width(ds), ArchGDAL.height(ds)
        raster_ref = ArchGDAL.importWKT(ArchGDAL.getproj(ds))
        geographic = GDAL.osrisgeographic(raster_ref) != 0
        bounds = (gt[1], gt[4] + height * gt[6], gt[1] + width * gt[2], gt[4])
        ids, wkbs, tags, wkt = read_buildings(buildings_path; bounds=bounds, layer=layer)
        if wkt === nothing || GDAL.osrissame(ArchGDAL.importWKT(wkt), raster_ref) == 0
            throw(ArgumentError(
                "$buildings_path is not in the depth raster's CRS; reproject it " *
                "first, e.g. with ogr2ogr -t_srs"))
        end

        footprints = [to_pixels(parse_wkb_polygons(w), gt) for w in wkbs]
        order = [i for (i, fp) in enumerate(footprints)
                 if fp.row_range[2] >= 0 && fp.row_range[1] < height &&
                    fp.col_range[2] >= 0 && fp.col_range[1] < width]
        sort!(order; by=i -> footprints[i].row_range[1])

        band = ArchGDAL.getband(ds, 1)
        k = 1
        while k <= length(order)
            group = [order[k]]
            top = max(footprints[order[k]].row_range[1], 0)
            k += 1
            while k <= length(order) && footprints[order[k]].row_range[1] < top + STRIP_ROWS
                push!(group, order[k])
                k += 1
            end
            bottom = min(maximum(footprints[i].row_range[2] for i in group), height - 1)
            left = max(minimum(footprints[i].col_range[1] for i in group), 0)
            right = min(maximum(footprints[i].col_range[2] for i in group), width - 1)
            strip = ArchGDAL.read(band, left, top, right - left + 1, bottom - top + 1)
            for i in group
                fp = footprints[i]
                pixels = footprint_pixels(fp, height, width)
                isempty(pixels) && continue
                considered += 1
                depths = Float32[strip[c - left + 1, r - top + 1] for (r, c) in pixels]
                all(isnan, depths) && !include_dry && continue
                results[i] = building_record(ids[i], tags[i], fp, depths, gt, geographic)
            end
        end
    end

    records = Dict{String,Any}[]
    for i in sort!(collect(keys(results)))
        record = results[i]
        record["wkb"] = wkbs[i]
        push!(records, record)
    end
    return records, summarize_exposure(records, considered)
end


function building_record(id, tags, fp::Footprint, depths::Vector{Float32},
                         gt::Vector{Float64}, geographic::Bool)
    class, source = building_class(tags)
    pixel_area = if geographic
        lat = gt[4] + fp.anchor[2] * gt[6]
        pixel_dimensions_m(gt, lat)[3]
    else
        abs(gt[2] * gt[6])
    end
    footprint_m2 = fp.area_px * pixel_area

    wet = Float64[Float64(d) for d in depths if !isnan(d)]
    total = 0.0
    for d in wet
        total += d
    end
    fraction = 0.0
    if haskey(DAMAGE_CURVES, class)
        for d in depths
            fraction += damage_fraction(d, class)
        end
        fraction /= length(depths)
    end
    return Dict{String,Any}(
        "building_id" => id,
        "class" => class,
        "class_source" => source,
        "footprint_m2" => footprint_m2,
        "pixels" => length(depths),
        "flooded_pixels" => length(wet),
        "flooded_share" => length(wet) / length(depths),
        "depth_max_m" => maximum(wet; init=0.0),
        "depth_mean_m" => isempty(wet) ? 0.0 : total / length(wet),
        "damage_fraction" => fraction,
        "damage_eur" => max_damage_eur_m2(class) * footprint_m2 * fraction,
        "anchor" => (gt[1] + fp.anchor[1] * gt[2], gt[4] + fp.anchor[2] * gt[6]),
        "dwelling" => class == "residential" &&
                      !(something(tags["building"], "") in NOT_DWELLINGS),
    )
end


function summarize_exposure(records, considered)
    records = [r for r in records if r["flooded_pixels"] > 0]
    by_class = Dict(name => Dict{String,Any}("buildings" => 0, "footprint_m2" => 0.0,
                                             "damage_eur" => 0.0) for name in CLASSES)
    for r in records
        row = by_class[r["class"]]
        row["buildings"] += 1
        row["footprint_m2"] += r["footprint_m2"] * r["flooded_share"]
        row["damage_eur"] += r["damage_eur"]
    end
    return Dict{String,Any}(
        "buildings_considered" => considered,
        "buildings_affected" => length(records),
        "by_class" => by_class,
        "flooded_footprint_m2" => sum(by_class[c]["footprint_m2"] for c in CLASSES),
        "damage_eur" => sum(by_class[c]["damage_eur"] for c in CLASSES),
        "price_year" => PRICE_YEAR,
        "price_factor" => PRICE_FACTOR,
    )
end


"Metadata recording the damage basis, written with every output."
exposure_tags() = Dict(
    "DAMAGE_SOURCE" => DAMAGE_SOURCE,
    "PRICE_SOURCE" => PRICE_SOURCE,
    "PRICE_YEAR" => string(PRICE_YEAR),
    "DEPTH" => "static depth, an upper bound; see the depth raster",
)


"""
    save_buildings_gpkg(records, wkt, path)

Write the affected buildings, with the fields of `BUILDING_FIELDS`, to a
GeoPackage (layer `buildings`, CRS `wkt`). The damage basis is stored in the
layer metadata.
"""
function save_buildings_gpkg(records, wkt::AbstractString, path::AbstractString)
    isfile(path) && rm(path)
    ArchGDAL.create(path; driver=ArchGDAL.getdriver("GPKG")) do ds
        layer = ArchGDAL.createlayer(name="buildings", dataset=ds,
                                     geom=ArchGDAL.wkbMultiPolygon,
                                     spatialref=ArchGDAL.importWKT(wkt))
        for name in BUILDING_FIELDS
            type = name in ("building_id", "class", "class_source") ? ArchGDAL.OFTString :
                   name in ("pixels", "flooded_pixels") ? ArchGDAL.OFTInteger64 :
                   ArchGDAL.OFTReal
            ArchGDAL.addfielddefn!(layer, name, type)
        end
        for (key, value) in exposure_tags()
            GDAL.gdalsetmetadataitem(Ptr{Cvoid}(layer.ptr), key, value, C_NULL)
        end
        for r in records
            ArchGDAL.addfeature(layer) do feature
                for (i, name) in enumerate(BUILDING_FIELDS)
                    ArchGDAL.setfield!(feature, i - 1, r[name])
                end
                geom = ArchGDAL.forceto(ArchGDAL.fromWKB(r["wkb"]), ArchGDAL.wkbMultiPolygon)
                ArchGDAL.setgeom!(feature, geom)
            end
        end
    end
    return path
end


"""
    save_class_table(summary, path)

Write the per-class totals as CSV, with a final `all` row.
"""
function save_class_table(summary::Dict, path::AbstractString)
    open(path, "w") do io
        println(io, "class,buildings_affected,flooded_footprint_m2,damage_eur_$PRICE_YEAR")
        for name in CLASSES
            row = summary["by_class"][name]
            println(io, name, ",", row["buildings"], ",",
                    @sprintf("%.2f", row["footprint_m2"]), ",",
                    @sprintf("%.2f", row["damage_eur"]))
        end
        println(io, "all,", summary["buildings_affected"], ",",
                @sprintf("%.2f", summary["flooded_footprint_m2"]), ",",
                @sprintf("%.2f", summary["damage_eur"]))
    end
    return path
end


"""
    print_exposure_summary(summary)

Print the buildings affected and the damage, by class.
"""
function print_exposure_summary(summary::Dict)
    println("BUILDINGS on the depth raster: ", summary["buildings_considered"],
            ", affected: ", summary["buildings_affected"])
    for name in CLASSES
        row = summary["by_class"][name]
        @printf("  %11s: %6d buildings, %12.1f m² flooded, EUR %14.0f\n",
                name, row["buildings"], row["footprint_m2"], row["damage_eur"])
    end
    @printf("  DAMAGE (static depth, an upper bound): EUR %.0f at %d prices\n",
            summary["damage_eur"], summary["price_year"])
end
