# Reviewing training logs

Read this when you review a runner's actual training with `scripts/analyze_training.py`, or by hand.

## What the scripts read

| Source | How to get it | What it gives |
| --- | --- | --- |
| Strava bulk export | Settings → My Account → Download or Delete Your Account → Request your archive | `activities.csv` plus the original files (`.fit.gz`, `.gpx.gz`, `.tcx.gz`) for every activity. Manual entries have only the CSV row. |
| FIT | The watch, or Garmin Connect → Export Original | Laps, a second-by-second stream (pace, HR, power), the local time zone, and Stryd developer power |
| Strava connector (MCP) JSON | Strava's official connector (Strava subscribers, in Claude for now): save what it returns | Strava API objects: summary, laps, and streams (time, distance, heartrate, watts), if fetched |
| GPX / TCX | Strava "Export GPX", most apps | A stream. GPX has no laps; TCX does. Strava's GPX includes power and HR. |
| CSV | Any spreadsheet with date, distance and time columns (Garmin Connect's activity list export works too) | Averages only |
| `activities.json` | You write it from a pasted or typed log (`workout_import.py --schema`) | Whatever the runner tells you, including reps as laps |

Dates are local. FIT files carry their own offset, and Strava connector JSON carries `utc_offset`. For GPX, TCX and Strava CSV the machine's time zone is used. `--utc-offset` overrides everything except FIT. Strava's offset follows the activity's time zone setting, which can be wrong after travel. If an evening run lands on the next day, pass `--utc-offset`. A CSV time without a zone (like `2027-01-05 18:40`) is taken as local, as written.

### Privacy

Workout files show where someone lives and runs. Read them locally, don't paste coordinates or file contents into the reply, and never commit them to a repo.

### Getting data out of Strava

| Route | Who | Allowed for AI review? |
| --- | --- | --- |
| Strava's official MCP connector | Strava subscribers, in Claude (Claude.ai, Cowork, Claude Code) for now | Yes. It's Strava's sanctioned AI path for personal use of your own data (API Policy §3.5, §5.3). |
| Bulk Data Export (zip) | Anyone | Yes. It's every user's right to their own data (§6.6). |
| Single-activity "Export GPX" / "Export Original" | Anyone, on strava.com | Yes. These are file downloads, not the API. |
| Files from the source: Stryd PowerCenter, Garmin Connect, Coros, the watch | Anyone | Yes, and not Strava data at all |
| A custom Strava API app, a third-party Strava MCP server, or a pipeline that archives Strava API data for an AI | — | No. §5.3 prohibits AI use, including "ingestion into a context window". §5.16 prohibits non-Strava MCP servers and agent interfaces. §5.5 and §6.2 prohibit bulk archiving and caching beyond 7 days. |

Source: [Strava API Policy, effective 1 June 2026](https://www.strava.com/legal/api_policy). The skill never calls Strava itself. It only reads what the runner or the official connector provides, and it shouldn't keep Strava data after the review.

## How each run is classified

1. **Not a run** (ride, walk, swim): counted as cross-training. It isn't in the mileage.
2. **Race:** the name looks like a race (race, parkrun, 10K, half marathon, tune-up) and the run was at MP or faster. A run of 40 km or more is the race itself; anything shorter is a tune-up.
3. **Quality sessions**, found in the stream from 30-second smoothed power (if the runner has CP) or pace (not on treadmills), or from laps when there's no stream:
   - **VO2max:** 3+ reps of 90 s to 8 min at VO2max level
   - **LT:** 12+ minutes at LT level, from blocks of 90 s or longer. Pickups under 90 s don't count, and VO2-level blocks longer than 8 min count as LT run too hard.
   - **MP segment:** 3+ mi (5 km) at MP level, inside a long run, MLR or GA run
4. **Long run:** the week's longest other run, if it's 12 mi (19 km) or more. Any run of 17 mi (27 km) or more is also a long run.
5. **MLR:** any other run of 10 mi (16 km) or more.
6. **GA or recovery:** the rest. A run is recovery when its HR is under the recovery ceiling, or, without HR, its pace is slower than recovery pace.

**Without zones** (no race, goal or CP), quality comes from the run's own contrast. Three or more reps clearly harder than the rest make a VO2max session; 12+ minutes of longer blocks make an LT session. These are labelled "zone unknown". A single, slightly faster stretch at the end is treated as a progression run, not a tempo.

**Level edges:** MP level starts 2% below MP's slow end. The LT and VO2max levels start halfway between neighbouring zones, so an effort at the top of the MP band isn't pulled up into LT. All thresholds are this skill's own (docs/VERIFY.md, section A).

**The runner's own workout titles settle calls at the boundaries:**

- "MP" or "marathon pace" in the name: LT-level blocks count as MP, unless any block reached VO2max.
- "Threshold", "LT", "tempo" or "cruise": MP-level blocks of 90 s or longer count as LT.
- "Openers", "priming", "shakeout", "strides", "recovery", "easy" or "EZ": only short pickups are kept, so these stay easy runs.
- A Strava "Competition" tag marks a race.

**A long run with work inside it** (MP blocks or LT blocks) is still the week's long run. The work is kept in its detail, and it counts as a hard day.

## Real-export quirks it handles

- **Duplicate uploads:** the same run from a watch and a phone app overlaps in time. Only the copy with the most data is kept (power first, then a stream, then laps).
- **Split sessions:** one workout saved as two files less than an hour apart is joined into one run, so it isn't counted as a double.
- **Wrist HR glitches:** HR above the GA ceiling at recovery-level power is treated as a bad reading, not a hard run, and listed in the data notes. Heat and fatigue also raise HR, so smaller mismatches are still reported.
- **Large exports:** with `--since` / `--until`, rows outside the window are skipped before any file is opened. A five-week review of a 2,400-activity export takes a few seconds.
- **MP power calibration:** when runs are labelled MP and there's a CP, the data notes compare the average MP-block power with the skill's MP band (82–90% of CP). The runner can then check that the mapping fits them.

## Findings

| id | Severity | Meaning | How to respond |
| --- | --- | --- | --- |
| `easy_too_fast` | high | 25%+ of easy runs were above the GA ceiling (HR first, then power, then pace) | Give a hard ceiling for easy days. Explain that easy days let the hard days work. |
| `missed_key` | high/medium | Planned long runs, MLRs or quality sessions weren't done | Don't make them up. Rejoin the plan (adaptation-rules.md). |
| `under_plan` | high/medium | 2+ weeks under 85% of the planned low end | Find out why. If it's persistent, drop a tier or re-plan. |
| `over_plan` | medium | A week over 110% of the planned high end | Stick to the ranges. |
| `consecutive_hard`, `streak`, `after_long`, `after_quality`, `before_race` | medium | Spacing rules broken by the actual week | Show how to reorder the week. |
| `doubles` | medium | Doubles below ~70 mpw | Combine them into one run. |
| `ramp` | medium | A full week 10%+ (and 3 mi / 5 km) above the highest earlier week | Hold volume for a week or two. |
| `missing_mlr` | medium/low | Full weeks without a medium-long run | Add one midweek, with easy days either side. |
| `missing_long` | medium/low | Full weeks without a 12+ mi run | Make sure each week has a long run. |
| `lt_too_hard` | medium | LT blocks at VO2max level | Give the LT pace / power / HR band. |
| `long_too_fast` | medium | Long run without MP above long-run effort | Slow down, unless MP work was planned. |
| `changed_key` | low | A key session swapped or cut short | Mention it; it only matters if it's a pattern. |
| `hr_drift` | low | Steady long run with more than 5% aerobic decoupling | Check pacing, fueling and heat before blaming fitness. |
| `*_ok`, `plan_ok` | good | What went well | Say so. |

"Full weeks" leave out the first and last weeks when the data covers only part of them. One quiet day at either end, such as a Monday rest day, still counts as a full week.

## Limits to tell the runner about

- Runs with averages only (CSV rows, manual entries) hide the workout inside them. A 10-mile run with 3 × 2 mi at LT looks like a moderate GA run.
- GPS pace on short reps, under trees or between tall buildings is noisy, so power or laps are better for intervals. Treadmill pace depends on the treadmill's calibration.
- Wrist HR can lock onto cadence, especially on cold days and in the first minutes. One odd run isn't a pattern.
- Heat, hills and altitude raise HR at a given pace. That's a reason to run by HR on easy days, not a sign of lost fitness.
- Zones are only as good as their anchors. An old race or a guessed max HR shifts every band.
