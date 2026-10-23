"""Tests for scripts/analyze_training.py on a synthetic two-week block."""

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

import analyze_training as at  # noqa: E402
import paces  # noqa: E402
import plan_factory as pf  # noqa: E402
import workout_fixtures as wf  # noqa: E402
import workout_import as wi  # noqa: E402


def zones(cp=300):
    return paces.zones(race=(21097.5, 5520), max_hr=186, cp=cp)


class Block(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        for i, (start, seg) in enumerate(wf.two_week_block()):
            with open(os.path.join(cls.dir, "run%02d.fit" % i), "wb") as fh:
                fh.write(wf.fit_bytes(start, seg))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def acts(self):
        return wi.load([self.dir], utc_offset_min=0)

    def report(self, z="default", plan=None, drop=(), until=None):
        acts = [a for a in self.acts() if a["date"] not in drop]
        return at.analyze(acts, zones() if z == "default" else z, plan, until=until)

    def types(self, rep):
        return {r["date"]: r["type"] for r in rep["runs"]}

    def ids(self, rep):
        return [f["id"] for f in rep["findings"]]

    def test_classification_with_power(self):
        t = self.types(self.report())
        self.assertEqual(t["2027-02-03"], "lt")
        self.assertEqual(t["2027-02-10"], "vo2")
        self.assertEqual(t["2027-02-11"], "lt")
        self.assertEqual(t["2027-02-07"], "long")
        self.assertEqual(t["2027-02-14"], "long")
        self.assertEqual(t["2027-02-12"], "mlr")
        self.assertEqual(t["2027-02-05"], "recovery")

    def test_classification_with_pace_only(self):
        rep = self.report(z=paces.zones(race=(21097.5, 5520), max_hr=186))
        t = self.types(rep)
        self.assertEqual((t["2027-02-03"], t["2027-02-10"], t["2027-02-11"]), ("lt", "vo2", "lt"))
        self.assertTrue(all(r["basis"] == "pace stream" for r in rep["runs"]))

    def test_lt_minutes(self):
        lt = next(r for r in self.report()["runs"] if r["date"] == "2027-02-03")
        self.assertAlmostEqual(lt["detail"]["lt_minutes"], 33, delta=2)

    def test_easy_runs_too_fast(self):
        rep = self.report()
        f = next(f for f in rep["findings"] if f["id"] == "easy_too_fast")
        self.assertEqual(f["severity"], "high")
        self.assertIn("2027-02-02", f["detail"])
        self.assertIn("151 bpm", f["detail"])
        self.assertTrue(any("151 bpm" in s for s in rep["next_steps"]))

    def test_spacing_problems_found(self):
        ids = self.ids(self.report())
        self.assertIn("consecutive_hard", ids)
        self.assertIn("streak", ids)

    def test_mlr_coverage(self):
        self.assertIn("missing_mlr", self.ids(self.report()))
        self.assertIn("missing_mlr", self.ids(self.report(drop=("2027-02-12",))))

    def test_weeks(self):
        weeks = self.report()["weeks"]
        self.assertEqual([w["start"] for w in weeks], ["2027-02-01", "2027-02-08"])
        self.assertFalse(weeks[0]["partial"])      # one quiet Monday is allowed
        self.assertEqual(weeks[1]["mlr"], 1)
        self.assertEqual(len(weeks[1]["quality"]), 2)

    def test_findings_sorted_by_severity(self):
        sev = [f["severity"] for f in self.report()["findings"]]
        self.assertEqual(sev, sorted(sev, key=lambda s: at.SEVERITY_ORDER[s]))

    def test_no_zones(self):
        rep = self.report(z=None)
        self.assertNotIn("easy_too_fast", self.ids(rep))
        self.assertTrue(any("intensity wasn't checked" in n for n in rep["data_notes"]))
        self.assertEqual(self.types(rep)["2027-02-03"], "lt")   # found from the run's own efforts

    def test_plan_adherence(self):
        plan = pf.build_plan("2027-02-01", pf.WEEKS_18, "2027-06-06")
        rep = self.report(plan=plan, drop=("2027-02-14",), until="2027-02-14")
        ids = self.ids(rep)
        self.assertIn("missed_key", ids)
        missed = next(f for f in rep["findings"] if f["id"] == "missed_key")
        self.assertIn("2027-02-14 long", missed["detail"])
        self.assertIn("changed_key", ids)                      # Wed MLR became an LT run
        self.assertEqual([r["week"] for r in rep["plan"]], [1, 2])
        self.assertTrue(any("Don't make up" in s for s in rep["next_steps"]))

    def test_render(self):
        text = at.render(self.report())
        self.assertIn("## Findings", text)
        self.assertIn("| 2027-02-10 | VO2max 5 reps |", text)


class LapsAndSummaries(unittest.TestCase):
    def test_lt_from_laps_only(self):
        acts = wi.read_activities_json(json.dumps({"units": "mi", "activities": [
            {"date": "2027-03-02", "distance": 9, "duration": "1:12:00", "laps": [
                {"distance": 2, "duration": "18:00"},
                {"distance": 1.6, "duration": "11:00"}, {"distance": 0.2, "duration": "1:30"},
                {"distance": 1.6, "duration": "11:00"}, {"distance": 0.2, "duration": "1:30"},
                {"distance": 1.6, "duration": "11:00"}, {"distance": 1.8, "duration": "18:00"}]}]}), "a.json")
        acts = [wi.finish(a) for a in acts]
        rep = at.analyze(acts, zones())
        self.assertEqual(rep["runs"][0]["type"], "lt")
        self.assertEqual(rep["runs"][0]["basis"], "laps")

    def test_treadmill_pace_not_used_for_easy_check(self):
        acts = [wi.finish(a) for a in wi.read_activities_json(json.dumps({"units": "mi", "activities": [
            {"date": "2027-03-02", "distance": 6, "duration": "45:00", "treadmill": True}]}), "a.json")]
        rep = at.analyze(acts, paces.zones(race=(21097.5, 5520)))
        self.assertNotIn("easy_too_fast", [f["id"] for f in rep["findings"]])
        self.assertTrue(any("Treadmill" in n for n in rep["data_notes"]))


class RealWorldQuirks(unittest.TestCase):
    """Patterns seen in real Strava/Stryd exports."""

    def load(self, files):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for name, start, seg in files:
            with open(os.path.join(d, name + ".fit"), "wb") as fh:
                fh.write(wf.fit_bytes(start, seg))
        return wi.load([d], utc_offset_min=0)

    def test_split_session_is_one_run(self):
        acts = self.load([("a", wf.utc(2027, 3, 2, 7), wf.intervals(2, 600, 412, 164, 285)),
                          ("b", wf.utc(2027, 3, 2, 8, 0), wf.easy(2, 540, 140, 215))])
        rep = at.analyze(acts, zones())
        self.assertEqual(len(rep["runs"]), 1)
        self.assertIn("(2 files)", rep["runs"][0]["session"])
        self.assertNotIn("doubles", [f["id"] for f in rep["findings"]])

    def test_named_mp_blocks_in_a_long_run(self):
        seg = wf.easy(3, 520, 145, 225)
        for _ in range(3):
            seg += [(1000, wf.MILE_M / 440, 160, 270), (240, 3.0, 150, 220)]  # ~90% CP, MP-ish pace
        seg += wf.easy(2, 520, 145, 225)
        acts = self.load([("lr", wf.utc(2027, 3, 7, 8), seg)])
        acts[0]["name"] = "Long Run w 3x 17:00 MP tempo"
        run = at.analyze(acts, zones())["runs"][0]
        self.assertEqual(run["type"], "long")
        self.assertTrue(run["detail"].get("mp_m"))
        self.assertEqual(run["hardness"], "hard")

    def test_named_threshold_blocks_count_as_lt(self):
        acts = self.load([("st", wf.utc(2027, 3, 3, 7), wf.intervals(3, 660, 430, 160, 273))])  # 91% CP
        acts[0]["name"] = "Sub-Threshold Intervals: 3x 11:00"
        self.assertEqual(at.analyze(acts, zones())["runs"][0]["type"], "lt")

    def test_wrist_hr_glitch_is_not_called_too_fast(self):
        acts = self.load([("e%d" % i, wf.utc(2027, 3, 2 + i, 7), wf.easy(6, 560, 172, 200)) for i in range(3)])
        rep = at.analyze(acts, zones())
        self.assertNotIn("easy_too_fast", [f["id"] for f in rep["findings"]])
        self.assertTrue(any("locking" in n for n in rep["data_notes"]))


class StravaConnectorData(unittest.TestCase):
    def test_strava_api_json_end_to_end(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        doc = [wf.strava_api_activity(1, wf.utc(2027, 3, 2, 14), wf.easy(6, 540, 140, 215), name="Easy"),
               wf.strava_api_activity(2, wf.utc(2027, 3, 3, 14), wf.intervals(3, 660, 412, 164, 285), name="Threshold"),
               wf.strava_api_activity(3, wf.utc(2027, 3, 6, 15), wf.easy(6.2, 395, 174, 300), name="Park 10K",
                                      workout_type=1, streams=False, laps=False)]
        path = os.path.join(d, "strava.json")
        with open(path, "w") as fh:
            json.dump(doc, fh)
        types = {r["date"]: r["type"] for r in at.analyze(wi.load([path]), zones())["runs"]}
        self.assertEqual(types, {"2027-03-02": "recovery", "2027-03-03": "lt", "2027-03-06": "tuneup"})


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        p = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "analyze_training.py")] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return p.returncode, p.stdout, p.stderr

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        for i, (start, seg) in enumerate(wf.two_week_block()[:5]):
            with open(os.path.join(self.dir, "r%d.gpx" % i), "w") as fh:
                fh.write(wf.gpx_text(start, seg))

    def test_markdown(self):
        code, out, err = self.run_cli(self.dir, "--race", "HM=1:32:00", "--max-hr", "186", "--utc-offset", "0")
        self.assertEqual(code, 0, err)
        self.assertIn("# Training review", out)

    def test_json(self):
        code, out, err = self.run_cli(self.dir, "--goal-time", "3:15:00", "--json", "--utc-offset", "0")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["period"]["runs"], 5)

    def test_cp_without_anchor_is_bad_input(self):
        self.assertEqual(self.run_cli(self.dir, "--cp", "300")[0], 2)

    def test_missing_path_is_bad_input(self):
        self.assertEqual(self.run_cli(os.path.join(self.dir, "nope"))[0], 2)


if __name__ == "__main__":
    unittest.main()
