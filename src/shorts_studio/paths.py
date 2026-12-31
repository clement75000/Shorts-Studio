"""The folders of the project. What the app makes is elsewhere: see `folders.py`."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KITS = ROOT / "kits"  # 3D parts shared by all concepts and universes
SKILLS = ROOT / ".claude" / "skills"  # guides and tools for Blender
REMOTION = ROOT / "remotion"  # draws the animated texts
ASSETS = ROOT / "assets"  # downloaded 3D models; Git ignores them
PRONUNCIATIONS = ROOT / "pronunciations"
