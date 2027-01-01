"""Compatibility import for the shared native-generation probe checker."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autoresearchlab.native_generation_probe import assess, digest

__all__ = ["assess", "digest"]
