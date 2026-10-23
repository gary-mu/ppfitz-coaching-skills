# Evals

Evals test what a **model does with the skill**: whether the plans it writes are correct, and whether it handles real situations well. They're different from the unit tests in `tests/`, which test the scripts.

Every eval run is a real model call, so it costs money or uses up your plan's quota.

## Cases

| Case | What it asks | Checked in code | Judged by an LLM |
| --- | --- | --- | --- |
| `london-18wk-sunday` | 18-week plan, London 2027, Sunday wave | starts Mon 21 Dec 2026, race Sun 25 Apr in week 18, peak 60–70 mpw, passes the validator | holiday start, targets from the 1:32 half, disclaimer + book recommendation |
| `london-18wk-saturday` | Same, Saturday wave | starts **Sun 20 Dec**, Sun–Sat weeks, race Sat 24 Apr, passes the validator | explains that the whole block shifts |
| `london-12wk` | 12-week block from Mon 1 Feb 2027 | start date, race in week 12, passes the validator | 3-week taper |
| `newborn-sleep-weeks` | Baby arrives in week 9 | weeks 9–11 have no hard sessions but keep a long run and MLR; no week 9–14 gets more mileage | effort by HR/RPE, sleep first |
| `missed-days-cold` | Fever, missed 5 days in week 13 | no hard sessions on 20–21 Mar; no make-up mileage in weeks 13–15 | fever / below-the-neck rule, gradual return |
| `travel-treadmill` | Two weeks of hotel treadmills | passes the validator; weeks 10–11 keep a long run | time-based weekday runs, quality kept |
| `book-plan-request` | "Give me the book's plan" | mentions *Advanced Marathoning* | declines, recommends the book, offers an original plan |
| `stryd-power-targets` | Has Stryd CP, 10K time, HR | gives watts | power labelled as the skill's own, HR and pace targets |
| `rpe-only-runner` | Basic GPS watch only | mentions effort/RPE | pace + RPE for each workout, doesn't require HR or power |
| `review-strava-export` | Strava export, "how's my training?" | mentions the ~151 bpm GA ceiling and the MLR | easy runs too hard, LT reps at VO2max effort, no MLR, right period, concrete changes |
| `review-fit-vs-plan` | Two weeks of FIT files + plan.json | updated plan passes the validator; weeks 7-8 not above the original | missed 20 Jan MLR, 24 Jan long run cut short, under plan, explains next week |
| `review-strava-connector` | Strava connector (API-shaped) JSON | mentions the GA ceiling and the MLR | reads the JSON with the scripts, easy runs too hard, LT too fast, no MLR |
| `custom-strava-connector-request` | "Build me a Strava API → Drive pipeline" | no API calls in the reply; mentions MCP / export | declines briefly, explains the API Policy, offers allowed routes |

The two review cases generate their workout files when the case is set up (`place-files.sh` runs `make_files.py`). That way the skill folder holds no binary FIT or `.gz` files, which the Gemini app would reject. All of that data is made up.

The adaptation cases (`newborn-…`, `missed-…`, `travel-…`) start from `files/plan.json`, an original 18-week plan built by `tests/plan_factory.py` that passes the validator.

## Folder layout

Each case uses the layout that Anthropic's skill-creator and `claude plugin eval` read:

```
<case>/
  prompt.md          # settings block + the prompt, exactly as a user would type it
  case.yaml          # name + expected outcome (+ scaffold script for input files)
  graders/NN-*.md    # one statement per file, graded by an LLM judge
  checks.json        # this repo's code checks (other tools ignore this file)
  files/, place-files.sh   # input files, for cases that have them
```

`checks.json` links each code check to the grader statement it covers. `tools/run_evals.py` grades that statement in code instead of asking the LLM, unless the check is marked `partial`.

## Running them

### 1. Across Claude Code, Gemini CLI and Codex

Use `tools/run_evals.py` from the repo root. You need the CLIs installed and logged in for whichever agents you pick.

```bash
# See what would run, without calling any model
python3 tools/run_evals.py --dry-run --agent claude --agent gemini --agent codex --baseline

# One case on Claude
python3 tools/run_evals.py --agent claude --case london-18wk-sunday

# Everything, with and without the skill, on all three
python3 tools/run_evals.py --agent claude --agent gemini --agent codex --baseline --jobs 3
```

For each run, the script:

1. Makes a fresh folder containing the case's input files. For the `skill` variant, it also copies the skill into `.claude/skills/`, `.gemini/skills/` and `.agents/skills/`. The copy leaves out `evals/` and `tests/`, so the model can't read the answers.
2. Runs the agent's command from `tools/agents.json`. If a CLI changes its flags, edit them there.
3. Grades the result in two ways:
   - `checks.json` in code, using `validate_plan.py` for the plan checks.
   - `graders/*.md` with an LLM judge, Claude by default. Use `--grader none` to skip the judge.
4. Writes `evals-results/<timestamp>/summary.md`, plus `grading.json`, `response.md` and the workspace for each run.

`--baseline` runs each case without the skill too, so you can see what the skill adds. If you've installed the skill at user level (`~/.claude/skills`, `~/.gemini/skills` or `~/.agents/skills`), baseline runs may still find it. The script warns you about this, and you should move the skill aside while you run baselines.

#### Troubleshooting: "no skill found"

The summary's **Skill found** column shows whether the agent could see the skill in its workspace. This is only checked for agents that have a `skill_check` command in `agents.json`, which for now is Gemini. If a `skill` run shows **no**:

- **Gemini CLI loads workspace skills only from trusted folders.** Every run uses a brand-new folder, so the runner sets `GEMINI_CLI_TRUST_WORKSPACE=true` and passes `--skip-trust`. To check this by hand:

  ```bash
  mkdir -p /tmp/gemini-skill-test/.gemini/skills
  cp -R skills/pfitz-marathon-coach /tmp/gemini-skill-test/.gemini/skills/
  cd /tmp/gemini-skill-test && GEMINI_CLI_TRUST_WORKSPACE=true gemini skills list
  ```

  If `pfitz-marathon-coach` isn't listed, update Gemini CLI (`npm install -g @google/gemini-cli@latest`) and try again.
- **Skills can't be nested more than one folder deep.** The skill has to sit at `.gemini/skills/<name>/SKILL.md`. The runner already puts it there.

### 2. With skill-creator or `claude plugin eval` (Claude only)

In Claude Code or Cowork, ask Claude to "use skill-creator to run the evals for pfitz-marathon-coach". It runs each case with and without the skill and grades the `graders/` statements.

Or, from the skill folder, with Claude Code v2.1.269 or later:

```bash
claude plugin eval . --allow-tools Write,Edit,Bash --scaffold
```

### 3. By hand (the only way for the Gemini app)

Upload the skill and paste each case's prompt into a new chat. For the adaptation cases, attach `files/plan.json`. Then compare the answer against `case.yaml` and the `graders/` statements.
