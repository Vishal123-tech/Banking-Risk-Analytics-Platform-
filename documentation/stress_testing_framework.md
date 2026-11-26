# Stress Testing Framework

The dashboard applies capped PD and LGD sensitivity multipliers to the selected base ECL. Stressed PD and LGD are capped at 1.0 before the ECL calculation:

| Scenario | PD multiplier | LGD multiplier |
| --- | ---: | ---: |
| Base | 1.00× | 1.00× |
| Mild Recession | 1.25× | 1.10× |
| Severe Recession | 1.50× | 1.30× |
| COVID Shock | 1.80× | 1.20× |
| 2008 Crisis | 2.00× | 1.50× |

## Formula used in the demo

Stress ECL = Base ECL × capped PD factor × capped LGD factor

## Interpretation

Scenario weights are calibrated from the observed DPD-bucket distribution in the selected snapshot history:

- **Base:** Current.
- **Mild Recession:** 1–29 DPD and 30–59 DPD.
- **Severe Recession:** 60–89 DPD and 90–119 DPD.
- **COVID Shock:** 120+ DPD.
- **2008 Crisis:** Default and Repossessed.

This is a transparent portfolio-conditioned probability proxy, not a calibrated macroeconomic scenario model or a regulatory capital forecast. The PD and LGD multipliers remain sensitivity shocks until they are replaced with parameters estimated from historical macroeconomic and loss data.
