module CoastalFloodMakieExt

using CoastalFlood
using Makie

function CoastalFlood.plot_results(mask::AbstractMatrix{UInt8},
                                   geotransform::Vector{Float64};
                                   title::String="Flood extent")
    nx, ny = size(mask)
    # Pixel edges, so that the cells cover exactly their ground.
    lons = [geotransform[1] + i * geotransform[2] for i in 0:nx]
    lats = [geotransform[4] + j * geotransform[6] for j in 0:ny]

    fig = Figure(size=(1000, 700))
    # A degree of longitude is shorter than one of latitude.
    ax = Axis(fig[1, 1]; title, xlabel="Longitude (°)", ylabel="Latitude (°)")
    colsize!(fig.layout, 1,
             Aspect(1, abs(lons[end] - lons[1]) * cosd((lats[1] + lats[end]) / 2) /
                       abs(lats[end] - lats[1])))
    colours = [:white, :firebrick3, :dodgerblue3]
    heatmap!(ax, lons, reverse(lats), Float32.(reverse(mask; dims=2));
             colormap=cgrad(colours, 3; categorical=true), colorrange=(-0.5, 2.5))
    Legend(fig[1, 2], [PolyElement(color=c, strokewidth=1) for c in colours],
           ["Dry land", "Newly inundated", "Baseline water"])
    return fig
end

end
