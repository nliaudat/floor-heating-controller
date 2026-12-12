#!/usr/bin/env python3
"""Test the Home Assistant templates with simulated states (no Home Assistant needed).

    pip install jinja2 pyyaml
    python tests/test_thermal_kpi.py
"""
import math
import sys
from pathlib import Path

import jinja2
import yaml

sys.dont_write_bytecode = True
PACKAGE_DIR = Path(__file__).resolve().parents[1] / "homeassistant"
sys.path.insert(0, str(PACKAGE_DIR))
import generate_thermal_kpi as gen  # noqa: E402

states, attrs = {}, {}
failures = 0


def is_number(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


env = jinja2.Environment(undefined=jinja2.StrictUndefined)
env.filters["is_number"] = env.tests["is_number"] = is_number
env.globals.update(
    states=lambda e: states.get(e, "unknown"),
    state_attr=lambda e, a: attrs.get(e, {}).get(a),
    is_state=lambda e, v: states.get(e) == v,
    log=math.log,
)


def render(template):
    return env.from_string(template).render().strip()


def check(name, got, want):
    global failures
    failures += got != want
    print("ok  " if got == want else "FAIL", name, got, "expected", want)


# The committed package must match the generator and its settings.
check("yaml is up to date",
      (PACKAGE_DIR / "thermal_kpi.yaml").read_text(encoding="utf-8") == gen.build(), True)

# Test the templates with fixed settings, whatever the user's calibration is.
gen.SUPPLY_OFFSET = gen.RETURN_OFFSET = 0.0
gen.BAND, gen.MIN_SUPPLY_EXCESS = 0.5, 3.0
cfg = yaml.safe_load(gen.build())

binary = {s["name"]: s for s in cfg["template"][0]["binary_sensor"]}
sensors = {s["name"]: s for s in cfg["template"][1]["sensor"]}
for s in binary.values():
    render(s["state"])
for s in sensors.values():
    render(s["availability"])

room, channel, temp = gen.ROOMS[0]
delta = sensors[f"KPI {room} delta theta H"]
below, above = sensors[f"KPI {room} below"], sensors[f"KPI {room} above"]
climate = f"climate.{gen.DEVICE}_{room}"
cover = f"cover.{gen.DEVICE}_ch{channel}"
settled = f"binary_sensor.kpi_{room}_valve_settled"


def water(supply, ret, room_temp, valve="on"):
    states.update({gen.SUPPLY: supply, gen.RETURN: ret, temp: room_temp, settled: valve})


water("35", "30", "21")
check("delta available", render(delta["availability"]), "True")
check("delta value", render(delta["state"]), "11.32")
for name, args in {
    "valve closed": ("35", "30", "21", "off"),
    "supply too cold": ("23", "22", "21"),
    "return below room": ("35", "20", "21"),
    "return above supply": ("30", "31", "21"),
    "return equals supply": ("35", "35", "21"),
    "sensor unavailable": ("unavailable", "30", "21"),
}.items():
    water(*args)
    check(name, render(delta["availability"]), "False")

valve = binary[f"KPI {room} valve settled"]
attrs[cover] = {"current_position": 40}
check("valve open", render(valve["state"]), "True")
attrs[cover] = {"current_position": 0}
check("valve shut", render(valve["state"]), "False")

states[climate] = "heat"
for attribute in ("temperature", "target_temp_low"):
    attrs[climate] = {attribute: 21.0}
    states[temp] = "19.8"
    check(f"below ({attribute})", render(below["state"]), "0.7")
    check(f"above when cold ({attribute})", render(above["state"]), "0")
states[temp] = "22.0"
check("above", render(above["state"]), "0.5")
check("below when warm", render(below["state"]), "0")
states[temp] = "21.3"
check("inside band", (render(below["state"]), render(above["state"])), ("0", "0"))
states[climate], states[temp] = "off", "15"
check("thermostat off", render(below["state"]), "0")
attrs[climate] = {}
check("no setpoint", render(below["availability"]), "False")

print(f"{failures} failure(s)")
sys.exit(1 if failures else 0)
