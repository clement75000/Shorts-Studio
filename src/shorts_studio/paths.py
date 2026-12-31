"""Where the app finds its folders."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONCEPTS = ROOT / "concepts"
UNIVERSES = ROOT / "universes"  # the worlds that concepts can use
KITS = ROOT / "kits"  # 3D parts shared by all concepts and universes
SKILLS = ROOT / ".claude" / "skills"  # guides and tools for Blender
REMOTION = ROOT / "remotion"  # draws the animated texts
ASSETS = ROOT / "assets"  # downloaded 3D models; Git ignores them
PRONUNCIATIONS = ROOT / "pronunciations"
DATA = ROOT / "data"  # videos and the database; Git ignores it
