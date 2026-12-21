# Exposure per census subsection: residents, buildings and damage.
#
# The same rules as python/coastal_flood/sections.py. The sections are INE's
# BGRI 2021 (Censos 2021, CC BY 4.0). Each building belongs to the section that
# contains the mean vertex of its exterior ring. The residents of a section are
# shared among its dwellings in proportion to footprint area, since the census
# does not say which building they live in; those in affected dwellings count
# as affected.

"Fields read from the BGRI layer: code, buildings, residents, aged 65 or more."
const CENSUS_FIELDS = ("BGRI2021", "N_EDIFICIOS_CLASSICOS", "N_INDIVIDUOS",
                       "N_INDIVIDUOS_65_OU_MAIS")

const CENSUS_SOURCE = "INE, Censos 2021, BGRI 2021 (CC BY 4.0)"


# Whether a point lies inside, by the even-odd rule over all the rings.
function inside(polygons::Vector{Vector{Matrix{Float64}}}, x::Float64, y::Float64)
    within = false
    for rings in polygons, ring in rings
        for i in 1:size(ring, 1) - 1
            x0, y0, x1, y1 = ring[i, 1], ring[i, 2], ring[i + 1, 1], ring[i + 1, 2]
            if (y0 > y) != (y1 > y) && x < x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                within = !within
            end
        end
    end
    return within
end


# The sections touching `bounds`: (codes, counts, wkbs, wkt).
function read_sections(path::AbstractString, bounds, layer)
    codes, counts, wkbs = String[], NTuple{3,Int}[], Vector{UInt8}[]
    wkt = ArchGDAL.read(path) do ds
        lyr = layer === nothing ? ArchGDAL.getlayer(ds, 0) : ArchGDAL.getlayer(ds, layer)
        defn = ArchGDAL.layerdefn(lyr)
        names = [ArchGDAL.getname(ArchGDAL.getfielddefn(defn, i))
                 for i in 0:ArchGDAL.nfield(defn) - 1]
        absent = [name for name in CENSUS_FIELDS if !(name in names)]
        isempty(absent) || throw(ArgumentError(
            "$path is not a BGRI 2021 layer: no field " * join(absent, ", ")))
        ArchGDAL.setspatialfilter!(lyr, bounds...)
        for feature in lyr
            geom = ArchGDAL.getgeom(feature)
            Ptr{Cvoid}(geom.ptr) == C_NULL && continue
            ArchGDAL.flattento2d!(geom)
            push!(codes, string(ArchGDAL.getfield(feature, CENSUS_FIELDS[1])))
            push!(counts, ntuple(3) do k
                v = ArchGDAL.getfield(feature, CENSUS_FIELDS[k + 1])
                v === nothing || v === missing ? 0 : trunc(Int, v)
            end)
            push!(wkbs, ArchGDAL.toWKB(geom))
        end
        ref = ArchGDAL.getspatialref(lyr)
        Ptr{Cvoid}(ref.ptr) == C_NULL ? nothing : ArchGDAL.toWKT(ref)
    end
    return codes, counts, wkbs, wkt
end


"""
    assess_sections(records, depth_path, census_path; layer=nothing)

Aggregate buildings to census sections. `records` must hold every building on
the depth raster, dry ones included: those of
`assess_buildings(...; include_dry=true)`. `census_path` holds BGRI 2021
polygons in the raster's CRS.

Returns `(sections, summary)`: one `Dict` per section that touches the raster,
in order of its code, and their totals, with the same keys as in Python.
`"whole"` is false for a section cut by the raster's edge, some of whose
buildings may be missing. The affected residents are estimates.
"""
function assess_sections(records, depth_path::AbstractString,
                         census_path::AbstractString; layer=nothing)
    bounds, raster_wkt = ArchGDAL.read(depth_path) do ds
        gt = ArchGDAL.getgeotransform(ds)
        ((gt[1], gt[4] + ArchGDAL.height(ds) * gt[6],
          gt[1] + ArchGDAL.width(ds) * gt[2], gt[4]), ArchGDAL.getproj(ds))
    end
    codes, counts, wkbs, wkt = read_sections(census_path, bounds, layer)
    if wkt === nothing ||
       GDAL.osrissame(ArchGDAL.importWKT(wkt), ArchGDAL.importWKT(raster_wkt)) == 0
        throw(ArgumentError(
            "$census_path is not in the depth raster's CRS; reproject it " *
            "first, e.g. with ogr2ogr -t_srs"))
    end

    order = sort(eachindex(records); by=i -> records[i]["anchor"][1])
    xs = Float64[records[i]["anchor"][1] for i in order]
    ys = Float64[records[i]["anchor"][2] for i in order]
    free = trues(length(order))

    sections = Dict{String,Any}[]
    for i in sortperm(codes)
        polygons = parse_wkb_polygons(wkbs[i])
        west, east = extrema(p for rings in polygons for r in rings for p in @view r[:, 1])
        south, north = extrema(p for rings in polygons for r in rings for p in @view r[:, 2])
        members = Int[]
        for k in searchsortedfirst(xs, west):searchsortedlast(xs, east)
            # A building on a shared edge goes to the first section only.
            if free[k] && inside(polygons, xs[k], ys[k])
                free[k] = false
                push!(members, order[k])
            end
        end
        sort!(members)
        whole = west >= bounds[1] && south >= bounds[2] &&
                east <= bounds[3] && north <= bounds[4]
        push!(sections, section_record(codes[i], whole, counts[i], records[members]))
    end
    return sections, summarize_sections(sections, count(free))
end


function section_record(code, whole::Bool, census::NTuple{3,Int}, buildings)
    census_buildings, residents, residents_65 = census
    dwellings = affected_dwellings = damage = 0.0
    affected = mapped = 0
    for b in buildings
        # Roofs, ruins and building sites are not buildings to the census.
        mapped += b["class"] != "none"
        wet = b["flooded_pixels"] > 0
        affected += wet
        damage += b["damage_eur"]
        if b["dwelling"]
            dwellings += b["footprint_m2"]
            wet && (affected_dwellings += b["footprint_m2"])
        end
    end
    share = dwellings > 0 ? affected_dwellings / dwellings : 0.0
    return Dict{String,Any}(
        "section_id" => code,
        "whole" => whole,
        "buildings_census" => census_buildings,
        "buildings_osm" => mapped,
        "buildings_affected" => affected,
        "residents" => residents,
        "residents_65" => residents_65,
        "residents_affected" => residents * share,
        "residents_65_affected" => residents_65 * share,
        "damage_eur" => damage,
        "has_dwellings" => dwellings > 0,
    )
end


function summarize_sections(sections, outside::Integer)
    total(name, rows=sections; init=0) = sum((s[name] for s in rows); init)
    whole = [s for s in sections if s["whole"]]
    affected = [s for s in sections if s["buildings_affected"] > 0]
    return Dict{String,Any}(
        "sections" => length(sections),
        "sections_affected" => length(affected),
        "sections_affected_cut" => count(s -> !s["whole"], affected),
        "residents_affected" => total("residents_affected"; init=0.0),
        "residents_65_affected" => total("residents_65_affected"; init=0.0),
        "residents_unplaced" => total(
            "residents", [s for s in sections if !s["has_dwellings"]]),
        "buildings_outside" => outside,
        "whole_sections" => length(whole),
        "whole_buildings_census" => total("buildings_census", whole),
        "whole_buildings_osm" => total("buildings_osm", whole),
        "census_source" => CENSUS_SOURCE,
    )
end


"""
    save_section_table(sections, path)

Write one row per census section as CSV. Join it to the BGRI polygons on
`section_id` = `BGRI2021` to map it.
"""
function save_section_table(sections, path::AbstractString)
    open(path, "w") do io
        println(io, "section_id,whole,buildings_census,buildings_osm,",
                "buildings_affected,residents,residents_65,residents_affected_est,",
                "residents_65_affected_est,damage_eur_$PRICE_YEAR")
        for s in sections
            println(io, join((
                s["section_id"], Int(s["whole"]), s["buildings_census"],
                s["buildings_osm"], s["buildings_affected"], s["residents"],
                s["residents_65"], @sprintf("%.2f", s["residents_affected"]),
                @sprintf("%.2f", s["residents_65_affected"]),
                @sprintf("%.2f", s["damage_eur"])), ","))
        end
    end
    return path
end


"""
    print_section_summary(summary)

Print the affected residents and how complete the building map is.
"""
function print_section_summary(summary::Dict)
    println("CENSUS SECTIONS on the depth raster: ", summary["sections"],
            ", with affected buildings: ", summary["sections_affected"],
            " (", summary["sections_affected_cut"], " cut by the raster's edge)")
    @printf("  residents in affected dwellings (estimate): %.0f, aged 65 or more: %.0f\n",
            summary["residents_affected"], summary["residents_65_affected"])
    println("  residents of sections with no mapped dwelling, not counted: ",
            summary["residents_unplaced"])
    census, osm = summary["whole_buildings_census"], summary["whole_buildings_osm"]
    share = census > 0 ? @sprintf(" (%.0f%%)", 100 * osm / census) : ""
    println("  mapped buildings in the ", summary["whole_sections"],
            " whole sections: ", osm, " of ", census, " in the census", share)
    println("  buildings in no census section: ", summary["buildings_outside"])
end
