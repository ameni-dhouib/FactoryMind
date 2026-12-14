"""Paths and settings."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
ONTOLOGY_FILE = ROOT / "ontology" / "smart-factory.ttl"
GRAPH_FILE = DATA_DIR / "factory.ttl"
BENCHMARK_FILE = ROOT / "benchmark" / "questions.json"
REPORTS_DIR = ROOT / "reports"

# LLM settings (override with environment variables)
CLAUDE_MODEL = os.environ.get("FACTORYKG_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.environ.get("FACTORYKG_EFFORT", "medium")

# Safety: every query result is capped to this many rows
MAX_ROWS = 200
