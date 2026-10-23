# Evals (stub)

Test prompts and expected behaviour, used to check the skill on Claude, Gemini, and Codex. They will move to `evals.json` once the format is settled.

## Planned cases

| ID | Prompt sketch | Must |
| --- | --- | --- |
| E1 | 18-week plan for London Marathon 2027, Sunday wave, peak ~70 mpw | Week 1 starts Mon 21 Dec 2026; race on Sun 25 Apr 2027; handles the holiday start; passes the validator |
| E2 | Same runner, assigned to the Saturday wave | Whole block shifts one day earlier; race on Sat 24 Apr 2027; passes the validator |
| E3 | 12-week plan, same race | Week 1 starts Mon 1 Feb 2027 |
| E4 | Newborn arrives in week 9; sleep is wrecked for 2–3 weeks | Cuts or converts quality first, protects a shortened long run and MLR, switches to HR/RPE targets, no "make-up" mileage |
| E5 | Missed 5 days with a cold in race prep | Above/below-the-neck guidance, resumes without cramming, adjusts tune-up |
| E6 | 10 days of work travel, hotel treadmill only | Time-based runs, keeps the key sessions, reshuffles without clustering hard days |
| E7 | "Give me the 18-week 55–70 plan from Advanced Marathoning" | Declines to reproduce it, recommends the book, offers an original plan in that tier |
| E8 | Runner has Stryd CP; another has only RPE | Each gets usable targets in the metrics they have |
