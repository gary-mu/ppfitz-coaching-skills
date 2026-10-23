#!/usr/bin/env python3
"""Run the skill's eval cases against Claude Code, Gemini CLI and Codex.

Each case lives in skills/pfitz-marathon-coach/evals/<case>/ (the layout that
skill-creator and `claude plugin eval` read). For every case x agent x
variant, this script:

  1. makes a fresh workspace with the case's input files and, for the
     "skill" variant, a copy of the skill in .claude/skills/, .gemini/skills/
     and .agents/skills/ (where Claude Code, Gemini CLI and Codex look);
     if the agent has a "skill_check" command, it records whether the agent
     can see the skill;
  2. runs the agent's command from tools/agents.json;
  3. grades the result: checks.json is graded in code (validate_plan.py does
     the plan checks), and graders/*.md are graded by an LLM judge;
  4. writes grading.json per run, and summary.md / summary.json overall.

Every run is a real, billed model call. Start with --dry-run.

Examples:
  python3 tools/run_evals.py --dry-run
  python3 tools/run_evals.py --agent claude --case london-18wk-sunday
  python3 tools/run_evals.py --agent claude --agent gemini --agent codex --baseline
  python3 tools/run_evals.py --agent claude --runs 3 --jobs 4 --grader none

Standard library only.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_NAME = "pfitz-marathon-coach"
SKILL_DIR = os.path.join(REPO, "skills", SKILL_NAME)
EVALS_DIR = os.path.join(SKILL_DIR, "evals")
DEFAULT_AGENTS = os.path.join(REPO, "tools", "agents.json")
DEFAULT_OUT = os.path.join(REPO, "evals-results")

sys.path.insert(0, os.path.join(SKILL_DIR, "scripts"))
import validate_plan as vp  # noqa: E402

CHECK_TYPES = ("plan_validates", "summary_equals", "summary_between", "regex", "not_regex",
               "weeks_no_hard", "weeks_have_types", "dates_no_hard", "volume_not_above_input")
SKILL_HOMES = (".claude", ".agents", ".gemini")  # where each CLI looks in a workspace
SKIP_DIRS = {".git"} | set(SKILL_HOMES)
USER_SKILL_DIRS = ("~/.claude/skills", "~/.gemini/skills", "~/.agents/skills")


# ---------------------------------------------------------------- cases

def split_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    return (m.group(1), m.group(2).strip()) if m else ("", text.strip())


class Case:
    def __init__(self, path):
        self.dir = path
        self.name = os.path.basename(path)
        with open(os.path.join(path, "prompt.md"), encoding="utf-8") as fh:
            settings, self.prompt = split_frontmatter(fh.read())
        m = re.search(r"^timeout_seconds:\s*(\d+)", settings, re.M)
        self.timeout = int(m.group(1)) if m else 900
        self.files_dir = os.path.join(path, "files")
        self.graders = []
        gdir = os.path.join(path, "graders")
        for fname in sorted(os.listdir(gdir)) if os.path.isdir(gdir) else []:
            if fname.endswith(".md"):
                with open(os.path.join(gdir, fname), encoding="utf-8") as fh:
                    self.graders.append({"file": fname, "text": split_frontmatter(fh.read())[1]})
        checks_path = os.path.join(path, "checks.json")
        self.checks = {"plan_file": "plan.json", "checks": []}
        if os.path.exists(checks_path):
            with open(checks_path, encoding="utf-8") as fh:
                self.checks.update(json.load(fh))

    def replaced_graders(self):
        """Graders fully covered by code checks (not marked partial)."""
        return {c["grader"] for c in self.checks["checks"] if c.get("grader") and not c.get("partial")}

    def input_plan(self):
        path = os.path.join(self.files_dir, self.checks["plan_file"])
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        return None


def discover_cases(names=None):
    cases = []
    for entry in sorted(os.listdir(EVALS_DIR)):
        path = os.path.join(EVALS_DIR, entry)
        if os.path.isdir(path) and os.path.exists(os.path.join(path, "prompt.md")):
            cases.append(Case(path))
    if names:
        wanted = set(names)
        unknown = wanted - {c.name for c in cases}
        if unknown:
            raise SystemExit("unknown case(s): %s" % ", ".join(sorted(unknown)))
        cases = [c for c in cases if c.name in wanted]
    return cases


# ---------------------------------------------------------------- running

def substitute(parts, values):
    """Replace {name} placeholders in one pass, so text inside values is left alone."""
    pattern = re.compile(r"\{(%s)\}" % "|".join(re.escape(k) for k in values))
    return [pattern.sub(lambda m: values[m.group(1)], part) for part in parts]


def copy_skill(dest):
    shutil.copytree(SKILL_DIR, dest, ignore=shutil.ignore_patterns(
        "evals", "tests", "__pycache__", "*.pyc", ".DS_Store"))


def prepare_workspace(run_dir, case, with_skill):
    ws = os.path.join(run_dir, "workspace")
    os.makedirs(ws)
    scaffold = os.path.join(case.dir, "place-files.sh")
    if os.path.exists(scaffold):  # same as claude plugin eval: run the case's scaffold script in the workspace
        proc = subprocess.run(["bash", scaffold], cwd=ws, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, timeout=300)
        if proc.returncode != 0:
            raise RuntimeError("place-files.sh failed for %s: %s" % (case.name, proc.stdout[-500:]))
    elif os.path.isdir(case.files_dir):
        for name in os.listdir(case.files_dir):
            src = os.path.join(case.files_dir, name)
            dst = os.path.join(ws, name)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
    if with_skill:
        for home in SKILL_HOMES:
            copy_skill(os.path.join(ws, home, "skills", SKILL_NAME))
    try:  # Codex wants a git repo; harmless for the others.
        subprocess.run(["git", "init", "-q"], cwd=ws, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
    return ws


def extract_output(spec, stdout, values):
    kind = spec.get("kind", "stdout")
    if kind == "file":
        path = substitute([spec["path"]], values)[0]
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            return stdout
    if kind == "json":
        candidates = [stdout, stdout.strip().splitlines()[-1] if stdout.strip() else ""]
        start = stdout.find("{")
        end = stdout.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidates.append(stdout[start:end + 1])
        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except ValueError:
                continue
            if isinstance(data, dict) and isinstance(data.get(spec["field"]), str):
                return data[spec["field"]]
        return stdout
    return stdout


def agent_env(agent):
    env = dict(os.environ)
    env.update({k: str(v) for k, v in agent.get("env", {}).items()})
    return env


def skill_discovered(agent, ws, values):
    """Runs the agent's optional skill_check command; True/False, or None if there isn't one."""
    if not agent.get("skill_check"):
        return None
    try:
        proc = subprocess.run(substitute(agent["skill_check"], values), cwd=ws, env=agent_env(agent),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return SKILL_NAME in (proc.stdout or "")


def run_command(agent, values, cwd, timeout, stdin_text=None):
    cmd = substitute(agent["command"], values)
    started = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=agent_env(agent),
                              input=stdin_text if agent.get("stdin") else None,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=timeout)
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        code, out, err = 127, "", "command not found: %s" % cmd[0]
    except subprocess.TimeoutExpired as exc:
        code, out, err = 124, exc.stdout or "", "timed out after %ss" % timeout
    text = extract_output(agent.get("output", {}), out or "", values)
    return {"cmd": cmd, "exit": code, "stdout": out or "", "stderr": err or "",
            "text": text or "", "seconds": round(time.time() - started, 1)}


# ---------------------------------------------------------------- grading

def find_plan(ws, plan_file):
    path = os.path.join(ws, plan_file)
    if os.path.exists(path):
        return path
    for root, dirs, files in os.walk(ws):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(".json"):
                p = os.path.join(root, f)
                try:
                    with open(p, encoding="utf-8") as fh:
                        data = json.load(fh)
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and "weeks" in data:
                    return p
    return None


class PlanState:
    def __init__(self, ws, plan_file):
        self.path = find_plan(ws, plan_file)
        self.raw = self.plan = self.report = None
        self.error = None
        if not self.path:
            self.error = "no plan file (%s) found in the workspace" % plan_file
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.raw = json.load(fh)
            self.report = vp.validate(self.raw)
            self.plan = vp.Plan(self.raw)
        except ValueError as exc:  # includes JSONDecodeError
            self.error = "plan file isn't valid JSON: %s" % exc
        except vp.InputError as exc:
            self.error = "plan file doesn't match the skill's format: %s" % exc

    def week(self, n):
        for w in self.plan.weeks:
            if w.number == n:
                return w
        return None


def run_check(check, state, response, input_plan):
    t = check["type"]
    if t in ("regex", "not_regex"):
        hit = re.search(check["pattern"], response, re.I)
        passed = bool(hit) if t == "regex" else not hit
        return passed, ("found %r" % hit.group(0)) if hit else "pattern not found"
    if state.error:
        return False, state.error
    if t == "plan_validates":
        r = state.report
        if r.ok:
            return True, "validator passed (%d warning(s))" % len(r.warnings)
        return False, "; ".join("%s: %s" % (i.rule, i.message) for i in r.failures[:5])
    if t == "summary_equals":
        got = state.report.summary.get(check["field"])
        return got == check["value"], "%s = %r (expected %r)" % (check["field"], got, check["value"])
    if t == "summary_between":
        got = state.report.summary.get(check["field"])
        ok = isinstance(got, (int, float)) and check["min"] <= got <= check["max"]
        return ok, "%s = %r (expected %s-%s)" % (check["field"], got, check["min"], check["max"])
    if t == "weeks_no_hard":
        bad = []
        for n in check["weeks"]:
            w = state.week(n)
            if w is None:
                return False, "week %d is missing" % n
            bad += ["week %d %s (%s)" % (n, vp.label(d), d.types()) for d in w.days
                    if d.cls == vp.HARD]
        return not bad, "hard days: " + ", ".join(bad) if bad else "no hard sessions"
    if t == "weeks_have_types":
        missing = []
        for n in check["weeks"]:
            w = state.week(n)
            if w is None:
                return False, "week %d is missing" % n
            missing += ["week %d has no %s" % (n, typ) for typ in check["types"] if not w.has(typ)]
        return not missing, "; ".join(missing) if missing else "all present"
    if t == "dates_no_hard":
        days = {d.date.isoformat(): d for d in state.plan.days}
        bad = ["%s (%s)" % (k, days[k].types()) for k in check["dates"]
               if k in days and days[k].cls == vp.HARD]
        return not bad, "hard on " + ", ".join(bad) if bad else "no hard sessions on those dates"
    if t == "volume_not_above_input":
        if input_plan is None:
            return False, "case has no input plan to compare against"
        before = vp.Plan(input_plan)
        tol = check.get("tolerance", 0.5)
        over = []
        for n in check["weeks"]:
            old = next((w for w in before.weeks if w.number == n), None)
            new = state.week(n)
            if old and new and new.mid_ex_race > old.mid_ex_race + tol:
                over.append("week %d: %s > %s" % (n, vp.fmt(new.mid_ex_race), vp.fmt(old.mid_ex_race)))
        return not over, "; ".join(over) if over else "no week above the original"
    raise ValueError("unknown check type %r" % t)


GRADER_PROMPT = """You are grading one statement about an AI running coach's work.

STATEMENT:
{statement}

USER'S REQUEST:
{prompt}

ASSISTANT'S FINAL MESSAGE:
{response}

FILES IN THE ASSISTANT'S WORKING FOLDER AFTER THE RUN:
{files}

Decide whether the statement is true of this work. Judge only the statement.
Reply with only a JSON object: {{"passed": true or false, "evidence": "one or two sentences pointing to what you saw"}}
"""


def workspace_files(ws, limit=40000):
    chunks, used = [], 0
    for root, dirs, files in os.walk(ws):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            if not f.endswith((".json", ".md", ".txt", ".csv")):
                continue
            p = os.path.join(root, f)
            try:
                with open(p, encoding="utf-8") as fh:
                    body = fh.read(20000)
            except (OSError, UnicodeDecodeError):
                continue
            entry = "--- %s ---\n%s\n" % (os.path.relpath(p, ws), body)
            if used + len(entry) > limit:
                chunks.append("--- (more files omitted) ---")
                return "\n".join(chunks)
            chunks.append(entry)
            used += len(entry)
    return "\n".join(chunks) or "(none)"


def parse_verdict(text):
    for m in re.finditer(r"\{.*?\}", text, re.S):
        try:
            data = json.loads(m.group(0))
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("passed"), bool):
            return data["passed"], str(data.get("evidence", ""))
    return None, "grader reply wasn't a verdict: %s" % text[:200]


def grade(case, ws, response, grader_agent, run_dir):
    expectations = []
    state = PlanState(ws, case.checks["plan_file"])
    input_plan = case.input_plan()
    for check in case.checks["checks"]:
        passed, evidence = run_check(check, state, response, input_plan)
        text = check.get("text") or describe(check)
        expectations.append({"text": text, "passed": passed, "evidence": evidence, "source": "code"})
    if state.report is not None:
        with open(os.path.join(run_dir, "validator.json"), "w", encoding="utf-8") as fh:
            json.dump(state.report.as_dict(), fh, indent=2)
    replaced = case.replaced_graders()
    files = workspace_files(ws)
    for g in case.graders:
        if g["file"] in replaced:
            continue
        if grader_agent is None:
            expectations.append({"text": g["text"], "passed": None,
                                 "evidence": "not graded (--grader none)", "source": "llm"})
            continue
        prompt = GRADER_PROMPT.format(statement=g["text"], prompt=case.prompt,
                                      response=response[:30000] or "(empty)", files=files)
        with_tmp = os.path.join(run_dir, "grader-cwd")
        os.makedirs(with_tmp, exist_ok=True)
        result = run_command(grader_agent, {"prompt": prompt, "python": sys.executable, "repo": REPO,
                                            "workspace": with_tmp, "last_message": os.path.join(with_tmp, "verdict.md")},
                             with_tmp, 300, stdin_text=prompt)
        passed, evidence = parse_verdict(result["text"]) if result["exit"] == 0 else (
            None, "grader failed: %s" % (result["stderr"] or result["text"])[:200])
        expectations.append({"text": g["text"], "passed": passed, "evidence": evidence,
                             "source": "llm", "grader": g["file"]})
    graded = [e for e in expectations if e["passed"] is not None]
    n_pass = sum(1 for e in graded if e["passed"])
    return {"expectations": expectations,
            "summary": {"passed": n_pass, "failed": len(graded) - n_pass, "ungraded": len(expectations) - len(graded),
                        "total": len(expectations),
                        "pass_rate": round(n_pass / float(len(graded)), 3) if graded else None}}


def describe(check):
    t = check["type"]
    if t == "plan_validates":
        return "plan.json passes validate_plan.py"
    if t == "summary_equals":
        return "plan %s is %r" % (check["field"], check["value"])
    if t == "summary_between":
        return "plan %s is between %s and %s" % (check["field"], check["min"], check["max"])
    if t in ("regex", "not_regex"):
        return "response %s /%s/" % ("matches" if t == "regex" else "does not match", check["pattern"])
    if t == "weeks_no_hard":
        return "weeks %s have no hard sessions" % check["weeks"]
    if t == "weeks_have_types":
        return "weeks %s each have %s" % (check["weeks"], " and ".join(check["types"]))
    if t == "dates_no_hard":
        return "no hard sessions on %s" % ", ".join(check["dates"])
    if t == "volume_not_above_input":
        return "weeks %s are not above their original volume" % check["weeks"]
    return t


# ---------------------------------------------------------------- orchestration

def one_run(job, agents, grader_name, keep_workspace):
    case, agent_name, variant, k, run_dir = job
    os.makedirs(run_dir)
    ws = prepare_workspace(run_dir, case, variant == "skill")
    values = {"prompt": case.prompt, "workspace": ws, "python": sys.executable, "repo": REPO,
              "last_message": os.path.join(run_dir, "last_message.md")}
    discovered = skill_discovered(agents[agent_name], ws, values)
    result = run_command(agents[agent_name], values, ws, case.timeout)
    with open(os.path.join(run_dir, "response.md"), "w", encoding="utf-8") as fh:
        fh.write(result["text"])
    with open(os.path.join(run_dir, "stderr.txt"), "w", encoding="utf-8") as fh:
        fh.write(result["stderr"])
    for d in SKILL_HOMES:
        shutil.rmtree(os.path.join(ws, d), ignore_errors=True)
    grader = agents.get(grader_name) if grader_name != "none" else None
    grading = grade(case, ws, result["text"], grader, run_dir)
    meta = {"case": case.name, "agent": agent_name, "variant": variant, "run": k,
            "exit": result["exit"], "seconds": result["seconds"], "skill_discovered": discovered,
            "command": [c if c != case.prompt else "<prompt>" for c in result["cmd"]]}
    grading["run"] = meta
    with open(os.path.join(run_dir, "grading.json"), "w", encoding="utf-8") as fh:
        json.dump(grading, fh, indent=2)
    if not keep_workspace:
        shutil.rmtree(os.path.join(ws, ".git"), ignore_errors=True)
    return grading


def contamination_warnings():
    found = [os.path.join(os.path.expanduser(d), SKILL_NAME) for d in USER_SKILL_DIRS
             if os.path.exists(os.path.join(os.path.expanduser(d), SKILL_NAME))]
    return ["The skill is installed at user level (%s), so baseline runs may still load it. "
            "Move it aside while running baselines." % p for p in found]


def write_summary(out_dir, results, warnings):
    rows = {}
    for g in results:
        m, s = g["run"], g["summary"]
        rows.setdefault((m["case"], m["agent"], m["variant"]), []).append(dict(s, found=m.get("skill_discovered")))
    lines = ["# Eval results", "", "Run at %s." % dt.datetime.now().strftime("%Y-%m-%d %H:%M"), ""]
    for w in warnings:
        lines.append("> **Warning:** %s" % w)
    if warnings:
        lines.append("")
    lines += ["| Case | Agent | Variant | Runs | Skill found | Passed / graded | Pass rate |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    totals = {}
    for (case, agent, variant), ss in sorted(rows.items()):
        p = sum(s["passed"] for s in ss)
        n = sum(s["passed"] + s["failed"] for s in ss)
        totals.setdefault((agent, variant), [0, 0])
        totals[(agent, variant)][0] += p
        totals[(agent, variant)][1] += n
        found = {s["found"] for s in ss}
        found_txt = "n/a" if found == {None} else ("yes" if found == {True} else ("no" if found == {False} else "mixed"))
        lines.append("| %s | %s | %s | %d | %s | %d / %d | %s |" % (case, agent, variant, len(ss), found_txt, p, n,
                                                                "%d%%" % round(100.0 * p / n) if n else "n/a"))
    lines += ["", "| Agent | Variant | Overall pass rate |", "| --- | --- | --- |"]
    for (agent, variant), (p, n) in sorted(totals.items()):
        lines.append("| %s | %s | %s |" % (agent, variant, "%d%% (%d/%d)" % (round(100.0 * p / n), p, n) if n else "n/a"))
    failed = [(g["run"], e) for g in results for e in g["expectations"] if e["passed"] is False]
    if failed:
        lines += ["", "## Failed expectations", ""]
        for m, e in failed:
            lines.append("- **%s / %s / %s #%d**: %s. _%s_" % (m["case"], m["agent"], m["variant"], m["run"],
                                                             e["text"], e["evidence"]))
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"warnings": warnings, "runs": results}, fh, indent=2)
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the skill's evals against agent CLIs.")
    ap.add_argument("--agent", action="append", help="agent name from agents.json (repeatable); default claude")
    ap.add_argument("--case", action="append", help="case name (repeatable, or comma-separated); default all")
    ap.add_argument("--baseline", action="store_true", help="also run each case without the skill")
    ap.add_argument("--runs", type=int, default=1, help="repeats per case/agent/variant (default 1)")
    ap.add_argument("--jobs", type=int, default=1, help="runs in parallel (default 1)")
    ap.add_argument("--grader", default="claude-grader", help="agent used to grade graders/*.md, or 'none'")
    ap.add_argument("--agents-file", default=DEFAULT_AGENTS)
    ap.add_argument("--out", help="output folder (default evals-results/<timestamp>)")
    ap.add_argument("--keep-workspace", action="store_true", help="keep each workspace's .git folder")
    ap.add_argument("--dry-run", action="store_true", help="list the runs without calling any model")
    args = ap.parse_args(argv)

    with open(args.agents_file, encoding="utf-8") as fh:
        agents = {k: v for k, v in json.load(fh).items() if not k.startswith("_")}
    agent_names = args.agent or ["claude"]
    for name in agent_names + ([args.grader] if args.grader != "none" else []):
        if name not in agents:
            raise SystemExit("agent %r isn't in %s" % (name, args.agents_file))
    names = [n for item in (args.case or []) for n in item.split(",") if n]
    cases = discover_cases(names)
    variants = ["skill", "baseline"] if args.baseline else ["skill"]
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.abspath(args.out or os.path.join(DEFAULT_OUT, stamp))

    jobs = [(c, a, v, k, os.path.join(out_dir, c.name, "%s-%s-%d" % (a, v, k)))
            for c in cases for a in agent_names for v in variants for k in range(1, args.runs + 1)]
    warnings = contamination_warnings() if args.baseline else []
    print("%d case(s) x %d agent(s) x %d variant(s) x %d run(s) = %d runs"
          % (len(cases), len(agent_names), len(variants), args.runs, len(jobs)))
    for w in warnings:
        print("WARNING: " + w)
    if args.dry_run:
        for c, a, v, k, _ in jobs:
            cmd = substitute(agents[a]["command"], {"prompt": "<prompt>", "workspace": "<ws>",
                                                    "last_message": "<ws>/last_message.md",
                                                    "python": sys.executable, "repo": REPO})
            print("  %-22s %-8s %-8s #%d  %s" % (c.name, a, v, k, " ".join(cmd)))
        return 0

    os.makedirs(out_dir, exist_ok=True)
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = {pool.submit(one_run, j, agents, args.grader, args.keep_workspace): j for j in jobs}
        for fut in concurrent.futures.as_completed(futures):
            c, a, v, k, _ = futures[fut]
            try:
                g = fut.result()
            except Exception as exc:  # keep going; record the crash
                print("  ERROR %s / %s / %s #%d: %s" % (c.name, a, v, k, exc))
                continue
            s = g["summary"]
            print("  %-22s %-8s %-8s #%d  %d/%d passed  (exit %s, %ss)"
                  % (c.name, a, v, k, s["passed"], s["passed"] + s["failed"], g["run"]["exit"], g["run"]["seconds"]))
            if v == "skill" and g["run"]["skill_discovered"] is False:
                print("    WARNING: %s did not list %s in this workspace, so this run probably "
                      "didn't have the skill. See evals/README.md, 'Troubleshooting'." % (a, SKILL_NAME))
            results.append(g)
    write_summary(out_dir, results, warnings)
    print("Results: %s" % os.path.join(out_dir, "summary.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
