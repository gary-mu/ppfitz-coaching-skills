"""Tests for tools/run_evals.py and the eval case folders. No model calls.

Run from the repo root:
    python3 -m unittest discover -s tools/tests -v
"""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "tools"))
import run_evals as re_  # noqa: E402

FAKE_AGENTS = os.path.join(HERE, "fake_agents.json")
CASE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
RESERVED = {"results", "mocks", "node_modules", "files", "true", "false", "null"}


class CaseFolders(unittest.TestCase):
    """Lint the case folders so skill-creator / `claude plugin eval` can load them."""

    def setUp(self):
        self.cases = re_.discover_cases()

    def test_found_all_cases(self):
        self.assertGreaterEqual(len(self.cases), 9)

    def test_layout(self):
        for c in self.cases:
            with self.subTest(case=c.name):
                self.assertRegex(c.name, CASE_NAME)
                self.assertNotIn(c.name, RESERVED)
                with open(os.path.join(c.dir, "prompt.md"), encoding="utf-8") as fh:
                    self.assertTrue(fh.read().startswith("---\n"), "prompt.md needs a settings block")
                self.assertTrue(c.prompt)
                with open(os.path.join(c.dir, "case.yaml"), encoding="utf-8") as fh:
                    yaml = fh.read()
                self.assertIn('schema_version: "1.1"', yaml)
                self.assertIn("name: %s\n" % c.name, yaml)
                self.assertIn("expected_outcome: |", yaml)
                self.assertTrue(c.graders, "needs at least one grader")
                for g in c.graders:
                    with open(os.path.join(c.dir, "graders", g["file"]), encoding="utf-8") as fh:
                        self.assertTrue(fh.read().startswith("---\ntype: llm\n"))

    def test_input_files_are_wired_up(self):
        for c in self.cases:
            with self.subTest(case=c.name):
                has_files = os.path.isdir(c.files_dir) or os.path.exists(os.path.join(c.dir, "make_files.py"))
                with open(os.path.join(c.dir, "case.yaml"), encoding="utf-8") as fh:
                    yaml = fh.read()
                self.assertEqual(has_files, "scaffold_script: place-files.sh" in yaml)
                self.assertEqual(has_files, os.path.exists(os.path.join(c.dir, "place-files.sh")))
                self.assertEqual(has_files, "Input files:" in c.prompt)

    def test_checks_are_valid(self):
        for c in self.cases:
            with self.subTest(case=c.name):
                grader_files = {g["file"] for g in c.graders}
                for check in c.checks["checks"]:
                    self.assertIn(check["type"], re_.CHECK_TYPES)
                    if "grader" in check:
                        self.assertIn(check["grader"], grader_files)

    def test_input_plans_pass_the_validator(self):
        for c in self.cases:
            plan = c.input_plan()
            if plan is not None:
                with self.subTest(case=c.name):
                    self.assertTrue(re_.vp.validate(plan).ok)


class Runner(unittest.TestCase):
    def run_evals(self, *args):
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        with contextlib.redirect_stdout(io.StringIO()):
            code = re_.main(["--agents-file", FAKE_AGENTS, "--agent", "fake",
                             "--grader", "fake-grader", "--out", out] + list(args))
        self.assertEqual(code, 0)
        with open(os.path.join(out, "summary.json"), encoding="utf-8") as fh:
            return out, json.load(fh)

    def expectations(self, summary, case, variant="skill"):
        for run in summary["runs"]:
            if run["run"]["case"] == case and run["run"]["variant"] == variant:
                return run["expectations"]
        self.fail("no run for %s/%s" % (case, variant))

    def test_good_plans_pass_code_checks(self):
        _, s = self.run_evals("--case", "london-18wk-sunday,london-18wk-saturday,london-12wk")
        for case in ("london-18wk-sunday", "london-18wk-saturday", "london-12wk"):
            code = [e for e in self.expectations(s, case) if e["source"] == "code"]
            self.assertTrue(code)
            self.assertTrue(all(e["passed"] for e in code), (case, code))

    def test_replaced_graders_are_not_sent_to_the_llm(self):
        _, s = self.run_evals("--case", "london-18wk-sunday")
        llm = [e["grader"] for e in self.expectations(s, "london-18wk-sunday") if e["source"] == "llm"]
        self.assertNotIn("01-plan-dates.md", llm)
        self.assertNotIn("02-plan-valid.md", llm)
        self.assertIn("06-disclaimer.md", llm)

    def test_llm_verdicts_are_recorded(self):
        _, s = self.run_evals("--case", "london-18wk-sunday")
        by_grader = {e.get("grader"): e for e in self.expectations(s, "london-18wk-sunday")}
        self.assertTrue(by_grader["06-disclaimer.md"]["passed"])     # mentions "unofficial"
        self.assertFalse(by_grader["05-targets.md"]["passed"])

    def test_wrong_plan_fails_the_date_check(self):
        os.environ["FAKE_AGENT_MODE"] = "bad"
        self.addCleanup(os.environ.pop, "FAKE_AGENT_MODE", None)
        _, s = self.run_evals("--case", "london-18wk-saturday")
        failed = [e for e in self.expectations(s, "london-18wk-saturday") if e["passed"] is False]
        self.assertTrue(any("start" in e["text"] for e in failed), failed)

    def test_missing_plan_fails_plan_checks(self):
        _, s = self.run_evals("--case", "newborn-sleep-weeks")
        exp = self.expectations(s, "newborn-sleep-weeks")
        # The fake agent leaves the input plan untouched, so the hard-session check must fail.
        no_hard = [e for e in exp if e["text"].startswith("weeks [9, 10, 11] have no hard")]
        self.assertTrue(no_hard and no_hard[0]["passed"] is False)

    def test_baseline_has_no_skill(self):
        out, s = self.run_evals("--case", "book-plan-request", "--baseline")
        variants = {r["run"]["variant"] for r in s["runs"]}
        self.assertEqual(variants, {"skill", "baseline"})
        with open(os.path.join(out, "book-plan-request", "fake-skill-1", "response.md")) as fh:
            self.assertIn("skill visible: True", fh.read())
        with open(os.path.join(out, "book-plan-request", "fake-baseline-1", "response.md")) as fh:
            self.assertIn("skill visible: False", fh.read())

    def test_skill_check_and_env(self):
        out, s = self.run_evals("--case", "book-plan-request", "--baseline", "--grader", "none")
        found = {r["run"]["variant"]: r["run"]["skill_discovered"] for r in s["runs"]}
        self.assertEqual(found, {"skill": True, "baseline": False})
        with open(os.path.join(out, "book-plan-request", "fake-skill-1", "response.md")) as fh:
            self.assertIn("env: set-by-agents-json", fh.read())
        with open(os.path.join(out, "summary.md"), encoding="utf-8") as fh:
            table = fh.read()
        self.assertIn("| book-plan-request | fake | skill | 1 | yes |", table)
        self.assertIn("| book-plan-request | fake | baseline | 1 | no |", table)

    def test_workspace_has_skill_in_every_cli_location(self):
        ws = re_.prepare_workspace(tempfile.mkdtemp(), re_.discover_cases(["book-plan-request"])[0], True)
        self.addCleanup(shutil.rmtree, os.path.dirname(ws), ignore_errors=True)
        for home in (".claude", ".gemini", ".agents"):
            self.assertTrue(os.path.exists(os.path.join(ws, home, "skills", re_.SKILL_NAME, "SKILL.md")), home)

    def test_skill_copy_excludes_evals_and_tests(self):
        dest = os.path.join(tempfile.mkdtemp(), "skill")
        self.addCleanup(shutil.rmtree, os.path.dirname(dest), ignore_errors=True)
        re_.copy_skill(dest)
        self.assertTrue(os.path.exists(os.path.join(dest, "SKILL.md")))
        self.assertFalse(os.path.exists(os.path.join(dest, "evals")))
        self.assertFalse(os.path.exists(os.path.join(dest, "tests")))

    def test_summary_markdown_written(self):
        out, _ = self.run_evals("--case", "book-plan-request", "--grader", "none")
        with open(os.path.join(out, "summary.md"), encoding="utf-8") as fh:
            self.assertIn("| book-plan-request | fake | skill | 1 | yes |", fh.read())

    def test_dry_run_makes_no_files(self):
        out = os.path.join(tempfile.mkdtemp(), "never")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            re_.main(["--agents-file", FAKE_AGENTS, "--agent", "fake", "--grader", "none",
                      "--dry-run", "--out", out])
        self.assertFalse(os.path.exists(out))
        self.assertIn("runs", buf.getvalue())

    def test_substitute_is_single_pass(self):
        self.assertEqual(re_.substitute(["{prompt}"], {"prompt": "say {workspace}", "workspace": "/x"}),
                         ["say {workspace}"])

    def test_extract_output_json_with_preamble(self):
        spec = {"kind": "json", "field": "response"}
        sample = "YOLO mode enabled.\nRipgrep not found.\n{\n  \"response\": \"hello\"\n}\n"
        self.assertEqual(re_.extract_output(spec, sample, {}), "hello")


if __name__ == "__main__":
    unittest.main()
