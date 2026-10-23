# Verification checklist

Every number the skill relies on, to check against a physical copy of *Advanced Marathoning* (4th ed.). Fill in the page and status columns. Record **page numbers only**. Never paste text or tables from the book here.

Status: `todo` · `ok` (matches) · `changed` (book differs; update the skill) · `ours` (our own rule, not from the book; label it that way in the skill)

Source: `spec` (project brief) · `recall` (from earlier editions; likely but unconfirmed) · `review` (public 4th-ed review) · `ours`

## Intensities

| # | Claim | Value used | Source | Page | Status |
| - | --- | --- | --- | --- | --- |
| I1 | LT pace definition | ≈ pace you could race for ~45–60 min; ≈ 15K–HM pace for experienced runners | spec | | todo |
| I2 | LT heart rate | 82–91% max HR | spec | | todo |
| I3 | GA pace | 15–25% slower than MP (we read this as time per mile × 1.15–1.25) | spec | | todo |
| I4 | GA heart rate | 70–81% max HR | spec | | todo |
| I5 | Long run / MLR pace | 10–20% slower than MP (time per mile × 1.10–1.20) | spec | | todo |
| I6 | Long run / MLR heart rate | 74–84% max HR | spec | | todo |
| I7 | MP heart rate | 79–88% max HR | spec | | todo |
| I8 | VO2max pace | ≈ 5K race pace (3K–5K?) | spec | | todo |
| I9 | VO2max heart rate | 93–95% max HR | spec | | todo |
| I10 | Recovery heart rate | < ~76% max HR | recall | | todo |
| I11 | Heart rate reserve (%HRR) equivalents for each zone | recovery <70, GA 62–75, long 65–78, MP 73–84, LT 77–88, VO2 91–94 | recall | | todo |
| I12 | Age-predicted max HR is unreliable | qualitative | review (4th ed. cites Shookster 2020) | | todo |
| I13 | RPE mapping | skill-defined | ours | n/a | ours |
| I14 | Power (%CP) mapping | skill-defined | ours | n/a | ours |

## Plan structure

| # | Claim | Value used | Source | Page | Status |
| - | --- | --- | --- | --- | --- |
| P1 | Plan lengths | 12 and 18 weeks | spec, review | | todo |
| P2 | Peak-mileage tiers | <55, 55–70, 70–85, 85+ mpw | spec, review | | todo |
| P3 | Mesocycle order | endurance → LT + endurance → race prep → taper → recovery | spec | | todo |
| P4 | 18-week mesocycle lengths | ~6 / 5 / 4 / 3 weeks | recall | | todo |
| P5 | 12-week mesocycle lengths | skill default 3 / 3 / 3 / 3 weeks; taper stays 3 weeks | ours, pending book | | todo |
| P6 | Tune-up races in race prep | 2 tune-ups, distance range ? | spec | | todo |
| P7 | Taper length | 3 weeks | spec | | todo |
| P8 | Taper volume reductions | ~20–25% → ~40% → ~60% of peak | recall | | todo |
| P9 | Entry fitness before week 1 | ? (weekly volume and long run the runner should already handle) | todo | | todo |
| P10 | Post-race recovery length | skill default 2–4 weeks | ours, pending book | | todo |
| P11 | Taper keeps some intensity (short LT/VO2/MP) | qualitative | recall | | todo |
| P12 | Tune-up race followed by a long run the next day | allowed at easy effort | review (4th-ed week example) | | todo |

## 4th-edition rules

| # | Claim | Value used | Source | Page | Status |
| - | --- | --- | --- | --- | --- |
| R1 | Runs prescribed as distance ranges | typically 1–2 mi wide | spec, review | | todo |
| R2 | LT sessions prescribed by time | ranges of minutes | spec, review | | todo |
| R3 | Few or no doubles below ~70 mpw | threshold ~70 mpw | spec, review | | todo |
| R4 | No clusters of 3+ moderate/hard days | qualitative | spec, review | | todo |
| R5 | Recovery days around key sessions | qualitative | spec | | todo |
| R6 | VO2 reps shortened in places | qualitative | review | | todo |

## Validator defaults (ours unless the book says otherwise)

| # | Rule | Default | Source | Page | Status |
| - | --- | --- | --- | --- | --- |
| V1 | Volume ramp cap | ≤10% (or +3 mi / +5 km, whichever is larger) above the highest earlier build week | ours | n/a | ours |
| V2 | Lighter (recovery) week frequency | no more than 3 build weeks in a row without one | ours | n/a | ours |
| V3 | Max run-range width | ≤2 mi / 3 km | ours | n/a | ours |
| V4 | Day after a long run | rest or recovery | ours, from R5 | n/a | ours |
| V5 | Day after LT/VO2 | easy, or an MLR at most (then an easy day) | ours, from R4/R5 | n/a | ours |
| V6 | Day classes | hard = LT, VO2, tune-up, MP long run, race; moderate = long run, MLR; easy = everything else | ours | n/a | ours |
| V7 | Metric priority | easy days led by HR/RPE ceiling; quality days led by pace (flat) or power (hills) | ours | n/a | ours |
| V8 | What counts as a lighter week | ≥10% below the highest earlier build week | ours | n/a | ours |
| V9 | MLR coverage | fail if fewer than 75% of endurance–race-prep weeks have an MLR | ours | n/a | ours |
| V10 | Taper depth (warning only) | taper weeks ≤ 85% / 70% / 50% of peak | ours, loose bounds around P8 | n/a | ours |
| V11 | Peak timing (warning only) | peak week 2–5 weeks before the taper starts | ours | n/a | ours |
| V12 | Default holidays (warning only) | 24–26 Dec, 31 Dec, 1 Jan; plans can add their own | ours | n/a | ours |
| V13 | Doubles at ≥70 mpw | allowed only if the extra run is a recovery run | ours, from R3 | n/a | ours |

## External facts used in tests

| # | Fact | Value | Source | Status |
| - | --- | --- | --- | --- |
| X1 | London Marathon 2027 | two days: Sat 24 Apr and Sun 25 Apr 2027 | organiser announcements, 2026 | ok |
| X2 | 18-week block ending Sun 25 Apr 2027 | week 1 starts Mon 21 Dec 2026 | computed | ok |
| X3 | 12-week block ending Sun 25 Apr 2027 | week 1 starts Mon 1 Feb 2027 | computed | ok |
