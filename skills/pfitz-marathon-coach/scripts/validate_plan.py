#!/usr/bin/env python3
"""Code-checked rules for a marathon plan written as JSON.

Status: stub. Python 3.8+ standard library only, no network access.

Planned interface:
    python3 scripts/validate_plan.py plan.json [--json]
    python3 scripts/validate_plan.py --schema

Planned checks: calendar (race on race day, contiguous weeks), volume
ramp, recovery-week cadence, hard-day spacing and clustering, recovery
after key sessions, doubles below ~70 mpw, run ranges and LT-by-time
format, taper shape. Exit code 0 = pass, 1 = rule failures, 2 = bad input.
"""

import sys


def main(argv=None):
    sys.stderr.write("validate_plan.py is not implemented yet.\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
