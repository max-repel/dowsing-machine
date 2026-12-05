"""Start Dagster's UI and its sensors: `.venv/Scripts/python.exe -m orchestration`.

Then open http://localhost:3000. Run history and partition status live in .dagster/
(DAGSTER_HOME), so they survive restarts. Extra arguments go to `dagster dev`
(e.g. `-p 3001`). A `.env` file in the repo root is loaded, e.g. MOTHERDUCK_TOKEN=...
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

if __name__ == "__main__":
    os.environ.setdefault("DAGSTER_HOME", str(ROOT / ".dagster"))
    command = [sys.executable, "-m", "dagster", "dev", "-m", "orchestration.definitions", *sys.argv[1:]]
    sys.exit(subprocess.call(command, cwd=ROOT))
