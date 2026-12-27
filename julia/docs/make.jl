# Build the Julia API manual into julia/docs/build. The Docs workflow publishes it
# under julia/ on the project's site, next to the pages MkDocs builds from website/.

using CoastalFlood
using Documenter

DocMeta.setdocmeta!(CoastalFlood, :DocTestSetup, :(using CoastalFlood); recursive=true)

makedocs(;
    modules=[CoastalFlood],
    authors="Nigel Randsley",
    sitename="CoastalFlood.jl",
    format=Documenter.HTML(;
        canonical="https://randsley.github.io/coastal-flood-modeling/julia",
        edit_link="main",
        prettyurls=get(ENV, "CI", "false") == "true",
    ),
    pages=["Home" => "index.md", "Regions" => "regions.md", "API" => "api.md"],
    # An exported name that the API page leaves out is an error.
    checkdocs=:exports,
)
