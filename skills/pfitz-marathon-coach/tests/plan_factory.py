"""Builds original test plans from this skill's own rules.

These plans are generated from a generic weekly template and a list of
weekly volumes. They are not taken from any book or paid plan.
"""

import copy
import datetime as dt

# Each template is 7 days, in order from the first day of the week.
# A day is a list of (type, share_of_weekly_volume, extra_fields).
# The session marked "absorb" takes up rounding so the week hits its volume.
_GA = ("ga", 0.15, {"strides": 6})
_MLR = ("mlr", 0.20, {})
_GA_ABSORB = ("ga", 0.15, {"absorb": True})
_REC = ("recovery", 0.08, {})
_GA_SAT = ("ga", 0.12, {"strides": 6})
_LONG = ("long", 0.30, {})
_LONG_MP = ("long", 0.30, {"mp": True})
_LT = ("lt", 0.15, {"lt_minutes": [25, 30]})
_VO2 = ("vo2", 0.15, {"reps": "5 x 1000 m at 5K pace, 2-3 min jog"})

TEMPLATES = {
    "ga":     [[], [_GA], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG]],
    "lt":     [[], [_LT], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG]],
    "lt_mp":  [[], [_LT], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG_MP]],
    "vo2":    [[], [_VO2], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG]],
    "vo2_mp": [[], [_VO2], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG_MP]],
    "tuneup": [[], [_VO2], [("recovery", 0.11, {"absorb": True})], [_MLR],
               [("recovery", 0.11, {})], [("tuneup", 0.15, {"race_distance": "10K"})],
               [("long", 0.28, {})]],
    "taper_lt":  [[], [_LT], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG]],
    "taper_vo2": [[], [_VO2], [_MLR], [_GA_ABSORB], [_REC], [_GA_SAT], [_LONG]],
    "race_week": [[], [("ga", 0.30, {"strides": 6, "absorb": True})],
                  [("lt", 0.30, {"lt_minutes": [10, 15]})], [("recovery", 0.22, {})], [],
                  [("recovery", 0.18, {"strides": 4})], [("race", 0, {})]],
}

# (phase, template, weekly volume in miles). Volume excludes the marathon itself.
WEEKS_18 = [
    ("endurance", "ga", 48), ("endurance", "ga", 51), ("endurance", "ga", 54),
    ("endurance", "ga", 47), ("endurance", "lt", 55), ("endurance", "ga", 58),
    ("lt_endurance", "lt", 60), ("lt_endurance", "lt", 52), ("lt_endurance", "lt_mp", 61),
    ("lt_endurance", "lt", 64), ("lt_endurance", "lt_mp", 66),
    ("race_prep", "vo2", 57), ("race_prep", "tuneup", 66), ("race_prep", "vo2_mp", 68),
    ("race_prep", "tuneup", 62),
    ("taper", "taper_lt", 52), ("taper", "taper_vo2", 42), ("taper", "race_week", 26),
]

WEEKS_12 = [
    ("endurance", "ga", 55), ("endurance", "ga", 58), ("endurance", "lt", 61),
    ("lt_endurance", "lt", 54), ("lt_endurance", "lt_mp", 62), ("lt_endurance", "lt", 65),
    ("race_prep", "vo2_mp", 67), ("race_prep", "tuneup", 60), ("race_prep", "tuneup", 66),
    ("taper", "taper_lt", 52), ("taper", "taper_vo2", 41), ("taper", "race_week", 26),
]


def _week_days(template, volume):
    days, absorber, total = [], None, 0.0
    for spec in TEMPLATES[template]:
        sessions = []
        for type_, share, extra in spec:
            extra = dict(extra)
            absorb = extra.pop("absorb", False)
            mp = extra.pop("mp", False)
            session = {"type": type_}
            if type_ != "race":
                lo = max(1, int(round(share * volume - 0.5)))
                session["distance"] = [lo, lo + 1]
                total += lo + 0.5
                if absorb:
                    absorber = session
            if mp:
                session["_mp"] = True
            session.update(extra)
            sessions.append(session)
        days.append(sessions)
    if absorber is not None:
        shift = int(round(volume - total))
        absorber["distance"] = [absorber["distance"][0] + shift, absorber["distance"][1] + shift]
    for sessions in days:
        for s in sessions:
            if s.pop("_mp", False):
                lo = s["distance"][0]
                s["mp_distance"] = [max(1, lo - 8), max(2, lo - 6)]
    return days


def build_plan(start, weeks, race_date, race_name="London Marathon"):
    """start: ISO date of week 1 day 1. weeks: list of (phase, template, volume)."""
    day0 = dt.date.fromisoformat(start)
    plan = {"units": "mi", "race": {"name": race_name, "date": race_date}, "weeks": []}
    for n, (phase, template, volume) in enumerate(weeks, 1):
        sessions = _week_days(template, volume)
        plan["weeks"].append({
            "week": n,
            "phase": phase,
            "days": [{"date": (day0 + dt.timedelta(days=7 * (n - 1) + i)).isoformat(),
                      "sessions": sessions[i]} for i in range(7)],
        })
    return plan


def london_sunday_18():
    """18 weeks, Mon-Sun weeks, week 1 = Mon 21 Dec 2026, race Sun 25 Apr 2027."""
    return build_plan("2026-12-21", WEEKS_18, "2027-04-25")


def london_saturday_18():
    """Whole block one day earlier: Sun-Sat weeks, race Sat 24 Apr 2027."""
    return build_plan("2026-12-20", WEEKS_18, "2027-04-24")


def london_sunday_12():
    """12 weeks, week 1 = Mon 1 Feb 2027, race Sun 25 Apr 2027."""
    return build_plan("2027-02-01", WEEKS_12, "2027-04-25")


def day(plan, week, index):
    """The day dict at week number `week`, position `index` (0 = first day)."""
    return plan["weeks"][week - 1]["days"][index]


def clone(plan):
    return copy.deepcopy(plan)
