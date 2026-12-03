"""python -m tests.restore_drill: run the drill, print the JSON report, exit 1 unless it passed."""
import json
import sys

from tests.restore_drill import run_drill

if __name__ == "__main__":
    report = run_drill()
    print(json.dumps(report, indent=2, sort_keys=True))
    sys.exit(0 if report["passed"] else 1)
