# Tuning the tanh curve from recorded data

```text
opening = A * tanh(B * (target - room) + C), limited to 0..1
```

| Letter | In the controller |
|---|---|
| B | `tanh_steepness`, one per channel |
| A | the boost factor, one value for **all** channels |
| C | 0 in `heating_channel_tanh.yaml`. `C / B` has the same effect as raising the target by that many degrees |

## Run

```powershell
python tools/tune_tanh.py <raw_data folder> --rooms dining,office --linear-before 2024-05-01
```

The folder holds headerless "UTC time,value" CSV files (`.csv` or `.csv.gz`), one value per minute: `<room>_temperature`, `<room>_target_temperature`, `outdoor_temperature`, `solar_radiation`. It needs `numpy` and `pandas`, and takes a few minutes.

| Option | Default | Meaning |
|---|---|---|
| `--steepness` | 0.70 | your present `tanh_steepness` |
| `--since` | 2024-10-01 | from when that setting has been in use |
| `--test-from` | 2025-10-01 | later data, used only to check the result |
| `--linear-before` | off | until when the linear curve was in use: enables the model check |
| `--min-movement` | 5 | percent, as set in the controller |
| `--max-travel` | 2 | most valve movement accepted, full strokes per day |
| `--amplitudes` | 1.0 | values of A to try |

## How it works, and its limit

Records were made with one setting, so they cannot say what another would have done. For each room the script keeps the simulated rooms that behave like the recorded one, and tries the settings on those. It is a simplified room model.

**`--linear-before` tests that model**, if your home ran the linear curve before: the rooms are chosen from the linear winters and must then predict the tanh winters. If they do not, the script says `DO NOT TRUST`.

## Example: one house, four rooms

What was recorded, without any model:

| Winter | Curve | Room minus target | Within 0.5 °C |
|---|---|---|---|
| 2022/23 | linear | +1.24 °C | 16 % |
| 2023/24 | linear | +1.26 °C | 18 % |
| 2024/25 | tanh 0.70 | +0.30 °C | 59 % |
| 2025/26 | tanh 0.70 | +0.50 °C | 62 % |

Targets, weather and other things also changed between winters, but the difference is large.

The model check passed for the bathroom only. It predicted the three other rooms 0.6 to 1.3 °C warmer than they were, so their suggestions are not to be used.

Bathroom, scored on 2025/26 onwards (A = 1, C = 0):

| `tanh_steepness` | Within 0.5 °C | Average vs target | Heat | Valve travel per day |
|---|---|---|---|---|
| 0.70 (present) | 57 % | -0.32 °C | | 0.8 |
| 1.0 | 84 % | -0.21 °C | +1 % | 1.4 |
| **1.4** | **90 %** | -0.13 °C | +2 % | 2.2 |
| 2.0 | 91 % | -0.06 °C | +2 % | 3.4 |

These are simulated figures, the same within 1 point for three different sets of rooms. Try one value on the real room for two weeks and compare.
