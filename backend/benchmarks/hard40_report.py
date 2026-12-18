"""The hard missions' verdicts of one or more arms, as markdown; an arm is a folder with one result file per case:

python3 -m benchmarks.hard40_report M0_PLUS=out/M0_PLUS SONNET=out/SONNET
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from benchmarks.evaluate.final_boxes import judge
from benchmarks.expectations.hard40 import ANSWERS


def verdicts(path: Path) -> dict[str, list[str]]:
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    rows = [row for file in files for row in json.loads(file.read_text())["results"]]
    return {
        row["scenario"]: judge(
            ANSWERS[row["scenario"].removeprefix("LH_")],
            row["status"],
            row["trace"]["task_rows"],
            row["trace"]["rejection_reason"],
        )
        for row in rows
        if row["scenario"].removeprefix("LH_") in ANSWERS
    }


def main(arguments: list[str]) -> None:
    for argument in arguments:
        label, path = argument.split("=", 1)
        found = verdicts(Path(path))
        right = sum(not errors for errors in found.values())
        print(f"## {label}: {right} of {len(found)} right\n")
        for case, errors in found.items():
            print(f"- {case}: {'right' if not errors else 'WRONG: ' + '; '.join(errors)[:300]}")
        print()


if __name__ == "__main__":
    main(sys.argv[1:])
