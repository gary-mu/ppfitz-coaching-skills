"""Synthetic workout files for tests and evals: FIT, Strava-style GPX, TCX, and a Strava export.

Everything here is made up. Formats follow what real exports look like (Strava's GPX puts
<power> directly under <extensions> and starts with hr 0; its activities.csv repeats
column names), but no real athlete's data is used.
"""

import csv
import datetime as dt
import gzip
import io
import os
import zipfile

import fit_writer

MILE_M = 1609.344


def segments_to_laps(segments):
    """segments: [(seconds, speed_m_s, hr, power)] -> fit_writer laps."""
    return [{"distance_m": sec * speed, "seconds": sec, "hr": hr, "power": power or 0}
            for sec, speed, hr, power in segments]


def easy(miles, pace_s_mi, hr, power=200):
    return [(int(round(miles * pace_s_mi)), MILE_M / pace_s_mi, hr, power)]


def intervals(reps, rep_s, rep_pace_s_mi, rep_hr, rep_power, rec_s=60, warm_mi=2.0, cool_mi=1.5,
              easy_pace=540, easy_hr=135, easy_power=215):
    seg = easy(warm_mi, easy_pace, easy_hr, easy_power)
    for i in range(reps):
        seg.append((rep_s, MILE_M / rep_pace_s_mi, rep_hr, rep_power))
        if i < reps - 1:
            seg.append((rec_s, 1.6, rep_hr - 15, 120))
    return seg + easy(cool_mi, easy_pace, easy_hr, easy_power)


def fit_bytes(start, segments, **kw):
    return fit_writer.build_run(start, segments_to_laps(segments), **kw)


def gpx_text(start, segments, name="Run", lat0=51.5, lon0=-0.12):
    """Strava-style GPX with 1-s points heading north."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx creator="StravaGPX" version="1.1" xmlns="http://www.topografix.com/GPX/1/1" '
           'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">',
           " <metadata><time>%s</time></metadata>" % start.strftime("%Y-%m-%dT%H:%M:%SZ"),
           " <trk><name>%s</name><type>running</type><trkseg>" % name]
    t, dist = 0, 0.0
    first = True
    for sec, speed, hr, power in segments:
        for _ in range(sec):
            lat = lat0 + dist / 111195.0
            when = start + dt.timedelta(seconds=t)
            out.append('  <trkpt lat="%.7f" lon="%.7f"><ele>10.0</ele><time>%s</time><extensions>'
                       '<power>%d</power><gpxtpx:TrackPointExtension><gpxtpx:hr>%d</gpxtpx:hr>'
                       '<gpxtpx:cad>88</gpxtpx:cad></gpxtpx:TrackPointExtension></extensions></trkpt>'
                       % (lat, lon0, when.strftime("%Y-%m-%dT%H:%M:%SZ"), power or 0, 0 if first else hr))
            first = False
            t += 1
            dist += speed
    out.append(" </trkseg></trk>\n</gpx>")
    return "\n".join(out)


def tcx_text(start, segments):
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">',
           '<Activities><Activity Sport="Running"><Id>%s</Id>' % start.isoformat()]
    t, dist = 0, 0.0
    for sec, speed, hr, power in segments:
        lap_start = start + dt.timedelta(seconds=t)
        out.append('<Lap StartTime="%s"><TotalTimeSeconds>%d</TotalTimeSeconds><DistanceMeters>%.1f</DistanceMeters>'
                   '<AverageHeartRateBpm><Value>%d</Value></AverageHeartRateBpm><Intensity>Active</Intensity><Track>'
                   % (lap_start.strftime("%Y-%m-%dT%H:%M:%SZ"), sec, sec * speed, hr))
        for s in range(0, sec, 5):
            out.append('<Trackpoint><Time>%s</Time><DistanceMeters>%.1f</DistanceMeters>'
                       '<HeartRateBpm><Value>%d</Value></HeartRateBpm></Trackpoint>'
                       % ((start + dt.timedelta(seconds=t + s)).strftime("%Y-%m-%dT%H:%M:%SZ"), dist + s * speed, hr))
        t += sec
        dist += sec * speed
        out.append("</Track></Lap>")
    out.append("</Activity></Activities></TrainingCenterDatabase>")
    return "\n".join(out)


STRAVA_HEADER = ["Activity ID", "Activity Date", "Activity Name", "Activity Type", "Activity Description",
                 "Elapsed Time", "Distance", "Max Heart Rate", "Relative Effort", "Commute",
                 "Activity Private Note", "Activity Gear", "Filename", "Athlete Weight", "Bike Weight",
                 "Elapsed Time", "Moving Time", "Distance", "Max Speed", "Average Speed", "Elevation Gain",
                 "Elevation Loss", "Max Heart Rate", "Average Heart Rate", "Max Watts", "Average Watts",
                 "Calories", "Perceived Exertion", "Competition"]


def strava_date(when):
    hour = when.hour % 12 or 12
    return "%s %d, %d, %d:%02d:%02d %s" % (when.strftime("%b"), when.day, when.year, hour, when.minute,
                                            when.second, "AM" if when.hour < 12 else "PM")


def strava_export(files, rows_only=()):
    """files: [(activity_id, start_utc, name, segments, kind 'fit'|'gpx')]. rows_only: manual entries
    [(activity_id, start_utc, name, km, moving_s, avg_hr)]. Returns {relative path: bytes}."""
    out = {}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(STRAVA_HEADER)
    for entry in files:
        aid, start, name, segments, kind = entry[:5]
        race = len(entry) > 5 and entry[5]
        rel = "activities/%s.%s.gz" % (aid, kind)
        raw = fit_bytes(start, segments) if kind == "fit" else gpx_text(start, segments, name).encode("utf-8")
        out[rel] = gzip.compress(raw)
        secs = sum(s[0] for s in segments)
        meters = sum(s[0] * s[1] for s in segments)
        hr = int(round(sum(s[0] * s[2] for s in segments) / float(secs)))
        w.writerow([aid, strava_date(start), name, "Run", "", secs, "%.2f" % (meters / 1000), hr + 8, 40, "false",
                    "", "", rel, "", "", secs, secs, "%.1f" % meters, 5.0, "%.3f" % (meters / secs), 20, 20,
                    hr + 8, hr, "", "", 600, "", "1.0" if race else ""])
    for aid, start, name, km, moving, hr in rows_only:
        w.writerow([aid, strava_date(start), name, "Run", "", moving, "%.2f" % km, "", "", "false", "", "", "", "",
                    "", moving, moving, "%.1f" % (km * 1000), "", "%.3f" % (km * 1000 / moving), "", "", "", hr,
                    "", "", "", "4", ""])
    out["activities.csv"] = buf.getvalue().encode("utf-8")
    return out


def write_tree(root, files):
    for rel, data in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)


def write_zip(path, files, prefix="export_12345/"):
    with zipfile.ZipFile(path, "w") as z:
        for rel, data in files.items():
            z.writestr(prefix + rel, data)


def utc(*args):
    return fit_writer.utc(*args)


# A made-up runner: HM 1:32 -> MP ~7:19/mi; max HR 186 -> GA ceiling 151 bpm; CP 300 W.
ZONE_ARGS = {"race": "HM=1:32:00", "max_hr": 186, "cp": 300}


def two_week_block():
    """Two Mon-Sun weeks from Mon 1 Feb 2027 as (date, segments) for an analysis test.

    Week 1: easy runs too hot (HR 158-162), LT intervals in band, long run, no MLR.
    Week 2: VO2max reps, a GA run, an MLR, hard Thu right after the VO2 Wed, long run.
    """
    d = lambda day, hh=13: utc(2027, 2, day, hh)  # noqa: E731
    lt = intervals(3, 660, 412, 164, 285)                      # 3 x 11 min at ~6:52/mi
    vo2 = intervals(5, 240, 380, 176, 315, rec_s=150)          # 5 x 4 min at ~6:20/mi
    return [
        (d(2), easy(7, 500, 160, 235)),      # Tue: "easy" at 8:20/mi, HR 160 (too fast)
        (d(3), lt),                          # Wed: LT
        (d(4), easy(6, 505, 158, 232)),      # Thu: too fast again
        (d(5), easy(5, 560, 132, 205)),      # Fri: proper recovery
        (d(7), easy(15, 520, 148, 225)),     # Sun: long run
        (d(9), easy(6, 540, 140, 215)),      # Tue: GA
        (d(10), vo2),                        # Wed: VO2max
        (d(11), intervals(2, 900, 412, 163, 285)),  # Thu: LT straight after VO2 (spacing problem)
        (d(12), easy(11, 520, 147, 224)),    # Fri: MLR
        (d(14), easy(16, 525, 149, 226)),    # Sun: long run
    ]


def strava_api_activity(aid, start, segments, name="Run", utc_offset_s=-25200, workout_type=0,
                        streams=True, laps=True, streams_as_list=False, trainer=False):
    """An activity shaped like Strava's API / MCP output, with optional laps and streams."""
    secs = sum(s[0] for s in segments)
    meters = sum(s[0] * s[1] for s in segments)
    hr = round(sum(s[0] * s[2] for s in segments) / float(secs), 1)
    watts = round(sum(s[0] * (s[3] or 0) for s in segments) / float(secs), 1)
    act = {"id": aid, "name": name, "type": "Run", "sport_type": "VirtualRun" if trainer else "Run",
           "trainer": trainer, "start_date": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "start_date_local": (start + dt.timedelta(seconds=utc_offset_s)).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "utc_offset": float(utc_offset_s), "distance": round(meters, 1), "moving_time": secs,
           "elapsed_time": secs, "average_heartrate": hr, "max_heartrate": max(s[2] for s in segments) + 4,
           "average_watts": watts, "total_elevation_gain": 12.0, "workout_type": workout_type}
    if laps:
        act["laps"] = [{"lap_index": i + 1, "distance": round(sec * sp, 1), "moving_time": sec, "elapsed_time": sec,
                        "average_heartrate": h, "max_heartrate": h + 3, "average_watts": p}
                       for i, (sec, sp, h, p) in enumerate(segments)]
    if streams:
        t, d, hrs, ws, total = [], [], [], [], 0.0
        for sec, sp, h, p in segments:
            for _ in range(sec):
                t.append(len(t))
                d.append(round(total, 1))
                hrs.append(h)
                ws.append(p or 0)
                total += sp
        arrays = {"time": t, "distance": d, "heartrate": hrs, "watts": ws}
        if streams_as_list:
            act["streams"] = [{"type": k, "data": v, "series_type": "time"} for k, v in arrays.items()]
        else:
            act["streams"] = {k: {"data": v, "series_type": "time", "original_size": len(v), "resolution": "high"}
                              for k, v in arrays.items()}
    return act


def strava_api_bundle(act):
    """The per-run bundle layout some export pipelines use: summary + detail + laps + streams side by side."""
    detail = {k: v for k, v in act.items() if k not in ("laps", "streams")}
    summary = {k: detail[k] for k in ("id", "name", "type", "sport_type", "start_date", "distance", "moving_time",
                                      "elapsed_time", "average_heartrate", "average_watts")}
    return {"exported_at": "2027-01-10T00:00:00Z", "activity_id": str(act["id"]), "summary": summary,
            "activity": detail, "laps": act.get("laps"), "zones": None, "streams": act.get("streams")}
