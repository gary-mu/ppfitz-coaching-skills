# Contributing

Thanks for helping. This is a public repo built around someone else's published work, so the content rules come first.

## Content rules (must follow)

1. **No schedules.** Don't commit day-by-day or week-by-week plans from *Advanced Marathoning* (any edition) or from Pfitzinger Coaching's paid plans. That includes partial plans, single "example weeks" copied from a plan, and lightly edited versions of them.
2. **No passages or tables.** Write the methodology in your own words. Short factual values, such as heart-rate ranges, are fine when they're needed. Reproducing the book's tables or prose is not.
3. **Generated, not copied.** Example plans in `evals/` or the docs must come from this skill's own rules, and they should pass `validate_plan.py`.
4. **Fact-check privately.** Page references belong in `docs/VERIFY.md`. Keep scans, photos, and notes out of git, in `private/` or `book-notes/`, both of which are git-ignored.
5. **No real workout data.** Never commit anyone's FIT, GPX, TCX or Strava export, including your own. These files reveal where people live and run. Keep samples in `private/`. Test and eval data comes from `tests/workout_fixtures.py` and is made up.
6. **No affiliation claims.** Don't imply endorsement by Pete Pfitzinger, Pfitzinger Coaching, or Human Kinetics.

## Technical rules

- Scripts use only the Python 3.8+ standard library. No network calls, no third-party packages, no npm or npx.
- No Strava API clients, Strava MCP servers, or scripts that fetch or archive Strava data. Strava's [API Policy](https://www.strava.com/legal/api_policy) (§5.3, §5.5, §5.16) prohibits them for AI use. The skill reads what Strava's official connector returns, or the runner's own exports.
- Scripts must never shadow standard-library module names. That is why the calendar script is named `race_calendar.py`, not `calendar.py`: a file called `calendar.py` breaks `datetime.strptime` for every script in the same folder.
- Skill folders hold plain-text files only, because the Gemini app rejects binary files. Binary fixtures (FIT, `.gz`) are generated at test or eval time, and `tests/test_skill_hygiene.py` enforces this.
- Keep `SKILL.md` under 500 lines. Move detail into `references/`.
- `name` in `SKILL.md` must match the folder name: lowercase letters, digits, and single hyphens.

## Workflow

Work on a branch, open a PR against `main`, and say in the description which `docs/VERIFY.md` items your change touches.
