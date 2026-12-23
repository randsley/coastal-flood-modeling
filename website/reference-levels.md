# Reference levels

Published water levels for the north and centre of the Portuguese coast, to choose a scenario's levels from and to compare a scenario with. Heights are in metres. "The datum" is Cascais 1938, the zero of DGT's terrain heights. Hydrographic Zero (ZH), the zero of tide tables, is 2.00 m below it on most of the coast [2].

The datum is the mean sea level of 1938, not today's: see [Method](method.md#vertical-datum).

## Today

| Quantity | Value | Source |
|---|---|---|
| Mean sea level in 2000 | 0.13 above the datum | [1], Fig. 8 |
| Mean sea level in 2024, Cascais | 0.233 above the datum, the highest yearly mean on record | [3] |
| Allowance to add to Leixões tide predictions for the rise in mean sea level | about 0.1 | [4] |
| Highest astronomical tide, Leixões | 3.95 ZH (1.95 above the datum) | [4], Table 1 |
| Storm surge, Viana do Castelo | 0.75 (50-year), 0.81 (100-year) | [2], Table 1 |
| Storm surge, Cascais | 0.62 (50-year), 0.66 (100-year) | [2], Table 1 |

- The surges come from a Gumbel fit to yearly maxima: 1978–2008 at Viana do Castelo and 1959–2018 at Cascais. Leixões had too little data, so [2] uses Viana do Castelo for the whole north.
- The highest tide at Leixões comes from tide predictions for 1979–2006. A port document gives a lower highest tide at Aveiro; one tide for the whole coast is a simplification.
- The 2024 level was a record year, so it is a high estimate of "today".

## Projected mean sea level

Mean sea level only: no tide, surge or waves. **The published values start from different zeros; convert them before comparing or using them.**

| Projection | Around 2050 | Around 2100 | Counted from | Source |
|---|---|---|---|---|
| IPCC AR6, SSP2-4.5 | 0.27 | 0.52 | 1995–2014 | [5], Table 2 |
| IPCC AR6, SSP5-8.5 | 0.30 | 0.67 | 1995–2014 | [5], Table 2 |
| Extrapolated from the Cascais tide gauge | | 1.14 | the datum | [1] |

The AR6 values are averages for 2046–2065 and 2081–2100. A later paper by the authors of [1] gives 1.15 for the same extrapolation [6].

Converted (our calculation, not published values):

| Projection | Above the datum, 2100 | Still to come after 2024, 2100 |
|---|---|---|
| IPCC AR6, SSP2-4.5 | 0.65 | 0.4 |
| IPCC AR6, SSP5-8.5 | 0.80 | 0.6 |
| Extrapolated from Cascais | 1.14 | 0.9 |

- "Above the datum" adds 0.13 to the AR6 values for the rise to 2000. This is approximate, since AR6 counts from 1995–2014. The value from [1] already includes it: do not add it again.
- "Still to come" subtracts the 2024 level, 0.233. Because 2024 was a record year, this understates the rise slightly.
- Use the "above the datum" column for `slr`, with `baseline.slr = 0.233`, so that both are counted from the same zero.
- The extrapolation from Cascais is at the high end of the central estimates for 2100.
- The national adaptation roadmap gives 0.65 (RCP4.5) and 0.84 (RCP8.5) by 2100 near Costa Nova [7]. The period these are counted from is not stated where we read them, so they are not converted here.

## Extreme total water levels

Mean sea level + tide + storm surge, **without waves**, above the datum, from [8], Table 4. Add 2.00 for ZH.

| Site | Period | 4-year | 25-year | 100-year |
|---|---|---|---|---|
| Viana do Castelo | 1971–2000 | 2.15 | 2.55 | 2.95 |
| | 2041–2070, RCP4.5 | 2.60 | 2.95 | 3.25 |
| | 2041–2070, RCP8.5 | 2.63 | 2.95 | 3.25 |
| | 2071–2100, RCP4.5 | 2.78 | 3.12 | 3.45 |
| | 2071–2100, RCP8.5 | 2.92 | 3.25 | 3.55 |
| Aveiro | 1971–2000 | 1.95 | 2.32 | 2.62 |
| | 2041–2070, RCP4.5 | 2.41 | 2.72 | 3.02 |
| | 2041–2070, RCP8.5 | 2.45 | 2.72 | 3.02 |
| | 2071–2100, RCP4.5 | 2.54 | 2.87 | 3.12 |
| | 2071–2100, RCP8.5 | 2.72 | 3.02 | 3.22 |

- These are totals and cannot be split into tide, surge and rise. Give them with `level_zh` (see [Method](method.md#parts-or-a-total)).
- Adding the highest tide to a 100-year surge does not give a 100-year level: [8] puts the return period of that sum at more than 400 years.
- There is no site between Viana do Castelo and Aveiro. A level for Espinho or Porto is an interpolation, and should be given as the range between the two sites. For a region that spans both, give the two levels as level points (see [Method](method.md#a-level-that-varies-along-the-coast)), and the model interpolates between them by latitude.
- The sites are the tide gauges of the hydrographic harbours ([8], §2.1). The paper gives no coordinates; the PSMSL station list [9] puts the Viana do Castelo gauge (station 1482) at 41.683° N, 8.833° W and the Aveiro gauge (station 1402) at 40.65° N, 8.75° W. [8] gives chart datum as 2.00 below the Cascais 1938 datum at both harbours.
- Waves raise the water at the shore further (set-up and run-up), which none of these levels include.

## How the published scenario compares

The figures on [Results](results.md) use a tide of 3.8 ZH, a surge of 0.6 and a rise of 1.13: 3.53 above the datum, with today's water at 1.80.

- The total, 3.53, is close to the 100-year level for 2071–2100 under RCP8.5 at Viana do Castelo (3.55), but 0.31 above the same event at Aveiro (3.22).
- The origin of 3.8 and 0.6 was not recorded. 3.8 is not the highest astronomical tide at Leixões (3.95), and 0.6 is near the 50-year surge at Cascais, not at Viana do Castelo.
- The 1.13 rise is close to the 1.14 of [1], counted from the datum.
- Today's water, at 1.80, leaves out today's mean sea level. With the highest tide at Leixões and the 2024 level it would be 3.95 − 2.00 + 0.233 = 2.18.

The `scenarios/` folder has Espinho examples at the two published totals (`espinho_total_aveiro.toml`, `espinho_total_viana.toml`) and with the two AR6 rises (`espinho_ar6_ssp245.toml`, `espinho_ar6_ssp585.toml`), all with today's water at 2.18.

## Sources

1. Antunes, C. (2019). *Journal of Marine Science and Engineering*, 7, 61. <https://doi.org/10.3390/jmse7030061>
2. Antunes, C., Rocha, C., & Catita, C. (2019). Coastal flood assessment due to sea level rise and extreme storm events: a case study of the Atlantic coast of Portugal's mainland. *Geosciences*, 9, 239. <https://doi.org/10.3390/geosciences9050239>
3. Highest sea level ever recorded at Cascais in 2024, figure by Carlos Antunes (Faculdade de Ciências, Universidade de Lisboa), as reported by *Portugal Resident*, January 2025. The faculty's own announcement is no longer online. <https://www.portugalresident.com/highest-sea-level-ever-recorded-at-cascais-in-2024/>
4. Luís, L., Freire, S., Barros, J., Lopes, H., Lemos, R., Fortes, J., & Neves, G. (2022). Estudos e projetos do prolongamento do quebra-mar exterior do Porto de Leixões. *10as Jornadas de Engenharia Costeira e Portuária*, Sines. <https://pianc.pt/wp-content/uploads/2022/05/34-ESTUDOS-E-PROJETOS-DO-PROLONGAMENTO-DO-QUEBRA-MAR-EXTERIOR-DO-PORTO-DE-LEIXO%CC%83ES.pdf>
5. Lopes, C. L., et al. (2022). Evaluation of future estuarine floods in a sea level rise context. *Scientific Reports*, 12, 8083. <https://doi.org/10.1038/s41598-022-12122-7>
6. Rocha, C., Antunes, C., & Catita, C. (2020). *Water*, 12, 360. <https://doi.org/10.3390/w12020360>
7. National Roadmap for Adaptation 2100 (RNA2100), WP4C5. <https://rna2100.apambiente.pt/sites/default/files/inline-files/wp4c5_sectoral_impacts_modelling-coastal_areas_from_sea_level_rise_to_coastal_erosion.pdf>
8. Antunes, C., & Lemos, G. (2025). *Estuarine, Coastal and Shelf Science*, 313, 109060. <https://doi.org/10.1016/j.ecss.2024.109060>
9. Permanent Service for Mean Sea Level (PSMSL), station pages for VIANA (1482) and AVEIRO (1402), data authority Instituto Hidrográfico. <https://psmsl.org/data/obtaining/stations/1482.php>, <https://psmsl.org/data/obtaining/stations/1402.php>
