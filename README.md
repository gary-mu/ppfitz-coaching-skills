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

Tell your AI assistant about your race and your current running, and the skill turns it into a marathon coach that follows Pfitzinger-style principles. It writes you an original 12- or 18-week plan. It gives target paces in whatever metrics you use. It checks the plan against its own training rules, reviews the training you actually did (from a Strava export, watch files or a typed log), and adjusts the plan when life gets in the way.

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

### Reviewing your training

Give it your workouts and it tells you how training is going:

- **Input:** Strava's official connector (in Claude), a Strava bulk export (zip or folder), FIT files from your watch, GPX/TCX files, a CSV, or a pasted log.
- **Workout detection:** `analyze_training.py` works out what each run was from its power or pace stream: easy, long, medium-long, threshold, VO2max or MP. On real files, it picked out 5 × 6:48 and 3 × 11:20 threshold reps from Stryd power.
- **Checks:** easy runs that were too hard, threshold reps that drifted into 5K effort, a missing midweek medium-long run, hard days back to back, and heart-rate drift on long runs.
- **Plan comparison:** with your `plan.json`, it compares planned and actual weeks and flags missed or cut-short key sessions.
- **Next steps:** it suggests what to change, then updates the plan from today forward without adding missed mileage back.

Everything is read on your machine, or in the assistant's sandbox; nothing is uploaded. The skill itself never calls Strava. See [Connecting Strava](#connecting-strava) for the ways to get your data in.

### Connecting Strava

**Easiest: Strava's official connector, in Claude.** This needs a paid Strava subscription. Strava's connector launched in June 2026 and currently works only with Claude.

1. **Connect it:**
   - **Claude.ai or the Claude desktop app (including Cowork):** go to **Customize → Connectors → +**, search for **Strava**, click **Connect**, and approve access in Strava.
   - **Claude Code:** run `claude mcp add --transport http strava-mcp https://mcp.strava.com/mcp`.
2. **Install this skill** in the same place. See [Install](#install).
3. **Ask:**

   > Use my Strava connector to get my runs from the last 4 weeks, with laps and streams for the long runs and workouts, then review them with the pfitz-marathon-coach skill. Goal marathon 2:59:59, CP 310 W, max HR 186.

The assistant fetches the runs, saves them to a working file and runs the skill's analysis on it. It understands Strava's own JSON format, so no conversion is needed. Access is read-only, and you can revoke it from Strava → Settings → My Apps.

**No subscription, or not using Claude** (Gemini, ChatGPT, Codex): use the bulk export, Strava's per-activity **Export GPX**, or files straight from your watch, Stryd, Garmin or Coros. See [the Gemini app guide](#install).

**Why not a custom Strava connector?** Some AI agents can build a Strava API client for you (OAuth app, scripts, a daily export to Google Drive). Strava's [API Policy](https://www.strava.com/legal/api_policy), in force since 1 June 2026, prohibits that use:

- **§5.3:** no Strava API data in any AI application, including "ingestion into a context window". Strava's own MCP is the only exception.
- **§5.16:** no third-party MCP servers or agent interfaces for Strava data.
- **§5.5 and §6.2:** no bulk archives, and no caching beyond 7 days.

So this repo doesn't ship or document one. The official connector and the bulk export give you the same data within the rules.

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
| "Use my Strava connector to get the last 4 weeks and review them." (Claude, with Strava's connector) | Fetches your runs with laps and streams, then runs the same review |
| "Here's my Strava export. How's my training looking?" | Reviews the period you choose: easy days too hard, threshold reps too fast, a missing MLR, what's going well, and what to change |
| "These are my Garmin FIT files for the last two weeks, and my plan.json. How did I do?" | Compares planned and actual weeks, flags missed or shortened key sessions, and adjusts next week without adding missed miles back |

### What it won't do

- Reproduce schedules from the book or from Pfitzinger Coaching's paid plans
- Give medical advice. It tells you to stop and see a doctor for warning signs, and it doesn't cover returning to running after pregnancy.
- Connect to the internet or to your accounts itself. Strava data comes through Strava's own connector or your exports.
- Replace a human coach who knows you

### Status

`SKILL.md` is drafted. `validate_plan.py`, `paces.py` and the training review (`workout_import.py`, `analyze_training.py`) work, and there are 13 eval cases. `race_calendar.py` and some reference files are still placeholders, so for those steps the model does the work by hand.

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

**On your phone:** do the upload once on a computer (web or the Mac app). Sign in to the Gemini mobile app with the same Google account, and the skill should be there: type `/` or `@` in a chat to pick it.

**Getting your training reviewed in the Gemini app**

The Gemini app takes about 10 files per message, so send a slice of your training, not the whole history.

1. **Get your files** (on a computer: Strava's exports aren't available in the phone app):
   - **Quickest, averages only:** request Strava's bulk export (Settings → My Account → Download or Delete Your Account → Request your archive). When the email arrives, unzip it and take just `activities.csv`. It covers every activity, but it can't see the intervals inside a run.
   - **Best for workouts:** for up to 9 key runs (threshold, interval and long runs), open each activity on strava.com and choose **⋯ → Export GPX**. GPX files include pace, heart rate and power second by second, so the skill can find the reps. A FIT file from Garmin Connect ("Export Original") works too, if Gemini accepts the upload.
   - **No files?** Paste your runs as text (date, distance, time, average HR or power, and any reps), or attach a screenshot of the activity.
2. **Start a chat with the skill:** type `/` (or `@`) and pick `pfitz-marathon-coach`, then attach the files.
3. **Ask, and give it your anchors.** The more it knows, the more it can check:

   > Review my training from 21 Sep to 23 Oct against the Pfitz approach. Goal marathon 2:59:59, my CP is 310 W, max HR 186. activities.csv is my Strava export; the GPX files are my key workouts. What's going well, what should I change, and how should next week look?

   With a plan you're following, attach `plan.json` too and ask: *"How did I do against my plan this week, and what should change for next week? Update the plan."*
4. **What you get back:** what each run was (easy, long, medium-long, threshold, VO2max, MP), the 2–3 most important findings with dates and numbers, what's going well, concrete next steps, and what the data couldn't show.

If a file type is rejected, rename a `.gpx` to `.xml` (the skill reads it either way) or paste the numbers. I haven't confirmed that the Gemini app runs the skill's Python scripts on uploaded files. If it doesn't, the skill falls back to reviewing by hand from the same rules and says so.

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
      log-analysis.md           # how training reviews work
    scripts/                    # Python stdlib only, no network
      paces.py                  # training targets from a race result or goal (pace / HR / power / RPE)
      race_calendar.py          # week grid backwards from race day
      validate_plan.py          # code-checked plan rules
      workout_import.py         # Strava export, FIT, GPX, TCX, CSV, activities.json -> one list
      fitfile.py                # FIT decoder (stdlib)
      analyze_training.py       # training review: classify runs, findings, plan comparison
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
