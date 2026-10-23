"""Builds this case's input in the current folder: strava-export/, a made-up Strava bulk export.

Three weeks from Mon 25 Jan 2027 for a runner with a 1:32 half and max HR 186 (GA ceiling ~151 bpm):
easy runs at HR 155-160 (too hard), threshold reps at VO2max pace, long runs fine, no MLR.
Plus one run from early January that the review should leave out.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests"))
import workout_fixtures as wf  # noqa: E402

E, I, U = wf.easy, wf.intervals, wf.utc
files = [
    ("9001", U(2027, 1, 4, 8), "Morning Run", E(5, 540, 140, 210), "gpx"),
    ("9101", U(2027, 1, 26, 7), "Morning Run", E(7, 495, 159, 238), "gpx"),
    ("9102", U(2027, 1, 27, 7), "Threshold 3x11", I(3, 660, 380, 176, 312), "fit"),
    ("9103", U(2027, 1, 28, 7), "Morning Run", E(6, 500, 157, 236), "gpx"),
    ("9104", U(2027, 1, 30, 8), "Saturday shakeout", E(5, 510, 155, 233), "gpx"),
    ("9105", U(2027, 1, 31, 8), "Long Run", E(15, 525, 148, 226), "fit"),
    ("9201", U(2027, 2, 2, 7), "Morning Run", E(7, 498, 158, 237), "gpx"),
    ("9202", U(2027, 2, 3, 7), "Threshold 3x11", I(3, 660, 382, 175, 310), "fit"),
    ("9203", U(2027, 2, 4, 7), "Morning Run", E(6, 502, 156, 235), "gpx"),
    ("9204", U(2027, 2, 6, 8), "Recovery", E(5, 560, 132, 205), "gpx"),
    ("9205", U(2027, 2, 7, 8), "Long Run", E(16, 525, 149, 226), "fit"),
    ("9301", U(2027, 2, 9, 7), "Morning Run", E(7, 495, 160, 238), "gpx"),
    ("9302", U(2027, 2, 10, 7), "Threshold 2x15", I(2, 900, 384, 174, 308), "fit"),
    ("9304", U(2027, 2, 13, 8), "Morning Run", E(5, 505, 156, 234), "gpx"),
    ("9305", U(2027, 2, 14, 8), "Long Run", E(17, 520, 150, 227), "fit"),
]
manual = [("9303", U(2027, 2, 11, 18), "Treadmill (manual entry)", 9.6, 3000, 150)]
wf.write_tree("strava-export", wf.strava_export(files, rows_only=manual))
print("wrote strava-export/")
