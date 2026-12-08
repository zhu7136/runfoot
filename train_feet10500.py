"""Root-level Flux entrypoint; forward arguments without importing the simulator.

Proposed Flux work directory: runfoot. Start command must still use gm-run.
"""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parent / "flux" / "personal_bootstrap.py"), run_name="__main__")
