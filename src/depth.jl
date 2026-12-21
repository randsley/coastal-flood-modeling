# Flood depth over newly inundated land, and its hazard bands.
#
# Depth is a plain `Matrix{Float32}` with NaN where there is no depth, so the
# statistics, GeoTIFF and map functions accept depth from any source. The
# static estimate here can later be replaced by a time-dependent model without
# changing them.

"""
Upper limits of the hazard bands in metres. Each band includes its upper limit:
0–0.3 m, 0.3–1 m, 1–2 m, and more than 2 m.
"""
const DEPTH_BAND_EDGES_M = (0.3, 1.0, 2.0)

"Labels of the hazard bands, shallowest first."
const DEPTH_BAND_LABELS = ("0–0.3 m", "0.3–1 m", "1–2 m", "> 2 m")


"""
    static_depth(dem, flood_threshold, mask)

Static flood depth: the scenario water level minus the ground, in metres.

Only newly inundated land (`CLASS_NEW` in `mask`) gets a depth. Elsewhere the
result is NaN, including over baseline water: there the DGT survey measured the
water surface, not the bed, so a depth would be meaningless.

The sea is assumed to hold its peak level for as long as it takes to fill every
connected low area, so this is an upper bound on the real depth. The difference
is taken in double precision and then rounded to `Float32`, the same as in the
Python implementation.
"""
function static_depth(dem::AbstractMatrix{<:Real}, flood_threshold::Real,
                      mask::AbstractMatrix{UInt8})
    size(dem) == size(mask) ||
        throw(DimensionMismatch("dem $(size(dem)) and mask $(size(mask)) differ in size"))
    threshold = Float64(flood_threshold)
    depth = fill(NaN32, size(dem))
    @inbounds for i in eachindex(dem, mask, depth)
        if mask[i] == CLASS_NEW
            depth[i] = Float32(threshold - Float64(dem[i]))
        end
    end
    return depth
end


"""
    depth_band(depth_m)

Hazard band of a depth: 1 for 0–0.3 m, 2, 3, and 4 for more than 2 m. The
depth is compared in double precision, so a `Float32` depth that rounds to a
band limit is placed the same way in both implementations.
"""
depth_band(depth_m::Real) = 1 + count(<(Float64(depth_m)), DEPTH_BAND_EDGES_M)


"""
    depth_statistics(depth, geotransform, bounds)

Depth figures for newly inundated land, as a `Dict` with the same keys the
Python implementation uses: `depth_max_m` and `depth_mean_m` (0.0 when nothing
floods), and per band, in the order of [`DEPTH_BAND_LABELS`](@ref),
`depth_band_pixels` and `depth_band_km2`. NaN means no depth.
"""
function depth_statistics(depth::AbstractMatrix{<:AbstractFloat},
                          geotransform::Vector{Float64}, bounds::Tuple)
    center_lat = (bounds[2] + bounds[4]) / 2
    _, _, pixel_area_m2 = pixel_dimensions_m(geotransform, center_lat)

    band_pixels = zeros(Int, length(DEPTH_BAND_LABELS))
    total = 0.0
    largest = 0.0
    for d in depth
        isnan(d) && continue
        band_pixels[depth_band(d)] += 1
        total += Float64(d)
        largest = max(largest, Float64(d))
    end
    n = sum(band_pixels)

    return Dict{String,Any}(
        "depth_max_m" => largest,
        "depth_mean_m" => n == 0 ? 0.0 : total / n,
        "depth_band_pixels" => band_pixels,
        "depth_band_km2" => band_pixels .* pixel_area_m2 ./ 1_000_000,
    )
end


"""
    print_depth_summary(metadata; indent="")

Print the depth figures of newly inundated land.
"""
function print_depth_summary(metadata::Dict; indent::String="")
    @printf("%sDEPTH over newly inundated land (static, an upper bound): mean %.2f m, max %.2f m\n",
            indent, metadata["depth_mean_m"], metadata["depth_max_m"])
    for (label, km2) in zip(DEPTH_BAND_LABELS, metadata["depth_band_km2"])
        @printf("%s  %8s: %.3f km²\n", indent, label, km2)
    end
end
