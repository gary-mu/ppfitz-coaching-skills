# Pfitz-style Coaching Skills (unofficial)

Open-source [Agent Skills](https://agentskills.io) for marathon training in the style of Pete Pfitzinger's methodology. The skills are built to work in Claude, Gemini (app and CLI), and OpenAI Codex.

> **Disclaimer**
>
> This project is **not affiliated with, endorsed by, or connected to Pete Pfitzinger, Scott Douglas, Pfitzinger Coaching, or Human Kinetics.** All names are used only to describe the training approach these skills are modeled on.
>
> The methodology is summarized in our own words. This repo contains **no training schedules** from *Advanced Marathoning* or from Pfitzinger Coaching's paid plans. Every plan the skill produces is generated fresh for the runner.
>
> If you find this useful, **buy the book**: *Advanced Marathoning* (4th edition) by Pete Pfitzinger and Scott Douglas, published by Human Kinetics. It explains the reasoning far better than any skill can, and the official plans are there.
>
> This is not medical advice. Check with a clinician before starting a hard training block, especially after injury, illness, or pregnancy.

## Skills

| Skill | What it does | Status |
| --- | --- | --- |
| [`pfitz-marathon-coach`](skills/pfitz-marathon-coach/) | Builds and adapts original 12- or 18-week marathon plans. Paces are anchored to lactate threshold (LT) and marathon pace (MP), and every plan is code-checked by a bundled validator. | In development |

## What `pfitz-marathon-coach` does

Tell your AI assistant about your race and your current running, and the skill turns it into a marathon coach that follows Pfitzinger-style principles. It writes you an original 12- or 18-week plan. It gives target paces in whatever metrics you use. It checks the plan against its own training rules, and it adjusts the plan when life gets in the way.

### How it works

1. **Asks about you:** race and date, recent weekly mileage, longest run, a recent race result or goal time, days available, and which metrics you have (GPS pace, heart rate, a Stryd or other power meter, or just feel). If you'd rather start right away, it fills gaps with sensible defaults and lists them.
2. **Picks plan length and mileage level:** 18 or 12 weeks, at a peak of <55, 55–70, 70–85, or 85+ miles per week, matched to what you can realistically handle.
3. **Sets your targets** for each workout type (recovery, general aerobic, long run, medium-long run, marathon pace, lactate threshold, VO2max). Targets come in every metric you have: pace and effort always, plus heart rate and power if you have them. Lactate threshold (LT) pace and marathon pace (MP) are the anchors for everything else.
4. **Lays out the calendar** backwards from race day. It handles Saturday races (the whole block shifts a day) and holidays, such as an 18-week London 2027 block that starts in Christmas week.
5. **Builds each week from rules,** never from a copied schedule:
   - one long run and one midweek medium-long run
   - one quality session (threshold, VO2max, or a tune-up race, depending on the phase)
   - easy and recovery runs in between
   - distances as ranges, threshold work in minutes
6. **Checks the plan** with `validate_plan.py`: volume ramp, no back-to-back hard days, recovery after key sessions, no doubles below ~70 mpw, and the shape of the 3-week taper. Without code execution, it works through the same checklist by hand and tells you so.
7. **Presents** a summary, your targets, and a day-by-day table for each week.

When things go wrong (missed runs, illness, travel, a newborn, a race-day change), it adapts the plan using the same rules and re-checks the weeks it changed.

### Use cases

| You say | The skill |
| --- | --- |
| "Build me an 18-week plan for London 2027, Sunday wave. I'm at 45 mpw and want to peak around 65." | Writes an original 55–70 mpw plan starting Mon 21 Dec 2026, with Christmas week kept light |
| "I got the Saturday wave instead." | Shifts the entire block one day earlier, so the race still ends the final week |
| "What should my paces be? Ran a 1:32 half last month, max HR 186, no power meter." | Gives pace, heart-rate, and effort targets for every workout type |
| "I have a Stryd. Can I train by power?" | Adds power targets for each workout type (this skill's own mapping, not the book's) |
| "Baby arrived. I'm sleeping 4 hours a night for the next few weeks." | Cuts hard sessions first, keeps shorter long and medium-long runs at easy effort, switches targets to heart rate and effort |
| "Missed 5 days with a cold." | Tells you when to rest and when easy running is OK, and resumes without making up the missed mileage |
| "Two weeks of work travel, hotel treadmill only." | Switches to runs measured in minutes, keeps the key sessions, and reshuffles the week without stacking hard days |
| "Why is there a medium-long run on Wednesday?" | Explains the reasoning behind the method |
| "Give me the 18/55 plan from *Advanced Marathoning*." | Declines to reproduce it, recommends the book, and offers an original plan at the same level |

**Planned:** *"Here's my Strava/Garmin CSV export. How am I doing?"* The skill will read workout logs (CSV, GPX/TCX, or pasted text). It will check them against the same rules, flag things like easy runs that were too fast or a missing medium-long run, compare them with your plan, and suggest next steps. All of this stays offline: live Strava sync would need a separate connector.

### What it won't do

- Reproduce schedules from the book or from Pfitzinger Coaching's paid plans
- Give medical advice. It tells you to stop and see a doctor for warning signs, and it doesn't cover returning to running after pregnancy.
- Connect to the internet or to your accounts
- Replace a human coach who knows you

### Status

`SKILL.md` is drafted, `validate_plan.py` works, and there are 9 eval cases. `paces.py`, `race_calendar.py`, and the reference files are still placeholders, so for those steps the model does the work by hand. Roadmap: `paces.py` and `race_calendar.py`, then the reference files, then workout-log analysis.

## Testing

There are two kinds of test:

- **Unit tests** check the scripts. They need only Python 3.8+ and make no model calls. GitHub Actions runs them on every pull request.

  ```bash
  python3 -m unittest discover -s skills/pfitz-marathon-coach/tests -v
  python3 -m unittest discover -s tools/tests -v
  ```

- **Evals** check what a model does with the skill: correct dates for London 2027, safe changes for a newborn or a cold, declining to copy the book, and so on. They make real model calls on Claude Code, Gemini CLI, and Codex. See [the evals README](skills/pfitz-marathon-coach/evals/README.md) for details.

  ```bash
  python3 tools/run_evals.py --dry-run --agent claude --agent gemini --agent codex --baseline
  python3 tools/run_evals.py --agent claude --case london-18wk-sunday
  ```

The skill's numbers are being checked against the book in [docs/VERIFY.md](docs/VERIFY.md).

## Design principles

- **Methodology, not copies.** The skill encodes principles: training anchored to LT, a midweek medium-long run, mesocycles, a 3-week taper, and spacing between hard days. It never reproduces the book's day-by-day tables.
- **Verified by code.** `validate_plan.py` checks ramp rate, spacing of hard days, recovery after key sessions, and taper shape. Any model's plan gets the same checks.
- **Works offline.** Scripts use only the Python 3.8+ standard library. They make no network calls and have no npm or pip dependencies, so they run in sandboxes without internet access, such as Gemini app skills.
- **Any metric.** Every workout can have targets for pace, heart rate, power (Stryd or similar, optional), and RPE. Runners use whichever metrics they have.

## Install

The skill lives in `skills/pfitz-marathon-coach/`. Each platform needs that folder, with `SKILL.md` at its top level.

**Any agent, via [skills.sh](https://skills.sh)**

The `skills` CLI uses Node only to install. The skill itself doesn't need it.

```bash
npx skills add gary-mu/ppfitz-coaching-skills
```

**Claude Code**

```bash
git clone https://github.com/gary-mu/ppfitz-coaching-skills.git
cp -R ppfitz-coaching-skills/skills/pfitz-marathon-coach ~/.claude/skills/
```

**Claude.ai / Claude desktop app**

Zip the skill folder itself, not its contents. Then upload it under **Customize > Skills**.

```bash
cd ppfitz-coaching-skills/skills
zip -r pfitz-marathon-coach.zip pfitz-marathon-coach -x '*.DS_Store' '*__pycache__*'
```

**Gemini app** (gemini.google.com, the Mac app, or mobile)

You don't need a terminal for this. You need to be 18 or over, signed in to Gemini, and have [Keep Activity](https://myactivity.google.com/product/gemini) turned on.

1. **Download the skill.** On this repo's GitHub page, click **Code → Download ZIP**. Unzip it.
2. **Find the skill folder.** Inside the unzipped folder, open `skills/`. The folder to upload is `pfitz-marathon-coach`, which has `SKILL.md` directly inside it. Don't upload the whole repo, because Gemini needs `SKILL.md` at the top of what you upload.
3. **Open Skills in Gemini.** Go to [gemini.google.com](https://gemini.google.com) or open the Mac app. In the sidebar, click **Customize** (it may be under **More**), then **Skills** at the top.
4. **Upload.** Click **Create → Upload**, select the `pfitz-marathon-coach` folder, and click **Open**.
5. **Review and create.** Check the name and description, then click **Create**.
6. **Use it.** Ask for a marathon plan and Gemini will pick the skill up automatically. To call it directly, type `/` (or `@`) in a chat and choose `pfitz-marathon-coach`.

If the upload fails, the folder probably contains hidden files. The Gemini app only accepts plain-text files. On a Mac, press **Cmd + Shift + .** in Finder to show hidden files, delete any `.DS_Store` files, and upload again.

**Updating:** Gemini doesn't pull changes from GitHub. To get a new version, download the ZIP again, open the skill on the Skills page, and choose **More → Replace skill**.

**Gemini CLI**

```bash
gemini skills install https://github.com/gary-mu/ppfitz-coaching-skills.git --path skills/pfitz-marathon-coach
```

Then run `/skills list` in a session to confirm Gemini found it. You can also copy or symlink the folder into `~/.gemini/skills/` (or `~/.agents/skills/`) instead.

**OpenAI Codex**

Copy the folder into `~/.agents/skills/` (all your projects) or `<repo>/.agents/skills/` (one repo). Then invoke it with `$pfitz-marathon-coach`.

## Repository layout

```
skills/
  pfitz-marathon-coach/
    SKILL.md                    # entry point: workflow + core rules
    references/                 # loaded on demand
      methodology.md
      workout-types.md
      intensity-modes.md        # pace / HR / power / RPE mapping
      plan-selection.md
      adaptation-rules.md
      taper-race-recovery.md
    scripts/                    # Python stdlib only, no network
      paces.py                  # training targets from race result / LT / MP
      race_calendar.py          # week grid backwards from race day
      validate_plan.py          # code-checked plan rules
    tests/                      # unit tests for the scripts (stdlib unittest)
    evals/<case>/               # eval cases: prompt, expected outcome, graders, code checks
tools/
  run_evals.py                  # runs the evals on Claude Code / Gemini CLI / Codex
  agents.json                   # each CLI's command line (edit if flags change)
.github/workflows/tests.yml     # runs the unit tests on every PR
docs/
  VERIFY.md                     # numbers to check against the book
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The most important rule: **never paste schedules, tables, or passages from the book or from paid plans.** Page references for fact-checking go in `docs/VERIFY.md`.

## License

[MIT](LICENSE). The license covers this repository's original text and code only. It grants no rights to *Advanced Marathoning* or to any Pfitzinger Coaching material.
