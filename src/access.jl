# Who is cut off when roads flood, and which critical sites keep working.
#
# The same rules as python/coastal_flood/access.py. Emergency vehicles start
# from fire and ambulance stations. Each building and site takes the road vertex
# nearest to it, and its access is the shortest route there from any station: on
# dry roads, and again without the stations and the stretches of road that the
# flood closes.
#
# `coastal-flood build-network` (Python) extracts the roads and sites from
# OpenStreetMap once, so that both implementations work on the same graph.

const OSM_SOURCE = "OpenStreetMap contributors (ODbL)"

"""
Deepest water each vehicle can drive through, in metres: the limits in still
water for a small passenger car and a large 4WD in Smith, Modra, Tucker and Cox
(2017), WRL Technical Report 2017/07, Table ES-1.
"""
const VEHICLE_DEPTH_M = (emergency=0.5, car=0.3)
const VEHICLES = ("emergency", "car")

"A route this much longer than on dry roads is a long detour, in metres."
const DETOUR_M = 2000.0

"Farthest a building or site may be from a road, in metres."
const MAX_SNAP_M = 250.0

"Categories of site that emergency vehicles start from."
const BASES = ("fire_station", "ambulance_station")

const SITE_CATEGORIES = ("school", "kindergarten", "hospital", "health_centre",
                         "care_home", BASES...)

"`unknown`: no road within `MAX_SNAP_M`, or no route even on dry roads."
const ACCESS_CLASSES = ("reachable", "detour", "cut_off", "unknown")

const SITE_STATUSES = ("operational", "cut_off", "flooded", "unknown")

const ROWS_PER_READ = 2048


"""
Road vertices (`x`, `y` in the layer's CRS, sorted) and the steps between them:
start and end vertex, direction, whether off the ground, length in metres.
"""
struct RoadGraph
    x::Vector{Float64}
    y::Vector{Float64}
    from::Vector{Int}
    to::Vector{Int}
    oneway::Vector{Int}
    off_ground::Vector{Bool}
    length_m::Vector{Float64}
end

function RoadGraph(lines::Vector{Matrix{Float64}}, oneway, off_ground)
    points = sort!(unique!([(l[i, 1], l[i, 2]) for l in lines for i in axes(l, 1)]))
    index = Dict(p => i for (i, p) in enumerate(points))
    from, to, direction, off, length_m = Int[], Int[], Int[], Bool[], Float64[]
    for (line, d, o) in zip(lines, oneway, off_ground), i in 1:size(line, 1) - 1
        x0, y0, x1, y1 = line[i, 1], line[i, 2], line[i + 1, 1], line[i + 1, 2]
        push!(from, index[(x0, y0)])
        push!(to, index[(x1, y1)])
        push!(direction, d)
        push!(off, o != 0)
        dx = (x1 - x0) * METERS_PER_DEG_LAT * cos(deg2rad((y0 + y1) / 2))
        dy = (y1 - y0) * METERS_PER_DEG_LAT
        push!(length_m, sqrt(dx * dx + dy * dy))
    end
    return RoadGraph(first.(points), last.(points), from, to, direction, off, length_m)
end


# The steps leaving each vertex, as (offsets, steps): those of vertex v are
# steps[offsets[v]:offsets[v+1]-1], negative where taken from end to start.
function adjacency(g::RoadGraph, usable; directed::Bool=true)
    offsets = zeros(Int, length(g.x) + 1)
    forward(i) = usable[i] && (!directed || g.oneway[i] >= 0)
    backward(i) = usable[i] && (!directed || g.oneway[i] <= 0)
    for i in eachindex(g.from)
        forward(i) && (offsets[g.from[i] + 1] += 1)
        backward(i) && (offsets[g.to[i] + 1] += 1)
    end
    offsets[1] = 1
    cumsum!(offsets, offsets)
    next = copy(offsets)
    steps = Vector{Int}(undef, offsets[end] - 1)
    for i in eachindex(g.from)
        if forward(i)
            steps[next[g.from[i]]] = i
            next[g.from[i]] += 1
        end
        if backward(i)
            steps[next[g.to[i]]] = -i
            next[g.to[i]] += 1
        end
    end
    return offsets, steps
end


# Mask of the vertices in the largest connected part of the network; of equal
# parts, the one with the first vertex.
function main_part(g::RoadGraph)
    offsets, steps = adjacency(g, trues(length(g.from)); directed=false)
    label = zeros(Int, length(g.x))
    sizes = Int[]
    stack = Int[]
    for s in eachindex(label)
        label[s] == 0 || continue
        push!(sizes, 0)
        label[s] = length(sizes)
        push!(stack, s)
        while !isempty(stack)
            v = pop!(stack)
            sizes[end] += 1
            for k in offsets[v]:offsets[v + 1] - 1
                w = steps[k] > 0 ? g.to[steps[k]] : g.from[-steps[k]]
                label[w] == 0 || continue
                label[w] = length(sizes)
                push!(stack, w)
            end
        end
    end
    return label .== argmax(sizes)
end


# A binary min-heap of (distance, vertex) pairs.
function heap_push!(heap::Vector{Tuple{Float64,Int}}, item::Tuple{Float64,Int})
    push!(heap, item)
    i = length(heap)
    while i > 1 && item < heap[i ÷ 2]
        heap[i] = heap[i ÷ 2]
        i ÷= 2
    end
    heap[i] = item
    return heap
end

function heap_pop!(heap::Vector{Tuple{Float64,Int}})
    top, item = heap[1], pop!(heap)
    n = length(heap)
    n == 0 && return top
    i = 1
    while 2i <= n
        child = 2i < n && heap[2i + 1] < heap[2i] ? 2i + 1 : 2i
        item <= heap[child] && break
        heap[i] = heap[child]
        i = child
    end
    heap[i] = item
    return top
end


# Shortest distance from any of `sources` to every vertex, Inf if there is no
# route (Dijkstra's algorithm).
function distances(g::RoadGraph, sources, usable)
    offsets, steps = adjacency(g, usable)
    distance = fill(Inf, length(g.x))
    heap = Tuple{Float64,Int}[]
    for s in sources
        distance[s] = 0.0
        heap_push!(heap, (0.0, s))
    end
    while !isempty(heap)
        d, v = heap_pop!(heap)
        d > distance[v] && continue
        for k in offsets[v]:offsets[v + 1] - 1
            i = abs(steps[k])
            w = steps[k] > 0 ? g.to[i] : g.from[i]
            through = d + g.length_m[i]
            if through < distance[w]
                distance[w] = through
                heap_push!(heap, (through, w))
            end
        end
    end
    return distance
end


# The vertex of mask `among` nearest to each point; 0 if none is near. The
# vertices are sorted into square cells of side MAX_SNAP_M.
function nearest_vertices(g::RoadGraph, xs, ys, among)
    # One scale for all, that of the middle of the network.
    south, north = extrema(g.y)
    scale = METERS_PER_DEG_LAT * cos(deg2rad((south + north) / 2))
    cell(x, y) = (floor(Int, x / MAX_SNAP_M), floor(Int, y / MAX_SNAP_M))
    cells = Dict{Tuple{Int,Int},Vector{Int}}()
    px, py = g.x .* scale, g.y .* METERS_PER_DEG_LAT
    for v in eachindex(px)
        among[v] && push!(get!(Vector{Int}, cells, cell(px[v], py[v])), v)
    end
    return map(xs, ys) do lon, lat
        x, y = lon * scale, lat * METERS_PER_DEG_LAT
        best, found = MAX_SNAP_M^2, 0
        cx, cy = cell(x, y)
        for i in cx - 1:cx + 1, j in cy - 1:cy + 1
            for v in get(cells, (i, j), Int[])
                d = (px[v] - x)^2 + (py[v] - y)^2
                if d < best || (d == best && v < found)
                    best, found = d, v
                end
            end
        end
        found
    end
end


# Vertices of a 2D WKB LineString, n×2.
function parse_wkb_line(wkb::Vector{UInt8})
    order = wkb[1] == 0x01 ? ltoh : ntoh
    kind, n = order.(reinterpret(UInt32, wkb[2:9]))
    kind % 1000 == 2 || throw(ArgumentError("roads must be lines; found WKB type $kind"))
    return permutedims(reshape(order.(reinterpret(Float64, wkb[10:9 + 16n])), 2, Int(n)))
end


layer_names(ds) = [ArchGDAL.getname(ArchGDAL.getlayer(ds, i))
                   for i in 0:ArchGDAL.nlayer(ds) - 1]

field_names(layer) = (defn = ArchGDAL.layerdefn(layer);
    [ArchGDAL.getname(ArchGDAL.getfielddefn(defn, i)) for i in 0:ArchGDAL.nfield(defn) - 1])


# The "roads" layer (or the first) of a file by `coastal-flood build-network`.
function read_network(path::AbstractString, raster_ref)
    lines, oneway, off_ground = Matrix{Float64}[], Int[], Int[]
    ArchGDAL.read(path) do ds
        layer = "roads" in layer_names(ds) ? ArchGDAL.getlayer(ds, "roads") :
                ArchGDAL.getlayer(ds, 0)
        absent = setdiff(("off_ground", "oneway"), field_names(layer))
        isempty(absent) || throw(ArgumentError(
            "$path is not a road network by `coastal-flood build-network`: " *
            "no field " * join(absent, ", ")))
        ref = ArchGDAL.getspatialref(layer)
        if Ptr{Cvoid}(ref.ptr) == C_NULL ||
           GDAL.osrissame(ArchGDAL.importWKT(ArchGDAL.toWKT(ref)), raster_ref) == 0
            throw(ArgumentError("$path is not in the depth raster's CRS"))
        end
        for feature in layer
            geom = ArchGDAL.getgeom(feature)
            ArchGDAL.flattento2d!(geom)
            push!(lines, parse_wkb_line(ArchGDAL.toWKB(geom)))
            push!(oneway, ArchGDAL.getfield(feature, "oneway"))
            push!(off_ground, ArchGDAL.getfield(feature, "off_ground"))
        end
    end
    isempty(lines) && throw(ArgumentError("$path has no roads"))
    return RoadGraph(lines, oneway, off_ground)
end


# Critical sites: the "sites" layer of a file by `coastal-flood build-network`,
# or a CSV with the columns name, category, lon and lat, and optionally site_id
# (by default the row number).
function read_sites(path::AbstractString)
    number(v) = v isa AbstractString ? parse(Float64, v) : Float64(v)
    text(v) = v === nothing || v === missing ? "" : string(v)
    ArchGDAL.read(path) do ds
        layer = "sites" in layer_names(ds) ? ArchGDAL.getlayer(ds, "sites") :
                ArchGDAL.getlayer(ds, 0)
        names = field_names(layer)
        absent = [n for n in ("name", "category", "lon", "lat") if !(n in names)]
        isempty(absent) || throw(ArgumentError("$path: no column " * join(absent, ", ")))
        sites = Dict{String,Any}[]
        for (i, feature) in enumerate(layer)
            category = text(ArchGDAL.getfield(feature, "category"))
            category in SITE_CATEGORIES || throw(ArgumentError(
                "$path: unknown category \"$category\"; use one of " *
                join(SITE_CATEGORIES, ", ")))
            push!(sites, Dict{String,Any}(
                "site_id" => "site_id" in names ?
                             text(ArchGDAL.getfield(feature, "site_id")) : string(i),
                "category" => category,
                "name" => text(ArchGDAL.getfield(feature, "name")),
                "lon" => number(ArchGDAL.getfield(feature, "lon")),
                "lat" => number(ArchGDAL.getfield(feature, "lat"))))
        end
        sites
    end
end


# Greatest depth along each step, sampled at least once per pixel; 0 where dry,
# outside the raster, and on bridges and in tunnels.
function road_depths(g::RoadGraph, ds)
    gt = ArchGDAL.getgeotransform(ds)
    width, height = ArchGDAL.width(ds), ArchGDAL.height(ds)
    band = ArchGDAL.getband(ds, 1)
    # Per strip of rows, the (step, column, row) samples in it.
    strips = [Tuple{Int,Int,Int}[] for _ in 1:cld(height, ROWS_PER_READ)]
    for i in eachindex(g.from)
        g.off_ground[i] && continue
        c0, r0 = (g.x[g.from[i]] - gt[1]) / gt[2], (g.y[g.from[i]] - gt[4]) / gt[6]
        c1, r1 = (g.x[g.to[i]] - gt[1]) / gt[2], (g.y[g.to[i]] - gt[4]) / gt[6]
        (max(c0, c1) >= 0 && min(c0, c1) < width &&
         max(r0, r1) >= 0 && min(r0, r1) < height) || continue
        n = max(ceil(Int, max(abs(c1 - c0), abs(r1 - r0))), 1)
        for k in 0:n
            col = floor(Int, c0 + (c1 - c0) * (k / n))
            row = floor(Int, r0 + (r1 - r0) * (k / n))
            0 <= col < width && 0 <= row < height &&
                push!(strips[row ÷ ROWS_PER_READ + 1], (i, col, row))
        end
    end
    depth = zeros(length(g.from))
    for (s, samples) in enumerate(strips)
        isempty(samples) && continue
        top = (s - 1) * ROWS_PER_READ
        left, right = extrema(p[2] for p in samples)
        pixels = ArchGDAL.read(band, left, top, right - left + 1,
                               min(ROWS_PER_READ, height - top))
        update_depths!(depth, samples, pixels, left, top)
    end
    return depth
end

function update_depths!(depth, samples, pixels, left, top)
    for (i, col, row) in samples
        value = Float64(pixels[col - left + 1, row - top + 1])
        isnan(value) || (depth[i] = max(depth[i], value))
    end
    return depth
end


# Depth at each site: the greatest in the building it stands in, or failing that
# the depth at the point.
function site_depths(sites, records, ds)
    gt = ArchGDAL.getgeotransform(ds)
    width, height = ArchGDAL.width(ds), ArchGDAL.height(ds)
    band = ArchGDAL.getband(ds, 1)
    xs, ys = Float64[s["lon"] for s in sites], Float64[s["lat"] for s in sites]
    depths = map(xs, ys) do x, y
        col, row = floor(Int, (x - gt[1]) / gt[2]), floor(Int, (y - gt[4]) / gt[6])
        0 <= col < width && 0 <= row < height || return 0.0
        value = Float64(ArchGDAL.read(band, col, row, 1, 1)[1])
        isnan(value) ? 0.0 : value
    end
    # Only buildings close to a site can contain it: 0.005 degrees, 400 m or more.
    ax = Float64[r["anchor"][1] for r in records]
    ay = Float64[r["anchor"][2] for r in records]
    close = falses(length(records))
    for (x, y) in zip(xs, ys)
        close .|= (abs.(ax .- x) .< 0.005) .& (abs.(ay .- y) .< 0.005)
    end
    near = findall(close)
    shapes = Vector{Vector{Matrix{Float64}}}[parse_wkb_polygons(records[i]["wkb"])
                                             for i in near]
    for (i, found) in zip(near, locate(xs, ys, shapes))
        depths[found] .= records[i]["depth_max_m"]
    end
    return depths
end


# One of ACCESS_CLASSES, from the route lengths without and with the flood.
function access_class(dry_m::Float64, flooded_m::Float64, detour_m::Float64)
    isfinite(dry_m) || return "unknown"
    isfinite(flooded_m) || return "cut_off"
    return flooded_m - dry_m > detour_m ? "detour" : "reachable"
end


"""
    assess_access(records, depth_path, network_path; sites_path=nothing,
                  sections=nothing, emergency_depth=0.5, car_depth=0.3,
                  detour_m=2000.0)

Access from the fire and ambulance stations to every building, critical site and
census section. `records` must hold every building, dry ones included: those of
`assess_buildings(...; include_dry=true)`. `network_path` is a file written by
`coastal-flood build-network` (Python), `sites_path` a CSV of sites to use
instead of the ones in it (columns name, category, lon, lat), and `sections`
those of [`assess_sections`](@ref), for the residents. `emergency_depth` and
`car_depth` are the deepest water each vehicle can drive through, and a route
more than `detour_m` longer than on dry roads is a detour.

Returns a `Dict` with the same keys as in Python: `"buildings"`, `"sites"`,
`"sections"`, `"roads"` and `"summary"`.
"""
function assess_access(records, depth_path::AbstractString,
                       network_path::AbstractString; sites_path=nothing,
                       sections=nothing, emergency_depth::Real=VEHICLE_DEPTH_M.emergency,
                       car_depth::Real=VEHICLE_DEPTH_M.car, detour_m::Real=DETOUR_M)
    limits = Dict("emergency" => Float64(emergency_depth), "car" => Float64(car_depth))
    detour = Float64(detour_m)
    graph, sites, depth, at_site, bounds = ArchGDAL.read(depth_path) do ds
        ref = ArchGDAL.importWKT(ArchGDAL.getproj(ds))
        GDAL.osrisgeographic(ref) != 0 ||
            throw(ArgumentError("the access analysis needs a raster in EPSG:4326"))
        gt = ArchGDAL.getgeotransform(ds)
        g = read_network(network_path, ref)
        s = read_sites(something(sites_path, network_path))
        (g, s, road_depths(g, ds), site_depths(s, records, ds),
         (gt[1], gt[4] + ArchGDAL.height(ds) * gt[6],
          gt[1] + ArchGDAL.width(ds) * gt[2], gt[4]))
    end

    main = main_part(graph)
    site_vertex = nearest_vertices(graph, Float64[s["lon"] for s in sites],
                                   Float64[s["lat"] for s in sites], main)
    base = Bool[s["category"] in BASES for s in sites]
    any(base .& (site_vertex .> 0)) ||
        throw(ArgumentError("no fire or ambulance station on the road network"))
    working = base .& (at_site .== 0)
    routes = Dict("dry" => distances(graph, site_vertex[base .& (site_vertex .> 0)],
                                     trues(length(depth))))
    for vehicle in VEHICLES
        routes[vehicle] = distances(graph, site_vertex[working .& (site_vertex .> 0)],
                                    depth .<= limits[vehicle])
    end

    function access(vertex)
        lengths = Dict(name => vertex > 0 ? route[vertex] : Inf for (name, route) in routes)
        row = Dict{String,Any}("distance_$(name)_m" => d for (name, d) in lengths)
        for vehicle in VEHICLES
            row["access_$vehicle"] = access_class(lengths["dry"], lengths[vehicle], detour)
        end
        return row
    end

    buildings = Dict{String,Any}[access(v) for v in nearest_vertices(
        graph, Float64[r["anchor"][1] for r in records],
        Float64[r["anchor"][2] for r in records], main)]

    site_rows = Dict{String,Any}[]
    for (site, vertex, d) in zip(sites, site_vertex, at_site)
        bounds[1] <= site["lon"] < bounds[3] && bounds[2] < site["lat"] <= bounds[4] ||
            continue
        row = merge(site, Dict{String,Any}("depth_m" => d), access(vertex))
        found = row["access_emergency"]
        row["status"] = d > 0 ? "flooded" :
                        found in ("cut_off", "unknown") ? found : "operational"
        push!(site_rows, row)
    end

    section_rows = Dict{String,Any}[section_access(s, records, buildings)
                                    for s in something(sections, ())]
    wet = findall(>(0), depth)
    shallow = limits["emergency"] <= limits["car"] ? "emergency" : "car"
    roads = [Dict{String,Any}(
        "line" => [(graph.x[v], graph.y[v]) for v in (graph.from[i], graph.to[i])],
        "depth_m" => depth[i],
        "length_m" => graph.length_m[i],
        "closed_to" => depth[i] > maximum(values(limits)) ? "all" :
                       depth[i] <= minimum(values(limits)) ? "none" : shallow)
             for i in wet]

    summary = Dict{String,Any}(
        "road_km" => sum(graph.length_m) / 1000,
        "road_km_flooded" => sum(graph.length_m[wet]) / 1000,
        "bases" => count(base),
        "bases_flooded" => count(base .& .!working),
        "sites" => Dict(c => Dict(s => count(r -> r["category"] == c && r["status"] == s,
                                             site_rows) for s in SITE_STATUSES)
                        for c in SITE_CATEGORIES),
        "depth_limits_m" => limits,
        "detour_m" => detour,
        "osm_source" => OSM_SOURCE,
    )
    for vehicle in VEHICLES
        summary["road_km_closed_$vehicle"] =
            sum(graph.length_m[depth .> limits[vehicle]]) / 1000
        summary["buildings_$vehicle"] = Dict(
            c => count(b -> b["access_$vehicle"] == c, buildings) for c in ACCESS_CLASSES)
        for name in ("residents_cut_off", "residents_65_cut_off",
                     "residents_cut_off_dry", "residents_detour")
            summary["$(name)_$vehicle"] =
                sum(s["$(name)_$vehicle"] for s in section_rows; init=0.0)
        end
    end
    return Dict{String,Any}("buildings" => buildings, "sites" => site_rows,
                            "sections" => section_rows, "roads" => roads,
                            "summary" => summary)
end


# Residents of a census section by access, shared among its dwellings by
# footprint area as in `assess_sections`, and the access of the section by
# emergency vehicles: "partly_cut_off" if some of its buildings are cut off.
function section_access(section, records, buildings)
    members = section["members"]
    row = Dict{String,Any}("section_id" => section["section_id"],
                           "buildings" => length(members))
    homes = [i for i in members if records[i]["dwelling"]]
    dwellings = 0.0
    for i in homes
        dwellings += records[i]["footprint_m2"]
    end
    for vehicle in VEHICLES
        cut = cut_dry = detour = 0.0
        for i in homes
            area, found = records[i]["footprint_m2"], buildings[i]["access_$vehicle"]
            if found == "cut_off"
                cut += area
                records[i]["flooded_pixels"] == 0 && (cut_dry += area)
            elseif found == "detour"
                detour += area
            end
        end
        if dwellings > 0
            cut, cut_dry, detour = cut / dwellings, cut_dry / dwellings, detour / dwellings
        end
        row["buildings_cut_off_$vehicle"] =
            count(i -> buildings[i]["access_$vehicle"] == "cut_off", members)
        row["residents_cut_off_$vehicle"] = section["residents"] * cut
        row["residents_65_cut_off_$vehicle"] = section["residents_65"] * cut
        row["residents_cut_off_dry_$vehicle"] = section["residents"] * cut_dry
        row["residents_detour_$vehicle"] = section["residents"] * detour
    end
    seen = setdiff(Set(buildings[i]["access_emergency"] for i in members), ["unknown"])
    row["access"] = isempty(seen) ? "unknown" :
                    seen == Set(["cut_off"]) ? "cut_off" :
                    "cut_off" in seen ? "partly_cut_off" :
                    "detour" in seen ? "detour" : "reachable"
    return row
end


const BUILDING_ACCESS_FIELDS = (
    "building_id", "class", "flooded", "access_emergency", "access_car",
    "distance_dry_m", "distance_emergency_m", "distance_car_m")

"Metadata recording the basis of the analysis, written with the layers."
access_tags(summary) = Dict(
    "SOURCE" => OSM_SOURCE,
    "EMERGENCY_DEPTH_LIMIT_M" => @sprintf("%.2f", summary["depth_limits_m"]["emergency"]),
    "CAR_DEPTH_LIMIT_M" => @sprintf("%.2f", summary["depth_limits_m"]["car"]),
    "DETOUR_M" => @sprintf("%.0f", summary["detour_m"]))


"""
    save_access_gpkg(result, records, wkt, path)

Write what the flood changes to a GeoPackage: layer `buildings`, those that a
vehicle reaches only by a detour or not at all, and layer `roads`, the flooded
stretches, with `depth_m`, `length_m` and `closed_to` (all, car or none).
"""
function save_access_gpkg(result::Dict, records, wkt::AbstractString, path::AbstractString)
    isfile(path) && rm(path)
    rows = [merge(b, Dict{String,Any}(
                "building_id" => r["building_id"], "class" => r["class"],
                "flooded" => Int32(r["flooded_pixels"] > 0), "wkb" => r["wkb"]))
            for (r, b) in zip(records, result["buildings"])
            if any(b["access_$v"] in ("detour", "cut_off") for v in VEHICLES)]

    ArchGDAL.create(path; driver=ArchGDAL.getdriver("GPKG")) do ds
        function write_layer(name, items, geometry, fields, kind)
            layer = ArchGDAL.createlayer(; name, dataset=ds, geom=kind,
                                         spatialref=ArchGDAL.importWKT(wkt))
            for field in fields
                ArchGDAL.addfielddefn!(layer, field,
                    endswith(field, "_m") ? ArchGDAL.OFTReal :
                    field == "flooded" ? ArchGDAL.OFTInteger : ArchGDAL.OFTString)
            end
            for (key, value) in access_tags(result["summary"])
                GDAL.gdalsetmetadataitem(Ptr{Cvoid}(layer.ptr), key, value, C_NULL)
            end
            # One transaction: SQLite would otherwise sync the file per feature.
            GDAL.ogr_l_starttransaction(layer)
            for item in items
                ArchGDAL.addfeature(layer) do feature
                    for (i, field) in enumerate(fields)
                        value = item[field]
                        # No route: leave the distance NULL.
                        value isa Float64 && !isfinite(value) && continue
                        ArchGDAL.setfield!(feature, i - 1, value)
                    end
                    ArchGDAL.setgeom!(feature, geometry(item))
                end
            end
            GDAL.ogr_l_committransaction(layer)
        end
        write_layer("buildings", rows,
                    r -> ArchGDAL.forceto(ArchGDAL.fromWKB(r["wkb"]), ArchGDAL.wkbMultiPolygon),
                    BUILDING_ACCESS_FIELDS, ArchGDAL.wkbMultiPolygon)
        write_layer("roads", result["roads"], r -> ArchGDAL.createlinestring(r["line"]),
                    ("depth_m", "length_m", "closed_to"), ArchGDAL.wkbLineString)
    end
    return path
end


function write_rows(path, names, rows)
    text(v::AbstractFloat) = isfinite(v) ? @sprintf("%.2f", v) : ""
    text(v) = string(v)
    # Quoted as Python's csv module does.
    text(v::AbstractString) =
        any(in(v), (',', '"', '\n', '\r')) ? "\"" * replace(v, "\"" => "\"\"") * "\"" : v
    open(path, "w") do io
        println(io, join(names, ","))
        for row in rows
            println(io, join((text(row[name]) for name in names), ","))
        end
    end
    return path
end


const SITE_FIELDS = ("site_id", "category", "status", "access_emergency", "access_car",
                     "depth_m", "distance_dry_m", "distance_emergency_m",
                     "distance_car_m", "lon", "lat", "name")

"""
    save_site_table(sites, path)

Write one row per critical site as CSV. No distance means no route.
"""
save_site_table(sites, path::AbstractString) = write_rows(path, SITE_FIELDS, [
    merge(s, Dict{String,Any}("lon" => @sprintf("%.6f", s["lon"]),
                              "lat" => @sprintf("%.6f", s["lat"]))) for s in sites])


const SECTION_ACCESS_FIELDS = ("section_id", "access", "buildings",
    ("$(name)_$vehicle" for vehicle in VEHICLES
     for name in ("buildings_cut_off", "residents_cut_off", "residents_65_cut_off",
                  "residents_cut_off_dry", "residents_detour"))...)

"""
    save_section_access_table(sections, path)

Write one row per census section as CSV; the residents are estimates.
"""
save_section_access_table(sections, path::AbstractString) =
    write_rows(path, SECTION_ACCESS_FIELDS, sections)


"""
    print_access_summary(summary)

Print the roads closed, the residents cut off and the status of the sites.
"""
function print_access_summary(summary::Dict)
    @printf("ROADS: %.0f km in the network, %.1f km flooded; closed to cars %.1f km, to emergency vehicles %.1f km\n",
            summary["road_km"], summary["road_km_flooded"],
            summary["road_km_closed_car"], summary["road_km_closed_emergency"])
    println("  fire and ambulance stations: ", summary["bases"],
            ", flooded: ", summary["bases_flooded"])
    for vehicle in VEHICLES
        found = summary["buildings_$vehicle"]
        println("  by ", vehicle, ": buildings cut off ", found["cut_off"],
                ", long detour ", found["detour"], ", unknown ", found["unknown"],
                @sprintf("; residents cut off (estimate) %.0f, aged 65 or more %.0f, in dry homes %.0f",
                         summary["residents_cut_off_$vehicle"],
                         summary["residents_65_cut_off_$vehicle"],
                         summary["residents_cut_off_dry_$vehicle"]))
    end
    for category in SITE_CATEGORIES
        row = summary["sites"][category]
        println("  ", lpad(category, 17), ": ",
                join(["$(row[s]) $s" for s in SITE_STATUSES], ", "))
    end
end
