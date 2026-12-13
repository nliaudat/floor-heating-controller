#!/usr/bin/env python3
"""Find better settings for the tanh valve curve from your own recorded data.

    opening = A * tanh(B * (target - room) + C), limited to 0..1

B is tanh_steepness, A the boost factor (1.0 = 100 %), and C / B shifts the target.

Records alone cannot say how a room would react to another setting, because they were
made with one setting only. So, for each room, the script
  1. simulates thousands of floor heated rooms with your weather and targets, run with
     your present setting, and keeps those that behave like the recorded room;
  2. tries many A, B, C on those rooms;
  3. scores the best ones again on a later winter that played no part.
The result is an estimate from a simplified room model. Records can test that model only
if the home has run another curve before: with --linear-before, rooms are picked from
the older linear winters and must then predict what happened under tanh. A room that
fails this check is marked "do not trust".

It first prints what really happened, winter by winter.

Input: a folder of headerless "UTC time,value" CSV files (.csv or .csv.gz), one value
per minute: <room>_temperature, <room>_target_temperature, outdoor_temperature,
solar_radiation. Needs numpy and pandas.

    python tune_tanh.py <raw_data folder> --rooms dining,office
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

DT = 900                  # seconds between two decisions, close to check_interval
PER_DAY = 86400 // DT
SETTLE = 3 * PER_DAY      # steps ignored after a gap, while the simulated room settles
STRETCH = 14 * PER_DAY    # shortest gap-free period used
BOOST_TARGET = 25.0       # targets from here on (boost) are not scored
HEATING_MONTHS = [10, 11, 12, 1, 2, 3, 4]

STEEPNESS = [0.15, 0.3, 0.5, 0.7, 1.0, 1.4, 2.0, 2.8, 4.0, 5.6, 8.0]  # B
SHIFTS = [-0.75, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75]        # C / B, in degrees


def read(folder, name, keep_flat_days=False):
    path = folder / f"{name}.csv"
    if not path.exists():
        path = folder / f"{name}.csv.gz"
    s = pd.read_csv(path, header=None, names=["t", "v"], parse_dates=["t"], index_col="t")["v"]
    s = pd.to_numeric(s, errors="coerce").dropna()
    s = s[~s.index.duplicated()].sort_index()
    if not keep_flat_days:  # a day without any change is a filled gap
        changes = s.resample("D").nunique()
        s = s[~s.index.floor("D").isin(changes.index[changes <= 1])]
    return s


def room_table(folder, room):
    """15 minute values of one room, heating months only."""
    table = pd.concat({
        "outdoor": read(folder, "outdoor_temperature").resample("15min").mean(),
        "solar": read(folder, "solar_radiation").resample("15min").mean(),
        "room": read(folder, f"{room}_temperature").resample("15min").mean(),
        "target": read(folder, f"{room}_target_temperature", keep_flat_days=True)
                  .resample("15min").last().ffill(limit=PER_DAY),
    }, axis=1).dropna()
    return table[table.index.month.isin(HEATING_MONTHS)]


def stretches(table):
    """Gap-free periods of at least two weeks, one after the other."""
    group = table.index.to_series().diff().ne(pd.Timedelta("15min")).cumsum()
    parts = [p for _, p in table.groupby(group) if len(p) >= STRETCH]
    if not parts:
        return None
    joined = pd.concat(parts)
    starts = np.zeros(len(joined), bool)
    starts[np.cumsum([0] + [len(p) for p in parts[:-1]])] = True
    age = np.concatenate([np.arange(len(p)) for p in parts])
    return {"starts": starts, "scored": (age >= SETTLE) & (joined.target.to_numpy() < BOOST_TARGET),
            **{c: joined[c].to_numpy("float32") for c in joined}}


def random_rooms(n, seed):
    """Floor heated rooms. Values are per square metre of floor."""
    rng = np.random.default_rng(seed)

    def between(low, high):
        return rng.uniform(low, high, n).astype("float32")

    return {
        "c_slab": between(60e3, 250e3),    # J/K, screed and covering
        "c_air": between(50e3, 500e3),     # J/K, air, furniture, inner walls
        "h_water": between(1.5, 12.0),     # W/K, water to slab at full flow
        "h_floor": between(5.0, 12.0),     # W/K, slab to room
        "h_loss": between(0.2, 2.5),       # W/K, room to outside
        "solar": between(0.0, 0.08),       # share of horizontal radiation entering
        "gains": between(0.0, 8.0),        # W, people, appliances, neighbouring rooms
        "flow_shape": between(0.05, 3.0),  # how early in its travel a valve passes water
        "curve": between(0.25, 0.9),       # heating curve of the water supply
    }


def simulate(rooms, data, a, b, shift, min_movement, linear=False):
    """Every room with its own A, B, shift, over the whole period. Returns statistics.

    linear=True uses the curve of heating_channel_linear.yaml instead of tanh.
    """
    n = len(rooms["c_slab"])
    a, b, shift = (np.broadcast_to(np.asarray(v, "float32"), n) for v in (a, b, shift))
    shape = rooms["flow_shape"]
    full = 1 - np.exp(-shape)
    k_slab, k_air = DT / rooms["c_slab"], DT / rooms["c_air"]
    noise = np.random.default_rng(1)
    total = {k: np.zeros(n) for k in ("abs_error", "offset", "within", "square", "opening", "heat", "travel")}
    count = 0
    for i in range(len(data["room"])):
        outdoor, solar, target = data["outdoor"][i], data["solar"][i], data["target"][i]
        if data["starts"][i]:
            air = np.full(n, data["room"][i], "float32")
            slab = air + 1
            valve = np.zeros(n, "float32")
        error = air - target
        measured = error + noise.normal(0, 0.03)
        if linear:
            wanted = np.clip(np.round((1 - measured) / 2, 1), 0, 1)
        else:
            wanted = np.clip(a * np.tanh(b * (shift - measured)), 0, 1)
        moved = np.where(np.abs(wanted - valve) > min_movement, wanted, valve)
        flow = (1 - np.exp(-shape * moved)) / full
        supply = np.clip(22 + rooms["curve"] * (20 - outdoor), 24, 45)
        heat = rooms["h_water"] * flow * (supply - slab)
        to_room = rooms["h_floor"] * (slab - air)
        if data["scored"][i]:
            total["abs_error"] += np.abs(error)
            total["offset"] += error
            total["square"] += error * error
            total["within"] += np.abs(error) <= 0.5
            total["opening"] += moved
            total["heat"] += heat
            total["travel"] += np.abs(moved - valve)
            count += 1
        slab = slab + k_slab * (heat - to_room)
        air = air + k_air * (to_room - rooms["h_loss"] * (air - outdoor)
                             + rooms["solar"] * solar + rooms["gains"])
        valve = moved
    result = {k: v / count for k, v in total.items()}
    result["swing"] = np.sqrt(np.maximum(result.pop("square") - result["offset"] ** 2, 0))
    result["travel"] *= PER_DAY
    return result


def curve_opening(error, steepness, linear):
    """Opening the curve in use asked for, from recorded room - target."""
    wanted = np.round((1 - error) / 2, 1) if linear else np.tanh(-steepness * error)
    return np.clip(wanted, 0, 1)


def recorded_behaviour(data, steepness, linear=False):
    scored = data["scored"]
    error = data["room"][scored] - data["target"][scored]
    return {"offset": error.mean(), "swing": error.std(),
            "opening": curve_opening(error, steepness, linear).mean()}


def matching_rooms(data, steepness, min_movement, candidates, keep, seed, linear=False):
    """The candidate rooms that behave most like the recorded one under the present setting."""
    recorded = recorded_behaviour(data, steepness, linear)
    rooms = random_rooms(candidates, seed)
    simulated = simulate(rooms, data, 1.0, steepness, 0.0, min_movement, linear)
    tolerance = {"offset": 0.25, "swing": 0.2, "opening": 0.03}
    distance = sum(((simulated[k] - recorded[k]) / tolerance[k]) ** 2 for k in tolerance)
    best = np.argsort(distance)[:keep]
    fit = {k: (float(recorded[k]), float(simulated[k][best].mean())) for k in tolerance}
    return {k: v[best] for k, v in rooms.items()}, fit


def what_happened(folder, rooms, args):
    """Recorded comfort per winter: no model involved."""
    print("What really happened (all rooms, targets below the boost value)")
    print("  winter    curve    room - target   within 0.5 °C   mean distance   mean opening   outdoor")
    tables = [room_table(folder, room) for room in rooms]
    winter = [np.where(d.index.month >= 8, d.index.year, d.index.year - 1) for d in tables]
    for year in sorted({y for w in winter for y in w}):
        rows = []
        for table, years in zip(tables, winter):
            part = table[(years == year) & (table.target < BOOST_TARGET)]
            if len(part) < 30 * PER_DAY:
                continue
            linear = bool(args.linear_before) and part.index[0] < pd.Timestamp(args.linear_before)
            error = (part.room - part.target).to_numpy()
            rows.append((error.mean(), (np.abs(error) <= 0.5).mean(), np.abs(error).mean(),
                         curve_opening(error, args.steepness, linear).mean(), part.outdoor.mean(), linear))
        if rows:
            offset, within, distance, opening, outdoor, linear = np.mean(rows, axis=0)
            print(f"  {year}-{(year + 1) % 100:02d}   {'linear' if linear > 0.5 else 'tanh  '}"
                  f"      {offset:+.2f} °C          {within:4.0%}           {distance:.2f} °C        {opening:5.1%}"
                  f"      {outdoor:4.1f} °C")


def model_check(table, args, deadband):
    """Rooms picked on the linear winters, asked to predict the tanh ones."""
    before = stretches(table[table.index < args.linear_before])
    after = stretches(table[table.index >= args.since])
    if before is None or after is None:
        return None
    rooms, _ = matching_rooms(before, args.steepness, deadband, args.candidates, args.keep,
                              args.seed, linear=True)
    predicted = simulate(rooms, after, 1.0, args.steepness, 0.0, deadband)
    recorded = recorded_behaviour(after, args.steepness)
    return {k: (float(recorded[k]), float(predicted[k].mean())) for k in recorded}


def evaluate(rooms, data, settings, min_movement):
    """Every setting in every room. Returns statistics of shape [settings, rooms]."""
    n_rooms, n_settings = len(rooms["c_slab"]), len(settings)
    tiled = {k: np.tile(v, n_settings) for k, v in rooms.items()}
    a, b, shift = (np.repeat([s[i] for s in settings], n_rooms) for i in range(3))
    result = simulate(tiled, data, a, b, shift, min_movement)
    return {k: v.reshape(n_settings, n_rooms).mean(axis=1) for k, v in result.items()}


def describe(setting, stats, i, base_heat):
    a, b, shift = setting
    return (f"A {a:.1f}  B {b:4.2f}  C {b * shift:+5.2f}   error {stats['abs_error'][i]:.2f} °C"
            f"   within 0.5 °C {100 * stats['within'][i]:3.0f} %   average {stats['offset'][i]:+.2f} °C"
            f"   heat {100 * (stats['heat'][i] / base_heat - 1):+5.1f} %   travel/day {stats['travel'][i]:.1f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("raw", type=Path, help="folder with the CSV files")
    parser.add_argument("--rooms", default="bathroom,bedroom,dining,office")
    parser.add_argument("--steepness", type=float, default=0.70, help="the present tanh_steepness")
    parser.add_argument("--min-movement", type=float, default=5, help="percent, as in the controller")
    parser.add_argument("--since", default="2024-10-01", help="start of the present tanh setting")
    parser.add_argument("--test-from", default="2025-10-01", help="later data, only used to check")
    parser.add_argument("--candidates", type=int, default=20000)
    parser.add_argument("--keep", type=int, default=100, help="matching rooms kept per room")
    parser.add_argument("--amplitudes", default="1.0",
                        help="values of A to try, e.g. 0.6,0.8,1.0. In the controller, A is the "
                             "boost factor, one value for all channels")
    parser.add_argument("--max-travel", type=float, default=2.0,
                        help="most valve travel accepted, in full strokes per day")
    parser.add_argument("--seed", type=int, default=7, help="draws other simulated rooms")
    parser.add_argument("--linear-before", help="date until which the linear curve was in use, "
                        "e.g. 2024-05-01: enables the check of the room model")
    parser.add_argument("--out", type=Path, help="write all results to this CSV file")
    args = parser.parse_args()

    deadband = args.min_movement / 100
    present = (1.0, args.steepness, 0.0)
    amplitudes = [float(a) for a in args.amplitudes.split(",")]
    settings = [present] + [(a, b, s) for a in amplitudes for b in STEEPNESS for s in SHIFTS]
    what_happened(args.raw, args.rooms.split(","), args)
    rows, common = [], {}
    for room in args.rooms.split(","):
        whole = room_table(args.raw, room)
        table = whole[whole.index >= args.since]
        choose = stretches(table[table.index < args.test_from])
        check = stretches(table[table.index >= args.test_from])
        if choose is None or check is None:
            print(f"\n== {room}: not enough data before or after {args.test_from}")
            continue

        rooms, fit = matching_rooms(choose, args.steepness, deadband, args.candidates, args.keep, args.seed)
        print(f"\n== {room}")
        if args.linear_before:
            check_result = model_check(whole, args, deadband)
            if check_result:
                off, sw = check_result["offset"], check_result["swing"]
                good = abs(off[0] - off[1]) <= 0.3 and abs(sw[0] - sw[1]) <= 0.3
                print(f"  model check: average room - target recorded {off[0]:+.2f}, predicted {off[1]:+.2f} °C;"
                      f" swing recorded {sw[0]:.2f}, predicted {sw[1]:.2f} °C")
                print("  -> the room model holds here" if good else
                      "  -> DO NOT TRUST the suggestions below: the room model fails this check")
        print("  matching rooms (recorded / simulated): " + ", ".join(
            f"{k} {a:+.2f} / {b:+.2f}" for k, (a, b) in fit.items()))
        stats = evaluate(rooms, choose, settings, deadband)
        heat = stats["heat"]
        gentle = stats["travel"] <= max(args.max_travel, stats["travel"][0])
        comfort = int(np.argmin(np.where(gentle, stats["abs_error"], np.inf)))
        frugal_ok = np.where(gentle & (heat <= heat[0] * 1.005))[0]
        frugal = int(frugal_ok[np.argmin(stats["abs_error"][frugal_ok])])

        chosen = [("present", present), ("best, no extra heat", settings[frugal]),
                  ("best comfort", settings[comfort])]
        again = evaluate(rooms, check, [s for _, s in chosen], deadband)
        print(f"  checked on data from {args.test_from}:")
        for i, (label, setting) in enumerate(chosen):
            print(f"  {label:20} " + describe(setting, again, i, again["heat"][0]))
            rows.append({"room": room, "choice": label, "A": setting[0], "B": setting[1],
                         "C": setting[1] * setting[2], **{k: float(v[i]) for k, v in again.items()}})
        for key, value in (("choose", stats), ("data", check), ("rooms", rooms)):
            common.setdefault(key, []).append(value)

    if len(common.get("choose", [])) > 1:
        error = np.mean([s["abs_error"] for s in common["choose"]], axis=0)
        heat = np.mean([s["heat"] / s["heat"][0] for s in common["choose"]], axis=0)
        travel = np.mean([s["travel"] for s in common["choose"]], axis=0)
        ok = np.where((heat <= 1.005) & (travel <= max(args.max_travel, travel[0])))[0]
        best = settings[int(ok[np.argmin(error[ok])])]
        checked = [evaluate(r, d, [present, best], deadband)
                   for r, d in zip(common["rooms"], common["data"])]
        mean = {k: np.mean([s[k] for s in checked], axis=0) for k in checked[0]}
        print("\n== one setting for all rooms, without extra heat")
        for i, (label, setting) in enumerate([("present", present), ("best", best)]):
            print(f"  {label:20} " + describe(setting, mean, i, mean["heat"][0]))
            rows.append({"room": "all", "choice": label, "A": setting[0], "B": setting[1],
                         "C": setting[1] * setting[2], **{k: float(v[i]) for k, v in mean.items()}})

    if args.out:
        pd.DataFrame(rows).to_csv(args.out, index=False, float_format="%.4f")
        print(f"\nWritten to {args.out}")


if __name__ == "__main__":
    main()
