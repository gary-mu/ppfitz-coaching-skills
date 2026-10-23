"""Builds strava-activities.json in the current folder: made-up runs in the shape Strava's
connector (MCP) / API returns them. Same runner and problems as review-strava-export:
easy runs at HR 155-160, threshold reps at VO2max pace, no MLR."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests"))
import workout_fixtures as wf  # noqa: E402

E, I, U, A = wf.easy, wf.intervals, wf.utc, wf.strava_api_activity
runs = [
    A(101, U(2027, 1, 26, 15), E(7, 495, 159, 238), "Morning Run", streams=False),
    A(102, U(2027, 1, 27, 15), I(3, 660, 380, 176, 312), "Threshold 3x11"),
    A(103, U(2027, 1, 28, 15), E(6, 500, 157, 236), "Morning Run", streams=False),
    A(104, U(2027, 1, 30, 16), E(5, 510, 155, 233), "Shakeout", streams=False),
    A(105, U(2027, 1, 31, 16), E(15, 525, 148, 226), "Long Run"),
    A(201, U(2027, 2, 2, 15), E(7, 498, 158, 237), "Morning Run", streams=False),
    A(202, U(2027, 2, 3, 15), I(3, 660, 382, 175, 310), "Threshold 3x11"),
    A(203, U(2027, 2, 4, 15), E(6, 502, 156, 235), "Morning Run", streams=False),
    A(205, U(2027, 2, 7, 16), E(16, 525, 149, 226), "Long Run"),
]
with open("strava-activities.json", "w") as fh:
    json.dump(runs, fh)
print("wrote strava-activities.json")
