"""PyInstaller-friendly CLI entry script."""

import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from rf_fixture_agent.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
