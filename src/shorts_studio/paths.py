"""Where the app finds its folders."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONCEPTS = ROOT / "concepts"
ASSETS = ROOT / "assets"  # downloaded 3D models; Git ignores them
PRONUNCIATIONS = ROOT / "pronunciations"
DATA = ROOT / "data"  # videos and the database; Git ignores it
