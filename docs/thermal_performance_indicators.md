# Thermal performance indicators for the floor heating controller

*Literature review and method, 12 December 2026. Numbers in brackets refer to the [references](#references); each one states how far it was checked.*

## 1. Scope

This document asks which thermal performance indicators can be computed from the data this controller provides.

A thermal *efficiency* (useful heat divided by energy input) cannot be computed. Delivered heat power is $\dot m\,c_p\,(\theta_V-\theta_R)$, which needs the water mass flow $\dot m$; the direct heat meters described in [1] measure it, this repository does not. Energy input at the heat source is not measured either. The indicators below are therefore dimensionless or relative indices, not energies.

## 2. Available data

| Symbol | Quantity | Source in the repository | Limitation |
|---|---|---|---|
| $\theta_V$ | Supply water temperature | DS18B20, 60 s, `packages/onewire.yaml` | One sensor for the whole circuit |
| $\theta_R$ | Return water temperature | DS18B20, 60 s, `packages/onewire.yaml` | Mixture of all open loops |
| $\theta_{i,k}$ | Air temperature of room $k$ | Home Assistant sensors, `sensor_temperature.yaml` | Channels 3, 4 and 5 share one sensor |
| $u_k \in [0,1]$ | Valve position of channel $k$ | Cover entities, `packages/heating_channel_tanh.yaml` | Estimated from a 60 s travel time and end stops; not proportional to flow |
| $\theta_{set,k}$ | Setpoint, mode and preset | Thermostat entities | |

Not available: flow rate, pump running state, outdoor temperature, floor area per loop, floor surface temperature, electric or fuel input.

The active controller sets each valve to $u=\tanh\big(s\,(\theta_{set}-\theta_i)\big)$, multiplied by a boost factor and clipped to $[0,1]$, with $s=0.7$, re-evaluated every 15 to 18 minutes (`config.yaml`, `packages/heating_channel_tanh.yaml`).

## 3. Indicators

### 3.1 Heating medium differential temperature

EN 1264-2 [2] relates the heat flux of an embedded system to the logarithmic mean temperature difference between water and room. Olesen [3, Eq. 6] gives it as

$$\Delta\theta_H=\frac{\theta_V-\theta_R}{\ln\dfrac{\theta_V-\theta_i}{\theta_R-\theta_i}}$$

with the characteristic curve [3, Eq. 5]

$$q = B\,\prod_j a_j^{m_j}\;\Delta\theta_H = K_H\,\Delta\theta_H \quad [\mathrm{W/m^2}]$$

where $B$ and the factors $a_j^{m_j}$ depend on the floor construction (covering, pipe spacing, pipe diameter, screed). The heat flux is linear in $\Delta\theta_H$. So for one loop, $\Delta\theta_H$ is proportional to the heat flux even when $K_H$ is unknown.

The floor surface to room relation, $q = 8.92\,(\theta_{S,m}-\theta_i)^{1.1}$ [3, Eq. 1], cannot be used here because the surface temperature $\theta_{S,m}$ is not measured.

### 3.2 Emission effectiveness

If the water in a loop exchanges heat with surroundings at a uniform temperature $\theta_i$, the loop behaves as a heat exchanger with capacity rate ratio zero. The effectiveness-NTU method [4] then gives

$$\varepsilon=\frac{\theta_V-\theta_R}{\theta_V-\theta_i}=1-e^{-NTU},\qquad NTU=\frac{UA}{\dot m\,c_p},\qquad NTU=-\ln(1-\varepsilon)$$

Applying this to the floor loops is a derivation made for this document; no source found in this review uses it for floor heating. It also treats the slab as quasi-steady.

$\varepsilon$ is **not** an efficiency. A higher value can mean better heat transfer (larger $UA$) or simply less flow. It is useful as a trend under comparable valve openings: a drift may indicate a change in flow (balancing, obstruction, air) or in heat transfer (floor covering).

For several open loops, use a valve-weighted room temperature $\theta_i^{*}=\sum_k u_k\theta_{i,k}\,/\sum_k u_k$. This is an approximation.

*Example:* $\theta_V=35$, $\theta_R=30$, $\theta_i=21$ °C gives $\varepsilon=0.36$ and $\Delta\theta_H=11.3$ K.

### 3.3 Per-room heat allocation index

Heat accounting without flow meters is established practice. Insertion time counters (ITC) register valve opening time and compensate it either with the mean fluid temperature (ITC-TC, UNI 11388) or with heating degree days (ITC-DD, UNI 9019) [1, p. 7]. Canale et al. list ITC as feasible for underfloor heating panels, while heat cost allocators mounted on emitters (HCA) are not [1, Table 5].

The ITC-TC expression [1, Table 6] weights opening time by $\big[(T_m-T_a)/(T_{m,c}-T_{a,c})\big]^n$ and adds a term for heat still emitted after the valve closes. Adapted to a floor ($n=1$, consistent with section 3.1), with the fractional position $u_k$ in place of an open/closed state, and without the closing term:

$$AU_k=A_k\int u_k(t)\,\frac{\Delta\theta_{H,k}(t)}{\Delta\theta_{H,ref}}\,dt,\qquad \text{share}_k=\frac{AU_k}{\sum_j AU_j}$$

$A_k$ is the heated floor area (or nominal loop power) and has to be supplied by the user. Without it, $AU_k/A_k$ is only a per-square-metre index. $\Delta\theta_{H,ref}$ is any fixed reference.

Accuracy: a study reviewed in [1, p. 9] reports seasonal share errors of about 7.1 % (ITC-DD) and 8.2 % (ITC-TC), up to 12.4 %. These figures should be read as coming from radiator installations, not floor heating, and they apply to standardised devices, not to this adaptation. No floor heating validation was found.

### 3.4 Room control quality

EN 15500-1 [5] defines temperature control accuracy for individual zone controllers. Its procedure was not consulted. The indicators below are simpler definitions proposed here, per room and per day:

$$DH^{-}=\int\max(0,\;\theta_{set}-b-\theta_i)\,dt \qquad DH^{+}=\int\max(0,\;\theta_i-\theta_{set}-b)\,dt \quad [\mathrm{K\,h}]$$

with a tolerance band $b$ (for example 0.5 K), plus the maximum overshoot after each setpoint increase.

Floor heating is prone to overshoot because of its thermal inertia, particularly with on/off valve control [6]. The controller here is proportional only: at 0.3 K below setpoint the valve target is 0.21, and at or above setpoint it is 0. A persistent offset below setpoint is therefore to be expected, and $DH^{-}$ is the quantity to watch when tuning `tanh_steepness`.

### 3.5 Room thermal response (later stage)

Grey-box models identify building thermal properties from measured time series, by building up model complexity step by step and testing each extension [7]. A minimal candidate for one room is

$$\frac{d\theta_i}{dt}=\frac{\theta_\infty-\theta_i}{\tau}+k\,u\,\Delta\theta_H$$

with time constant $\tau$ and heating gain $k$. This model is a proposal and is not taken from [7]. Expected difficulties: there is no outdoor temperature (so $\theta_\infty$ must be fitted), the slab adds a delay that a first-order model ignores, and data collected under feedback control are harder to identify.

## 4. Data validity rules

Evaluate $\varepsilon$, $\Delta\theta_H$ and $AU$ only when water is actually circulating. The pump state is not measured, so these proxy conditions are proposed (thresholds to be tuned):

1. At least one valve open for 15 minutes or more (transport and settling delay).
2. $\theta_V-\theta_i > 3$ K.
3. $\theta_V > \theta_R > \theta_i$ (required by the logarithm).

**Sensor offsets.** The DS18B20 is specified at ±0.5 °C over -10 to +85 °C [8], so a 5 K difference may be wrong by up to 1 K. Before use, circulate water without heat input until both sensors settle, record the offset and subtract it.

**Single-loop measurements.** When only one valve is open, $\theta_R$ belongs to that loop alone. These periods give per-loop $\varepsilon$ values and can be detected from the valve positions.

## 5. Interpretation and limits

| Indicator | Answers | Does not answer |
|---|---|---|
| $DH^{-}$, $DH^{+}$ | Is the room kept at its setpoint? | How much energy was used |
| $AU_k$ | Which room takes what share of the heat? | Absolute kWh |
| $\varepsilon$ | Has hydraulic or heat transfer behaviour changed? | Efficiency |
| $\tau$, $k$ | How fast does the room respond? | Heat loss coefficient in W/K |

- Comparing consumption between weeks requires outdoor temperature. Energy signature methods regress consumption on outdoor temperature [9], [10]. Adding an outdoor sensor from Home Assistant would allow $\sum_k AU_k$ to be used in place of metered energy, an approach that would need its own validation.
- Low return temperature matters for condensing boilers and heat pumps [6]. $\theta_R$ is measured directly and can be tracked as it is.
- A local loop fault can be hidden by raising the supply temperature centrally [6]. Per-room indicators help to locate it.
- Fault detection from temperature data has been demonstrated on district heating substations using hourly meter readings [11]. Transferring it to a home floor circuit is untested.
- A broader set of system-level building performance indicators, including thermal comfort, is proposed in [12].

## 6. Suggested implementation order

1. Calibrate the two water temperature sensors.
2. Compute $DH^{\pm}$ and $\Delta\theta_H$ from Home Assistant history (no firmware change).
3. Add $\varepsilon$ and $AU_k$ with the validity rules.
4. Fit the response model once a heating season of data is logged.

## 7. Home Assistant implementation

[`homeassistant/thermal_kpi.yaml`](../homeassistant/thermal_kpi.yaml) implements $\Delta\theta_H$ (section 3.1), $DH^{\pm}$ (section 3.4) and the validity rules (section 4) for the eight rooms. It is generated by `homeassistant/generate_thermal_kpi.py`. The effectiveness, allocation and response indicators are not implemented, nor is the overshoot maximum.

Per room, the validity rules use that room's own valve and temperature. Degree hours are not counted while the thermostat is off. Sensors are computed from the time of installation, not from past history.

**Installation**

1. In the generator, check the entity ids (they are assumed from the ESPHome names), set the sensor offsets, then run `python generate_thermal_kpi.py`.
2. Copy `thermal_kpi.yaml` to `<config>/packages/`.
3. In `configuration.yaml`, enable packages if not already done:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

4. Check the configuration and restart Home Assistant (2024.7 or later, for `max_sub_interval`).

**Entities per room**

| Entity | Content |
|---|---|
| `sensor.kpi_<room>_delta_theta_h` | $\Delta\theta_H$ in K; unavailable when the validity rules are not met |
| `sensor.kpi_<room>_below_degree_hours` | $DH^-$, cumulative |
| `sensor.kpi_<room>_above_degree_hours` | $DH^+$, cumulative |
| `sensor.kpi_<room>_below_degree_hours_today`, `..._above_...` | Daily values; confirm the exact ids after the first start |

The templates are tested with simulated states, outside Home Assistant:

```bash
pip install jinja2 pyyaml
python tests/test_thermal_kpi.py
```

## 8. Computing the indicators from recorded data

[`tools/compute_thermal_kpi.py`](../tools/compute_thermal_kpi.py) computes the indicators from exported history. No data is included in this repository.

```bash
pip install pandas numpy
python tools/compute_thermal_kpi.py <data folder> --out kpi_results
```

**Input.** CSV files without a header, two columns (UTC time, value), one value per minute:

- `<room>_temperature.csv` and `<room>_target_temperature.csv` for `bathroom`, `bedroom`, `dining` and `office` (edit `ROOMS` in the script for other rooms)
- `heating_circuit_input_temp.csv`, `heating_circuit_output_temp.csv`
- `outdoor_temperature.csv`

**Data preparation.** A day on which a measured temperature never changes is treated as a filled gap and dropped (targets are exempt). Water temperatures outside 5 to 60 °C are dropped as sensor faults. A heating season runs from October to April.

**Valve positions are reconstructed**, not measured: $u=\tanh(0.7\,(\theta_{set}-\theta_i))$, clipped to $[0,1]$ and held for 15 minutes. The boost factor, the minimum movement, manual moves and any earlier control formula are ignored. Every result that uses $u$ is an estimate.

**Output** (in the `--out` folder, also printed, except the daily table):

| File | Content |
|---|---|
| `comfort.csv` | Per season and room: days of data, $DH^-$ and $DH^+$ per day, $DH^-$ per day without targets of 25 °C or more, share of time with such targets, share of time inside the band, mean error |
| `water_monthly.csv` | Monthly medians of supply, return, valve-weighted room temperature, $\Delta\theta_H$ and $\varepsilon$; months with under 24 valid hours are left out |
| `allocation_share.csv` | Share of $AU/A$ per season, in %. Per square metre and over the listed rooms only; uses $u$ |
| `signature.csv` | Per season: daily water $K\,h$, its slope against outdoor temperature, $R^2$, the value fitted at 5 °C outdoor, and an effort/demand ratio that uses $u$ |
| `daily.csv` | The daily values behind `signature.csv` |

The script also prints the median supply minus return difference in June to August, as a hint of a sensor offset. It is not applied.

**Energy signature.** $K\,h$ is the daily time integral of $\theta_V-\theta_R$ while water appears to circulate ($\theta_V-\bar\theta_i>3$ K and $\theta_V-\theta_R>0.5$ K). It uses measured values only, but it is proportional to heat only if the flow is constant, which is not verified. A change between seasons is therefore not proof of savings. The effort/demand ratio is partly circular, because the reconstructed valve depends on the room temperature.

The results describe the occupants' home. `kpi_results/` is listed in `.gitignore`.

## References

Verification levels: **read** = text consulted; **abstract** = abstract and bibliographic record checked; **record** = bibliographic record or catalogue title only; **not checked** = cited from general knowledge. Obtain and check the last two before relying on them in academic work.

[1] L. Canale, M. Dell'Isola, G. Ficco, T. Cholewa, S. Siggelsten and I. Balen, "A comprehensive review on heat accounting and cost allocation in residential buildings in EU," *Energy and Buildings*, vol. 202, 109398, 2019. [doi:10.1016/j.enbuild.2019.109398](https://doi.org/10.1016/j.enbuild.2019.109398). **Read** (relevant sections).

[2] EN 1264-2:2021, *Water based surface embedded heating and cooling systems. Part 2: Floor heating: Prove methods for the determination of the thermal output using calculation and test methods*. CEN. **Record** (standard not consulted; equations taken from [3]).

[3] B. W. Olesen, "New European standards for design, dimensioning and testing embedded radiant heating and cooling systems," in *Proc. Clima 2007 WellBeing Indoors*, 2007. [PDF](https://www.irbnet.de/daten/iconda/CIB8359.pdf). **Read**. It describes the drafts and editions current in 2007; check the equations against EN 1264-2:2021.

[4] T. L. Bergman et al., *Fundamentals of Heat and Mass Transfer*, 7th ed. Wiley, 2011, chapter on heat exchangers. **Not checked**.

[5] EN 15500-1:2017, *Energy performance of buildings. Control for heating, ventilating and air-conditioning applications. Part 1: Electronic individual zone control equipment*. CEN. **Record**.

[6] K. M. Smith, N. Hu, D. S. Østergaard and S. Svendsen, "A novel concept for energy-efficient floor heating systems with minimal hot water return temperatures," *J. Phys.: Conf. Ser.*, vol. 2069, 012106, 2021. [doi:10.1088/1742-6596/2069/1/012106](https://doi.org/10.1088/1742-6596/2069/1/012106). **Read**. A simulation study.

[7] P. Bacher and H. Madsen, "Identifying suitable models for the heat dynamics of buildings," *Energy and Buildings*, vol. 43, no. 7, pp. 1511-1522, 2011. [doi:10.1016/j.enbuild.2011.02.005](https://doi.org/10.1016/j.enbuild.2011.02.005). **Abstract**.

[8] Analog Devices (Maxim Integrated), *DS18B20 Programmable Resolution 1-Wire Digital Thermometer*, datasheet. [PDF](https://www.analog.com/media/en/technical-documentation/data-sheets/ds18b20.pdf). **Not checked** (the site did not respond).

[9] M. F. Fels, "PRISM: An introduction," *Energy and Buildings*, vol. 9, pp. 5-18, 1986. [doi:10.1016/0378-7788(86)90003-4](https://doi.org/10.1016/0378-7788(86)90003-4). **Record**.

[10] S. Hammarsten, "A critical appraisal of energy-signature models," *Applied Energy*, vol. 26, no. 2, pp. 97-110, 1987. [doi:10.1016/0306-2619(87)90012-2](https://doi.org/10.1016/0306-2619(87)90012-2). **Record**.

[11] H. Gadd and S. Werner, "Fault detection in district heating substations," *Applied Energy*, vol. 157, pp. 51-59, 2015. [doi:10.1016/j.apenergy.2015.07.061](https://doi.org/10.1016/j.apenergy.2015.07.061). **Abstract**.

[12] H. Li, T. Hong, S. H. Lee and M. Sofos, "System-level key performance indicators for building performance evaluation," *Energy and Buildings*, vol. 209, 109703, 2020. [doi:10.1016/j.enbuild.2019.109703](https://doi.org/10.1016/j.enbuild.2019.109703). **Abstract**.
