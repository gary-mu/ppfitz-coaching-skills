"""Tiny FIT encoder for tests: builds synthetic run files in memory.

Writes file_id, field_description (optional Stryd-style developer power),
records, laps, a session and an activity message, little-endian, with CRCs.
Field numbers match scripts/fitfile.py.
"""

import datetime as dt
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from fitfile import FIT_EPOCH, crc16  # noqa: E402

U8, U16, U32, STR = (0x02, "B", 1), (0x84, "H", 2), (0x86, "I", 4), (0x07, None, None)


def _ts(when):
    return int((when - FIT_EPOCH).total_seconds())


class _Writer:
    def __init__(self):
        self.body = bytearray()
        self.local = {}

    def define(self, key, gnum, fields, devs=()):
        """fields: [(field_num, (base, code, size) or ('str', n))]"""
        local = self.local.setdefault(key, len(self.local) % 16)
        header = 0x40 | local | (0x20 if devs else 0)
        rec = bytearray([header, 0, 0]) + struct.pack("<H", gnum) + bytes([len(fields)])
        for num, t in fields:
            if t[0] == "str":
                rec += bytes([num, t[1], 0x07])
            else:
                rec += bytes([num, t[2], t[0]])
        if devs:
            rec += bytes([len(devs)])
            for num, size, idx in devs:
                rec += bytes([num, size, idx])
        self.body += rec
        return local

    def data(self, local, fields, values, dev_values=()):
        rec = bytearray([local])
        for (num, t), v in zip(fields, values):
            if t[0] == "str":
                raw = v.encode("utf-8")[:t[1] - 1]
                rec += raw + b"\x00" * (t[1] - len(raw))
            else:
                rec += struct.pack("<" + t[1], v)
        for v in dev_values:
            rec += struct.pack("<H", v)
        self.body += rec

    def finish(self):
        header = bytearray([14, 0x20]) + struct.pack("<H", 2132) + struct.pack("<I", len(self.body)) + b".FIT"
        header += struct.pack("<H", crc16(header))
        data = bytes(header) + bytes(self.body)
        return data + struct.pack("<H", crc16(data))


def build_run(start, laps, sub_sport=0, utc_offset_hours=0, dev_power=False, record_every=5,
              hr_drift_per_hour=0.0):
    """Build a FIT run.

    start: aware UTC datetime. laps: list of dicts with distance_m, seconds, hr, power (optional),
    intensity (optional int). Records are written every `record_every` seconds at constant speed
    within each lap; HR rises by hr_drift_per_hour bpm per hour (for decoupling tests).
    """
    w = _Writer()
    fid_fields = [(0, U8), (1, U16), (2, U16), (4, U32)]
    w.data(w.define("file_id", 0, fid_fields), fid_fields, [4, 255, 1, _ts(start)])

    native_power = not dev_power
    rec_fields = [(253, U32), (3, U8), (5, U32), (6, U16)] + ([(7, U16)] if native_power else [])
    devs = []
    if dev_power:
        fd_fields = [(0, U8), (1, U8), (2, U8), (3, ("str", 16))]
        w.data(w.define("field_desc", 206, fd_fields), fd_fields, [0, 0, 0x84, "Power"])
        devs = [(0, 2, 0)]
    rec_local = w.define("record", 20, rec_fields, devs)

    t, dist, elapsed = _ts(start), 0.0, 0
    lap_msgs = []
    for lap in laps:
        lap_start, lap_dist0 = t, dist
        speed = lap["distance_m"] / float(lap["seconds"])
        for s in range(0, lap["seconds"], record_every):
            hr = int(round(lap["hr"] + hr_drift_per_hour * (elapsed + s) / 3600.0))
            vals = [t + s, hr, int(round((dist + speed * s) * 100)), int(round(speed * 1000))]
            power = lap.get("power", 0)
            if native_power:
                vals.append(power)
            w.data(rec_local, rec_fields, vals, [power] if dev_power else [])
        t += lap["seconds"]
        elapsed += lap["seconds"]
        dist += lap["distance_m"]
        lap_msgs.append((lap_start, t, lap, lap_dist0))

    lap_fields = [(253, U32), (2, U32), (7, U32), (8, U32), (9, U32), (13, U16), (15, U8), (16, U8),
                  (19, U16), (23, U8)]
    lap_local = w.define("lap", 19, lap_fields)
    for lap_start, lap_end, lap, _ in lap_msgs:
        speed = lap["distance_m"] / float(lap["seconds"])
        w.data(lap_local, lap_fields, [lap_end, lap_start, lap["seconds"] * 1000, lap["seconds"] * 1000,
                                       int(round(lap["distance_m"] * 100)), int(round(speed * 1000)),
                                       lap["hr"], lap["hr"] + 5, lap.get("power", 0xFFFF) or 0xFFFF,
                                       lap.get("intensity", 0)])

    total_s = sum(l["seconds"] for l in laps)
    avg_hr = int(round(sum(l["hr"] * l["seconds"] for l in laps) / float(total_s)))
    sess_fields = [(253, U32), (2, U32), (5, U8), (6, U8), (7, U32), (8, U32), (9, U32), (14, U16),
                   (16, U8), (17, U8)]
    w.data(w.define("session", 18, sess_fields), sess_fields,
           [t, _ts(start), 1, sub_sport, total_s * 1000, total_s * 1000, int(round(dist * 100)),
            int(round(dist / total_s * 1000)), avg_hr, max(l["hr"] for l in laps) + 5])
    act_fields = [(253, U32), (5, U32)]
    w.data(w.define("activity", 34, act_fields), act_fields, [t, t + int(utc_offset_hours * 3600)])
    return w.finish()


def easy_laps(miles, pace_s_per_mi, hr, power=None):
    """Whole-mile auto laps (plus a remainder) at one pace."""
    laps, left = [], miles
    while left > 1e-6:
        part = min(1.0, left)
        lap = {"distance_m": part * 1609.344, "seconds": int(round(pace_s_per_mi * part)), "hr": hr}
        if power:
            lap["power"] = power
        laps.append(lap)
        left -= part
    return laps


def utc(y, m, d, hh=12, mm=0):
    return dt.datetime(y, m, d, hh, mm, tzinfo=dt.timezone.utc)
