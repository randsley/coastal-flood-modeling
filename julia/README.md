# CoastalFlood (Julia)

Coastal flood extent and impact for Portugal from the DGT 50 cm LiDAR terrain. This is the Julia half of [coastal-flood-modeling](https://github.com/randsley/coastal-flood-modeling); the Python package in the same repository gives identical results.

Documentation: https://randsley.github.io/coastal-flood-modeling/

Install: `using Pkg; Pkg.add("CoastalFlood")` · from a checkout: `julia --project=julia -e 'using Pkg; Pkg.instantiate()'` · tests: `julia --project=julia -e 'using Pkg; Pkg.test()'`, from the repository root.

`assets/` holds copies of the Python package's page templates and municipality names; a test checks that they match.
