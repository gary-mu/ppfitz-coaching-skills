#!/usr/bin/env python3
"""Training targets for every workout type, in whatever metrics the runner has.

Python 3.8+ standard library only. No network access.

Usage:
    python3 scripts/paces.py --race 10K=41:30 --max-hr 186 --resting-hr 48 --cp 285
    python3 scripts/paces.py --goal-time 3:15:00 --units km
    python3 scripts/paces.py --goal-mp 7:20/mi --json

Pace comes from a recent race (Riegel equivalence) or a goal marathon time /
pace. Heart-rate bands are % of max HR, or % of heart-rate reserve when a
resting HR is given. Power (%CP) and RPE mappings are this skill's own, not
from the book. See docs/VERIFY.md.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

MARATHON_M = 42195.0
MILE_M = 1609.344
RIEGEL = 1.06

DISTANCES = {
    "1500": 1500, "1500m": 1500, "mile": MILE_M, "1mi": MILE_M, "3k": 3000, "5k": 5000, "8k": 8000,
    "10k": 10000, "12k": 12000, "15k": 15000, "10mi": 10 * MILE_M, "10mile": 10 * MILE_M,
    "20k": 20000, "hm": 21097.5, "half": 21097.5, "halfmarathon": 21097.5, "25k": 25000,
    "30k": 30000, "m": MARATHON_M, "marathon": MARATHON_M, "full": MARATHON_M,
}

TYPES = ("recovery", "ga", "long", "mp", "lt", "vo2")
LABELS = {"recovery": "Recovery", "ga": "General aerobic", "long": "Long run / MLR",
          "mp": "Marathon pace", "lt": "Lactate threshold", "vo2": "VO2max"}

# Pace as a multiple of MP time-per-distance: [fast, slow]. None = open-ended.
PACE_X_MP = {"recovery": (1.25, None), "ga": (1.15, 1.25), "long": (1.10, 1.20), "mp": (0.99, 1.02)}
# % of max HR [low, high] (docs/VERIFY.md I2-I10), and % of HR reserve (I11, unverified).
HR_MAX_PCT = {"recovery": (None, 76), "ga": (70, 81), "long": (74, 84), "mp": (79, 88),
              "lt": (82, 91), "vo2": (93, 95)}
HRR_PCT = {"recovery": (None, 70), "ga": (62, 75), "long": (65, 78), "mp": (73, 84),
           "lt": (77, 88), "vo2": (91, 94)}
# This skill's own mappings (docs/VERIFY.md I13-I14).
POWER_CP_PCT = {"recovery": (None, 70), "ga": (70, 80), "long": (75, 85), "mp": (82, 90),
                "lt": (92, 100), "vo2": (103, 110)}
RPE = {"recovery": "2-3", "ga": "3-4", "long": "4-5", "mp": "5-6", "lt": "7", "vo2": "8-9"}


class InputError(Exception):
    pass


def parse_duration(text):
    """'41:30' -> 2490, '1:32:10' -> 5530, '3:15' (h:mm for marathons is ambiguous) -> mm:ss."""
    parts = str(text).strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        raise InputError("can't read time %r; use mm:ss or h:mm:ss" % text)
    if len(nums) == 1:
        return nums[0] * 60.0
    total = 0.0
    for n in nums:
        total = total * 60 + n
    return total


def parse_distance(text):
    key = re.sub(r"[\s_-]", "", str(text).lower())
    if key in DISTANCES:
        return float(DISTANCES[key])
    m = re.match(r"^([\d.]+)(km|k|m|mi|mile|miles)$", key)
    if not m:
        raise InputError("can't read distance %r; use e.g. 5K, 10K, HM, marathon, 10mi, 5000m" % text)
    value, unit = float(m.group(1)), m.group(2)
    return value * {"km": 1000, "k": 1000, "m": 1, "mi": MILE_M, "mile": MILE_M, "miles": MILE_M}[unit]


def parse_pace(text):
    """'7:20/mi' or '4:33/km' -> seconds per meter."""
    m = re.match(r"^\s*([\d:.]+)\s*/?\s*(mi|mile|km)?\s*$", str(text).lower())
    if not m:
        raise InputError("can't read pace %r; use e.g. 7:20/mi or 4:33/km" % text)
    unit = MILE_M if (m.group(2) or "mi").startswith("mi") else 1000.0
    return parse_duration(m.group(1)) / unit


def riegel_time(t1, d1, d2):
    return t1 * (d2 / d1) ** RIEGEL


def distance_for_time(t1, d1, t):
    """Distance a runner could race in t seconds, by Riegel."""
    return d1 * (t / t1) ** (1.0 / RIEGEL)


def zones(race=None, goal_time=None, goal_mp=None, max_hr=None, resting_hr=None, cp=None):
    """race: (meters, seconds). goal_time: marathon seconds. goal_mp: seconds per meter.

    Returns {"mp": s/m, "source": str, "notes": [...], "bands": {type: {...}}}; pace in s/m.
    """
    notes = []
    if goal_mp:
        ref_d, ref_t, source = MARATHON_M, goal_mp * MARATHON_M, "goal marathon pace"
    elif goal_time:
        ref_d, ref_t, source = MARATHON_M, float(goal_time), "goal marathon time"
    elif race:
        ref_d, ref_t = float(race[0]), float(race[1])
        source = "race result (%s in %s)" % (fmt_distance(ref_d), fmt_duration(ref_t))
        if ref_d < 21000:
            notes.append("MP predicted from a race shorter than a half marathon is often optimistic "
                         "unless the runner already does high mileage; a recent half or a realistic "
                         "goal time is a better anchor.")
    else:
        raise InputError("give a race result, a goal marathon time, or a goal marathon pace")
    if not 0 < ref_t:
        raise InputError("time must be positive")

    mp = riegel_time(ref_t, ref_d, MARATHON_M) / MARATHON_M
    pace_for = lambda secs: secs / distance_for_time(ref_t, ref_d, secs)  # noqa: E731
    race_pace = lambda dist: riegel_time(ref_t, ref_d, dist) / dist  # noqa: E731
    pace = {t: (mp * lo if lo else None, mp * hi if hi else None) for t, (lo, hi) in PACE_X_MP.items()}
    # LT: ~45-60 min race pace, widened toward 15K-HM pace, but never more than 3% slower than
    # 60-min race pace (so slower runners don't get half-marathon pace as "threshold").
    p45, p60 = pace_for(45 * 60), pace_for(60 * 60)
    pace["lt"] = (min(p45, race_pace(15000)), max(p60, min(race_pace(21097.5), p60 * 1.03)))
    pace["vo2"] = (race_pace(3000), race_pace(5000))             # 3K-5K race pace

    if max_hr and resting_hr and not resting_hr < max_hr:
        raise InputError("resting HR must be below max HR")
    bands = {}
    for t in TYPES:
        b = {"label": LABELS[t], "pace": list(pace[t]), "rpe": RPE[t]}
        if max_hr:
            table, basis = (HRR_PCT, "hrr") if resting_hr else (HR_MAX_PCT, "max")
            lo, hi = table[t]
            to_bpm = (lambda pct: resting_hr + pct / 100.0 * (max_hr - resting_hr)) if resting_hr \
                else (lambda pct: pct / 100.0 * max_hr)
            b["hr"] = [round(to_bpm(lo)) if lo else None, round(to_bpm(hi)) if hi else None]
            b["hr_basis"] = basis
            b["hr_max_pct"] = list(HR_MAX_PCT[t])
        if cp:
            lo, hi = POWER_CP_PCT[t]
            b["power"] = [round(cp * lo / 100.0) if lo else None, round(cp * hi / 100.0) if hi else None]
        bands[t] = b
    if max_hr:
        notes.append("Heart-rate bands assume a measured max HR. Age formulas are unreliable.")
    if cp:
        notes.append("Power bands are this skill's own mapping from critical power, not from the book. "
                     "Calibrate them against your own MP and LT runs.")
    return {"mp": mp, "marathon_time": mp * MARATHON_M, "source": source, "notes": notes, "bands": bands}


def fmt_duration(secs):
    secs = int(round(secs))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def fmt_distance(meters):
    for name, d in (("marathon", MARATHON_M), ("half marathon", 21097.5)):
        if abs(meters - d) < 1:
            return name
    if abs(meters / MILE_M - round(meters / MILE_M)) < 0.01 and meters >= MILE_M * 0.99 and meters % 1000:
        return "%g mi" % round(meters / MILE_M)
    return "%gK" % (meters / 1000.0)


def fmt_pace(s_per_m, units="mi"):
    if s_per_m is None:
        return ""
    unit = MILE_M if units == "mi" else 1000.0
    secs = int(round(s_per_m * unit))
    return "%d:%02d" % divmod(secs, 60)


def pace_range(band, units="mi"):
    fast, slow = band["pace"]
    u = "/" + units
    if fast and slow:
        return "%s-%s%s" % (fmt_pace(fast, units), fmt_pace(slow, units), u)
    if fast:
        return "slower than %s%s" % (fmt_pace(fast, units), u)
    return "faster than %s%s" % (fmt_pace(slow, units), u)


def num_range(lo, hi, unit):
    if lo and hi:
        return "%d-%d %s" % (lo, hi, unit)
    return ("under %d %s" % (hi, unit)) if hi else ("over %d %s" % (lo, unit))


def render(z, units="mi"):
    lines = ["Marathon pace %s%s (marathon %s), from %s." % (
        fmt_pace(z["mp"], units), "/" + units, fmt_duration(z["marathon_time"]), z["source"]), ""]
    has_hr = "hr" in z["bands"]["ga"]
    has_power = "power" in z["bands"]["ga"]
    head = ["Workout", "Pace"] + (["Heart rate"] if has_hr else []) + (["Power"] if has_power else []) + ["RPE"]
    lines += ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    for t in TYPES:
        b = z["bands"][t]
        row = [b["label"], pace_range(b, units)]
        if has_hr:
            row.append(num_range(b["hr"][0], b["hr"][1], "bpm"))
        if has_power:
            row.append(num_range(b["power"][0], b["power"][1], "W"))
        row.append(b["rpe"])
        lines.append("| " + " | ".join(row) + " |")
    lines += [""] + ["- " + n for n in z["notes"]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Training targets from a race result or goal.")
    ap.add_argument("--race", help="recent race as DISTANCE=TIME, e.g. 10K=41:30 or HM=1:32:10")
    ap.add_argument("--goal-time", help="goal marathon time, e.g. 3:15:00")
    ap.add_argument("--goal-mp", help="goal marathon pace, e.g. 7:20/mi or 4:33/km")
    ap.add_argument("--max-hr", type=int)
    ap.add_argument("--resting-hr", type=int)
    ap.add_argument("--cp", type=float, help="critical power in watts (Stryd or similar)")
    ap.add_argument("--units", choices=("mi", "km"), default="mi")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        race = None
        if args.race:
            if "=" not in args.race:
                raise InputError("--race expects DISTANCE=TIME, e.g. 10K=41:30")
            d, t = args.race.split("=", 1)
            race = (parse_distance(d), parse_duration(t))
        z = zones(race=race, goal_time=parse_duration(args.goal_time) if args.goal_time else None,
                  goal_mp=parse_pace(args.goal_mp) if args.goal_mp else None,
                  max_hr=args.max_hr, resting_hr=args.resting_hr, cp=args.cp)
    except InputError as exc:
        sys.stderr.write("paces: %s\n" % exc)
        return 2
    if args.json:
        out = dict(z)
        out["units"] = args.units
        out["display"] = {t: pace_range(z["bands"][t], args.units) for t in TYPES}
        print(json.dumps(out, indent=2))
    else:
        print(render(z, args.units))
    return 0


if __name__ == "__main__":
    sys.exit(main())
