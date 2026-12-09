"""Root-level Flux entrypoint; no simulator import or cwd assumptions."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    print('{"event": "root_entry_started"}', flush=True)
    runpy.run_path(str(Path(__file__).resolve().parent / "flux" / "personal_bootstrap.py"), run_name="__main__")
