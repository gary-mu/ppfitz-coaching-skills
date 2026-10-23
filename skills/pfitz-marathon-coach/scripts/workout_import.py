#!/usr/bin/env python3
"""Read workout files into one normalized list of activities.

Python 3.8+ standard library only. No network access. Files never leave the machine.

Reads:
  - FIT files (.fit, .fit.gz): watches, Garmin Connect "Export Original", Stryd
  - GPX (.gpx, .gpx.gz) and TCX (.tcx, .tcx.gz), e.g. Strava's "Export GPX"
  - a Strava bulk export: the zip, the unzipped folder, or its activities.csv
  - a generic CSV log (date, distance, time, optional HR / power / RPE columns)
  - activities.json in this skill's format (see --schema), e.g. written from a pasted log

Usage:
    python3 scripts/workout_import.py private/export.zip -o activities.json
    python3 scripts/workout_import.py runs/ --since 2027-01-01 --summary
    python3 scripts/workout_import.py --schema
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import io
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitfile  # noqa: E402

MILE_M = 1609.344
MOVING_SPEED = 0.8   # m/s; slower than this counts as stopped
MAX_GAP_S = 10       # longer gaps between samples count as paused
RUN_WORDS = ("run", "running", "jog", "treadmill", "virtualrun", "trailrun")


class ImportError_(Exception):
    """A file couldn't be read."""


# ---------------------------------------------------------------- activity model

def new_activity(source, path=None):
    return {"id": None, "source": source, "file": os.path.basename(path) if path else None,
            "name": None, "sport": "run", "treadmill": False, "start_utc": None, "date": None,
            "utc_offset_min": None, "distance_m": None, "moving_s": None, "elapsed_s": None,
            "avg_hr": None, "max_hr": None, "avg_power": None, "ascent_m": None, "rpe": None,
            "laps": [], "efforts": [], "decoupling_pct": None, "has_stream": False, "race_flag": False,
            "_stream": None}


def sport_from(text):
    t = re.sub(r"[\s_-]", "", str(text or "").lower())
    if not t or t in ("1", "9"):  # FIT sport 1 / Strava GPX type 9 = running
        return "run"
    if any(w in t for w in RUN_WORDS):
        return "run"
    if "walk" in t or "hike" in t:
        return "walk"
    if "ride" in t or "cycl" in t or "bike" in t:
        return "ride"
    return "other"


def local_date(start_utc, offset_min):
    if start_utc is None:
        return None
    if offset_min is None:
        return start_utc.astimezone().date()  # the machine's time zone (handles DST)
    return (start_utc + dt.timedelta(minutes=offset_min)).date()


def finish(act, utc_offset_min=None):
    """Fill derived fields; utc_offset_min overrides the file / machine time zone."""
    if utc_offset_min is not None and (act["utc_offset_min"] is None or act.get("_offset_from_file") == "strava"):
        act["utc_offset_min"] = utc_offset_min
    if act["date"] is None:
        start = act["start_utc"]
        if isinstance(start, str):
            start = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
        act["date"] = local_date(start, act["utc_offset_min"])
    if isinstance(act["date"], dt.date):
        act["date"] = act["date"].isoformat()
    if isinstance(act["start_utc"], dt.datetime):
        act["start_utc"] = act["start_utc"].astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    if act["id"] is None:
        act["id"] = "%s-%s" % (act["date"], act["file"] or act["source"])
    return act


def public(act):
    """The JSON-serializable view (no raw stream)."""
    return {k: v for k, v in act.items() if not k.startswith("_")}


# ---------------------------------------------------------------- streams

def haversine(lat1, lon1, lat2, lon2):
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def resample(points):
    """points: [(t_seconds, dist_m or None, hr or None, power or None)], sorted by t.

    Returns a 1-second stream {t, dist, hr, power, moving} (lists) or None.
    Distance is interpolated; HR and power are carried forward; 0 HR counts as missing.
    """
    pts = [p for p in points if p[0] is not None]
    if len(pts) < 10:
        return None
    t0 = pts[0][0]
    total = int(pts[-1][0] - t0)
    if total < 60:
        return None
    dist, hr, power, moving = [0.0] * (total + 1), [None] * (total + 1), [None] * (total + 1), [False] * (total + 1)
    have_dist = any(p[1] is not None for p in pts)
    j = 0
    last = pts[0]
    for s in range(total + 1):
        t = t0 + s
        while j + 1 < len(pts) and pts[j + 1][0] <= t:
            j += 1
        a = pts[j]
        b = pts[j + 1] if j + 1 < len(pts) else a
        if have_dist and a[1] is not None:
            if b is not a and b[1] is not None and b[0] > a[0]:
                dist[s] = a[1] + (b[1] - a[1]) * (t - a[0]) / (b[0] - a[0])
            else:
                dist[s] = a[1]
        hr[s] = a[2] if a[2] else (hr[s - 1] if s else None)
        power[s] = a[3] if a[3] is not None else (power[s - 1] if s else None)
        gap = (b[0] - a[0]) if b is not a else 0
        moving[s] = gap <= MAX_GAP_S
        last = a
    del last
    if have_dist:
        for s in range(total + 1):
            lo, hi = max(0, s - 5), min(total, s + 5)
            speed = (dist[hi] - dist[lo]) / float(hi - lo) if hi > lo else 0.0
            moving[s] = moving[s] and speed >= MOVING_SPEED
    elif not any(p is not None and p > 0 for p in power):
        return None
    else:
        moving = [m and (p or 0) > 0 for m, p in zip(moving, power)]
    return {"t": list(range(total + 1)), "dist": dist if have_dist else None, "hr": hr, "power": power,
            "moving": moving}


def rolling(values, window):
    """Centered rolling mean of a list (None treated as missing)."""
    out, n = [], len(values)
    half = window // 2
    prefix, count = [0.0], [0]
    for v in values:
        prefix.append(prefix[-1] + (v if v is not None else 0.0))
        count.append(count[-1] + (1 if v is not None else 0))
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        c = count[hi] - count[lo]
        out.append((prefix[hi] - prefix[lo]) / c if c else None)
    return out


def speed_series(stream, window=30):
    d = stream["dist"]
    if d is None:
        return None
    half = window // 2
    n = len(d)
    return [(d[min(n - 1, i + half)] - d[max(0, i - half)]) / float(min(n - 1, i + half) - max(0, i - half) or 1)
            for i in range(n)]


def stream_summary(act, stream):
    """Fill moving time, distance, averages and decoupling from a 1-s stream."""
    moving = stream["moving"]
    mov_idx = [i for i, m in enumerate(moving) if m]
    if not mov_idx:
        return
    act["has_stream"] = True
    act["_stream"] = stream
    if act["moving_s"] is None:
        act["moving_s"] = len(mov_idx)
    if act["elapsed_s"] is None:
        act["elapsed_s"] = len(moving) - 1
    if act["distance_m"] is None and stream["dist"] is not None:
        act["distance_m"] = stream["dist"][-1]
    hrs = [stream["hr"][i] for i in mov_idx if stream["hr"][i]]
    if act["avg_hr"] is None and len(hrs) > 0.5 * len(mov_idx):
        act["avg_hr"] = round(sum(hrs) / float(len(hrs)))
    if act["max_hr"] is None and hrs:
        act["max_hr"] = max(hrs)
    pw = [stream["power"][i] for i in mov_idx if stream["power"][i] is not None]
    if act["avg_power"] is None and len(pw) > 0.5 * len(mov_idx) and any(pw):
        act["avg_power"] = round(sum(pw) / float(len(pw)))
    act["decoupling_pct"] = decoupling(stream)
    act["efforts"] = contrast_efforts(stream)


def decoupling(stream, warmup_s=600, min_s=3000):
    """Aerobic decoupling (%): drop in speed-per-heartbeat from the first half to the second,
    after a 10-min warm-up. Uses power instead of speed when there's no distance."""
    sp = speed_series(stream) if stream["dist"] is not None else stream["power"]
    if sp is None:
        return None
    idx = [i for i in range(warmup_s, len(stream["t"])) if stream["moving"][i] and stream["hr"][i]
           and sp[i] is not None and sp[i] > 0]
    if len(idx) < min_s:
        return None
    half = len(idx) // 2

    def ef(part):
        return sum(sp[i] for i in part) / sum(stream["hr"][i] for i in part)
    first, second = ef(idx[:half]), ef(idx[half:])
    return round(100.0 * (first - second) / first, 1)


def contrast_efforts(stream, min_s=60, merge_gap_s=20):
    """Unsupervised effort blocks: stretches clearly harder than the rest of the run.

    Uses 30-s smoothed power if the run has power, else speed. Returns [] for steady runs.
    """
    metric = None
    if stream["power"] is not None and sum(1 for p in stream["power"] if p) > 0.5 * len(stream["t"]):
        metric = rolling([p if p else None for p in stream["power"]], 30)
    if metric is None:
        metric = speed_series(stream)
    if metric is None:
        return []
    vals = sorted(v for v, m in zip(metric, stream["moving"]) if m and v is not None)
    if len(vals) < 300:
        return []
    p25, p90 = vals[len(vals) // 4], vals[int(len(vals) * 0.9)]
    thr = (p25 + p90) / 2.0
    blocks = find_blocks([m and v is not None and v >= thr for v, m in zip(metric, stream["moving"])],
                         min_s, merge_gap_s)
    efforts = [describe_block(stream, a, b) for a, b in blocks]
    inside = sum(b - a for a, b in blocks)
    if not efforts or inside > 0.7 * len(vals):
        return []
    out_idx = [i for i, m in enumerate(stream["moving"]) if m and not any(a <= i < b for a, b in blocks)]
    out_mean = sum(metric[i] for i in out_idx if metric[i] is not None) / float(len(out_idx) or 1)
    in_mean = sum(metric[i] for a, b in blocks for i in range(a, b) if metric[i] is not None) / float(inside or 1)
    if out_mean and in_mean / out_mean < 1.10:
        return []
    return efforts


def find_blocks(flags, min_s, merge_gap_s):
    blocks, start = [], None
    for i, f in enumerate(flags + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            blocks.append([start, i])
            start = None
    merged = []
    for b in blocks:
        if merged and b[0] - merged[-1][1] <= merge_gap_s:
            merged[-1][1] = b[1]
        else:
            merged.append(b)
    return [(a, b) for a, b in merged if b - a >= min_s]


def describe_block(stream, a, b):
    idx = [i for i in range(a, b) if stream["moving"][i]] or list(range(a, b))
    hrs = [stream["hr"][i] for i in idx if stream["hr"][i]]
    pw = [stream["power"][i] for i in idx if stream["power"][i] is not None]
    dist = (stream["dist"][b - 1] - stream["dist"][a]) if stream["dist"] is not None else None
    return {"start_s": a, "duration_s": b - a, "distance_m": round(dist, 1) if dist is not None else None,
            "avg_hr": round(sum(hrs) / float(len(hrs))) if hrs else None,
            "avg_power": round(sum(pw) / float(len(pw))) if pw and any(pw) else None}


# ---------------------------------------------------------------- FIT

def read_fit_activities(data, path):
    fit = fitfile.read_fit(data)
    offset_min = None
    for a in fit["activity"]:
        if "local_timestamp" in a and "timestamp_raw" in a:
            offset_min = int(round((a["local_timestamp"] - a["timestamp_raw"]) / 60.0))
    acts = []
    sessions = fit["session"] or [{}]
    for si, s in enumerate(sessions):
        act = new_activity("fit", path)
        act["sport"] = "run" if s.get("sport") in (None, 1) else sport_from(fitfile.SPORTS.get(s.get("sport"), "other"))
        act["treadmill"] = s.get("sub_sport") == 1
        act["start_utc"] = s.get("start_time") or (fit["record"][0]["timestamp"] if fit["record"] else None)
        act["utc_offset_min"] = offset_min
        act["distance_m"] = s.get("total_distance")
        act["moving_s"] = s.get("total_timer_time")
        act["elapsed_s"] = s.get("total_elapsed_time")
        act["avg_hr"], act["max_hr"] = s.get("avg_heart_rate"), s.get("max_heart_rate")
        act["avg_power"], act["ascent_m"] = s.get("avg_power"), s.get("total_ascent")
        start = act["start_utc"]
        end = start + dt.timedelta(seconds=act["elapsed_s"] or 0) if start and act["elapsed_s"] else None
        in_session = (lambda ts: True) if len(sessions) == 1 or not start else \
            (lambda ts: ts is not None and start <= ts <= (end or ts))
        for lap in fit["lap"]:
            if not in_session(lap.get("start_time")):
                continue
            speed = lap.get("enhanced_avg_speed") or lap.get("avg_speed")
            dur = lap.get("total_timer_time") or lap.get("total_elapsed_time")
            dist = lap.get("total_distance")
            if dist is None and speed and dur:
                dist = speed * dur
            act["laps"].append({"distance_m": dist, "duration_s": dur, "avg_hr": lap.get("avg_heart_rate"),
                                "max_hr": lap.get("max_heart_rate"), "avg_power": lap.get("avg_power"),
                                "intensity": fitfile.LAP_INTENSITY.get(lap.get("intensity"))})
        recs = [r for r in fit["record"] if "timestamp" in r and in_session(r["timestamp"])]
        if recs:
            t0 = recs[0]["timestamp"]
            pts = []
            for r in recs:
                power = r.get("power", r.get("dev_power"))
                pts.append(((r["timestamp"] - t0).total_seconds(), r.get("distance"), r.get("heart_rate"), power))
            stream = resample(pts)
            if stream:
                stream_summary(act, stream)
        if act["avg_power"] is None and act["_stream"] is None:
            dev = [r.get("dev_power") for r in recs if r.get("dev_power")]
            if dev:
                act["avg_power"] = round(sum(dev) / float(len(dev)))
        if len(sessions) > 1:
            act["id"] = "%s-%d" % (os.path.basename(path or "fit"), si)
        acts.append(act)
    return acts


# ---------------------------------------------------------------- GPX / TCX

def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _child_text(el, name):
    for c in el.iter():
        if _local(c.tag) == name and c.text and c.text.strip():
            return c.text.strip()
    return None


def _parse_time(text):
    if not text:
        return None
    return dt.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))


def _num(text):
    try:
        return float(text) if text not in (None, "") else None
    except ValueError:
        return None


def read_gpx(data, path):
    root = ET.fromstring(data)
    act = new_activity("gpx", path)
    trk = next((e for e in root.iter() if _local(e.tag) == "trk"), None)
    if trk is not None:
        for c in trk:
            if _local(c.tag) == "name" and c.text:
                act["name"] = c.text.strip()
            if _local(c.tag) == "type" and c.text:
                act["sport"] = sport_from(c.text)
    pts, prev, dist, t0, ascent, last_ele = [], None, 0.0, None, 0.0, None
    for p in root.iter():
        if _local(p.tag) != "trkpt":
            continue
        t = _parse_time(_child_text(p, "time"))
        if t is None:
            continue
        lat, lon = _num(p.get("lat")), _num(p.get("lon"))
        if t0 is None:
            t0 = t
            act["start_utc"] = t
        if lat is not None and lon is not None:
            if prev is not None:
                dist += haversine(prev[0], prev[1], lat, lon)
            prev = (lat, lon)
        ele = _num(_child_text(p, "ele"))
        if ele is not None:
            if last_ele is not None and ele > last_ele:
                ascent += ele - last_ele
            last_ele = ele
        hr = _num(_child_text(p, "hr"))
        power = _num(_child_text(p, "power"))
        pts.append(((t - t0).total_seconds(), dist if prev is not None else None,
                    int(hr) if hr else None, power))
    if not pts:
        raise ImportError_("%s has no timed track points" % os.path.basename(path or "gpx"))
    if prev is None:
        act["treadmill"] = True
    stream = resample(pts)
    if stream:
        stream_summary(act, stream)
        act["ascent_m"] = round(ascent) if last_ele is not None else None
    act["elapsed_s"] = act["elapsed_s"] or int(pts[-1][0])
    return [act]


def read_tcx(data, path):
    root = ET.fromstring(data)
    acts = []
    for a_el in (e for e in root.iter() if _local(e.tag) == "Activity"):
        act = new_activity("tcx", path)
        act["sport"] = sport_from(a_el.get("Sport"))
        pts, t0 = [], None
        for lap in (e for e in a_el.iter() if _local(e.tag) == "Lap"):
            start = _parse_time(lap.get("StartTime"))
            if act["start_utc"] is None:
                act["start_utc"] = start
            lapd = {"distance_m": None, "duration_s": None, "avg_hr": None, "max_hr": None,
                    "avg_power": None, "intensity": None}
            for c in lap:
                name = _local(c.tag)
                if name == "TotalTimeSeconds":
                    lapd["duration_s"] = _num(c.text)
                elif name == "DistanceMeters":
                    lapd["distance_m"] = _num(c.text)
                elif name == "AverageHeartRateBpm":
                    lapd["avg_hr"] = _num(_child_text(c, "Value"))
                elif name == "MaximumHeartRateBpm":
                    lapd["max_hr"] = _num(_child_text(c, "Value"))
                elif name == "Intensity" and c.text:
                    lapd["intensity"] = c.text.strip().lower()
                elif name == "Extensions":
                    lapd["avg_power"] = _num(_child_text(c, "AvgWatts"))
            act["laps"].append(lapd)
            for tp in (e for e in lap.iter() if _local(e.tag) == "Trackpoint"):
                t = _parse_time(_child_text(tp, "Time"))
                if t is None:
                    continue
                if t0 is None:
                    t0 = t
                hr_el = next((e for e in tp if _local(e.tag) == "HeartRateBpm"), None)
                hr = _num(_child_text(hr_el, "Value")) if hr_el is not None else None
                pts.append(((t - t0).total_seconds(), _num(next(
                    (e.text for e in tp if _local(e.tag) == "DistanceMeters"), None)),
                    int(hr) if hr else None, _num(_child_text(tp, "Watts"))))
        if act["laps"]:
            act["distance_m"] = sum(l["distance_m"] or 0 for l in act["laps"]) or None
            act["moving_s"] = sum(l["duration_s"] or 0 for l in act["laps"]) or None
        stream = resample(pts) if pts else None
        if stream:
            stream_summary(act, stream)
        acts.append(act)
    return acts


# ---------------------------------------------------------------- CSV logs

def parse_duration(text):
    if text in (None, ""):
        return None
    s = str(text).strip()
    if re.match(r"^\d+(\.\d+)?$", s):
        return float(s)  # already seconds
    parts = s.split(":")
    try:
        total = 0.0
        for p in parts:
            total = total * 60 + float(p)
        return total
    except ValueError:
        return None


def parse_number(text):
    if text in (None, ""):
        return None
    s = str(text).strip().replace(" ", "")
    if re.match(r"^-?\d+,\d+$", s):        # decimal comma
        s = s.replace(",", ".")
    s = s.replace(",", "")                 # thousands separator
    try:
        return float(s)
    except ValueError:
        return None


MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep",
                                      "oct", "nov", "dec"), 1)}


def parse_datetime(text):
    """Strava's 'Jan 5, 2027, 2:17:47 PM', ISO dates/times, or 'YYYY-MM-DD'. Naive = UTC."""
    s = str(text or "").strip()
    m = re.match(r"^([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4}),? (\d{1,2}):(\d{2})(?::(\d{2}))? ?([AaPp][Mm])?$", s)
    if m:
        hour = int(m.group(4)) % 12 if m.group(7) else int(m.group(4))
        if m.group(7) and m.group(7).lower() == "pm":
            hour += 12
        return dt.datetime(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)), hour,
                           int(m.group(5)), int(m.group(6) or 0), tzinfo=dt.timezone.utc), False
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return dt.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc), True
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T", 1))
        return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)), False
    except ValueError:
        return None, False


class Header:
    """CSV header lookup that keeps duplicate column names (Strava has several)."""

    def __init__(self, row):
        self.cols = {}
        for i, name in enumerate(row):
            self.cols.setdefault(name.strip().lower(), []).append(i)

    def get(self, row, names, occurrence=0):
        for name in names:
            idx = self.cols.get(name.lower())
            if idx and len(idx) > occurrence and idx[occurrence] < len(row):
                val = row[idx[occurrence]].strip()
                if val != "":
                    return val
        return None

    def count(self, name):
        return len(self.cols.get(name.lower(), []))


def read_strava_csv(text, opener, path, units_hint=None, since=None, until=None):
    """opener(relative_path) -> bytes or None, for the files named in the Filename column.

    since/until (YYYY-MM-DD) skip rows outside the window before any activity file is opened,
    so a years-long export stays fast. A day of slack on each side covers time zones."""
    lo = (dt.date.fromisoformat(since) - dt.timedelta(days=1)).isoformat() if since else None
    hi = (dt.date.fromisoformat(until) + dt.timedelta(days=1)).isoformat() if until else None
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    h = Header(rows[0])
    acts = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        start, _ = parse_datetime(h.get(row, ["Activity Date"]))
        if start is not None and ((lo and start.date().isoformat() < lo) or (hi and start.date().isoformat() > hi)):
            continue
        sport = sport_from(h.get(row, ["Activity Type"]))
        fname = h.get(row, ["Filename"])
        file_acts = []
        if fname and sport == "run":
            data = opener(fname)
            if data is not None:
                try:
                    file_acts = read_bytes(data, fname)
                except (ImportError_, fitfile.FitError, ET.ParseError, ValueError, OSError):
                    file_acts = []
        act = file_acts[0] if file_acts else new_activity("strava_csv", path)
        act["source"] = "strava_export" if file_acts else "strava_csv"
        act["id"] = "strava-%s" % (h.get(row, ["Activity ID"]) or len(acts))
        act["name"] = h.get(row, ["Activity Name"]) or act["name"]
        act["sport"] = sport
        act["start_utc"] = act["start_utc"] or start
        flag = str(h.get(row, ["Competition"]) or "").strip().lower()
        if flag in ("1", "1.0", "true", "yes"):
            act["race_flag"] = True  # tagged as a race on Strava
        moving = parse_duration(h.get(row, ["Moving Time"]))
        elapsed = parse_duration(h.get(row, ["Elapsed Time"]))
        act["moving_s"] = act["moving_s"] or moving
        act["elapsed_s"] = act["elapsed_s"] or elapsed
        if act["distance_m"] is None:
            act["distance_m"] = strava_distance(h, row, moving, units_hint)
        act["avg_hr"] = act["avg_hr"] or parse_number(h.get(row, ["Average Heart Rate"]))
        maxes = [parse_number(h.get(row, ["Max Heart Rate"], k)) for k in range(h.count("Max Heart Rate"))]
        act["max_hr"] = act["max_hr"] or max([m for m in maxes if m] or [None], key=lambda v: v or 0)
        act["avg_power"] = act["avg_power"] or parse_number(h.get(row, ["Average Watts"]))
        act["ascent_m"] = act["ascent_m"] if act["ascent_m"] is not None else parse_number(h.get(row, ["Elevation Gain"]))
        rpe = parse_number(h.get(row, ["Perceived Exertion"]))
        act["rpe"] = rpe if rpe and 1 <= rpe <= 10 else None
        acts.append(act)
    return acts


def strava_distance(h, row, moving_s, units_hint):
    """Strava's CSV has two Distance columns: the first in the athlete's units (km or mi),
    the second in meters. With only one, work out the unit from Average Speed (m/s)."""
    if h.count("Distance") >= 2:
        return parse_number(h.get(row, ["Distance"], 1))
    d = parse_number(h.get(row, ["Distance"]))
    if d is None:
        return None
    speed = parse_number(h.get(row, ["Average Speed"]))
    if speed and moving_s:
        expected = speed * moving_s
        return min((d * f for f in (1.0, 1000.0, MILE_M)), key=lambda v: abs(v - expected))
    return d * (MILE_M if units_hint == "mi" else 1000.0)


GENERIC = {
    "date": ["date", "day", "activity date", "start time", "start", "when", "date_local", "start_date_local",
             "start_date"],
    "distance": ["distance", "dist", "distance (mi)", "distance (km)", "miles", "km", "kilometers",
                 "distance_km", "distance_mi", "distance_m", "distance (m)", "meters"],
    "duration": ["moving time", "time", "duration", "elapsed time", "total time", "moving_time_s",
                 "moving_time", "elapsed_time_s", "duration_s"],
    "avg_hr": ["avg hr", "average heart rate", "avg heart rate", "hr", "heart rate", "average hr",
               "average_heartrate", "avg_heartrate", "avg_hr"],
    "max_hr": ["max hr", "max heart rate", "maximum heart rate", "max_heartrate", "max_hr"],
    "avg_power": ["avg power", "average power", "average watts", "power", "avg watts", "avg_power_w",
                  "average_watts"],
    "type": ["type", "activity type", "sport"],
    "name": ["name", "title", "activity name", "workout", "notes", "description"],
    "rpe": ["rpe", "effort", "perceived exertion"],
    "treadmill": ["treadmill", "indoor"],
}


def read_generic_csv(text, path, units="mi"):
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    h = Header(rows[0])
    header_text = " ".join(rows[0]).lower()
    dist_col = next((c for c in GENERIC["distance"] if c in h.cols), "")
    if dist_col in ("distance_m", "distance (m)", "meters"):
        dist_units = "m"
    else:
        dist_units = "km" if re.search(r"(\b|_)km\b|kilomet", header_text) else (
            "mi" if re.search(r"(\b|_)mi\b|miles", header_text) else units)
    if h.get(rows[0], GENERIC["date"]) is None and not any(n in h.cols for n in GENERIC["date"]):
        raise ImportError_("%s: no date column (looked for %s)" % (os.path.basename(path), ", ".join(GENERIC["date"])))
    acts = []
    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue
        raw_date = h.get(row, GENERIC["date"]) or ""
        start, date_only = parse_datetime(raw_date)
        if start is None:
            continue
        act = new_activity("csv", path)
        # A time without a zone in a log is the runner's local time: keep its date as written.
        local = date_only or not re.search(r"(Z|[+-]\d{2}:?\d{2})$", raw_date.strip())
        act["start_utc"] = None if local else start
        act["date"] = start.date() if local else None
        act["sport"] = sport_from(h.get(row, GENERIC["type"]))
        d = parse_number(h.get(row, GENERIC["distance"]))
        act["distance_m"] = d * {"mi": MILE_M, "km": 1000.0, "m": 1.0}[dist_units] if d is not None else None
        act["moving_s"] = parse_duration(h.get(row, GENERIC["duration"]))
        act["avg_hr"] = parse_number(h.get(row, GENERIC["avg_hr"]))
        act["max_hr"] = parse_number(h.get(row, GENERIC["max_hr"]))
        act["avg_power"] = parse_number(h.get(row, GENERIC["avg_power"]))
        act["name"] = h.get(row, GENERIC["name"])
        act["rpe"] = parse_number(h.get(row, GENERIC["rpe"]))
        act["treadmill"] = str(h.get(row, GENERIC["treadmill"]) or "").lower() in ("1", "yes", "true", "y")
        act["id"] = "csv-%d" % len(acts)
        acts.append(act)
    return acts


# ---------------------------------------------------------------- Strava API JSON

def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def stream_arrays(streams):
    """Strava streams, keyed by type ({"time": {"data": [...]}, ...}) or as a list
    ([{"type": "time", "data": [...]}, ...]), or plain {"time": [...]} -> {type: list}."""
    if not streams:
        return None
    if isinstance(streams, list):
        streams = {s.get("type"): s for s in streams if isinstance(s, dict) and s.get("type")}
    if not isinstance(streams, dict):
        return None
    out = {}
    for key, value in streams.items():
        data = value.get("data") if isinstance(value, dict) else value
        if isinstance(data, list):
            out[key] = data
    return out or None


def stream_points(arrays):
    """Index-aligned arrays (time s, distance m, heartrate bpm, watts W) -> resample() points."""
    t = arrays.get("time") if arrays else None
    if not t:
        return None
    n = len(t)

    def col(key):
        c = arrays.get(key)
        return c if isinstance(c, list) and len(c) == n else [None] * n
    dist, hr, watts = col("distance"), col("heartrate"), col("watts")
    return [(_f(t[i]), _f(dist[i]), int(hr[i]) if hr[i] else None, _f(watts[i])) for i in range(n)]


def is_strava_activity(obj):
    return isinstance(obj, dict) and "start_date" in obj and ("moving_time" in obj or "elapsed_time" in obj)


def is_strava_bundle(obj):
    return isinstance(obj, dict) and (is_strava_activity(obj.get("activity")) or is_strava_activity(obj.get("summary")))


def looks_like_strava_api(doc):
    items = doc.get("activities") if isinstance(doc, dict) and isinstance(doc.get("activities"), list) else doc
    if isinstance(items, list):
        return bool(items) and (is_strava_activity(items[0]) or is_strava_bundle(items[0]))
    return is_strava_activity(items) or is_strava_bundle(items)


def read_strava_api(doc, path):
    """Activities shaped like Strava's API (what a Strava connector returns): one activity
    object, a list of them, or bundles {"summary", "activity", "laps", "streams"}.
    Laps and streams may sit inside each activity or next to it; null means missing."""
    if isinstance(doc, dict) and isinstance(doc.get("activities"), list):
        items = doc["activities"]
    else:
        items = doc if isinstance(doc, list) else [doc]
    acts = []
    for i, item in enumerate(items):
        if is_strava_bundle(item):
            a = dict(item.get("summary") or {})
            a.update(item.get("activity") or {})          # the detailed object wins
            laps, streams = item.get("laps"), item.get("streams")
        elif is_strava_activity(item):
            a, laps, streams = item, item.get("laps"), item.get("streams")
        else:
            raise ImportError_("%s: item %d isn't a Strava activity (needs start_date and moving_time)"
                               % (os.path.basename(path or "json"), i))
        acts.append(strava_activity(a, laps, streams, path))
    return acts


def strava_activity(a, laps, streams, path):
    act = new_activity("strava_api", path)
    if a.get("id") is not None:
        act["id"] = "strava-%s" % a["id"]
    act["name"] = a.get("name")
    act["sport"] = sport_from(a.get("sport_type") or a.get("type"))
    act["treadmill"] = bool(a.get("trainer")) or a.get("sport_type") == "VirtualRun"
    act["start_utc"] = _parse_time(a.get("start_date"))        # UTC: the trustworthy timestamp
    if a.get("utc_offset") is not None:
        act["utc_offset_min"] = int(round(float(a["utc_offset"]) / 60.0))
        act["_offset_from_file"] = "strava"
    act["distance_m"] = _f(a.get("distance"))
    act["moving_s"] = _f(a.get("moving_time"))
    act["elapsed_s"] = _f(a.get("elapsed_time"))
    for key, src in (("avg_hr", "average_heartrate"), ("max_hr", "max_heartrate"), ("avg_power", "average_watts")):
        v = _f(a.get(src))
        act[key] = int(round(v)) if v is not None else None
    act["ascent_m"] = _f(a.get("total_elevation_gain"))
    act["race_flag"] = a.get("workout_type") == 1               # Strava: 1 = race (runs)
    rpe = _f(a.get("perceived_exertion"))
    act["rpe"] = rpe if rpe and 1 <= rpe <= 10 else None
    for lap in laps or []:
        if not isinstance(lap, dict):
            continue
        act["laps"].append({"distance_m": _f(lap.get("distance")),
                            "duration_s": _f(lap.get("moving_time")) or _f(lap.get("elapsed_time")),
                            "avg_hr": _f(lap.get("average_heartrate")), "max_hr": _f(lap.get("max_heartrate")),
                            "avg_power": _f(lap.get("average_watts")), "intensity": None})
    pts = stream_points(stream_arrays(streams))
    stream = resample(pts) if pts else None
    if stream:
        stream_summary(act, stream)
    return act


# ---------------------------------------------------------------- activities.json

SCHEMA = """activities.json format (write this from a pasted or typed log):

{
  "units": "mi",                      # units for every "distance" below: "mi" or "km"
  "activities": [
    {"date": "2027-01-05",            # local date of the run (required)
     "type": "run",                   # run | walk | ride | other (default run)
     "name": "Easy + strides",        # optional
     "distance": 8.2,                 # in "units" (required for runs)
     "duration": "1:05:30",           # moving time, h:mm:ss or mm:ss (or seconds)
     "avg_hr": 146, "max_hr": 158,    # optional
     "avg_power": 231,                # optional, watts
     "rpe": 4,                        # optional, 1-10
     "treadmill": false,              # optional
     "laps": [                        # optional: reps, splits or workout steps
       {"distance": 1.0, "duration": "6:41", "avg_hr": 165, "avg_power": 270}
     ],
     "stream": {                      # optional, index-aligned, ~1 sample per second
       "time": [0, 1, 2],             #   seconds from the start
       "distance": [0.0, 3.1, 6.3],   #   METERS, cumulative (not "units")
       "heartrate": [120, 121, 121],  #   bpm
       "watts": [210, 214, 213]}      #   W
    }
  ]
}

Strava API JSON is also read as-is: an activity object, a list of them, or bundles
{"summary": ..., "activity": ..., "laps": [...], "streams": {...}}, as returned by
Strava's own MCP connector or API (distance in meters, times in seconds, start_date in UTC).
"""


def read_activities_json(data, path):
    doc = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
    if looks_like_strava_api(doc):
        return read_strava_api(doc, path)
    if isinstance(doc, list):
        doc = {"activities": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("activities"), list):
        raise ImportError_("%s: expected an object with an 'activities' list (see --schema)" % os.path.basename(path))
    units = doc.get("units", "mi")
    if units not in ("mi", "km", "m"):  # "m" = already normalized (this script's own output)
        raise ImportError_("units must be 'mi' or 'km'")
    factor = MILE_M if units == "mi" else 1000.0
    acts = []
    for i, a in enumerate(doc["activities"]):
        if not isinstance(a, dict):
            raise ImportError_("activities[%d] must be an object" % i)
        act = new_activity(a.get("source", "json"), path)
        if "distance_m" in a or "start_utc" in a:     # already normalized (our own output)
            for k in act:
                if k in a and not k.startswith("_"):
                    act[k] = a[k]
            acts.append(act)
            continue
        if not a.get("date"):
            raise ImportError_("activities[%d] needs a 'date'" % i)
        act["date"] = str(a["date"])[:10]
        act["name"] = a.get("name")
        act["sport"] = sport_from(a.get("type", "run"))
        d = a.get("distance")
        act["distance_m"] = float(d) * factor if d is not None else None
        act["moving_s"] = parse_duration(a.get("duration"))
        for k in ("avg_hr", "max_hr", "avg_power", "rpe"):
            act[k] = a.get(k)
        act["treadmill"] = bool(a.get("treadmill"))
        for lap in a.get("laps") or []:
            ld = lap.get("distance")
            act["laps"].append({"distance_m": float(ld) * factor if ld is not None else None,
                                "duration_s": parse_duration(lap.get("duration")),
                                "avg_hr": lap.get("avg_hr"), "max_hr": lap.get("max_hr"),
                                "avg_power": lap.get("avg_power"), "intensity": lap.get("intensity")})
        pts = stream_points(stream_arrays(a.get("stream") or a.get("streams")))
        stream = resample(pts) if pts else None
        if stream:
            stream_summary(act, stream)
        act["id"] = a.get("id") or "json-%d" % i
        acts.append(act)
    return acts


# ---------------------------------------------------------------- dispatch

def read_bytes(data, name, units="mi"):
    lower = name.lower()
    if lower.endswith(".gz"):
        data = gzip.decompress(data)
        lower = lower[:-3]
    if lower.endswith(".fit"):
        return read_fit_activities(data, name)
    if lower.endswith(".gpx"):
        return read_gpx(data, name)
    if lower.endswith(".tcx"):
        return read_tcx(data.strip(), name)
    if lower.endswith(".json"):
        return read_activities_json(data, name)
    if lower.endswith((".xml", ".txt")) or "." not in os.path.basename(lower):
        # Chat apps sometimes only accept .xml/.txt, so a GPX/TCX may arrive renamed: sniff it.
        head = data[:2000].lstrip()[:2000].lower()
        if data[8:12] == b".FIT":
            return read_fit_activities(data, name)
        if b"<gpx" in head:
            return read_gpx(data, name)
        if b"<trainingcenterdatabase" in head:
            return read_tcx(data.strip(), name)
        if head.startswith(b"{") or head.startswith(b"["):
            return read_activities_json(data, name)
        lower = lower.rsplit(".", 1)[0] + ".csv"  # a pasted table saved as text
    if lower.endswith(".csv"):
        text = data.decode("utf-8-sig", "replace")
        first = text.split("\n", 1)[0].lower()
        if "activity id" in first and "activity date" in first:
            return read_strava_csv(text, lambda rel: None, name, units)
        return read_generic_csv(text, name, units)
    raise ImportError_("don't know how to read %s" % os.path.basename(name))


SUPPORTED = (".fit", ".gpx", ".tcx", ".csv", ".json", ".xml", ".txt")


def is_supported(name):
    lower = name.lower()
    lower = lower[:-3] if lower.endswith(".gz") else lower
    base = lower.split("/")[-1]  # zip names use "/"; a folder entry ends with it, so base is ""
    # no extension: a chat app may strip it, so read_bytes sniffs the content
    return lower.endswith(SUPPORTED) or (bool(base) and "." not in base)


def read_path(path, units="mi", warnings=None, since=None, until=None):
    """A file, a folder (recursive; a Strava export folder is read via its activities.csv) or a zip."""
    warnings = warnings if warnings is not None else []
    if os.path.isdir(path):
        csv_path = os.path.join(path, "activities.csv")
        if os.path.exists(csv_path):
            def opener(rel):
                full = os.path.join(path, rel)
                if os.path.exists(full):
                    with open(full, "rb") as fh:
                        return fh.read()
                return None
            with open(csv_path, encoding="utf-8-sig") as fh:
                return read_strava_csv(fh.read(), opener, csv_path, units, since, until)
        acts = []
        for root, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for f in sorted(files):
                if is_supported(f) and not f.startswith("."):
                    try:
                        acts += read_path(os.path.join(root, f), units, warnings, since, until)
                    except ImportError_ as exc:
                        warnings.append("skipped %s" % exc)
        return acts
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            csv_name = next((n for n in names if n.split("/")[-1] == "activities.csv"), None)
            if csv_name:
                prefix = csv_name[:-len("activities.csv")]

                def opener(rel):
                    try:
                        return z.read(prefix + rel)
                    except KeyError:
                        return None
                return read_strava_csv(z.read(csv_name).decode("utf-8-sig", "replace"), opener, path, units,
                                       since, until)
            acts = []
            for n in names:
                if is_supported(n) and not n.split("/")[-1].startswith("."):
                    try:
                        acts += read_bytes(z.read(n), n, units)
                    except (ImportError_, fitfile.FitError, ET.ParseError, ValueError) as exc:
                        warnings.append("skipped %s: %s" % (n, exc))
            return acts
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        return read_bytes(data, path, units)
    except (fitfile.FitError, ET.ParseError, ValueError, UnicodeDecodeError) as exc:
        raise ImportError_("%s: %s" % (os.path.basename(path), exc))


def load(paths, units="mi", since=None, until=None, utc_offset_min=None, runs_only=False, warnings=None):
    warnings = warnings if warnings is not None else []
    acts = []
    for p in paths:
        if not os.path.exists(p):
            raise ImportError_("%s doesn't exist" % p)
        try:
            acts += read_path(p, units, warnings, since, until)
        except ImportError_ as exc:
            if len(paths) == 1 and not os.path.isdir(p):
                raise
            warnings.append(str(exc))
    acts = [finish(a, utc_offset_min) for a in acts]
    acts = [a for a in acts if a["date"]]
    if since:
        acts = [a for a in acts if a["date"] >= since]
    if until:
        acts = [a for a in acts if a["date"] <= until]
    if runs_only:
        acts = [a for a in acts if a["sport"] == "run"]
    unique = dedupe(sorted(acts, key=lambda a: (a["date"], a["start_utc"] or "")), warnings)
    return unique


def _span(a):
    if not a["start_utc"]:
        return None
    start = dt.datetime.fromisoformat(a["start_utc"].replace("Z", "+00:00"))
    return start, start + dt.timedelta(seconds=a["elapsed_s"] or a["moving_s"] or 0)


def _richness(a):
    return (4 if a["avg_power"] else 0) + (2 if a["has_stream"] else 0) + (1 if a["laps"] else 0) + \
        (1 if a["avg_hr"] else 0)


def dedupe(acts, warnings):
    """The same run uploaded twice (say, from a watch and from a phone app) overlaps in time.
    Keep the copy with the most data: power, then a stream, then laps."""
    out, dropped = [], 0
    for a in acts:
        sa = _span(a)
        dup = None
        for b in out[-3:]:
            sb = _span(b)
            if not sa or not sb or b["date"] != a["date"] or b["sport"] != a["sport"]:
                continue
            overlap = (min(sa[1], sb[1]) - max(sa[0], sb[0])).total_seconds()
            shorter = min((sa[1] - sa[0]).total_seconds(), (sb[1] - sb[0]).total_seconds()) or 1
            if overlap / shorter >= 0.5:
                dup = b
                break
        if dup is None:
            out.append(a)
            continue
        dropped += 1
        if _richness(a) > _richness(dup):
            out[out.index(dup)] = a
    if dropped:
        warnings.append("merged %d duplicate upload(s) of the same run (kept the copy with the most data)" % dropped)
    return out


def summary_line(a, units="mi"):
    f = MILE_M if units == "mi" else 1000.0
    d = "%.2f %s" % ((a["distance_m"] or 0) / f, units) if a["distance_m"] else "-"
    t = a["moving_s"]
    tt = "%d:%02d:%02d" % (t // 3600, t % 3600 // 60, t % 60) if t else "-"
    extra = []
    if a["avg_hr"]:
        extra.append("HR %d" % a["avg_hr"])
    if a["avg_power"]:
        extra.append("%d W" % a["avg_power"])
    if a["efforts"]:
        extra.append("%d effort(s)" % len(a["efforts"]))
    if a["laps"]:
        extra.append("%d lap(s)" % len(a["laps"]))
    return "%s  %-5s %10s  %s  %s  %s" % (a["date"], a["sport"], d, tt, " ".join(extra), (a["name"] or "")[:40])


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read workout files into activities.json.")
    ap.add_argument("paths", nargs="*", help="files, folders or a Strava export zip")
    ap.add_argument("-o", "--output", help="write activities.json here (default: print summary)")
    ap.add_argument("--units", choices=("mi", "km"), default="mi",
                    help="units for CSV distances without a unit, and for the summary")
    ap.add_argument("--since", help="YYYY-MM-DD")
    ap.add_argument("--until", help="YYYY-MM-DD")
    ap.add_argument("--utc-offset", type=float, help="hours from UTC for files without a time zone "
                    "(default: this machine's time zone)")
    ap.add_argument("--runs-only", action="store_true")
    ap.add_argument("--summary", action="store_true", help="print one line per activity")
    ap.add_argument("--schema", action="store_true", help="print the activities.json format")
    args = ap.parse_args(argv)
    if args.schema:
        print(SCHEMA)
        return 0
    if not args.paths:
        ap.error("give at least one file or folder (or --schema)")
    warnings = []
    try:
        acts = load(args.paths, args.units, args.since, args.until,
                    int(round(args.utc_offset * 60)) if args.utc_offset is not None else None,
                    args.runs_only, warnings)
    except ImportError_ as exc:
        sys.stderr.write("workout_import: %s\n" % exc)
        return 2
    for w in warnings:
        sys.stderr.write("workout_import: warning: %s\n" % w)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            json.dump({"units": "m", "activities": [public(a) for a in acts]}, fh, indent=1)
        print("wrote %d activities to %s" % (len(acts), args.output))
    if args.summary or not args.output:
        for a in acts:
            print(summary_line(a, args.units))
        print("%d activities" % len(acts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
