"""Tests for scripts/workout_import.py with synthetic files."""

import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, HERE)

import workout_fixtures as wf  # noqa: E402
import workout_import as wi  # noqa: E402

MI = wf.MILE_M


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def load(self, *paths, **kw):
        kw.setdefault("utc_offset_min", 0)
        return wi.load(list(paths), **kw)


class Gpx(Tmp):
    def test_strava_style_gpx(self):
        seg = wf.easy(5, 540, 140, 210)
        path = self.write("run.gpx", wf.gpx_text(wf.utc(2027, 1, 5, 13), seg, "Morning Run"))
        a = self.load(path)[0]
        self.assertEqual(a["source"], "gpx")
        self.assertEqual(a["name"], "Morning Run")
        self.assertAlmostEqual(a["distance_m"], 5 * MI, delta=0.01 * 5 * MI)
        self.assertEqual(a["avg_hr"], 140)          # the hr=0 first point is ignored
        self.assertEqual(a["avg_power"], 210)
        self.assertEqual(a["efforts"], [])          # steady run: no efforts
        self.assertEqual(a["date"], "2027-01-05")

    def test_intervals_are_found(self):
        seg = wf.intervals(3, 660, 412, 164, 285)
        a = self.load(self.write("int.gpx", wf.gpx_text(wf.utc(2027, 1, 6, 13), seg)))[0]
        long_efforts = [e for e in a["efforts"] if e["duration_s"] > 300]
        self.assertEqual(len(long_efforts), 3)
        for e in long_efforts:
            self.assertAlmostEqual(e["duration_s"], 660, delta=40)

    def test_renamed_gpx_is_sniffed(self):
        seg = wf.easy(3, 540, 140)
        for name in ("run.xml", "run.gpx.txt"):
            path = self.write(name, wf.gpx_text(wf.utc(2027, 1, 5), seg))
            self.assertEqual(self.load(path)[0]["source"], "gpx")

    def test_renamed_files_in_folder(self):
        seg = wf.easy(3, 540, 140)
        for i, name in enumerate(("uploads/run.xml", "uploads/run.gpx.txt", "uploads/run")):
            self.write(name, wf.gpx_text(wf.utc(2027, 1, 5 + i), seg))
        self.write("uploads/notes.txt", "felt good this week\n")
        warnings = []
        acts = self.load(os.path.join(self.dir, "uploads"), warnings=warnings)
        self.assertEqual(sorted(a["date"] for a in acts), ["2027-01-05", "2027-01-06", "2027-01-07"])
        self.assertTrue(any("notes.txt" in w for w in warnings), warnings)

    def test_is_supported(self):
        for name in ("run.gpx", "run.xml", "run.gpx.txt", "run.fit.gz", "run", "export/run"):
            self.assertTrue(wi.is_supported(name), name)
        for name in ("photo.jpg", "export/", "run.pdf"):
            self.assertFalse(wi.is_supported(name), name)

    def test_gzipped(self):
        seg = wf.easy(3, 540, 140)
        path = self.write("run.gpx.gz", gzip.compress(wf.gpx_text(wf.utc(2027, 1, 5), seg).encode()))
        self.assertEqual(len(self.load(path)), 1)

    def test_local_date_uses_offset(self):
        seg = wf.easy(3, 540, 140)
        path = self.write("late.gpx", wf.gpx_text(wf.utc(2027, 1, 6, 3), seg))  # 03:00 UTC
        self.assertEqual(wi.load([path], utc_offset_min=-480)[0]["date"], "2027-01-05")  # 19:00 PST


class Fit(Tmp):
    def test_fit_with_laps_and_offset(self):
        path = self.write("run.fit", wf.fit_bytes(wf.utc(2027, 1, 6, 3), wf.intervals(5, 240, 380, 176, 315),
                                                  utc_offset_hours=-8))
        a = wi.load([path])[0]
        self.assertEqual(a["date"], "2027-01-05")   # the FIT file's own offset wins
        self.assertEqual(a["utc_offset_min"], -480)
        self.assertEqual(len(a["laps"]), 1 + 5 + 4 + 1)  # warm-up, reps, recoveries, cool-down
        self.assertTrue(a["has_stream"])

    def test_decoupling_on_long_steady_run(self):
        seg = wf.easy(14, 520, 145, 225)
        data = wf.fit_writer.build_run(wf.utc(2027, 1, 10), wf.segments_to_laps(seg), hr_drift_per_hour=10)
        a = self.load(self.write("long.fit", data))[0]
        self.assertGreater(a["decoupling_pct"], 3)


class Tcx(Tmp):
    def test_tcx_laps(self):
        seg = wf.easy(2, 540, 140) + [(600, 4.0, 165, 0)]
        a = self.load(self.write("run.tcx", wf.tcx_text(wf.utc(2027, 1, 7, 13), seg)))[0]
        self.assertEqual(len(a["laps"]), 2)
        self.assertEqual(a["laps"][1]["avg_hr"], 165)
        self.assertAlmostEqual(a["distance_m"], 2 * MI + 2400, delta=5)


class StravaExport(Tmp):
    def export(self):
        return wf.strava_export(
            [("101", wf.utc(2027, 1, 5, 14, 17), "Easy", wf.easy(6, 540, 140), "gpx"),
             ("102", wf.utc(2027, 1, 6, 14), "LT", wf.intervals(2, 900, 412, 163, 285), "fit")],
            rows_only=[("103", wf.utc(2027, 1, 8, 15), "Treadmill (manual)", 8.0, 2700, 138)])

    def check(self, acts):
        self.assertEqual([a["id"] for a in acts], ["strava-101", "strava-102", "strava-103"])
        self.assertEqual(acts[0]["source"], "strava_export")
        self.assertEqual(acts[0]["name"], "Easy")
        self.assertTrue(acts[1]["laps"])
        manual = acts[2]
        self.assertEqual(manual["source"], "strava_csv")
        self.assertAlmostEqual(manual["distance_m"], 8000, delta=1)   # second Distance column (meters)
        self.assertEqual(manual["avg_hr"], 138)
        self.assertEqual(manual["rpe"], 4)
        self.assertEqual(manual["date"], "2027-01-08")

    def test_folder(self):
        wf.write_tree(os.path.join(self.dir, "export"), self.export())
        self.check(self.load(os.path.join(self.dir, "export")))

    def test_zip(self):
        path = os.path.join(self.dir, "export.zip")
        wf.write_zip(path, self.export())
        self.check(self.load(path))

    def test_csv_alone(self):
        files = self.export()
        path = self.write("activities.csv", files["activities.csv"])
        acts = self.load(path)
        self.assertEqual(len(acts), 3)
        self.assertTrue(all(a["source"] == "strava_csv" for a in acts))

    def test_date_format(self):
        when, date_only = wi.parse_datetime("Jan 5, 2027, 2:17:47 PM")
        self.assertEqual(when, wf.utc(2027, 1, 5, 14, 17).replace(second=47))
        self.assertFalse(date_only)

    def test_single_distance_column_uses_average_speed(self):
        h = wi.Header(["Distance", "Average Speed"])
        self.assertAlmostEqual(wi.strava_distance(h, ["10.00", "3.0"], 3333, None), 10000)
        self.assertAlmostEqual(wi.strava_distance(h, ["6.21", "3.0"], 3333, None), 6.21 * MI)


class DuplicatesAndWindows(Tmp):
    def test_duplicate_uploads_keep_the_richest(self):
        seg = wf.easy(5, 540, 140, 215)
        start = wf.utc(2027, 1, 5, 13)
        gpx_no_power = wf.gpx_text(start + wf.dt.timedelta(seconds=1), [(s[0], s[1], s[2], 0) for s in seg])
        self.write("phone.gpx", gpx_no_power)
        self.write("watch.fit", wf.fit_bytes(start, seg))
        warnings = []
        acts = wi.load([self.dir], utc_offset_min=0, warnings=warnings)
        self.assertEqual(len(acts), 1)
        self.assertEqual(acts[0]["source"], "fit")
        self.assertTrue(any("duplicate" in w for w in warnings))

    def test_separate_runs_same_day_are_kept(self):
        self.write("am.fit", wf.fit_bytes(wf.utc(2027, 1, 5, 7), wf.easy(5, 540, 140)))
        self.write("pm.fit", wf.fit_bytes(wf.utc(2027, 1, 5, 18), wf.easy(4, 560, 135)))
        self.assertEqual(len(self.load(self.dir)), 2)

    def test_strava_window_skips_files_outside(self):
        files = wf.strava_export([
            ("1", wf.utc(2026, 6, 1, 13), "Old", wf.easy(5, 540, 140), "fit"),
            ("2", wf.utc(2027, 1, 5, 13), "New", wf.easy(5, 540, 140), "fit", True)])
        opened = []

        def opener(rel):
            opened.append(rel)
            return files.get(rel)
        acts = wi.read_strava_csv(files["activities.csv"].decode(), opener, "x.csv", since="2027-01-01")
        self.assertEqual([a["name"] for a in acts], ["New"])
        self.assertEqual(opened, ["activities/2.fit.gz"])
        self.assertTrue(acts[0]["race_flag"])     # Strava "Competition" tag


class StravaApiJson(Tmp):
    """Activities shaped like Strava's API, as a Strava connector (MCP) returns them."""

    def write_json(self, name, doc):
        return self.write(name, json.dumps(doc))

    def lt_session(self, aid=1, **kw):
        return wf.strava_api_activity(aid, wf.utc(2027, 1, 6, 14), wf.intervals(3, 660, 412, 164, 285),
                                      name="Threshold 3x11", **kw)

    def test_single_activity_with_laps_and_streams(self):
        a = wi.load([self.write_json("one.json", self.lt_session())])[0]
        self.assertEqual(a["source"], "strava_api")
        self.assertEqual(a["id"], "strava-1")
        self.assertEqual(len(a["laps"]), 7)
        self.assertTrue(a["has_stream"])
        self.assertEqual(len([e for e in a["efforts"] if e["duration_s"] > 300]), 3)
        self.assertEqual(a["utc_offset_min"], -420)
        self.assertEqual(a["date"], "2027-01-06")

    def test_list_and_streams_as_list(self):
        doc = [self.lt_session(1, streams_as_list=True),
               wf.strava_api_activity(2, wf.utc(2027, 1, 7, 14), wf.easy(6, 540, 140, 215), streams=False)]
        acts = wi.load([self.write_json("list.json", doc)])
        self.assertEqual(len(acts), 2)
        self.assertTrue(acts[0]["has_stream"])
        self.assertFalse(acts[1]["has_stream"])
        self.assertAlmostEqual(acts[1]["distance_m"], 6 * MI, delta=5)

    def test_bundle_with_null_streams(self):
        act = self.lt_session(3)
        bundle = wf.strava_api_bundle(act)
        bundle["streams"] = None
        bundle["laps"] = None
        a = wi.load([self.write_json("b.json", bundle)])[0]
        self.assertEqual(a["source"], "strava_api")
        self.assertFalse(a["has_stream"])
        self.assertEqual(a["laps"], [])
        self.assertEqual(a["avg_power"], round(act["average_watts"]))

    def test_race_and_treadmill_flags(self):
        race = wf.strava_api_activity(4, wf.utc(2027, 1, 9, 15), wf.easy(6.2, 400, 172, 290), workout_type=1)
        tread = wf.strava_api_activity(5, wf.utc(2027, 1, 10, 15), wf.easy(5, 540, 140), trainer=True)
        acts = wi.load([self.write_json("flags.json", [race, tread])])
        self.assertTrue(acts[0]["race_flag"])
        self.assertTrue(acts[1]["treadmill"])

    def test_utc_offset_option_overrides_strava_offset(self):
        late = wf.strava_api_activity(6, wf.utc(2027, 1, 6, 3), wf.easy(4, 540, 140), utc_offset_s=28800)  # Taiwan
        path = self.write_json("tz.json", late)
        self.assertEqual(wi.load([path])[0]["date"], "2027-01-06")                      # 11:00 in Taiwan
        self.assertEqual(wi.load([path], utc_offset_min=-480)[0]["date"], "2027-01-05")  # 19:00 in California

    def test_activities_json_with_stream(self):
        seg = wf.intervals(3, 660, 412, 164, 285)
        streams = wf.strava_api_activity(7, wf.utc(2027, 1, 6), seg)["streams"]
        doc = {"units": "mi", "activities": [{"date": "2027-01-06", "distance": 9.0, "duration": "1:12:00",
                                              "stream": {k: v["data"] for k, v in streams.items()}}]}
        a = wi.load([self.write_json("a.json", doc)])[0]
        self.assertTrue(a["has_stream"])
        self.assertEqual(len([e for e in a["efforts"] if e["duration_s"] > 300]), 3)

    def test_export_pipeline_summary_csv(self):
        path = self.write("strava_runs_summary.csv",
                          "activity_id,date_local,name,distance_km,moving_time_s,elapsed_time_s,avg_power_w,"
                          "weighted_power_w,max_power_w,avg_hr,max_hr,avg_cadence_spm,elevation_gain_m,kilojoules\n"
                          "11,2027-01-05 18:40,Easy,9.656,3300,3320,215,218,260,138,150,176,20,700\n")
        a = self.load(path)[0]
        self.assertEqual(a["date"], "2027-01-05")     # local time kept as written, not shifted
        self.assertAlmostEqual(a["distance_m"], 9656)
        self.assertEqual(a["moving_s"], 3300)
        self.assertEqual(a["avg_power"], 215)
        self.assertEqual(a["avg_hr"], 138)


class GenericCsvAndJson(Tmp):
    def test_generic_csv_km(self):
        path = self.write("log.csv", "Date,Distance (km),Time,Avg HR,Notes\n2027-01-05,12.5,1:02:30,141,easy\n"
                                     "2027-01-06,8,40:00,,recovery\n")
        acts = self.load(path)
        self.assertEqual(len(acts), 2)
        self.assertAlmostEqual(acts[0]["distance_m"], 12500)
        self.assertEqual(acts[0]["moving_s"], 3750)
        self.assertEqual(acts[0]["avg_hr"], 141)
        self.assertIsNone(acts[1]["avg_hr"])

    def test_activities_json_from_pasted_log(self):
        doc = {"units": "mi", "activities": [
            {"date": "2027-01-05", "distance": 8, "duration": "1:04:00", "avg_hr": 142},
            {"date": "2027-01-06", "distance": 10, "duration": "1:15:00",
             "laps": [{"distance": 1, "duration": "6:40", "avg_hr": 165}]}]}
        acts = self.load(self.write("a.json", json.dumps(doc)))
        self.assertAlmostEqual(acts[0]["distance_m"], 8 * MI)
        self.assertEqual(acts[1]["laps"][0]["duration_s"], 400)

    def test_round_trip_through_output(self):
        seg = wf.easy(4, 540, 140)
        src = self.write("run.gpx", wf.gpx_text(wf.utc(2027, 1, 5), seg))
        out = os.path.join(self.dir, "activities.json")
        code = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "workout_import.py"), src, "-o", out,
                               "--utc-offset", "0"], stdout=subprocess.PIPE).returncode
        self.assertEqual(code, 0)
        again = self.load(out)
        self.assertEqual(len(again), 1)
        self.assertAlmostEqual(again[0]["distance_m"], 4 * MI, delta=0.01 * 4 * MI)

    def test_since_until_and_runs_only(self):
        path = self.write("log.csv", "Date,Distance,Time,Type\n2027-01-01,5,40:00,Run\n2027-01-03,20,1:00:00,Ride\n"
                                     "2027-01-05,6,48:00,Run\n")
        self.assertEqual(len(self.load(path, since="2027-01-02")), 2)
        self.assertEqual(len(self.load(path, runs_only=True)), 2)
        self.assertEqual(len(self.load(path, until="2027-01-03", runs_only=True)), 1)

    def test_bad_inputs(self):
        with self.assertRaises(wi.ImportError_):
            self.load(self.write("x.csv", "Foo,Bar\n1,2\n"))
        with self.assertRaises(wi.ImportError_):
            self.load(os.path.join(self.dir, "missing.fit"))
        with self.assertRaises(wi.ImportError_):
            self.load(self.write("broken.fit", b"not fit data at all"))

    def test_schema_cli(self):
        out = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "workout_import.py"), "--schema"],
                             stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(out.returncode, 0)
        self.assertIn('"activities"', out.stdout)


if __name__ == "__main__":
    unittest.main()
