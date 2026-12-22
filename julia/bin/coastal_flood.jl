# Run a scenario file:
#   julia --project=julia julia/bin/coastal_flood.jl run --config scenarios/espinho.toml

using CoastalFlood

exit(CoastalFlood.main(ARGS))
