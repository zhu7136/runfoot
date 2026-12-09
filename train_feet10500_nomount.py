"""One bounded Flux pilot without a personal-storage mount.

Uses the existing hash-checked Git input shards and unchanged PPO implementation.
No service credentials, signed URLs, external installs, or automatic retries.
"""
import hashlib
import json
import re
import sys
import time
from pathlib import Path

print(json.dumps({"event": "nomount_entry_entered", "python_version": sys.version.split()[0]}), flush=True)
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "flux"))
import personal_bootstrap as bootstrap
from file_transport import reconstruct

MANIFEST_SHA = "5f710da6d6d28a00b2d711ce158170f43f4e6e883bdf11bc918d90a47e086641"


def prepare():
    manifest = ROOT / "flux/inputs/feet10500/manifest.json"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != MANIFEST_SHA:
        raise RuntimeError("Bundled manifest identity mismatch")
    archive = ROOT / "verified-bundled-inputs.tar.gz"
    info = reconstruct(manifest.parent, MANIFEST_SHA, archive)
    if info["sha256"] != bootstrap.ARCHIVE_SHA:
        raise RuntimeError("Bundled archive identity mismatch")
    bootstrap.INPUT = archive
    bootstrap.OUTPUT_ROOT = ROOT / "outputs/feet10500"
    print(json.dumps({"event": "nomount_inputs_reconstructed", "bytes": info["bytes"],
                      "sha256": info["sha256"], "personal_mount_required": False}), flush=True)


def diagnostics():
    """Only bounded text diagnostics; never stream checkpoint bytes or raw config."""
    for logfile in sorted(bootstrap.OUTPUT_ROOT.glob("TASK_*/worker.log"))[-1:]:
        with logfile.open(errors="replace") as reader:
            from collections import deque
            tail = list(deque(reader, maxlen=80))
        signatures = []
        for line in tail:
            if re.search(r'Traceback|Error:|Exception:|File "|CUDA out of memory', line):
                line = re.sub(r"https?://\S+", "[URL_REDACTED]", line.strip())
                line = re.sub(r"(?i)((?:token|password|secret|api[_-]?key)\s*[=:]\s*)\S+", r"\1[REDACTED]", line)
                signatures.append(line[:700])
        print(json.dumps({"event": "nomount_child_diagnostics", "error_signature": signatures[-25:]}), flush=True)
    for completion in sorted(bootstrap.OUTPUT_ROOT.glob("TASK_*/completion.json"))[-1:]:
        print(json.dumps({"event": "nomount_completion_summary", "completion": json.loads(completion.read_text())}), flush=True)


def main():
    started = time.time()
    prepare()
    try:
        return bootstrap.main()
    finally:
        diagnostics()
        print(json.dumps({"event": "nomount_entry_finished", "elapsed_s": round(time.time() - started, 2)}), flush=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"event": "nomount_entry_failed", "error_type": type(exc).__name__}), flush=True)
        raise SystemExit(1)