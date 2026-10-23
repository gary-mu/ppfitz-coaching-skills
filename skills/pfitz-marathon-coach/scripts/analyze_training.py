#!/usr/bin/env python3
"""Review a runner's actual training against this skill's rules and, optionally, their plan.

Python 3.8+ standard library only. No network access. Files never leave the machine.

Usage:
    python3 scripts/analyze_training.py private/export.zip --race HM=1:32:00 --max-hr 186
    python3 scripts/analyze_training.py runs/ --plan plan.json --cp 305 --since 2027-01-04
    python3 scripts/analyze_training.py activities.json --goal-time 3:15:00 --json

Inputs are anything scripts/workout_import.py reads (FIT, GPX, TCX, a Strava export,
a CSV log, activities.json). Zones come from scripts/paces.py; without a race, goal or
CP the review covers volume and structure only.

What it does:
  1. classifies each run (recovery, GA, long, MLR, MP, LT, VO2max, tune-up) from its
     stream (power or pace), its laps, or its summary;
  2. summarizes each week (volume, long run, MLR, quality sessions);
  3. checks the training itself against the plan rules (hard-day spacing, recovery
     after long runs, doubles, ramp) by reusing validate_plan.py;
  4. checks intensity (easy runs too fast, long runs too fast, LT work too hard,
     heart-rate drift on long runs);
  5. with --plan, compares planned and actual weeks and key sessions;
  6. lists findings (most important first) and suggested next steps.

The thresholds are this skill's own defaults (docs/VERIFY.md, section A).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paces  # noqa: E402
import validate_plan as vp  # noqa: E402
import workout_import as wi  # noqa: E402

MILE_M = paces.MILE_M
CFG = {
    "long_min_m": 12 * MILE_M,       # the week's longest run counts as the long run from here
    "long_always_m": 17 * MILE_M,    # any run this long is a long run
    "mlr_min_m": 10 * MILE_M,        # other runs this long are medium-long runs
    "lt_min_s": 12 * 60,             # LT-level work needed to call a run an LT session
    "vo2_min_reps": 3,               # VO2-level reps (90 s - 8 min) for a VO2max session
    "mp_min_m": 3 * MILE_M,          # MP-level distance for an MP segment
    "easy_fast_share": 0.25,         # flag when this share of easy runs is too fast
    "decoupling_pct": 5.0,           # HR drift on steady long runs worth mentioning
    "tolerance": 0.02,               # 2% slack on zone edges
    "under_plan": 0.85, "over_plan": 1.10,
}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "good": 3}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class InputError(Exception):
    pass


# ---------------------------------------------------------------- helpers

def fmt_dist(m, units):
    return "%.1f %s" % (m / (MILE_M if units == "mi" else 1000.0), units)


def fmt_min(s):
    return "%d min" % round(s / 60.0)


def day_label(iso):
    d = dt.date.fromisoformat(iso)
    return "%s %s" % (("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[d.weekday()], iso)


def pace_of(run):
    if run.get("distance_m") and run.get("moving_s"):
        return run["moving_s"] / run["distance_m"]
    return None


# ---------------------------------------------------------------- classification

class Levels:
    """Turns pace (s/m) or power (W) into zone levels: 0 below MP, 1 MP, 2 LT, 3 VO2."""

    def __init__(self, z, use_power, tol):
        self.z, self.use_power, self.tol = z, use_power, tol
        b = z["bands"]
        # Level edges: just below MP's slow end, then halfway between neighbouring zones, so an
        # effort at the top of one zone isn't pulled into the next.
        if use_power:
            self.edges = [b["mp"]["power"][0] * (1 - tol),
                          (b["mp"]["power"][1] + b["lt"]["power"][0]) / 2.0,
                          (b["lt"]["power"][1] + b["vo2"]["power"][0]) / 2.0]
        else:  # pace in s/m: faster = smaller
            self.edges = [b["mp"]["pace"][1] * (1 + tol),
                          (b["mp"]["pace"][0] + b["lt"]["pace"][1]) / 2.0,
                          (b["lt"]["pace"][0] + b["vo2"]["pace"][1]) / 2.0]

    def level(self, value):
        if value is None:
            return 0
        lvl = 0
        for i, edge in enumerate(self.edges, 1):
            ok = value >= edge if self.use_power else value <= edge
            if ok:
                lvl = i
        return lvl


def zone_blocks(run, levels):
    """Blocks of MP-or-faster running from the 1-s stream, each with a level."""
    s = run.get("_stream")
    if not s:
        return None
    if levels.use_power:
        if not s["power"] or sum(1 for p in s["power"] if p) < 0.5 * len(s["t"]):
            return None
        metric = wi.rolling([p if p else None for p in s["power"]], 30)
    else:
        sp = wi.speed_series(s)
        if sp is None or run.get("treadmill"):
            return None
        metric = [1.0 / v if v and v > 0.5 else None for v in sp]
    flags = [m and levels.level(v) >= 1 for v, m in zip(metric, s["moving"])]
    out = []
    for a, b in wi.find_blocks(flags, 60, 20):
        vals = [metric[i] for i in range(a, b) if metric[i] is not None]
        avg = sum(vals) / float(len(vals)) if vals else None
        blk = wi.describe_block(s, a, b)
        blk["level"] = levels.level(avg)
        blk["metric"] = avg
        out.append(blk)
    return out


def lap_blocks(run, levels):
    out = []
    for lap in run.get("laps") or []:
        dur, dist = lap.get("duration_s"), lap.get("distance_m")
        if not dur or dur < 45:
            continue
        if levels.use_power:
            value = lap.get("avg_power")
        else:
            value = dur / dist if dist and not run.get("treadmill") else None
        lvl = levels.level(value)
        if lvl:
            out.append({"duration_s": dur, "distance_m": dist, "avg_hr": lap.get("avg_hr"),
                        "avg_power": lap.get("avg_power"), "level": lvl, "metric": value})
    return out


MP_HINT = re.compile(r"\bMP\b|marathon[ -]pace", re.I)
LT_HINT = re.compile(r"threshold|\bLT\b|tempo|cruise", re.I)
EASY_HINT = re.compile(r"opener|priming|shakeout|strides|recovery|\beasy\b|\bEZ\b", re.I)


def classify_run(run, z, cfg):
    """Sets run['type'], run['detail'] and run['basis']."""
    run["detail"], run["blocks"] = {}, []
    name = (run.get("name") or "").lower()
    pace = pace_of(run)
    use_power = bool(z and "power" in z["bands"]["ga"] and run.get("avg_power"))
    levels = Levels(z, use_power, cfg["tolerance"]) if z else None
    blocks, basis = None, "summary"
    if levels:
        blocks = zone_blocks(run, levels)
        basis = ("power stream" if use_power else "pace stream") if blocks is not None else basis
        if blocks is None and use_power:  # power missing for part of the run: try pace
            pace_levels = Levels(z, False, cfg["tolerance"])
            blocks = zone_blocks(run, pace_levels)
            if blocks is not None:
                levels, basis = pace_levels, "pace stream"
        if blocks is None and run.get("laps"):
            blocks, basis = lap_blocks(run, levels), "laps"
    elif run.get("efforts"):
        basis = "efforts (no zones)"
    run["basis"] = basis
    blocks = blocks or []
    # The runner's own workout title settles MP-vs-LT calls at the zone boundary.
    if MP_HINT.search(name) and not any(b["level"] == 3 for b in blocks):
        for b in blocks:
            if b["level"] == 2:
                b["level"] = 1
        run["detail"]["mp_hint"] = True
    elif LT_HINT.search(name):
        for b in blocks:
            if b["level"] == 1 and b["duration_s"] >= 90:
                b["level"] = 2
    if EASY_HINT.search(name):
        blocks = [b for b in blocks if b["duration_s"] < 90]  # openers / strides: pickups only
    run["blocks"] = blocks

    race_like = re.search(r"\b(race|parkrun|tune.?up|5k|8k|10k|15k|half marathon|10 ?mile)\b", name) \
        and not re.search(r"pace|tempo|interval|workout|training|threshold", name)
    if run.get("race_flag") or (race_like and z and pace and pace <= z["mp"] * (1 + cfg["tolerance"])):
        run["type"] = "race" if (run.get("distance_m") or 0) >= 40000 else "tuneup"
        return run

    vo2_reps = [b for b in blocks if b["level"] == 3 and 90 <= b["duration_s"] <= 480]
    lt_s = sum(b["duration_s"] for b in blocks
               if b["duration_s"] >= 90 and (b["level"] == 2 or (b["level"] == 3 and b["duration_s"] > 480)))
    mp_m = sum(b["distance_m"] or 0 for b in blocks if b["level"] == 1)
    strides = [b for b in blocks if b["level"] >= 2 and b["duration_s"] < 90]
    if strides:
        run["detail"]["pickups"] = len(strides)
    if not levels and run.get("efforts"):  # no zones: fall back to the run's own contrast
        eff = run["efforts"]
        reps = [e for e in eff if 90 <= e["duration_s"] <= 480]
        blocks_4min = [e for e in eff if e["duration_s"] > 240]
        long_eff = sum(e["duration_s"] for e in blocks_4min)
        if len(blocks_4min) == 1 and not clearly_harder(run, blocks_4min[0]):
            long_eff = 0  # one long, slightly faster stretch: a progression run, not a tempo
        if len(reps) >= cfg["vo2_min_reps"] and long_eff < cfg["lt_min_s"]:
            run["type"], run["detail"]["reps"], run["detail"]["zone_unknown"] = "vo2", len(reps), True
            return run
        if long_eff >= cfg["lt_min_s"]:
            run["type"], run["detail"]["lt_minutes"], run["detail"]["zone_unknown"] = "lt", round(long_eff / 60.0), True
            return run
    if len(vo2_reps) >= cfg["vo2_min_reps"]:
        run["type"] = "vo2"
        run["detail"]["reps"] = len(vo2_reps)
        run["detail"]["rep_s"] = round(sum(b["duration_s"] for b in vo2_reps) / len(vo2_reps))
        return run
    if lt_s >= cfg["lt_min_s"]:
        run["type"] = "lt"
        run["detail"]["lt_minutes"] = round(lt_s / 60.0)
        return run
    if mp_m >= cfg["mp_min_m"]:
        run["detail"]["mp_m"] = round(mp_m)
    run["type"] = "easy"  # refined per week (long / mlr / ga / recovery)
    return run


def clearly_harder(run, effort, ratio=1.12):
    """Is a single effort block clearly harder than the run's average (power, else pace)?"""
    if effort.get("avg_power") and run.get("avg_power"):
        return effort["avg_power"] >= ratio * run["avg_power"]
    p = pace_of(run)
    if effort.get("distance_m") and effort.get("duration_s") and p:
        return p / (effort["duration_s"] / effort["distance_m"]) >= ratio
    return False


def refine_week_types(runs, z, cfg):
    """Long run, MLR, GA or recovery for runs without a quality session."""
    candidates = [r for r in runs if r["type"] in ("easy", "lt", "vo2")]
    longest = max(candidates, key=lambda r: r.get("distance_m") or 0, default=None)
    for r in candidates:
        d = r.get("distance_m") or 0
        if d >= cfg["long_always_m"] or (r is longest and d >= cfg["long_min_m"]):
            r["type"] = "long"  # quality inside a long run stays in r["detail"]
    for r in [r for r in runs if r["type"] == "easy"]:
        d = r.get("distance_m") or 0
        if d >= cfg["mlr_min_m"]:
            r["type"] = "mlr"
        else:
            r["type"] = "ga"
            if z and is_recovery(r, z):
                r["type"] = "recovery"
        if r["detail"].get("mp_m") and r["type"] in ("ga", "recovery"):
            r["type"] = "ga"


def is_recovery(run, z):
    b = z["bands"]["recovery"]
    if run.get("avg_hr") and b.get("hr") and b["hr"][1]:
        return run["avg_hr"] <= b["hr"][1]
    p = pace_of(run)
    return bool(p and b["pace"][0] and p >= b["pace"][0])


def effort_above(run, z, zone, check_hr=True, tol=0.02):
    """(True, evidence) when the run's average effort is above the zone's ceiling."""
    b = z["bands"][zone]
    if check_hr and run.get("avg_hr") and b.get("hr") and b["hr"][1]:
        if run["avg_hr"] > b["hr"][1]:
            easy_power = z["bands"]["recovery"].get("power", [None, None])[1]
            if run.get("avg_power") and easy_power and run["avg_power"] <= easy_power:
                # HR says hard but power is at recovery level: more likely a bad HR reading than a
                # hard run. (Heat or fatigue can raise HR too, so only flag clear mismatches.)
                run["hr_suspect"] = True
                return False, "avg HR %d above %d, but power %d W is easy" % (run["avg_hr"], b["hr"][1], run["avg_power"])
            return True, "avg HR %d > %d" % (run["avg_hr"], b["hr"][1])
        return False, "avg HR %d" % run["avg_hr"]
    if run.get("avg_power") and b.get("power") and b["power"][1]:
        if run["avg_power"] > b["power"][1] * (1 + tol):
            return True, "avg power %d W > %d W" % (run["avg_power"], b["power"][1])
        return False, "avg power %d W" % run["avg_power"]
    p = pace_of(run)
    if p and b["pace"][0] and not run.get("treadmill"):
        if p < b["pace"][0] * (1 - tol):
            return True, "avg pace %s faster than %s" % (paces.fmt_pace(p), paces.fmt_pace(b["pace"][0]))
        return False, "avg pace %s" % paces.fmt_pace(p)
    return False, None


HARDNESS = {"recovery": "easy", "ga": "easy", "mlr": "moderate", "long": "moderate", "lt": "hard",
            "vo2": "hard", "tuneup": "hard", "race": "hard", "xt": "easy"}


def hardness(run):
    d = run["detail"]
    if run["type"] in ("long", "mlr", "ga") and (d.get("mp_m") or d.get("lt_minutes") or d.get("reps")):
        return "hard"
    return HARDNESS.get(run["type"], "easy")


# ---------------------------------------------------------------- split sessions

SPLIT_GAP_S = 60 * 60


def merge_split_sessions(acts):
    """A run saved as two files (watch stopped mid-workout) is one session, not a double.
    Same-day runs less than an hour apart are joined, streams included."""
    out = []
    for a in acts:
        prev = out[-1] if out else None
        if prev is not None and prev["sport"] == "run" == a["sport"] and prev["date"] == a["date"]:
            sp, sa = wi._span(prev), wi._span(a)
            if sp and sa and 0 <= (sa[0] - sp[1]).total_seconds() < SPLIT_GAP_S:
                out[-1] = join_runs(prev, a)
                continue
        out.append(a)
    return out


def join_runs(a, b):
    m = dict(a)
    m["parts"] = a.get("parts", 1) + 1
    m["file"] = "%s + %s" % (a.get("file"), b.get("file"))
    for k in ("distance_m", "moving_s"):
        m[k] = (a.get(k) or 0) + (b.get(k) or 0) or None
    sa, sb = wi._span(a), wi._span(b)
    m["elapsed_s"] = (sb[1] - sa[0]).total_seconds()
    for k in ("avg_hr", "avg_power"):
        parts = [(x.get(k), x.get("moving_s") or 0) for x in (a, b) if x.get(k)]
        w = sum(t for _, t in parts)
        m[k] = round(sum(v * t for v, t in parts) / w) if parts and w else (parts[0][0] if parts else None)
    m["max_hr"] = max([x.get("max_hr") or 0 for x in (a, b)]) or None
    m["laps"] = (a.get("laps") or []) + (b.get("laps") or [])
    m["efforts"] = (a.get("efforts") or []) + (b.get("efforts") or [])
    s1, s2 = a.get("_stream"), b.get("_stream")
    if s1 and s2 and (s1["dist"] is None) == (s2["dist"] is None):
        off = s1["dist"][-1] if s1["dist"] is not None else 0
        n = len(s1["t"])
        m["_stream"] = {"t": s1["t"] + [n + t for t in s2["t"]],
                        "dist": (s1["dist"] + [off + d for d in s2["dist"]]) if s1["dist"] is not None else None,
                        "hr": s1["hr"] + s2["hr"], "power": (s1["power"] or [None] * n) + (s2["power"] or [None] * len(s2["t"])),
                        "moving": s1["moving"] + s2["moving"]}
    else:
        m["_stream"] = s1 or s2
    m["decoupling_pct"] = None
    return m


# ---------------------------------------------------------------- weeks

def week_start_of(d, start_weekday):
    return d - dt.timedelta(days=(d.weekday() - start_weekday) % 7)


def build_weeks(acts, start_weekday, since=None, until=None):
    dates = [dt.date.fromisoformat(a["date"]) for a in acts]
    first = dt.date.fromisoformat(since) if since else min(dates)
    last = dt.date.fromisoformat(until) if until else max(dates)
    ws = week_start_of(first, start_weekday)
    weeks = []
    while ws <= last:
        we = ws + dt.timedelta(days=6)
        days = {(ws + dt.timedelta(days=i)).isoformat(): [] for i in range(7)}
        for a in acts:
            if a["date"] in days:
                days[a["date"]].append(a)
        # Without --since/--until, allow one quiet day at either end (e.g. a Monday rest day).
        slack = 0 if since else 1
        slack_end = 0 if until else 1
        partial = (first - ws).days > slack or (we - last).days > slack_end
        weeks.append({"start": ws.isoformat(), "end": we.isoformat(), "days": days, "partial": partial})
        ws += dt.timedelta(days=7)
    return weeks


def week_stats(week, units):
    runs = [a for d in week["days"].values() for a in d if a["sport"] == "run"]
    vol = sum(r.get("distance_m") or 0 for r in runs)
    quality = [r for r in runs if hardness(r) == "hard"]
    longest = max(runs, key=lambda r: r.get("distance_m") or 0, default=None)
    week.update({
        "runs": len(runs), "volume_m": vol,
        "long_m": (longest.get("distance_m") or 0) if longest is not None and longest["type"] == "long" else 0,
        "longest_m": (longest.get("distance_m") or 0) if longest is not None else 0,
        "mlr": sum(1 for r in runs if r["type"] == "mlr"),
        "race_m": max([r.get("distance_m") or 0 for r in runs if r["type"] in ("tuneup", "race")
                       and (r.get("distance_m") or 0) >= 15000] or [0]),
        "quality": ["%s %s" % (r["date"], describe_type(r)) for r in quality],
        "xt_s": sum(a.get("moving_s") or 0 for d in week["days"].values() for a in d if a["sport"] != "run"),
    })
    return week


def describe_type(r):
    d = r["detail"]
    t = r["type"]
    if t == "lt":
        return "LT %s min%s" % (d.get("lt_minutes"), " (zone unknown)" if d.get("zone_unknown") else "")
    if t == "vo2":
        return "VO2max %d reps%s" % (d.get("reps", 0), " (zone unknown)" if d.get("zone_unknown") else "")
    if t == "long" and d.get("lt_minutes"):
        return "long run with %s min LT" % d["lt_minutes"]
    if t == "long" and d.get("reps"):
        return "long run with %d fast reps" % d["reps"]
    if d.get("mp_m"):
        return "%s with %s at MP" % ({"long": "long run", "mlr": "MLR", "ga": "GA run"}.get(t, t),
                                      "%.1f mi" % (d["mp_m"] / MILE_M))
    return {"tuneup": "tune-up race", "race": "race", "long": "long run", "mlr": "MLR", "ga": "GA",
            "recovery": "recovery"}.get(t, t)


# ---------------------------------------------------------------- method checks via validate_plan

def as_plan(weeks, units):
    raw_weeks = []
    for i, w in enumerate(weeks, 1):
        days = []
        for date, acts in w["days"].items():
            sessions = []
            for a in acts:
                if a["sport"] != "run":
                    sessions.append({"type": "xt"})
                    continue
                d = (a.get("distance_m") or 0) / (MILE_M if units == "mi" else 1000.0)
                t = a["type"] if a["type"] in vp.SESSION_TYPES else "ga"
                s = {"type": t, "distance": [round(d, 2), round(d, 2)]}
                if a["detail"].get("mp_m"):
                    mp = a["detail"]["mp_m"] / (MILE_M if units == "mi" else 1000.0)
                    s["mp_distance"] = [round(mp, 2), round(mp, 2)]
                sessions.append(s)
            days.append({"date": date, "sessions": sessions})
        raw_weeks.append({"week": i, "phase": "base", "days": days})
    return vp.Plan({"units": units, "race": {"date": weeks[-1]["end"]}, "weeks": raw_weeks})


def method_findings(weeks, units, findings):
    plan = as_plan(weeks, units)
    r = vp.Report()
    vp.check_spacing(plan, r)
    vp.check_doubles(plan, r)
    names = {"consecutive_hard": "Hard days back to back", "streak": "Too many demanding days in a row",
             "after_long": "No easy day after a long run", "after_quality": "Long run right after a quality day",
             "before_race": "Demanding day right before a race", "doubles": "Doubles at low mileage"}
    for issue in r.failures:
        findings.append({"id": issue.rule, "severity": "medium", "title": names.get(issue.rule, issue.rule),
                         "detail": issue.message, "date": issue.date.isoformat() if issue.date else None})
    full = [w for w in weeks if not w["partial"]]
    best = None
    for w in full:
        if best and w["volume_m"] > max(best * 1.10, best + (3 * MILE_M if units == "mi" else 5000)):
            findings.append({"id": "ramp", "severity": "medium", "title": "Big jump in weekly volume",
                             "detail": "week of %s: %s, %d%% above the highest earlier week (%s)" % (
                                 w["start"], fmt_dist(w["volume_m"], units), round(100 * (w["volume_m"] / best - 1)),
                                 fmt_dist(best, units))})
        best = w["volume_m"] if best is None else max(best, w["volume_m"])
    if full:
        no_long = [w["start"] for w in full if not w["long_m"] and not w.get("race_m")]
        no_mlr = [w["start"] for w in full if not w["mlr"]]
        if no_mlr:
            findings.append({"id": "missing_mlr", "severity": "medium" if len(no_mlr) > len(full) / 2 else "low",
                             "title": "No medium-long run in %d of %d full weeks" % (len(no_mlr), len(full)),
                             "detail": "The midweek MLR (about 10-15 mi) is the method's signature session. "
                                       "Weeks without one: %s" % ", ".join(no_mlr)})
        else:
            findings.append({"id": "mlr_ok", "severity": "good", "title": "A medium-long run every full week",
                             "detail": ""})
        if no_long:
            findings.append({"id": "missing_long", "severity": "medium" if len(no_long) > len(full) / 2 else "low",
                             "title": "No long run (12+ mi) in %d of %d full weeks" % (len(no_long), len(full)),
                             "detail": "Weeks: %s" % ", ".join(no_long)})


# ---------------------------------------------------------------- intensity checks

def intensity_findings(runs, z, cfg, units, findings):
    easy = [r for r in runs if r["type"] in ("ga", "recovery") and not r["detail"].get("mp_m")]
    too_fast, judged = [], 0
    for r in easy:
        above, ev = effort_above(r, z, "ga")
        if ev:
            judged += 1
        if above:
            too_fast.append("%s %s (%s)" % (day_label(r["date"]), fmt_dist(r.get("distance_m") or 0, units), ev))
    if judged and len(too_fast) / float(judged) >= cfg["easy_fast_share"]:
        ceiling = z["bands"]["ga"]
        limit = ("%d bpm" % ceiling["hr"][1]) if ceiling.get("hr") else (
            "%d W" % ceiling["power"][1] if ceiling.get("power") else
            "%s/%s" % (paces.fmt_pace(ceiling["pace"][0], units), units))
        findings.append({"id": "easy_too_fast", "severity": "high",
                         "title": "%d of %d easy runs were harder than general-aerobic effort" % (len(too_fast), judged),
                         "detail": "Ceiling %s. Runs: %s" % (limit, "; ".join(too_fast[:6])),
                         "fix": "keep easy and recovery days under %s" % limit})
    elif judged:
        findings.append({"id": "easy_ok", "severity": "good",
                         "title": "Easy runs mostly stayed easy (%d of %d within the GA ceiling)" % (judged - len(too_fast), judged),
                         "detail": ""})
    for r in runs:
        if r["type"] == "long" and not r["detail"].get("mp_m"):
            above, ev = effort_above(r, z, "long")
            if above:
                findings.append({"id": "long_too_fast", "severity": "medium",
                                 "title": "Long run on %s was faster than long-run effort" % day_label(r["date"]),
                                 "detail": ev, "date": r["date"]})
        if r["type"] == "lt":
            hot = [b for b in r["blocks"] if b["level"] == 3 and b["duration_s"] > 180]
            if hot:
                findings.append({"id": "lt_too_hard", "severity": "medium",
                                 "title": "Threshold work on %s drifted into VO2max effort" % day_label(r["date"]),
                                 "detail": "%d of the LT blocks were at VO2max level. LT should feel comfortably "
                                           "hard, not like a 5K." % len(hot), "date": r["date"]})
            else:
                findings.append({"id": "lt_ok", "severity": "good",
                                 "title": "LT session on %s was in the threshold band (%s min)" % (
                                     day_label(r["date"]), r["detail"].get("lt_minutes")), "detail": ""})
        if r["type"] == "long" and r.get("decoupling_pct") is not None and not r["blocks"] \
                and r["decoupling_pct"] > cfg["decoupling_pct"]:
            findings.append({"id": "hr_drift", "severity": "low",
                             "title": "Heart rate drifted %.1f%% on the long run on %s" % (r["decoupling_pct"], day_label(r["date"])),
                             "detail": "Pace per heartbeat fell from the first half to the second. Common causes: "
                                       "starting too fast, heat, under-fueling, or endurance that isn't there yet.",
                             "date": r["date"]})


# ---------------------------------------------------------------- plan adherence

def plan_adherence(plan_raw, weeks, units, findings, upto):
    """Compare plan weeks inside the analyzed period (first analyzed week .. upto) with what was run."""
    p = vp.Plan(plan_raw)
    frm = weeks[0]["start"]
    acts_by_date = {}
    for w in weeks:
        for date, acts in w["days"].items():
            acts_by_date[date] = [a for a in acts if a["sport"] == "run"]
    rows, missed, modified = [], [], []
    for pw in p.weeks:
        if not pw.days or pw.days[0].date.isoformat() > upto or pw.days[-1].date.isoformat() < frm:
            continue
        in_range = lambda iso: frm <= iso <= upto  # noqa: E731
        dates = [d.date.isoformat() for d in pw.days if in_range(d.date.isoformat())]
        actual = sum(a.get("distance_m") or 0 for d in dates for a in acts_by_date.get(d, []))
        factor = MILE_M if p.units == "mi" else 1000.0
        lo = sum(s.distance[0] for d in pw.days if in_range(d.date.isoformat()) for s in d.sessions
                 if s.is_run and s.distance) * factor
        hi = sum(s.distance[1] for d in pw.days if in_range(d.date.isoformat()) for s in d.sessions
                 if s.is_run and s.distance) * factor
        status = "on plan"
        if lo and actual < lo * CFG["under_plan"]:
            status = "under"
        elif hi and actual > hi * CFG["over_plan"]:
            status = "over"
        used = set()
        for d in pw.days:
            iso = d.date.isoformat()
            if not in_range(iso):
                continue
            for s in d.sessions:
                if s.type not in ("long", "mlr", "lt", "vo2", "tuneup", "race") and s.mp is None:
                    continue
                cands = [(iso, a) for a in acts_by_date.get(iso, [])]
                near = [(x.isoformat(), a) for x in (d.date - dt.timedelta(days=1), d.date + dt.timedelta(days=1))
                        if x.isoformat() <= upto for a in acts_by_date.get(x.isoformat(), [])]
                match = next(((di, a) for di, a in cands + near if id(a) not in used and same_kind(s, a)), None)
                label = "%s %s" % (day_label(iso), s.type + (" + MP" if s.mp else ""))
                if match:
                    used.add(id(match[1]))
                    a = match[1]
                    short = s.distance and (a.get("distance_m") or 0) < s.distance[0] * factor * 0.8
                    if short:
                        modified.append("%s: ran %s, planned %s-%s" % (label, fmt_dist(a.get("distance_m") or 0, units),
                                                                       vp.fmt(s.distance[0]), vp.fmt(s.distance[1])))
                else:
                    other = acts_by_date.get(iso, [])
                    if other:
                        modified.append("%s: ran %s instead" % (label, ", ".join(describe_type(a) for a in other)))
                    else:
                        missed.append(label)
        rows.append({"week": pw.number, "start": pw.days[0].date.isoformat(), "planned_m": [lo, hi],
                     "actual_m": actual, "status": status})
    if not rows:
        return None
    if missed:
        findings.append({"id": "missed_key", "severity": "high" if len(missed) >= 2 else "medium",
                         "title": "%d planned key session(s) not done" % len(missed), "detail": "; ".join(missed)})
    if modified:
        findings.append({"id": "changed_key", "severity": "low",
                         "title": "%d key session(s) changed or cut short" % len(modified), "detail": "; ".join(modified)})
    under = [r for r in rows if r["status"] == "under"]
    over = [r for r in rows if r["status"] == "over"]
    if len(under) >= 2:
        findings.append({"id": "under_plan", "severity": "high" if len(under) >= 3 else "medium",
                         "title": "Below planned volume in %d week(s)" % len(under),
                         "detail": ", ".join("week %d (%s of %s-%s)" % (r["week"], fmt_dist(r["actual_m"], units),
                                                                        fmt_dist(r["planned_m"][0], units),
                                                                        fmt_dist(r["planned_m"][1], units)) for r in under)})
    if over:
        findings.append({"id": "over_plan", "severity": "medium",
                         "title": "Above planned volume in %d week(s)" % len(over),
                         "detail": ", ".join("week %d" % r["week"] for r in over)})
    if not missed and not modified and not under and not over:
        findings.append({"id": "plan_ok", "severity": "good", "title": "Training matched the plan", "detail": ""})
    return rows


def same_kind(s, a):
    if s.type in ("lt", "vo2"):
        return a["type"] in ("lt", "vo2")
    if s.type in ("tuneup", "race"):
        return a["type"] in ("tuneup", "race")
    if s.type == "long":
        return a["type"] == "long"
    if s.type == "mlr":
        return a["type"] in ("mlr", "long")
    return True


# ---------------------------------------------------------------- next steps

NEXT = {
    "easy_too_fast": "Slow the easy days down: {fix}. Hard days only work if easy days are easy.",
    "missed_key": "Don't make up missed sessions. Pick up the plan from today; see the missed-workout and illness "
                  "rules in references/adaptation-rules.md.",
    "under_plan": "Volume has been under plan for several weeks. Either the tier is too high or life is in the way; "
                  "consider dropping to the next tier down or re-planning from current fitness.",
    "over_plan": "Volume is above plan. Extra miles at this stage add fatigue more than fitness; stick to the ranges.",
    "missing_mlr": "Add a midweek medium-long run (10-15 mi at long-run effort), with an easy day either side.",
    "missing_long": "Make sure each week has one long run at long-run effort.",
    "consecutive_hard": "Separate hard sessions with at least one easy day.",
    "streak": "Break up runs of demanding days with a recovery day.",
    "after_long": "Make the day after a long run a rest day or a short recovery run.",
    "lt_too_hard": "Run threshold reps in the LT band; going faster turns them into VO2max work.",
    "long_too_fast": "Run long runs at long-run effort unless the plan calls for an MP segment.",
    "hr_drift": "Start long runs slower, fuel during them, and allow for heat before judging fitness.",
    "ramp": "Hold volume steady for a week or two after a big jump.",
}


def next_steps(findings):
    out = []
    for f in findings:
        tmpl = NEXT.get(f["id"])
        if tmpl and f["severity"] != "good":
            text = tmpl.format(fix=f.get("fix", "")) if "{fix}" in tmpl else tmpl
            if text not in out:
                out.append(text)
    return out


# ---------------------------------------------------------------- main analysis

def analyze(acts, z=None, plan=None, units="mi", since=None, until=None, week_start=None, cfg=None):
    cfg = dict(CFG, **(cfg or {}))
    if not acts:
        raise InputError("no activities in the selected period")
    if week_start is None:
        if plan and plan.get("weeks") and plan["weeks"][0].get("days"):
            week_start = dt.date.fromisoformat(plan["weeks"][0]["days"][0]["date"]).weekday()
        else:
            week_start = 0
    acts = merge_split_sessions(sorted(acts, key=lambda a: (a["date"], a.get("start_utc") or "")))
    for a in acts:
        if a["sport"] == "run":
            classify_run(a, z, cfg)
        else:
            a["type"], a["detail"], a["blocks"], a["basis"] = "xt", {}, [], "summary"
    weeks = build_weeks(acts, week_start, since, until)
    for w in weeks:
        refine_week_types([a for d in w["days"].values() for a in d if a["sport"] == "run"], z, cfg)
        week_stats(w, units)
    runs = [a for a in acts if a["sport"] == "run"]
    findings = []
    method_findings(weeks, units, findings)
    notes = []
    if z:
        intensity_findings(runs, z, cfg, units, findings)
    else:
        notes.append("No race result, goal or CP given, so intensity wasn't checked. Add --race, --goal-time "
                     "or --goal-mp (plus --max-hr / --cp) for a full review.")
    adherence = None
    if plan:
        upto = until or max(a["date"] for a in acts)
        adherence = plan_adherence(plan, weeks, units, findings, upto)
    if z and z["bands"]["mp"].get("power"):
        cp = z["bands"]["lt"]["power"][1]  # LT top = 100% CP
        mp_blocks = [b for r in runs if r["detail"].get("mp_hint") for b in r["blocks"]
                     if b["level"] == 1 and b.get("avg_power") and b["duration_s"] >= 300]
        if mp_blocks and cp:
            avg = sum(b["avg_power"] * b["duration_s"] for b in mp_blocks) / float(sum(b["duration_s"] for b in mp_blocks))
            notes.append("Your MP-labelled efforts averaged %d W (%d%% of CP). This skill's MP power band is "
                         "%d-%d W (82-90%% of CP, its own mapping): check it matches how MP feels for you."
                         % (avg, round(100 * avg / cp), z["bands"]["mp"]["power"][0], z["bands"]["mp"]["power"][1]))
    suspect = [r["date"] for r in runs if r.get("hr_suspect")]
    if suspect:
        notes.append("Heart rate looked too high for the power on %s; that's usually a wrist sensor locking "
                     "onto cadence, so those runs were judged by power." % ", ".join(suspect))
    no_hr = sum(1 for r in runs if not r.get("avg_hr"))
    if no_hr:
        notes.append("%d of %d runs have no heart rate." % (no_hr, len(runs)))
    summary_only = sum(1 for r in runs if r["basis"] == "summary")
    if summary_only:
        notes.append("%d run(s) had no stream or laps, so workouts inside them can't be seen; they were "
                     "judged on averages only." % summary_only)
    if any(r.get("treadmill") for r in runs):
        notes.append("Treadmill runs: pace and distance depend on the treadmill's calibration.")
    if any(r["basis"] == "pace stream" for r in runs):
        notes.append("Pace from GPS is noisy on short reps, tree cover and tall buildings; power or laps are "
                     "more reliable for interval detection.")
    findings.sort(key=lambda f: SEVERITY_ORDER[f["severity"]])
    return {"period": {"start": weeks[0]["start"], "end": weeks[-1]["end"], "runs": len(runs),
                       "activities": len(acts)},
            "units": units, "zones": zone_summary(z, units) if z else None,
            "weeks": [{k: v for k, v in w.items() if k != "days"} for w in weeks],
            "runs": [run_view(r, units) for r in runs],
            "findings": findings, "next_steps": next_steps(findings), "plan": adherence, "data_notes": notes}


def zone_summary(z, units):
    out = {"marathon_pace": "%s/%s" % (paces.fmt_pace(z["mp"], units), units), "source": z["source"]}
    for t in ("ga", "long", "lt"):
        b = z["bands"][t]
        out[t] = {"pace": paces.pace_range(b, units)}
        if b.get("hr"):
            out[t]["hr"] = b["hr"]
        if b.get("power"):
            out[t]["power"] = b["power"]
    return out


def run_view(r, units):
    v = {k: r.get(k) for k in ("date", "name", "type", "basis", "avg_hr", "avg_power", "treadmill", "decoupling_pct",
                               "file", "source")}
    v["distance"] = round((r.get("distance_m") or 0) / (MILE_M if units == "mi" else 1000.0), 2)
    v["moving"] = paces.fmt_duration(r["moving_s"]) if r.get("moving_s") else None
    p = pace_of(r)
    v["pace"] = "%s/%s" % (paces.fmt_pace(p, units), units) if p else None
    v["session"] = describe_type(r) + (" (%d files)" % r["parts"] if r.get("parts") else "")
    v["detail"] = r["detail"]
    v["hardness"] = hardness(r)
    return v


# ---------------------------------------------------------------- output

def render(rep):
    u = rep["units"]
    lines = ["# Training review: %s to %s (%d runs)" % (rep["period"]["start"], rep["period"]["end"],
                                                        rep["period"]["runs"]), ""]
    if rep["zones"]:
        z = rep["zones"]
        bits = ["MP %s (from %s)" % (z["marathon_pace"], z["source"]), "GA %s" % z["ga"]["pace"]]
        if "hr" in z["ga"]:
            bits.append("GA HR up to %d bpm" % z["ga"]["hr"][1])
        if "power" in z["ga"]:
            bits.append("GA power up to %d W" % z["ga"]["power"][1])
        bits.append("LT %s" % z["lt"]["pace"])
        lines += ["Zones: " + "; ".join(bits), ""]
    lines += ["## Weeks", "", "| Week of | Runs | Volume | Long run | MLRs | Quality |", "| --- | --- | --- | --- | --- | --- |"]
    for w in rep["weeks"]:
        lines.append("| %s%s | %d | %s | %s | %d | %s |" % (
            w["start"], " (partial)" if w["partial"] else "", w["runs"], fmt_dist(w["volume_m"], u),
            fmt_dist(w["long_m"], u) if w["long_m"] else "-", w["mlr"], "; ".join(w["quality"]) or "-"))
    if rep["plan"]:
        lines += ["", "## Against the plan", "", "| Plan week | Planned | Actual | Status |", "| --- | --- | --- | --- |"]
        for r in rep["plan"]:
            lines.append("| %d (%s) | %s-%s | %s | %s |" % (r["week"], r["start"], fmt_dist(r["planned_m"][0], u),
                                                          fmt_dist(r["planned_m"][1], u), fmt_dist(r["actual_m"], u),
                                                          r["status"]))
    lines += ["", "## Runs", "", "| Date | Session | Distance | Pace | HR | Power | Read from |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rep["runs"]:
        lines.append("| %s | %s | %.1f %s | %s | %s | %s | %s |" % (
            r["date"], r["session"], r["distance"], u, r["pace"] or "-", r["avg_hr"] or "-",
            "%d W" % r["avg_power"] if r["avg_power"] else "-", r["basis"]))
    issues = [f for f in rep["findings"] if f["severity"] != "good"]
    good = [f for f in rep["findings"] if f["severity"] == "good"]
    lines += ["", "## Findings (most important first)", ""]
    lines += ["- **[%s] %s.** %s" % (f["severity"], f["title"], f["detail"]) for f in issues] or ["- Nothing to flag."]
    if good:
        lines += ["", "## Going well", ""] + ["- %s" % f["title"] for f in good]
    if rep["next_steps"]:
        lines += ["", "## Suggested next steps", ""] + ["%d. %s" % (i, s) for i, s in enumerate(rep["next_steps"], 1)]
    if rep["data_notes"]:
        lines += ["", "## Data notes", ""] + ["- " + n for n in rep["data_notes"]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Review actual training against the plan rules.")
    ap.add_argument("paths", nargs="+", help="workout files, folders, a Strava export, or activities.json")
    ap.add_argument("--plan", help="plan.json to compare against")
    ap.add_argument("--race", help="recent race, e.g. HM=1:32:00")
    ap.add_argument("--goal-time", help="goal marathon time, e.g. 3:15:00")
    ap.add_argument("--goal-mp", help="goal marathon pace, e.g. 7:20/mi")
    ap.add_argument("--max-hr", type=int)
    ap.add_argument("--resting-hr", type=int)
    ap.add_argument("--cp", type=float, help="critical power (W)")
    ap.add_argument("--units", choices=("mi", "km"), default="mi")
    ap.add_argument("--since", help="YYYY-MM-DD")
    ap.add_argument("--until", help="YYYY-MM-DD")
    ap.add_argument("--week-start", choices=WEEKDAYS, help="default: the plan's, else Monday")
    ap.add_argument("--utc-offset", type=float, help="hours from UTC for files without a time zone")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    warnings = []
    try:
        acts = wi.load(args.paths, args.units, args.since, args.until,
                       int(round(args.utc_offset * 60)) if args.utc_offset is not None else None,
                       warnings=warnings)
        z = None
        if args.race or args.goal_time or args.goal_mp:
            race = None
            if args.race:
                if "=" not in args.race:
                    raise InputError("--race expects DISTANCE=TIME, e.g. HM=1:32:00")
                d, t = args.race.split("=", 1)
                race = (paces.parse_distance(d), paces.parse_duration(t))
            z = paces.zones(race=race, goal_time=paces.parse_duration(args.goal_time) if args.goal_time else None,
                            goal_mp=paces.parse_pace(args.goal_mp) if args.goal_mp else None,
                            max_hr=args.max_hr, resting_hr=args.resting_hr, cp=args.cp)
        elif args.cp or args.max_hr:
            raise InputError("--max-hr / --cp need a pace anchor too: --race, --goal-time or --goal-mp")
        plan = None
        if args.plan:
            with open(args.plan, encoding="utf-8") as fh:
                plan = json.load(fh)
            vp.Plan(plan)  # fail early on a malformed plan
        rep = analyze(acts, z, plan, args.units, args.since, args.until,
                      WEEKDAYS.index(args.week_start) if args.week_start else None)
    except (InputError, wi.ImportError_, paces.InputError, vp.InputError, ValueError, OSError) as exc:
        sys.stderr.write("analyze_training: %s\n" % exc)
        return 2
    rep["data_notes"] = warnings + rep["data_notes"]
    print(json.dumps(rep, indent=2) if args.json else render(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
