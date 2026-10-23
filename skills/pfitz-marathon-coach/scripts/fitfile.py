#!/usr/bin/env python3
"""Minimal FIT file decoder (the binary format Garmin, Coros, Stryd and others use).

Python 3.8+ standard library only. No network access.

Reads only what a running analysis needs: file_id, session, lap, record,
activity (for the local time offset) and developer field descriptions (so
Stryd's developer "Power" field can be used). Everything else is skipped.

Usage:
    python3 scripts/fitfile.py run.fit            # summary
    python3 scripts/fitfile.py run.fit --json     # sessions, laps, record count
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import struct
import sys

FIT_EPOCH = dt.datetime(1989, 12, 31, tzinfo=dt.timezone.utc)

# Base type number (low 5 bits of the base type byte) -> (struct code, size, invalid value)
BASE_TYPES = {
    0x00: ("B", 1, 0xFF),        # enum
    0x01: ("b", 1, 0x7F),        # sint8
    0x02: ("B", 1, 0xFF),        # uint8
    0x03: ("h", 2, 0x7FFF),      # sint16
    0x04: ("H", 2, 0xFFFF),      # uint16
    0x05: ("i", 4, 0x7FFFFFFF),  # sint32
    0x06: ("I", 4, 0xFFFFFFFF),  # uint32
    0x07: ("s", 1, None),        # string
    0x08: ("f", 4, None),        # float32
    0x09: ("d", 8, None),        # float64
    0x0A: ("B", 1, 0x00),        # uint8z
    0x0B: ("H", 2, 0x0000),      # uint16z
    0x0C: ("I", 4, 0x00000000),  # uint32z
    0x0D: ("B", 1, 0xFF),        # byte
    0x0E: ("q", 8, 0x7FFFFFFFFFFFFFFF),
    0x0F: ("Q", 8, 0xFFFFFFFFFFFFFFFF),
    0x10: ("Q", 8, 0),
}

TS = "ts"  # marker: FIT timestamp (seconds since 1989-12-31 UTC)

# Global message number -> (name, {field number: (field name, scale or TS, offset)})
MESSAGES = {
    0: ("file_id", {0: ("type", 1, 0), 1: ("manufacturer", 1, 0), 2: ("product", 1, 0),
                    4: ("time_created", TS, 0)}),
    18: ("session", {253: ("timestamp", TS, 0), 2: ("start_time", TS, 0), 5: ("sport", 1, 0),
                     6: ("sub_sport", 1, 0), 7: ("total_elapsed_time", 1000, 0),
                     8: ("total_timer_time", 1000, 0), 9: ("total_distance", 100, 0),
                     14: ("avg_speed", 1000, 0), 16: ("avg_heart_rate", 1, 0),
                     17: ("max_heart_rate", 1, 0), 20: ("avg_power", 1, 0),
                     22: ("total_ascent", 1, 0), 124: ("enhanced_avg_speed", 1000, 0)}),
    19: ("lap", {253: ("timestamp", TS, 0), 2: ("start_time", TS, 0),
                 7: ("total_elapsed_time", 1000, 0), 8: ("total_timer_time", 1000, 0),
                 9: ("total_distance", 100, 0), 13: ("avg_speed", 1000, 0),
                 15: ("avg_heart_rate", 1, 0), 16: ("max_heart_rate", 1, 0),
                 19: ("avg_power", 1, 0), 21: ("total_ascent", 1, 0), 23: ("intensity", 1, 0),
                 24: ("lap_trigger", 1, 0), 110: ("enhanced_avg_speed", 1000, 0)}),
    20: ("record", {253: ("timestamp", TS, 0), 2: ("altitude", 5, 500), 3: ("heart_rate", 1, 0),
                    5: ("distance", 100, 0), 6: ("speed", 1000, 0), 7: ("power", 1, 0),
                    73: ("enhanced_speed", 1000, 0), 78: ("enhanced_altitude", 5, 500)}),
    34: ("activity", {253: ("timestamp", TS, 0), 5: ("local_timestamp", 1, 0)}),
    206: ("field_description", {0: ("developer_data_index", 1, 0), 1: ("field_definition_number", 1, 0),
                                2: ("fit_base_type_id", 1, 0), 3: ("field_name", 1, 0)}),
}

SPORTS = {0: "generic", 1: "running", 2: "cycling", 5: "swimming", 11: "walking", 17: "hiking"}
SUB_SPORTS = {0: "generic", 1: "treadmill", 2: "street", 3: "trail", 4: "track", 45: "virtual_activity"}
LAP_INTENSITY = {0: "active", 1: "rest", 2: "warmup", 3: "cooldown", 4: "recovery", 5: "interval"}

_CRC_TABLE = (0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
              0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400)


class FitError(Exception):
    """The file isn't a readable FIT file."""


def crc16(data, crc=0):
    for byte in data:
        tmp = _CRC_TABLE[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _CRC_TABLE[byte & 0xF]
        tmp = _CRC_TABLE[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _CRC_TABLE[(byte >> 4) & 0xF]
    return crc


def fit_time(raw):
    return FIT_EPOCH + dt.timedelta(seconds=raw)


def _decode(raw, base_byte, endian):
    base = base_byte & 0x1F
    code, size, invalid = BASE_TYPES.get(base, ("B", 1, None))
    if base == 0x07:
        return raw.split(b"\x00", 1)[0].decode("utf-8", "replace") or None
    if len(raw) < size or len(raw) % size:
        return None
    value = struct.unpack(endian + code, raw[:size])[0]  # arrays: first element only
    if invalid is not None and value == invalid:
        return None
    if code in ("f", "d") and value != value:  # NaN
        return None
    return value


def read_fit(data):
    """Decode FIT bytes (gzip is detected). Returns a dict of message lists plus 'warnings'."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    out = {"file_id": [], "session": [], "lap": [], "record": [], "activity": [], "warnings": []}
    pos = 0
    while pos < len(data):
        if len(data) - pos < 12:
            break
        header_size = data[pos]
        if header_size not in (12, 14) or data[pos + 8:pos + 12] != b".FIT":
            if pos == 0:
                raise FitError("not a FIT file (missing .FIT header)")
            break
        data_size = struct.unpack_from("<I", data, pos + 4)[0]
        start, end = pos + header_size, pos + header_size + data_size
        if end + 2 > len(data):
            out["warnings"].append("file is truncated; reading what's there")
            end = len(data)
        elif crc16(data[pos:end]) != struct.unpack_from("<H", data, end)[0]:
            out["warnings"].append("CRC mismatch; the file may be damaged")
        _read_records(data, start, end, out)
        pos = end + 2
    return out


def _read_records(data, p, end, out):
    defs, dev_fields, last_ts = {}, {}, None
    while p < end:
        header = data[p]
        p += 1
        if header & 0x80:  # compressed timestamp data message
            local = (header >> 5) & 0x03
            offset = header & 0x1F
            ts = None
            if last_ts is not None:
                ts = (last_ts & ~0x1F) + offset
                if offset < (last_ts & 0x1F):
                    ts += 0x20
                last_ts = ts
            p, last_ts = _read_data(data, p, defs, local, dev_fields, out, last_ts, ts)
        elif header & 0x40:  # definition message
            local, has_dev = header & 0x0F, bool(header & 0x20)
            if p + 5 > end:
                break
            endian = ">" if data[p + 1] == 1 else "<"
            gnum = struct.unpack_from(endian + "H", data, p + 2)[0]
            nfields = data[p + 4]
            p += 5
            fields = [tuple(data[p + 3 * i:p + 3 * i + 3]) for i in range(nfields)]
            p += 3 * nfields
            devs = []
            if has_dev:
                ndev = data[p]
                p += 1
                devs = [tuple(data[p + 3 * i:p + 3 * i + 3]) for i in range(ndev)]
                p += 3 * ndev
            defs[local] = (endian, gnum, fields, devs)
        else:
            p, last_ts = _read_data(data, p, defs, header & 0x0F, dev_fields, out, last_ts, None)


def _read_data(data, p, defs, local, dev_fields, out, last_ts, compressed_ts):
    if local not in defs:
        raise FitError("data message before its definition (local type %d)" % local)
    endian, gnum, fields, devs = defs[local]
    spec = MESSAGES.get(gnum)
    msg = {}
    for num, size, base in fields:
        raw = data[p:p + size]
        p += size
        if num == 253:
            v = _decode(raw, base, endian)
            if v is not None:
                last_ts = v
        if spec is None or num not in spec[1]:
            continue
        name, scale, offset = spec[1][num]
        value = _decode(raw, base, endian)
        if value is None:
            continue
        if scale == TS:
            msg[name] = fit_time(value)
            msg[name + "_raw"] = value
        elif isinstance(value, (int, float)) and (scale != 1 or offset):
            msg[name] = value / float(scale) - offset
        else:
            msg[name] = value
    for num, size, dev_index in devs:
        raw = data[p:p + size]
        p += size
        desc = dev_fields.get((dev_index, num))
        if desc and spec is not None:
            value = _decode(raw, desc[1], "<" if endian == "<" else ">")
            if value is not None:
                msg["dev_" + desc[0]] = value
    if spec is None:
        return p, last_ts
    if compressed_ts is not None and "timestamp" not in msg:
        msg["timestamp"] = fit_time(compressed_ts)
        msg["timestamp_raw"] = compressed_ts
    name = spec[0]
    if name == "field_description":
        if "field_name" in msg:
            dev_fields[(msg.get("developer_data_index", 0), msg.get("field_definition_number", 0))] = (
                str(msg["field_name"]).strip().lower().replace(" ", "_"), msg.get("fit_base_type_id", 0x84))
    else:
        out[name].append(msg)
    return p, last_ts


def read_fit_file(path):
    with open(path, "rb") as fh:
        return read_fit(fh.read())


def summary(fit):
    lines = []
    for s in fit["session"]:
        dist = s.get("total_distance", 0) / 1000.0
        secs = s.get("total_timer_time") or s.get("total_elapsed_time") or 0
        lines.append("%s  %s/%s  %.2f km  %d:%02d:%02d  avg HR %s  avg power %s" % (
            s.get("start_time", "?"), SPORTS.get(s.get("sport"), s.get("sport")),
            SUB_SPORTS.get(s.get("sub_sport"), s.get("sub_sport")), dist,
            secs // 3600, secs % 3600 // 60, secs % 60, s.get("avg_heart_rate", "-"), s.get("avg_power", "-")))
    lines.append("%d lap(s), %d record(s)" % (len(fit["lap"]), len(fit["record"])))
    lines += ["warning: " + w for w in fit["warnings"]]
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        fit = read_fit_file(argv[0])
    except (OSError, FitError) as exc:
        sys.stderr.write("fitfile: %s\n" % exc)
        return 2
    if "--json" in argv:
        def clean(m):
            return {k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in m.items()}
        print(json.dumps({"session": [clean(m) for m in fit["session"]],
                          "lap": [clean(m) for m in fit["lap"]],
                          "records": len(fit["record"]), "warnings": fit["warnings"]}, indent=2))
    else:
        print(summary(fit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
