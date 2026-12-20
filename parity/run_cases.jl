# Run the parity cases in Julia: run_cases.jl OUTPUT_DIR

using CoastalFlood

for case in readdir(joinpath(@__DIR__, "cases"); join=true)
    endswith(case, ".toml") || continue
    name = first(splitext(basename(case)))
    run_config(case; output=joinpath(ARGS[1], name))
end
