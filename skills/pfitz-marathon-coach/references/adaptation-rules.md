# Adaptation rules (partial)

Read this when real life breaks the plan.

## Illness

When a runner is sick, tell them which side of the neck check they're on and why. Don't just change the plan.

### The neck check

- **Above the neck only** (runny or stuffy nose, sneezing, mild sore throat) and no fever: easy running is fine. Swap quality sessions for GA or recovery runs until the symptoms clear. If they feel worse after the first 10 minutes, they should stop.
- **Below the neck or whole-body** (fever, chest congestion, a cough from the chest, body aches, nausea or diarrhea): no running. A fever already raises heart rate and fluid loss. A viral illness with fever can also inflame the heart muscle (myocarditis), and hard exercise during or just after it makes that worse.

### When to start again

All of these must hold before the first run back:

- At least 24 hours without a fever, with no fever-reducing medicine. Wait 48 hours if the fever lasted more than two days or there were chest symptoms.
- Chest symptoms are clearing, not just eased by medicine.
- If they track resting heart rate, it's back within about 5 beats per minute of normal.

The first run is short and easy: 20–40 minutes at recovery effort (RPE 2–3). Stop if any chest symptoms come back.

### Returning to the plan

- **Easy days before quality:** take at least as many easy days as there were days with a fever, and never fewer than two. After 3–7 days missed, plan 3–5 easy days.
- **First quality session back:** GA with strides or a short LT session. VO2max, marathon-pace and race efforts come later.
- **Tune-up races:** skip any that fall in the easy-day window. Replace them with a GA or recovery run, and don't move the race later in the week.
- **Long run:** the first weekend back, either drop it or run it shortened at easy effort.
- **Volume:** the first week back is 50–70% of the planned volume. Then rejoin the plan where it is. Never add the missed mileage back.
- **More than ~10 days missed:** re-plan from the current fitness instead of rejoining.

### Updating plan.json

- On the affected dates, change hard sessions (`lt`, `vo2`, `tuneup`, or any run with an `mp` segment) to `recovery` or `ga`, or leave the day empty for rest.
- Lower the distance ranges so each week's total is no higher than the original plan's.
- Re-run `validate_plan.py` and fix any spacing or ramp failures caused by the changes.

### Stop and see a doctor

- Chest pain, palpitations, fainting, or unusual breathlessness, at any point, including on the first runs back.
- A fever that lasts more than three days, or symptoms that come back when they start running again.

## Planned sections

- Missed workouts: one day, a few days, a week or more
- Sleep-disrupted weeks (newborn, shift work, jet lag): what to cut first and what to protect
- Travel: time-based runs, treadmills, shuffling the week
- Niggles and injury: when to stop and get assessed
- Race-date changes, including a Saturday wave at a two-day marathon (shift the whole block)
- Running behind or ahead of the plan's fitness assumptions
