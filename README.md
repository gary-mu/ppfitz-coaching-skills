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
    evals/                      # test prompts and expected behaviour
docs/
  VERIFY.md                     # numbers to check against the book
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The most important rule: **never paste schedules, tables, or passages from the book or from paid plans.** Page references for fact-checking go in `docs/VERIFY.md`.

## License

[MIT](LICENSE). The license covers this repository's original text and code only. It grants no rights to *Advanced Marathoning* or to any Pfitzinger Coaching material.
