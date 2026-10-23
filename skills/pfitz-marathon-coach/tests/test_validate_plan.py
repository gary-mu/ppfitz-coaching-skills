"""Unit tests for scripts/validate_plan.py.

Run from the repo root:
    python3 -m unittest discover -s skills/pfitz-marathon-coach/tests -v
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPT = os.path.join(SKILL, "scripts", "validate_plan.py")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
sys.path.insert(0, HERE)

import plan_factory as pf  # noqa: E402
import validate_plan as vp  # noqa: E402


def run(plan, **overrides):
    return vp.validate(plan, overrides or None)


class Base(unittest.TestCase):
    def assertPasses(self, report):
        self.assertTrue(report.ok, "expected pass, got: %s"
                        % [(i.rule, i.message) for i in report.failures])

    def assertFailsOn(self, report, rule):
        self.assertIn(rule, report.failed_rules(),
                      "expected a %r failure, got: %s"
                      % (rule, [(i.rule, i.message) for i in report.failures]))

    def assertWarnsOn(self, report, rule):
        self.assertIn(rule, report.warned_rules(),
                      "expected a %r warning, got: %s"
                      % (rule, [(i.rule, i.message) for i in report.warnings]))


class LondonCalendar(Base):
    """London Marathon 2027 runs Sat 24 and Sun 25 April."""

    def test_L1_sunday_wave_18_weeks(self):
        plan = pf.london_sunday_18()
        report = run(plan)
        self.assertPasses(report)
        self.assertEqual(report.warnings, [])
        self.assertEqual(report.summary["start"], "2026-12-21")
        self.assertEqual(report.summary["week_starts_on"], "Mon")
        self.assertEqual(plan["weeks"][-1]["days"][-1]["date"], "2027-04-25")

    def test_L2_saturday_wave_shifts_whole_block(self):
        report = run(pf.london_saturday_18())
        self.assertPasses(report)
        self.assertEqual(report.summary["start"], "2026-12-20")
        self.assertEqual(report.summary["week_starts_on"], "Sun")
        self.assertEqual(report.summary["race_date"], "2027-04-24")

    def test_L3_saturday_race_with_only_the_race_moved_fails(self):
        plan = pf.london_sunday_18()
        plan["race"]["date"] = "2027-04-24"
        pf.day(plan, 18, 5)["sessions"] = [{"type": "race"}]   # Saturday
        pf.day(plan, 18, 6)["sessions"] = []                   # Sunday now empty
        report = run(plan)
        self.assertFailsOn(report, "race_day")
        self.assertTrue(any("Sun-Sat" in i.message for i in report.failures))

    def test_L4_race_date_mismatch_fails(self):
        plan = pf.london_sunday_18()
        plan["race"]["date"] = "2027-04-24"
        self.assertFailsOn(run(plan), "race_day")

    def test_L5_twelve_weeks_starts_1_feb(self):
        report = run(pf.london_sunday_12())
        self.assertPasses(report)
        self.assertEqual(report.summary["start"], "2027-02-01")
        self.assertEqual(report.summary["weeks"], 12)

    def test_L6_threshold_on_christmas_day_warns(self):
        plan = pf.london_sunday_18()
        friday = pf.day(plan, 1, 4)
        self.assertEqual(friday["date"], "2026-12-25")
        friday["sessions"] = [{"type": "lt", "distance": [5, 6], "lt_minutes": [20, 25]}]
        report = run(plan)
        self.assertPasses(report)
        self.assertWarnsOn(report, "holiday")

    def test_custom_holiday_list(self):
        plan = pf.london_sunday_18()
        tuesday_week7 = pf.day(plan, 7, 1)        # an LT day
        plan["holidays"] = [tuesday_week7["date"]]
        self.assertWarnsOn(run(plan), "holiday")

    def test_missing_race_session_fails(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 18, 6)["sessions"] = []
        self.assertFailsOn(run(plan), "race_day")

    def test_post_race_recovery_weeks_allowed(self):
        plan = pf.london_sunday_18()
        plan["weeks"].append({"week": 19, "phase": "recovery", "days": [
            {"date": "2027-04-%02d" % (26 + i), "sessions": [] if i < 3 else
             [{"type": "recovery", "distance": [3, 4]}]} for i in range(5)] + [
            {"date": "2027-05-01", "sessions": [{"type": "recovery", "distance": [4, 5]}]},
            {"date": "2027-05-02", "sessions": [{"type": "ga", "distance": [5, 6]}]}]})
        self.assertPasses(run(plan))

    def test_gap_between_weeks_fails(self):
        plan = pf.london_sunday_18()
        for d in plan["weeks"][1]["days"]:
            d["date"] = d["date"].replace("2026-12-2", "2026-12-1")  # breaks contiguity
        self.assertFailsOn(run(plan), "calendar")

    def test_six_day_week_fails(self):
        plan = pf.london_sunday_18()
        plan["weeks"][3]["days"].pop()
        self.assertFailsOn(run(plan), "calendar")


class VolumeRules(Base):
    def weeks_with(self, **vol_by_week):
        weeks = [list(w) for w in pf.WEEKS_18]
        for key, vol in vol_by_week.items():
            weeks[int(key[1:]) - 1][2] = vol
        return pf.build_plan("2026-12-21", [tuple(w) for w in weeks], "2027-04-25")

    def test_ramp_over_10_percent_fails(self):
        self.assertFailsOn(run(self.weeks_with(w10=75)), "ramp")

    def test_ramp_limit_is_configurable(self):
        self.assertPasses(run(self.weeks_with(w10=75), ramp_max=0.25))

    def test_no_lighter_week_fails(self):
        weeks = [(ph, t, 48 + i if ph != "taper" else v)
                 for i, (ph, t, v) in enumerate(pf.WEEKS_18)]
        plan = pf.build_plan("2026-12-21", weeks, "2027-04-25")
        self.assertFailsOn(run(plan), "lighter_week")

    def test_taper_must_step_down(self):
        self.assertFailsOn(run(self.weeks_with(w16=45, w17=48)), "taper_stepdown")

    def test_shallow_taper_warns(self):
        report = run(self.weeks_with(w16=62))
        self.assertWarnsOn(report, "taper_depth")

    def test_two_week_taper_fails(self):
        plan = pf.london_sunday_18()
        plan["weeks"][15]["phase"] = "race_prep"
        self.assertFailsOn(run(plan), "taper_length")

    def test_phase_out_of_order_fails(self):
        plan = pf.london_sunday_18()
        plan["weeks"][7]["phase"] = "endurance"
        self.assertFailsOn(run(plan), "phase_order")

    def test_km_units(self):
        plan = pf.london_sunday_18()
        plan["units"] = "km"
        report = run(plan)
        self.assertPasses(report)
        self.assertEqual(report.summary["units"], "km")


class SpacingRules(Base):
    def test_two_hard_days_in_a_row_fail(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 7, 2)["sessions"] = [{"type": "lt", "distance": [9, 10], "lt_minutes": [25, 30]}]
        self.assertFailsOn(run(plan), "consecutive_hard")

    def test_three_moderate_hard_days_in_a_row_fail(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 7, 3)["sessions"] = [{"type": "mlr", "distance": [11, 12]}]   # Tue LT, Wed MLR, Thu MLR
        self.assertFailsOn(run(plan), "streak")

    def test_day_after_long_run_must_be_easy(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 2, 0)["sessions"] = [{"type": "ga", "distance": [6, 7]}]   # Monday after Sunday long
        self.assertFailsOn(run(plan), "after_long")

    def test_long_run_the_day_after_lt_fails(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 7, 2)["sessions"] = [{"type": "long", "distance": [15, 16]}]
        self.assertFailsOn(run(plan), "after_quality")

    def test_mlr_the_day_after_lt_is_allowed(self):
        plan = pf.london_sunday_18()
        self.assertEqual(pf.day(plan, 7, 1)["sessions"][0]["type"], "lt")
        self.assertEqual(pf.day(plan, 7, 2)["sessions"][0]["type"], "mlr")
        self.assertPasses(run(plan))

    def test_moderate_day_before_tuneup_fails(self):
        plan = pf.london_sunday_18()
        self.assertEqual(pf.day(plan, 13, 5)["sessions"][0]["type"], "tuneup")
        pf.day(plan, 13, 4)["sessions"] = [{"type": "speed", "distance": [6, 7], "reps": "8 x 200 m"}]
        self.assertFailsOn(run(plan), "before_race")

    def test_easy_long_run_after_tuneup_is_allowed(self):
        plan = pf.london_sunday_18()
        self.assertEqual(pf.day(plan, 13, 6)["sessions"][0]["type"], "long")
        self.assertNotIn("mp_distance", pf.day(plan, 13, 6)["sessions"][0])
        self.assertPasses(run(plan))

    def test_mp_long_run_after_tuneup_fails(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 13, 6)["sessions"][0]["mp_distance"] = [8, 10]
        self.assertFailsOn(run(plan), "consecutive_hard")


class DoublesAndFormat(Base):
    def test_double_under_70_mpw_fails(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 5, 3)["sessions"].append({"type": "recovery", "distance": [3, 4]})
        self.assertFailsOn(run(plan), "doubles")

    def test_recovery_double_at_70_plus_is_allowed(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 14, 3)["sessions"].append({"type": "recovery", "distance": [3, 4]})
        self.assertPasses(run(plan))

    def test_double_with_two_non_recovery_runs_fails(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 14, 3)["sessions"].append({"type": "ga", "distance": [3, 4]})
        self.assertFailsOn(run(plan), "doubles")

    def test_range_wider_than_2_miles_fails(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 3, 6)["sessions"][0]["distance"] = [15, 18]
        self.assertFailsOn(run(plan), "range_width")

    def test_single_number_range_warns(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 3, 6)["sessions"][0]["distance"] = [16, 16]
        report = run(plan)
        self.assertPasses(report)
        self.assertWarnsOn(report, "range")

    def test_lt_in_miles_fails(self):
        plan = pf.london_sunday_18()
        lt = pf.day(plan, 7, 1)["sessions"][0]
        del lt["lt_minutes"]
        lt["lt_distance"] = [5, 6]
        self.assertFailsOn(run(plan), "lt_by_time")

    def test_vo2_without_reps_fails(self):
        plan = pf.london_sunday_18()
        del pf.day(plan, 12, 1)["sessions"][0]["reps"]
        self.assertFailsOn(run(plan), "format")

    def test_missing_mlr_in_most_weeks_fails(self):
        plan = pf.london_sunday_18()
        for w in plan["weeks"][:15]:
            for d in w["days"]:
                for s in d["sessions"]:
                    if s["type"] == "mlr":
                        s["type"] = "ga"
        report = run(plan)
        self.assertFailsOn(report, "mlr")


class BadInput(Base):
    def assertBadInput(self, plan):
        with self.assertRaises(vp.InputError):
            vp.validate(plan)

    def test_not_an_object(self):
        self.assertBadInput([])

    def test_missing_weeks(self):
        self.assertBadInput({"race": {"date": "2027-04-25"}})

    def test_missing_race(self):
        plan = pf.london_sunday_18()
        del plan["race"]
        self.assertBadInput(plan)

    def test_unknown_session_type(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 1, 1)["sessions"][0]["type"] = "tempo"
        self.assertBadInput(plan)

    def test_distance_not_a_pair(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 1, 1)["sessions"][0]["distance"] = 8
        self.assertBadInput(plan)

    def test_bad_date(self):
        plan = pf.london_sunday_18()
        pf.day(plan, 1, 1)["date"] = "2026-13-40"
        self.assertBadInput(plan)

    def test_unknown_phase(self):
        plan = pf.london_sunday_18()
        plan["weeks"][0]["phase"] = "build"
        self.assertBadInput(plan)

    def test_unknown_config_key(self):
        plan = pf.london_sunday_18()
        plan["config"] = {"ramp_maximum": 0.2}
        self.assertBadInput(plan)


class CommandLine(unittest.TestCase):
    def cli(self, *args, stdin=None):
        proc = subprocess.run([sys.executable, "-I", SCRIPT] + list(args), input=stdin,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
        return proc.returncode, proc.stdout, proc.stderr

    def write(self, data):
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        with fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))
        self.addCleanup(os.unlink, fh.name)
        return fh.name

    def test_pass_exit_0(self):
        code, out, _ = self.cli(self.write(pf.london_sunday_18()))
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_failure_exit_1_and_json(self):
        plan = pf.london_sunday_18()
        plan["race"]["date"] = "2027-04-24"
        code, out, _ = self.cli(self.write(plan), "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertIn("race_day", {f["rule"] for f in data["failures"]})

    def test_broken_json_exit_2(self):
        code, _, err = self.cli(self.write("{not json"))
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)

    def test_stdin(self):
        code, out, _ = self.cli("-", stdin=json.dumps(pf.london_sunday_12()))
        self.assertEqual(code, 0, out)

    def test_set_override(self):
        weeks = [list(w) for w in pf.WEEKS_18]
        weeks[9][2] = 75
        path = self.write(pf.build_plan("2026-12-21", [tuple(w) for w in weeks], "2027-04-25"))
        self.assertEqual(self.cli(path)[0], 1)
        self.assertEqual(self.cli(path, "--set", "ramp_max=0.25")[0], 0)

    def test_schema(self):
        code, out, _ = self.cli("--schema")
        self.assertEqual(code, 0)
        self.assertIn("lt_minutes", out)
        self.assertIn("ramp_max", out)


if __name__ == "__main__":
    unittest.main()
