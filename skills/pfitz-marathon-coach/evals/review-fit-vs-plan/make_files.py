"""Builds this case's runs/ folder in the current folder: FIT files for weeks 5-6 of plan.json.

Week 5 (18-24 Jan 2027): LT done, Wednesday MLR missed, long run cut to 12 mi.
Week 6 (25-31 Jan 2027): Tue GA, Wed MLR and Sun long done; Thu-Sat nothing.
Made-up runner: 1:32 half, max HR 186.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests"))
import workout_fixtures as wf  # noqa: E402

E, I, U = wf.easy, wf.intervals, wf.utc
runs = [
    (U(2027, 1, 19, 7), I(2, 720, 410, 165, 284)),
    (U(2027, 1, 21, 7), E(8, 530, 145, 224)),
    (U(2027, 1, 22, 7), E(4, 570, 130, 204)),
    (U(2027, 1, 23, 8), E(7, 530, 144, 223)),
    (U(2027, 1, 24, 8), E(12, 525, 147, 225)),
    (U(2027, 1, 26, 7), E(8, 530, 144, 223)),
    (U(2027, 1, 27, 7), E(11.5, 525, 146, 225)),
    (U(2027, 1, 31, 8), E(17, 525, 149, 226)),
]
os.makedirs("runs", exist_ok=True)
for start, seg in runs:
    with open(os.path.join("runs", start.strftime("%Y-%m-%d") + ".fit"), "wb") as fh:
        fh.write(wf.fit_bytes(start, seg))
print("wrote runs/")
