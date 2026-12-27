"""Resolve files both in the checkout and in the self-contained distribution."""

from pathlib import Path
import sys

BUNDLED = bool(getattr(sys, "frozen", False))
ROOT = Path(sys.executable if BUNDLED else __file__).resolve().parent
LAUNCHER = ROOT / "elide-rex"
DIST = ROOT / "dist"
LUA = str(DIST / "lua") if BUNDLED else "lua"
