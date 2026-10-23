"""Tests for scripts/fitfile.py (FIT decoding) using files built by fit_writer."""

import gzip
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
sys.path.insert(0, HERE)

import fit_writer as fw  # noqa: E402
import fitfile  # noqa: E402


def sample(**kw):
    laps = fw.easy_laps(3, 480, 140, power=220) + [{"distance_m": 1000, "seconds": 230, "hr": 168,
                                                     "power": 300, "intensity": 5}]
    return fw.build_run(fw.utc(2027, 1, 5, 14, 30), laps, **kw)


class Decode(unittest.TestCase):
    def test_session_laps_records(self):
        fit = fitfile.read_fit(sample())
        self.assertEqual(fit["warnings"], [])
        s = fit["session"][0]
        self.assertEqual(s["sport"], 1)
        self.assertAlmostEqual(s["total_distance"], 3 * 1609.344 + 1000, delta=1)
        self.assertEqual(s["total_timer_time"], 3 * 480 + 230)
        self.assertEqual(s["start_time"], fw.utc(2027, 1, 5, 14, 30))
        self.assertEqual(len(fit["lap"]), 4)
        self.assertEqual(fit["lap"][-1]["intensity"], 5)
        self.assertEqual(fit["lap"][-1]["avg_heart_rate"], 168)
        self.assertGreater(len(fit["record"]), 300)
        self.assertEqual(fit["record"][0]["power"], 220)

    def test_local_time_offset(self):
        fit = fitfile.read_fit(sample(utc_offset_hours=-8))
        act = fit["activity"][0]
        self.assertEqual(act["local_timestamp"] - act["timestamp_raw"], -8 * 3600)

    def test_developer_power_field(self):
        fit = fitfile.read_fit(sample(dev_power=True))
        self.assertEqual(fit["record"][0]["dev_power"], 220)
        self.assertNotIn("power", fit["record"][0])

    def test_treadmill_sub_sport(self):
        self.assertEqual(fitfile.read_fit(sample(sub_sport=1))["session"][0]["sub_sport"], 1)

    def test_gzip(self):
        self.assertEqual(len(fitfile.read_fit(gzip.compress(sample()))["lap"]), 4)

    def test_crc_mismatch_warns(self):
        data = bytearray(sample())
        data[-3] ^= 0xFF
        self.assertTrue(any("CRC" in w for w in fitfile.read_fit(bytes(data))["warnings"]))

    def test_truncated_warns(self):
        data = sample()
        fit = fitfile.read_fit(data[:len(data) // 2 + 3])
        self.assertTrue(any("truncated" in w for w in fit["warnings"]))

    def test_not_a_fit_file(self):
        with self.assertRaises(fitfile.FitError):
            fitfile.read_fit(b"<gpx>not a fit file at all</gpx>")

    def test_compressed_timestamp_header(self):
        """A record with a compressed timestamp header gets its time from the previous record."""
        body = bytearray()
        # definition, local 0, record (20): timestamp(253,u32) heart_rate(3,u8)
        body += bytes([0x40, 0, 0]) + struct.pack("<H", 20) + bytes([2, 253, 4, 0x86, 3, 1, 0x02])
        body += bytes([0x00]) + struct.pack("<I", 1000000000) + bytes([150])
        # definition, local 1, record with heart_rate only, used with a compressed header
        body += bytes([0x41, 0, 0]) + struct.pack("<H", 20) + bytes([1, 3, 1, 0x02])
        offset = (1000000000 + 3) & 0x1F
        body += bytes([0x80 | (1 << 5) | offset, 152])
        header = bytes([12, 0x20]) + struct.pack("<H", 2132) + struct.pack("<I", len(body)) + b".FIT"
        data = header + bytes(body)
        data += struct.pack("<H", fitfile.crc16(data))
        recs = fitfile.read_fit(data)["record"]
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[1]["timestamp_raw"], 1000000003)
        self.assertEqual(recs[1]["heart_rate"], 152)

    def test_invalid_values_are_dropped(self):
        laps = [{"distance_m": 1000, "seconds": 300, "hr": 140}]  # no power -> 0xFFFF in laps
        fit = fitfile.read_fit(fw.build_run(fw.utc(2027, 1, 5), laps))
        self.assertNotIn("avg_power", fit["lap"][0])

    def test_cli(self):
        import subprocess
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".fit", delete=False) as fh:
            fh.write(sample())
        self.addCleanup(os.unlink, fh.name)
        out = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(HERE), "scripts", "fitfile.py"),
                              fh.name], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(out.returncode, 0)
        self.assertIn("running", out.stdout)


if __name__ == "__main__":
    unittest.main()
