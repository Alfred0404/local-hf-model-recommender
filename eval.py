"""Reproduce the results table: python eval.py [--levels 0,1] [--cases tests.jsonl]"""

import argparse
from pathlib import Path

from hfrec import levels
from hfrec.evaluation import load_cases, run, table

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--levels", default=",".join(map(str, sorted(levels.LEVELS))), help="comma-separated levels")
parser.add_argument("--cases", type=Path, default=Path(__file__).parent / "tests.jsonl")
args = parser.parse_args()

print(table(run([int(x) for x in args.levels.split(",")], load_cases(args.cases))))
