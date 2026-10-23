"""Tests for scripts/paces.py."""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "paces.py")
sys.path.insert(0, os.path.dirname(SCRIPT))
import paces  # noqa: E402


class Parsing(unittest.TestCase):
    def test_durations(self):
        self.assertEqual(paces.parse_duration("41:30"), 2490)
        self.assertEqual(paces.parse_duration("1:32:10"), 5530)

    def test_distances(self):
        self.assertEqual(paces.parse_distance("10K"), 10000)
        self.assertEqual(paces.parse_distance("HM"), 21097.5)
        self.assertEqual(paces.parse_distance("half marathon"), 21097.5)
        self.assertAlmostEqual(paces.parse_distance("10mi"), 16093.44)
        self.assertEqual(paces.parse_distance("5000m"), 5000)
        with self.assertRaises(paces.InputError):
            paces.parse_distance("far")

    def test_pace(self):
        self.assertAlmostEqual(paces.parse_pace("7:20/mi"), 440 / paces.MILE_M)
        self.assertAlmostEqual(paces.parse_pace("4:30/km"), 0.27)


class Zones(unittest.TestCase):
    def setUp(self):
        self.z = paces.zones(race=(21097.5, 5520), max_hr=186)

    def test_marathon_prediction(self):
        self.assertAlmostEqual(self.z["marathon_time"], 5520 * 2 ** 1.06, delta=30)

    def test_bands_are_ordered(self):
        b = self.z["bands"]
        mp = self.z["mp"]
        self.assertLess(b["vo2"]["pace"][1], b["lt"]["pace"][0] + 1e-9)
        self.assertLess(b["lt"]["pace"][1], mp)
        self.assertGreater(b["ga"]["pace"][0], b["long"]["pace"][0])
        for t in ("lt", "vo2", "ga", "long", "mp"):
            self.assertLess(b[t]["pace"][0], b[t]["pace"][1])

    def test_ga_is_15_to_25_percent_slower_than_mp(self):
        ga = self.z["bands"]["ga"]["pace"]
        self.assertAlmostEqual(ga[0] / self.z["mp"], 1.15)
        self.assertAlmostEqual(ga[1] / self.z["mp"], 1.25)

    def test_hr_percent_of_max(self):
        self.assertEqual(self.z["bands"]["ga"]["hr"], [round(0.70 * 186), round(0.81 * 186)])
        self.assertEqual(self.z["bands"]["ga"]["hr_basis"], "max")

    def test_hr_reserve(self):
        z = paces.zones(race=(21097.5, 5520), max_hr=186, resting_hr=48)
        self.assertEqual(z["bands"]["ga"]["hr_basis"], "hrr")
        self.assertEqual(z["bands"]["ga"]["hr"][1], round(48 + 0.75 * (186 - 48)))

    def test_power_labelled_ours(self):
        z = paces.zones(goal_time=3 * 3600 + 15 * 60, cp=300)
        self.assertEqual(z["bands"]["lt"]["power"], [276, 300])
        self.assertTrue(any("own mapping" in n for n in z["notes"]))

    def test_short_race_warning(self):
        z = paces.zones(race=(10000, 2490))
        self.assertTrue(any("optimistic" in n for n in z["notes"]))

    def test_needs_an_anchor(self):
        with self.assertRaises(paces.InputError):
            paces.zones(max_hr=186)

    def test_resting_must_be_below_max(self):
        with self.assertRaises(paces.InputError):
            paces.zones(goal_time=11000, max_hr=150, resting_hr=160)


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        p = subprocess.run([sys.executable, "-I", SCRIPT] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        return p.returncode, p.stdout, p.stderr

    def test_table(self):
        code, out, _ = self.run_cli("--race", "HM=1:32:00", "--max-hr", "186", "--cp", "300")
        self.assertEqual(code, 0)
        self.assertIn("| Lactate threshold |", out)
        self.assertIn(" W |", out)

    def test_json(self):
        code, out, _ = self.run_cli("--goal-mp", "4:30/km", "--units", "km", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["display"]["mp"].endswith("/km"), True)

    def test_bad_input_exit_2(self):
        self.assertEqual(self.run_cli("--race", "10K")[0], 2)


if __name__ == "__main__":
    unittest.main()
