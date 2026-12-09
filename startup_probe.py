"""Bounded startup probe: standard-library entry, PyTorch/CUDA, module discovery.

No PPO, datasets, checkpoints, credentials, package installs, or simulator launch.
"""
import importlib.util
import json
import signal
import sys
import time

START = time.monotonic()


def emit(event, **fields):
    print("ARIA_BOOT_PROBE_V1 " + json.dumps({"event": event,
          "elapsed_s": round(time.monotonic() - START, 3), **fields}), flush=True)


def main():
    emit("entry_entered", python_version=sys.version.split()[0])

    def timeout(signum, frame):
        emit("probe_timeout")
        raise SystemExit(124)

    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(60)
    phase = "torch_import"
    try:
        emit("torch_import_start")
        import torch
        emit("torch_import_ok", torch_version=str(torch.__version__), cuda_build=torch.version.cuda)
        phase = "cuda_availability"
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable")
        emit("cuda_available", device_count=torch.cuda.device_count(), device_name=torch.cuda.get_device_name(0))
        phase = "cuda_operation"
        x = torch.ones((32, 32), device="cuda:0")
        y = x @ x
        torch.cuda.synchronize()
        if not bool(torch.isfinite(y).all().item()) or float(y[0, 0].item()) != 32.0:
            raise RuntimeError("CUDA operation verification failed")
        emit("cuda_operation_ok", result=float(y[0, 0].item()))
        phase = "simulator_module_discovery"
        modules = {name: importlib.util.find_spec(name) is not None for name in ["isaaclab", "isaacsim"]}
        emit("simulator_modules_discovered", modules=modules, simulator_launched=False)
        emit("probe_passed", ppo_executed=False)
        return 0
    except Exception as exc:
        emit("probe_failed", phase=phase, error_type=type(exc).__name__)
        return 1
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    raise SystemExit(main())