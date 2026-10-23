#!/usr/bin/env python3
"""Check a marathon training plan (JSON) against this skill's rules.

Python 3.8+ standard library only. No network access.

Usage:
    python3 scripts/validate_plan.py plan.json
    python3 scripts/validate_plan.py plan.json --json
    python3 scripts/validate_plan.py plan.json --set ramp_max=0.12
    python3 scripts/validate_plan.py --schema
    cat plan.json | python3 scripts/validate_plan.py -

Exit codes: 0 = pass (warnings allowed), 1 = rule failures, 2 = bad input.

The thresholds are this skill's defaults, not numbers from any book.
Override them with "config" in the plan or with --set.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

RUN_TYPES = ("recovery", "ga", "mlr", "long", "lt", "vo2", "speed", "tuneup", "race")
NON_RUN_TYPES = ("rest", "xt")
SESSION_TYPES = RUN_TYPES + NON_RUN_TYPES
PHASES = ("base", "endurance", "lt_endurance", "race_prep", "taper", "recovery")
BUILD_PHASES = ("base", "endurance", "lt_endurance", "race_prep")
CORE_PHASES = ("endurance", "lt_endurance", "race_prep", "taper")
MARATHON = {"mi": 26.2, "km": 42.2}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

REST, EASY, MODERATE, HARD = 0, 1, 2, 3

# Defaults that don't depend on units.
DEFAULTS = {
    "ramp_max": 0.10,            # max rise over the highest earlier build week
    "lighter_drop": 0.10,        # a "lighter" week is this far below the highest earlier week
    "max_build_streak": 3,       # build weeks in a row before a lighter week is required
    "max_mod_hard_streak": 2,    # consecutive moderate/hard days allowed
    "mlr_min_coverage": 0.75,    # share of endurance..race_prep weeks with an MLR
    "taper_weeks": 3,
    "taper_max_fraction": [0.85, 0.70, 0.50],  # warn if a taper week exceeds this share of peak
    "peak_window": [2, 5],       # peak week should be this many weeks before the taper starts
    "plan_lengths": [12, 18],
    "holidays": ["12-24", "12-25", "12-26", "12-31", "01-01"],
}

# Distance-based defaults, per unit.
UNIT_DEFAULTS = {
    "mi": {"ramp_min_abs": 3.0, "max_range_width": 2.0, "doubles_min_weekly": 70.0},
    "km": {"ramp_min_abs": 5.0, "max_range_width": 3.0, "doubles_min_weekly": 113.0},
}


class InputError(Exception):
    """The plan can't be read: bad JSON, missing fields, wrong types."""


# ---------------------------------------------------------------- helpers

def fmt(x):
    """68.0 -> '68', 52.5 -> '52.5'."""
    return ("%.1f" % x).rstrip("0").rstrip(".")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _range(value, where):
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or not all(_is_number(v) for v in value)):
        raise InputError("%s must be a [low, high] pair of numbers, got %r" % (where, value))
    lo, hi = float(value[0]), float(value[1])
    if lo < 0 or hi < lo:
        raise InputError("%s must satisfy 0 <= low <= high, got %r" % (where, value))
    return lo, hi


def _date(value, where):
    if not isinstance(value, str):
        raise InputError("%s must be a date string YYYY-MM-DD, got %r" % (where, value))
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise InputError("%s is not a valid YYYY-MM-DD date: %r" % (where, value))


def label(day):
    return "%s %s" % (WEEKDAYS[day.date.weekday()], day.date.isoformat())


# ---------------------------------------------------------------- model

class Session:
    def __init__(self, raw, where):
        if not isinstance(raw, dict):
            raise InputError("%s must be an object, got %r" % (where, raw))
        t = raw.get("type")
        if t not in SESSION_TYPES:
            raise InputError("%s: unknown session type %r; use one of %s"
                             % (where, t, ", ".join(SESSION_TYPES)))
        self.type = t
        self.distance = self._opt_range(raw, "distance", where)
        self.mp = self._opt_range(raw, "mp_distance", where)
        self.lt_minutes = self._opt_range(raw, "lt_minutes", where)
        self.reps = raw.get("reps")
        self.race_distance = raw.get("race_distance")
        self.has_lt_distance = "lt_distance" in raw

    @staticmethod
    def _opt_range(raw, key, where):
        if raw.get(key) is None:
            return None
        return _range(raw[key], "%s.%s" % (where, key))

    @property
    def is_run(self):
        return self.type in RUN_TYPES

    @property
    def intensity(self):
        if self.type == "rest":
            return REST
        if self.type in ("lt", "vo2", "tuneup", "race") or self.mp is not None:
            return HARD
        if self.type in ("mlr", "long", "speed"):
            return MODERATE
        return EASY  # recovery, ga, xt

    def mid(self, units):
        if self.type == "race" and self.distance is None:
            return MARATHON[units]
        if not self.is_run or self.distance is None:
            return 0.0
        return (self.distance[0] + self.distance[1]) / 2.0


class Day:
    def __init__(self, raw, week_no, where):
        if not isinstance(raw, dict):
            raise InputError("%s must be an object" % where)
        self.date = _date(raw.get("date"), where + ".date")
        sessions = raw.get("sessions", [])
        if not isinstance(sessions, list):
            raise InputError("%s.sessions must be a list" % where)
        self.sessions = [Session(s, "%s.sessions[%d]" % (where, i)) for i, s in enumerate(sessions)]
        self.week = week_no

    @property
    def cls(self):
        return max([s.intensity for s in self.sessions] or [REST])

    def has(self, *types):
        return any(s.type in types for s in self.sessions)

    def types(self):
        return ", ".join(s.type for s in self.sessions) or "rest"


class Week:
    def __init__(self, raw, idx, units):
        where = "weeks[%d]" % idx
        if not isinstance(raw, dict):
            raise InputError("%s must be an object" % where)
        self.number = raw.get("week")
        if not isinstance(self.number, int) or isinstance(self.number, bool):
            raise InputError("%s.week must be an integer, got %r" % (where, self.number))
        self.phase = raw.get("phase")
        if self.phase not in PHASES:
            raise InputError("%s.phase must be one of %s, got %r"
                             % (where, ", ".join(PHASES), self.phase))
        days = raw.get("days")
        if not isinstance(days, list):
            raise InputError("%s.days must be a list" % where)
        self.days = [Day(d, self.number, "%s.days[%d]" % (where, i)) for i, d in enumerate(days)]
        runs = [s for d in self.days for s in d.sessions if s.is_run]
        self.mid = sum(s.mid(units) for s in runs)
        self.mid_ex_race = sum(s.mid(units) for s in runs if s.type != "race")

    def has(self, *types):
        return any(d.has(*types) for d in self.days)


class Plan:
    def __init__(self, raw, overrides=None):
        if not isinstance(raw, dict):
            raise InputError("the plan must be a JSON object")
        self.units = raw.get("units", "mi")
        if self.units not in UNIT_DEFAULTS:
            raise InputError("units must be 'mi' or 'km', got %r" % (self.units,))
        race = raw.get("race")
        if not isinstance(race, dict):
            raise InputError("missing 'race' object with at least a 'date'")
        self.race_name = race.get("name") or "race"
        self.race_date = _date(race.get("date"), "race.date")
        weeks = raw.get("weeks")
        if not isinstance(weeks, list) or not weeks:
            raise InputError("'weeks' must be a non-empty list")
        self.cfg = build_config(self.units, raw.get("config"), overrides)
        extra = raw.get("holidays", [])
        if not isinstance(extra, list) or not all(isinstance(h, str) for h in extra):
            raise InputError("'holidays' must be a list of 'MM-DD' or 'YYYY-MM-DD' strings")
        self.holidays = set(self.cfg["holidays"]) | set(extra)
        self.weeks = [Week(w, i, self.units) for i, w in enumerate(weeks)]
        self.days = [d for w in self.weeks for d in w.days]


def build_config(units, plan_cfg, overrides):
    cfg = dict(DEFAULTS)
    cfg.update(UNIT_DEFAULTS[units])
    for source in (plan_cfg or {}, overrides or {}):
        if not isinstance(source, dict):
            raise InputError("'config' must be an object")
        for key, value in source.items():
            if key not in cfg:
                raise InputError("unknown config key %r; known keys: %s"
                                 % (key, ", ".join(sorted(cfg))))
            if isinstance(cfg[key], list) != isinstance(value, list):
                raise InputError("config %r should be %s" % (key, "a list" if isinstance(cfg[key], list) else "a number"))
            if not isinstance(value, list) and not _is_number(value):
                raise InputError("config %r should be a number, got %r" % (key, value))
            cfg[key] = value
    return cfg


# ---------------------------------------------------------------- report

class Issue:
    def __init__(self, rule, message, week=None, date=None):
        self.rule, self.message, self.week, self.date = rule, message, week, date

    def as_dict(self):
        return {"rule": self.rule, "message": self.message, "week": self.week,
                "date": self.date.isoformat() if self.date else None}


class Report:
    def __init__(self):
        self.failures, self.warnings, self.summary = [], [], {}

    @property
    def ok(self):
        return not self.failures

    def fail(self, rule, message, week=None, date=None):
        self.failures.append(Issue(rule, message, week, date))

    def warn(self, rule, message, week=None, date=None):
        self.warnings.append(Issue(rule, message, week, date))

    def failed_rules(self):
        return {i.rule for i in self.failures}

    def warned_rules(self):
        return {i.rule for i in self.warnings}

    def as_dict(self):
        return {"ok": self.ok,
                "failures": [i.as_dict() for i in self.failures],
                "warnings": [i.as_dict() for i in self.warnings],
                "summary": self.summary}


# ---------------------------------------------------------------- rules

def check_calendar(p, r):
    prev_last = None
    for pos, w in enumerate(p.weeks, 1):
        if w.number != pos:
            r.fail("calendar", "week numbers should run 1, 2, 3, ...; position %d is numbered %d"
                   % (pos, w.number), week=w.number)
        if len(w.days) != 7:
            r.fail("calendar", "week %d has %d days; every week needs exactly 7"
                   % (w.number, len(w.days)), week=w.number)
        for a, b in zip(w.days, w.days[1:]):
            if (b.date - a.date).days != 1:
                r.fail("calendar", "dates must be consecutive: %s is followed by %s"
                       % (label(a), label(b)), week=w.number, date=b.date)
        if prev_last is not None and w.days and (w.days[0].date - prev_last).days != 1:
            r.fail("calendar", "week %d should start the day after week %d ends"
                   % (w.number, w.number - 1), week=w.number, date=w.days[0].date)
        if w.days:
            prev_last = w.days[-1].date


def find_race(p, r):
    """Returns the index of the race week, or None."""
    hits = [(i, w, d) for i, w in enumerate(p.weeks) for d in w.days if d.has("race")]
    if not hits:
        r.fail("race_day", "no session of type 'race' found")
        return None
    if len(hits) > 1 or sum(1 for s in hits[0][2].sessions if s.type == "race") > 1:
        r.fail("race_day", "more than one 'race' session; use type 'tuneup' for tune-up races")
    idx, w, d = hits[-1]
    if d.date != p.race_date:
        r.fail("race_day", "the race session is on %s but race.date is %s"
               % (label(d), p.race_date.isoformat()), week=w.number, date=d.date)
    if w.days and d is not w.days[-1]:
        r.fail("race_day",
               "the race (%s) must be the last day of its week, which ends %s. For a "
               "Saturday race, shift the whole block one day earlier so weeks run Sun-Sat."
               % (label(d), label(w.days[-1])), week=w.number, date=d.date)
    for later in p.weeks[idx + 1:]:
        if later.phase != "recovery":
            r.fail("race_day", "week %d comes after the race week but isn't a 'recovery' week"
                   % later.number, week=later.number)
    return idx


def check_phases(p, pre, r):
    rank = {ph: i for i, ph in enumerate(PHASES)}
    for a, b in zip(p.weeks, p.weeks[1:]):
        if rank[b.phase] < rank[a.phase]:
            r.fail("phase_order", "week %d is '%s' after week %d '%s'; phases run %s"
                   % (b.number, b.phase, a.number, a.phase, " > ".join(PHASES)), week=b.number)
    present = {w.phase for w in pre}
    missing = [ph for ph in CORE_PHASES if ph not in present]
    if missing:
        r.warn("phase_order", "no weeks in phase(s): %s" % ", ".join(missing))
    core = [w for w in pre if w.phase in CORE_PHASES]
    if len(core) not in p.cfg["plan_lengths"]:
        r.warn("plan_length", "%d weeks from endurance through taper; plans are usually %s weeks"
               % (len(core), " or ".join(str(n) for n in p.cfg["plan_lengths"])))


def check_volume(p, pre, r):
    u, cfg = p.units, p.cfg
    build = [w for w in pre if w.phase in BUILD_PHASES]
    best = None
    streak, streak_start, reported = 0, None, False
    for w in build:
        if best is not None:
            allowed = max(best * (1 + cfg["ramp_max"]), best + cfg["ramp_min_abs"])
            if w.mid > allowed + 1e-9:
                r.fail("ramp", "week %d: %s %s is %d%% above the highest earlier week (%s %s); "
                       "limit is %s %s" % (w.number, fmt(w.mid), u, round(100 * (w.mid / best - 1)),
                                           fmt(best), u, fmt(allowed), u), week=w.number)
        if w.phase != "base":
            lighter = best is not None and w.mid <= (1 - cfg["lighter_drop"]) * best + 1e-9
            if lighter:
                streak, reported = 0, False
            else:
                streak += 1
                if streak == 1:
                    streak_start = w.number
                if streak > cfg["max_build_streak"] and not reported:
                    r.fail("lighter_week",
                           "weeks %d-%d: %d build weeks in a row with no lighter week (at least "
                           "%d%% below the highest earlier week); add one at least every %d weeks"
                           % (streak_start, w.number, streak, round(100 * cfg["lighter_drop"]),
                              cfg["max_build_streak"] + 1), week=w.number)
                    reported = True
        best = w.mid if best is None else max(best, w.mid)

    peak = max([w for w in build if w.phase != "base"] or build or [None],
               key=lambda w: w.mid if w else 0)
    return peak


def check_taper(p, pre, race_idx, peak, r):
    cfg, u = p.cfg, p.units
    taper = [w for w in pre if w.phase == "taper"]
    if len(taper) != cfg["taper_weeks"]:
        r.fail("taper_length", "%d taper week(s); the taper should be %d weeks"
               % (len(taper), cfg["taper_weeks"]))
    if race_idx is not None and p.weeks[race_idx].phase != "taper":
        r.fail("taper_length", "the race week (week %d) should be the last taper week"
               % p.weeks[race_idx].number, week=p.weeks[race_idx].number)
    if not taper or peak is None or peak.mid <= 0:
        return
    if taper[0].mid_ex_race >= peak.mid:
        r.fail("taper_stepdown", "taper week %d (%s %s) isn't below peak volume (%s %s)"
               % (taper[0].number, fmt(taper[0].mid_ex_race), u, fmt(peak.mid), u),
               week=taper[0].number)
    for a, b in zip(taper, taper[1:]):
        if b.mid_ex_race >= a.mid_ex_race:
            r.fail("taper_stepdown", "taper week %d (%s %s) should be lower than week %d (%s %s)"
                   % (b.number, fmt(b.mid_ex_race), u, a.number, fmt(a.mid_ex_race), u),
                   week=b.number)
    for k, w in enumerate(taper):
        fracs = cfg["taper_max_fraction"]
        if k < len(fracs) and w.mid_ex_race > fracs[k] * peak.mid + 1e-9:
            r.warn("taper_depth", "taper week %d is %d%% of peak; aim for about %d%% or less"
                   % (w.number, round(100 * w.mid_ex_race / peak.mid), round(100 * fracs[k])),
                   week=w.number)
    hard = any(s.intensity == HARD and s.type != "race"
               for w in taper for d in w.days for s in d.sessions)
    if not hard:
        r.warn("taper_intensity", "no LT, VO2max, MP or tune-up work in the taper; keep short "
               "doses of intensity while volume drops")
    first_taper = p.weeks.index(taper[0])
    lo, hi = cfg["peak_window"]
    gap = first_taper - p.weeks.index(peak)
    if not lo <= gap <= hi:
        r.warn("peak_timing", "peak volume is in week %d, %d week(s) before the taper; aim for %d-%d"
               % (peak.number, gap, lo, hi), week=peak.number)


def check_spacing(p, r):
    days, cfg = p.days, p.cfg
    for a, b in zip(days, days[1:]):
        if a.cls == HARD and b.cls == HARD:
            r.fail("consecutive_hard", "two hard days in a row: %s (%s) and %s (%s)"
                   % (label(a), a.types(), label(b), b.types()), week=b.week, date=b.date)
        if a.has("long", "race") and not all(s.type in ("rest", "xt", "recovery") for s in b.sessions):
            r.fail("after_long", "%s follows a %s on %s; make it rest or a recovery run"
                   % (label(b), "race" if a.has("race") else "long run", label(a)),
                   week=b.week, date=b.date)
        if a.has("lt", "vo2") and b.has("long") and b.cls != HARD:
            r.fail("after_quality", "long run on %s the day after a quality session (%s); "
                   "use an easy day or an MLR at most" % (label(b), a.types()),
                   week=b.week, date=b.date)
        if b.has("tuneup", "race") and a.cls == MODERATE:
            r.fail("before_race", "%s (%s) is the day before a race; make it easy or rest"
                   % (label(a), a.types()), week=a.week, date=a.date)

    run = []

    def close(run):
        if len(run) > cfg["max_mod_hard_streak"]:
            r.fail("streak", "%d moderate/hard days in a row (%s to %s); max is %d"
                   % (len(run), label(run[0]), label(run[-1]), cfg["max_mod_hard_streak"]),
                   week=run[-1].week, date=run[-1].date)

    for d in days:
        if d.cls >= MODERATE:
            run.append(d)
        else:
            close(run)
            run = []
    close(run)


def check_doubles(p, r):
    u, thr = p.units, p.cfg["doubles_min_weekly"]
    for w in p.weeks:
        for d in w.days:
            runs = [s for s in d.sessions if s.is_run]
            if len(runs) < 2:
                continue
            if w.mid < thr:
                r.fail("doubles", "double run on %s in a %s %s week; no doubles below %s %s/week"
                       % (label(d), fmt(w.mid), u, fmt(thr), u), week=w.number, date=d.date)
            elif sum(1 for s in runs if s.type != "recovery") > 1:
                r.fail("doubles", "double on %s: the extra run should be an easy recovery run"
                       % label(d), week=w.number, date=d.date)


def check_format(p, r):
    u, width_max = p.units, p.cfg["max_range_width"]
    for w in p.weeks:
        for d in w.days:
            for s in d.sessions:
                where = "%s %s" % (s.type, label(d))
                if s.is_run and s.type != "race":
                    if s.distance is None:
                        r.fail("range", "%s has no distance range ('distance': [low, high])" % where,
                               week=w.number, date=d.date)
                    else:
                        width = s.distance[1] - s.distance[0]
                        if width > width_max + 1e-9:
                            r.fail("range_width", "%s range %s-%s %s is wider than %s %s"
                                   % (where, fmt(s.distance[0]), fmt(s.distance[1]), u,
                                      fmt(width_max), u), week=w.number, date=d.date)
                        elif width == 0:
                            r.warn("range", "%s is a single number; give a range" % where,
                                   week=w.number, date=d.date)
                if s.type == "lt" and (s.lt_minutes is None or s.has_lt_distance):
                    r.fail("lt_by_time", "%s: prescribe LT work in minutes ('lt_minutes': [low, high]), "
                           "not distance" % where, week=w.number, date=d.date)
                if s.type == "vo2" and not (isinstance(s.reps, str) and s.reps.strip()):
                    r.fail("format", "%s needs 'reps', e.g. '5 x 1000 m at 5K pace'" % where,
                           week=w.number, date=d.date)
                if s.type == "tuneup" and not (isinstance(s.race_distance, str) and s.race_distance.strip()):
                    r.fail("format", "%s needs 'race_distance', e.g. '10K'" % where,
                           week=w.number, date=d.date)
                if s.mp and s.distance and s.mp[1] > s.distance[1] + 1e-9:
                    r.fail("format", "%s: MP segment is longer than the run" % where,
                           week=w.number, date=d.date)


def check_key_runs(p, pre, r):
    eligible = [w for w in pre if w.phase in ("endurance", "lt_endurance", "race_prep")]
    missing = [w for w in eligible if not w.has("mlr")]
    for w in missing:
        r.warn("mlr", "week %d has no medium-long run" % w.number, week=w.number)
    if eligible and (len(eligible) - len(missing)) / float(len(eligible)) < p.cfg["mlr_min_coverage"]:
        r.fail("mlr", "only %d of %d build weeks have a medium-long run; it should appear in most weeks"
               % (len(eligible) - len(missing), len(eligible)))
    for w in eligible:
        if not w.has("long"):
            r.warn("long_run", "week %d has no long run" % w.number, week=w.number)


def check_holidays(p, r):
    for d in p.days:
        if d.cls == HARD and not d.has("race"):
            key = "%02d-%02d" % (d.date.month, d.date.day)
            if key in p.holidays or d.date.isoformat() in p.holidays:
                r.warn("holiday", "hard session (%s) on a holiday, %s; consider swapping days"
                       % (d.types(), label(d)), week=d.week, date=d.date)


def validate(raw, overrides=None):
    """Validate a plan dict. Returns a Report. Raises InputError on unreadable input."""
    p = Plan(raw, overrides)
    r = Report()
    check_calendar(p, r)
    race_idx = find_race(p, r)
    pre = p.weeks[:race_idx + 1] if race_idx is not None else [w for w in p.weeks if w.phase != "recovery"]
    check_phases(p, pre, r)
    peak = check_volume(p, pre, r)
    check_taper(p, pre, race_idx, peak, r)
    check_spacing(p, r)
    check_doubles(p, r)
    check_format(p, r)
    check_key_runs(p, pre, r)
    check_holidays(p, r)
    first = p.days[0] if p.days else None
    r.summary = {
        "race": p.race_name,
        "race_date": p.race_date.isoformat(),
        "units": p.units,
        "weeks": len(p.weeks),
        "start": first.date.isoformat() if first else None,
        "week_starts_on": WEEKDAYS[first.date.weekday()] if first else None,
        "peak_volume": round(peak.mid, 1) if peak else None,
        "peak_week": peak.number if peak else None,
        "race_week": p.weeks[race_idx].number if race_idx is not None else None,
        "weekly_volume": [round(w.mid, 1) for w in p.weeks],
    }
    return r


# ---------------------------------------------------------------- CLI

SCHEMA = """Plan JSON format for validate_plan.py

{
  "units": "mi",                       # "mi" (default) or "km"
  "race": {"name": "London Marathon", "date": "2027-04-25"},
  "holidays": ["2027-01-18"],          # optional extra dates ("YYYY-MM-DD" or "MM-DD")
  "config": {"ramp_max": 0.12},        # optional overrides (see below)
  "weeks": [
    {"week": 1, "phase": "endurance", "days": [      # exactly 7 consecutive days
      {"date": "2026-12-21", "sessions": []},         # empty list = rest day
      {"date": "2026-12-22", "sessions": [{"type": "ga", "distance": [7, 8], "strides": 6}]},
      {"date": "2026-12-23", "sessions": [{"type": "mlr", "distance": [10, 11]}]}
    ]}
  ]
}

Session types: %(types)s
  rest, xt (cross-training) need no distance. Every run except "race" needs
  "distance": [low, high]. Two sessions in one day = a double.
Optional session fields:
  "mp_distance": [low, high]   MP segment inside a long run / MLR / GA (makes it hard)
  "lt_minutes": [low, high]    required for "lt"
  "reps": "5 x 1000 m ..."     required for "vo2"; optional for "speed"
  "race_distance": "10K"       required for "tuneup"
Phases, in order: %(phases)s
  The race is the last day of the last non-recovery week; only "recovery"
  weeks may follow it.
Day classes: hard = lt, vo2, tuneup, race, any session with mp_distance;
  moderate = long, mlr, speed; easy = ga, recovery, xt; rest = rest/empty.

Config keys and defaults (%(units)s):
%(config)s
Exit codes: 0 pass (warnings allowed), 1 rule failures, 2 bad input.
"""


def schema_text():
    lines = []
    for units in ("mi", "km"):
        cfg = dict(DEFAULTS)
        cfg.update(UNIT_DEFAULTS[units])
        if units == "mi":
            for k in sorted(cfg):
                lines.append("  %-20s %s" % (k, json.dumps(cfg[k])))
        else:
            lines.append("  (km: %s)" % ", ".join("%s=%s" % (k, fmt(v)) for k, v in sorted(UNIT_DEFAULTS["km"].items())))
    return SCHEMA % {"types": ", ".join(SESSION_TYPES), "phases": " > ".join(PHASES),
                     "units": "mi", "config": "\n".join(lines)}


def load(path):
    try:
        if path == "-":
            text = sys.stdin.read()
        else:
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
    except OSError as exc:
        raise InputError("can't read %s: %s" % (path, exc))
    try:
        return json.loads(text)
    except ValueError as exc:
        raise InputError("not valid JSON: %s" % exc)


def parse_sets(items):
    out = {}
    for item in items:
        if "=" not in item:
            raise InputError("--set expects KEY=VALUE, got %r" % item)
        key, value = item.split("=", 1)
        try:
            out[key.strip()] = json.loads(value)
        except ValueError:
            raise InputError("--set %s: value must be a number or JSON list, got %r" % (key, value))
    return out


def render_text(report):
    s = report.summary
    head = "PASS" if report.ok else "FAIL"
    out = ["validate_plan: %s (%d failure(s), %d warning(s))"
           % (head, len(report.failures), len(report.warnings)),
           "Plan: %s weeks from %s %s, %s on %s, peak %s %s (week %s)"
           % (s["weeks"], s["week_starts_on"], s["start"], s["race"], s["race_date"],
              fmt(s["peak_volume"] or 0), s["units"], s["peak_week"])]
    for kind, issues in (("FAIL", report.failures), ("WARN", report.warnings)):
        for i in issues:
            out.append("%s  %-16s %s" % (kind, i.rule, i.message))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a marathon plan JSON against this skill's rules.")
    ap.add_argument("plan", nargs="?", help="path to plan JSON, or - for stdin")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--schema", action="store_true", help="print the plan format and exit")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="override a config value, e.g. --set ramp_max=0.12")
    args = ap.parse_args(argv)
    if args.schema:
        print(schema_text())
        return 0
    if not args.plan:
        ap.error("a plan file is required (or --schema)")
    try:
        report = validate(load(args.plan), parse_sets(args.set))
    except InputError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            sys.stderr.write("validate_plan: bad input: %s\n" % exc)
        return 2
    print(json.dumps(report.as_dict(), indent=2) if args.json else render_text(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
