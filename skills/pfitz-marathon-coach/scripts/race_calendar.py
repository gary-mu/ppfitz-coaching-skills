#!/usr/bin/env python3
"""Week grid counted backwards from race day.

Status: stub. Python 3.8+ standard library only, no network access.

Named race_calendar.py, not calendar.py, on purpose: a calendar.py in this
folder would shadow the standard-library module and break
datetime.strptime for every script here.

Planned interface:
    python3 scripts/race_calendar.py --race-date 2027-04-25 --weeks 18
                                     [--week-start mon] [--json]

Planned output: week number, start/end dates, mesocycle, and flags for
holidays or other user-supplied blackout dates. When the race falls on a
Saturday, the whole block shifts one day earlier so the race still ends
the final week.
"""

import sys


def main(argv=None):
    sys.stderr.write("race_calendar.py is not implemented yet.\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
