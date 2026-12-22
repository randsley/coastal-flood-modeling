# Coastal flood simulation for Portugal

Which land would the sea reach, how deep would the water be, and who would it affect? This software answers that for the Portuguese coast, from the 50 cm terrain survey of the Direção-Geral do Território (DGT). It follows the water from the sea, so low ground that the sea cannot reach stays dry, and it separates newly flooded land from water that is already there today.

[See the Espinho map](demo.md){ .md-button .md-button--primary }
[Install it](install.md){ .md-button }

## What it found

A tide of 3.8 m, a storm surge of 0.6 m and 1.13 m of sea-level rise, or water at 3.53 m above the Cascais 1938 datum, the zero of the terrain heights:

| Region | Newly flooded land |
|---|---|
| Espinho | 1.296 km² |
| Caminha to Aveiro | 93.747 km², of which 90.4 km² in Portugal |

These are upper bounds for this water level, because the water is assumed to stay at its peak. [Results](results.md) explains the figures and how firm they are, and [Reference levels](reference-levels.md) compares the level with published ones.

## Quick start

A scenario file describes a run, and Python and Julia both read it. They give identical results, which is checked on every change. With the [terrain data](install.md#data-setup) in place:

=== "Python"

    ```bash
    uv run coastal-flood run --config scenarios/espinho.toml
    ```

    [uv](https://docs.astral.sh/uv/) installs everything needed on first use.

=== "Julia"

    ```bash
    julia --project=julia -e 'using Pkg; Pkg.instantiate()'   # first time only
    julia --project=julia julia/bin/coastal_flood.jl run --config scenarios/espinho.toml
    ```

## Where to go next

- [Usage](usage.md): scenario files, and calling the functions yourself
- [Large regions](tiling.md): more than about 50 km of coast
- [How the flood is computed](method.md) and [who and what it affects](impact.md)
- [Output files](outputs.md) and [troubleshooting](troubleshooting.md)

This is independent research. It is not an official flood map or a forecast.
