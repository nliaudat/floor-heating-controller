#!/usr/bin/env python3
"""Compute the indicators of docs/thermal_performance_indicators.md from recorded data.

Input: a folder of headerless "UTC time,value" CSV files, one value per minute
(<room>_temperature.csv, <room>_target_temperature.csv,
heating_circuit_input_temp.csv, heating_circuit_output_temp.csv,
outdoor_temperature.csv).

Valve positions are not in the data. They are RECONSTRUCTED with the controller
formula u = tanh(s * (target - room)), held for 15 minutes.

    python compute_thermal_kpi.py <raw_data folder> --out <results folder>
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOMS = ["bathroom", "bedroom", "dining", "office"]
HEATING_MONTHS = [10, 11, 12, 1, 2, 3, 4]
BAND = 0.5              # K
STEEPNESS = 0.70
MIN_SUPPLY_EXCESS = 3.0  # K
SETTLE_MINUTES = 15
BOOST_TARGET = 25.0     # degC, targets from here on are reported separately
REFERENCE_OUTDOOR = 5.0  # degC, weather point used to compare seasons
WATER_RANGE = (5, 60)   # outside: sensor fault (85 degC is the DS18B20 reset value)


def read(folder, name, keep_flat_days=False):
    s = pd.read_csv(folder / f"{name}.csv", header=None, names=["t", "v"],
                    parse_dates=["t"], index_col="t")["v"]
    s = pd.to_numeric(s, errors="coerce").dropna()
    s = s[~s.index.duplicated()].sort_index()
    if not keep_flat_days:  # a day without any change is a filled gap
        n = s.resample("D").nunique()
        s = s[~s.index.floor("D").isin(n.index[n <= 1])]
    return s


def season(index):
    start = np.where(index.month >= 10, index.year, index.year - 1)
    return pd.Series([f"{y}-{(y + 1) % 100:02d}" for y in start], index=index)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("raw", type=Path)
    parser.add_argument("--out", type=Path, default=Path("kpi_results"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    supply = read(args.raw, "heating_circuit_input_temp")
    ret = read(args.raw, "heating_circuit_output_temp")
    supply = supply[supply.between(*WATER_RANGE)]
    ret = ret[ret.between(*WATER_RANGE)]
    outdoor = read(args.raw, "outdoor_temperature")
    rooms = {r: read(args.raw, f"{r}_temperature") for r in ROOMS}
    targets = {r: read(args.raw, f"{r}_target_temperature", keep_flat_days=True) for r in ROOMS}

    index = pd.date_range(min(s.index[0] for s in rooms.values()),
                          max(s.index[-1] for s in rooms.values()), freq="min")
    heating = index.month.isin(HEATING_MONTHS)

    # --- comfort degree hours, per room and heating season --------------------
    comfort, valve = [], {}
    for r in ROOMS:
        t = rooms[r].reindex(index)
        target = targets[r].reindex(index)
        u = np.tanh(STEEPNESS * (target - t)).clip(0, 1)
        valve[r] = u.resample("15min").first().reindex(index, method="ffill", limit=14)
        d = pd.DataFrame({"below": (target - BAND - t).clip(lower=0),
                          "above": (t - target - BAND).clip(lower=0),
                          "inside": ((t - target).abs() <= BAND).astype(float),
                          "error": t - target}).where((t.notna() & target.notna()), np.nan)
        d = d[heating].dropna()
        g = d.groupby(season(d.index))
        boost = target.reindex(d.index) >= BOOST_TARGET
        normal = d.below[~boost]
        comfort.append(pd.DataFrame({
            "room": r,
            "days": g.size() / 1440,
            "below_Kh_per_day": g["below"].mean() * 24,
            "below_Kh_per_day_without_boost": normal.groupby(season(normal.index)).mean() * 24,
            "boost_time_pct": boost.groupby(season(d.index)).mean() * 100,
            "above_Kh_per_day": g["above"].mean() * 24,
            "time_in_band_pct": g["inside"].mean() * 100,
            "mean_error_K": g["error"].mean(),
        }))
    comfort = pd.concat(comfort).rename_axis("season").reset_index()

    # --- water side: delta theta H and effectiveness --------------------------
    u = pd.DataFrame(valve)
    temps = pd.DataFrame({r: rooms[r].reindex(index) for r in ROOMS})
    s, rt = supply.reindex(index), ret.reindex(index)
    water = s.notna() & rt.notna()

    def delta_theta_h(room_temp, open_mask):
        settled = open_mask.astype(float).rolling(SETTLE_MINUTES).min().eq(1)
        ok = settled & water & (s - room_temp > MIN_SUPPLY_EXCESS) & (s > rt) & (rt > room_temp)
        x, y = (s - room_temp)[ok], (rt - room_temp)[ok]
        return ((s - rt)[ok] / np.log(x / y)).reindex(index)

    weight = u.where(temps.notna())
    mean_room = (weight * temps).sum(axis=1) / weight.sum(axis=1).replace(0, np.nan)
    dth = delta_theta_h(mean_room, weight.sum(axis=1) > 0)
    ok = dth.notna()
    hyd = pd.DataFrame({"supply": s[ok], "return": rt[ok], "room": mean_room[ok],
                        "delta_theta_H": dth[ok],
                        "effectiveness": (s[ok] - rt[ok]) / (s[ok] - mean_room[ok])})
    monthly = hyd.resample("MS").median()
    monthly["valid_hours"] = hyd["supply"].resample("MS").size() / 60
    monthly = monthly[monthly.valid_hours >= 24]

    # --- allocation index (per unit floor area) -------------------------------
    au = pd.DataFrame({r: u[r] * delta_theta_h(temps[r], u[r] > 0) / 60 for r in ROOMS})
    au = au.fillna(0)[heating & water]  # K h at valve 100 %
    allocation = au.groupby(season(au.index)).sum()
    share = allocation.div(allocation.sum(axis=1), axis=0) * 100

    # --- energy signature: measured water only, per day -----------------------
    circulating = water & (s - temps.mean(axis=1) > MIN_SUPPLY_EXCESS) & (s - rt > 0.5)
    minutes = pd.DataFrame({"kh": (s - rt).where(circulating, 0.0),
                            "out": outdoor.reindex(index),
                            "water": water.astype(float),
                            "effort": au.sum(axis=1).reindex(index),
                            "demand": temps.mean(axis=1) - outdoor.reindex(index)})[water]
    day = minutes.resample("D").agg({"kh": "sum", "out": "mean", "water": "sum",
                                     "effort": "sum", "demand": "mean"})
    day = day[(day.water > 0.9 * 1440) & day.index.month.isin(HEATING_MONTHS)].dropna()
    day["kh"] /= 60
    signature = []
    for name, g in day.groupby(season(day.index)):
        slope, intercept = np.polyfit(g.out, g.kh, 1)
        signature.append({"season": name, "days": len(g),
                          "mean_outdoor": g.out.mean(),
                          "water_Kh_per_day": g.kh.mean(),
                          "water_Kh_at_reference": slope * REFERENCE_OUTDOOR + intercept,
                          "slope_Kh_per_day_per_K": slope,
                          "r2": np.corrcoef(g.out, g.kh)[0, 1] ** 2,
                          "effort_over_demand": g.effort.sum() / g.demand.sum()})
    signature = pd.DataFrame(signature).set_index("season")

    # --- sensor offset check: water sensors outside the heating season --------
    summer = water & index.month.isin([6, 7, 8]) & ((s - rt).abs() < 1)
    offset = (s - rt)[summer].median()

    for name, table in {"comfort": comfort, "water_monthly": monthly,
                        "allocation_share": share, "signature": signature,
                        "daily": day}.items():
        table.round(3).to_csv(args.out / f"{name}.csv")
        if name != "daily":
            print(f"\n## {name}\n{table.round(2).to_string()}")
    print(f"\nsummer median supply - return: {offset:+.2f} K ({int(summer.sum() / 60)} h)")


if __name__ == "__main__":
    main()
