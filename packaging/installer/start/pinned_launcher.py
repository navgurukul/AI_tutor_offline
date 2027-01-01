"""Installed as <install>\\launcher\\aitutor_launcher.py, for the taskbar and Start pins made before
#149: they run this path, which Setup cannot change. It opens MITRA as the shortcuts now do,
through start\\aitutor_start.py, with the same options."""

import sys
from pathlib import Path

if "aitutor_start" in sys.modules:  # the starter found no version folder and ran this file
    raise SystemExit("no version of MITRA is installed")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "start"))
import aitutor_start  # noqa: E402

sys.exit(aitutor_start.main(sys.argv[1:]))
