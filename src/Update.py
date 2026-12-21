#!/usr/bin/env python3
"""Update every metric in data/ by running all the pull scripts, one after another."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path


SRC_DIR = Path(__file__).resolve().parent
# Run in this order: PullStores.py writes the hub list PullAttendance.py reads.
SCRIPTS = [
    "PullStores.py",
    "PullAttendance.py",
    "PullShifts.py",
    "PullAttrition.py",
    "PullHubPeople.py",
]


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    failed = []
    for index, script in enumerate(SCRIPTS, start=1):
        print(f"\n=== {script} ({index}/{len(SCRIPTS)}) ===", flush=True)
        started = time.monotonic()
        # -u shows each script's progress as it happens, also in GitHub Actions logs.
        code = subprocess.run([sys.executable, "-u", str(SRC_DIR / script)]).returncode
        result = "done" if code == 0 else f"FAILED (exit code {code})"
        print(f"{script}: {result} in {time.monotonic() - started:.0f} s", flush=True)
        # The rest still run: each one keeps its own saved data up to date.
        if code != 0:
            failed.append(script)

    if failed:
        print(f"\nNot updated: {', '.join(failed)}. See the errors above.", flush=True)
        return 1
    print("\nAll metrics updated.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
