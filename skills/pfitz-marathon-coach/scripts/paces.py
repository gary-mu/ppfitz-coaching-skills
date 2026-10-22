#!/usr/bin/env python3
"""Training targets for every workout type, in whatever metrics the runner has.

Status: stub. Python 3.8+ standard library only, no network access.

Planned interface:
    python3 scripts/paces.py --race 10K=41:30 [--goal-mp 7:05/mi]
                             [--max-hr 186] [--resting-hr 48]
                             [--cp 290] [--units mi|km] [--json]

Planned output: one row per workout type (recovery, GA, long/MLR, MP, LT,
VO2max, strides) with a pace range, plus HR (%max and %HRR), power (%CP)
and RPE when the inputs allow. Power and RPE mappings are this skill's own
and are labeled that way.
"""

import sys


def main(argv=None):
    sys.stderr.write("paces.py is not implemented yet.\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
