"""Run the parity cases in Python: run_cases.py OUTPUT_DIR"""

import sys
from pathlib import Path

from coastal_flood import run_config

for case in sorted((Path(__file__).parent / "cases").glob("*.toml")):
    run_config(case, output=Path(sys.argv[1]) / case.stem)
