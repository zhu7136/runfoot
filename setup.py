"""Minimal metadata only; runtime dependencies must come from the Flux image."""
from setuptools import setup

setup(
    name="aria-flux-startup-probe",
    version="0.0.1",
    py_modules=["startup_probe"],
    install_requires=[],
    python_requires=">=3.10",
)