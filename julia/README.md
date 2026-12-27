# CoastalFlood (Julia)

[![Coverage](https://codecov.io/gh/randsley/coastal-flood-modeling/branch/main/graph/badge.svg)](https://codecov.io/gh/randsley/coastal-flood-modeling)

Coastal flood extent and impact from high-resolution terrain, set up for Portugal (DGT 50 cm LiDAR) and configurable for other countries with a region file. This is the Julia half of [coastal-flood-modeling](https://github.com/randsley/coastal-flood-modeling); the Python package in the same repository gives identical results.

API manual: https://randsley.github.io/coastal-flood-modeling/julia/ · method, data and results: https://randsley.github.io/coastal-flood-modeling/

Install: `using Pkg; Pkg.add("CoastalFlood")` · from a checkout: `julia --project=julia -e 'using Pkg; Pkg.instantiate()'` · tests: `julia --project=julia -e 'using Pkg; Pkg.test()'`, from the repository root.

`assets/` holds copies of the Python package's page templates and Portugal's region file and municipality names; a test checks that they match.
