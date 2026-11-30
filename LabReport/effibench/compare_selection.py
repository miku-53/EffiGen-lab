"""Compatibility entry point for the selection comparison now in optimization."""
from pathlib import Path
from runpy import run_path

if __name__ == "__main__":
    run_path(str(Path(__file__).resolve().parents[1] / "optimization" / "compare_selection.py"), run_name="__main__")