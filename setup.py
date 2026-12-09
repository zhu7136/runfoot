"""Minimal loader metadata, mirroring the successful startup probe."""
from setuptools import setup

setup(
    name="aria-flux-lightweight-ppo-entry",
    version="0.0.1",
    py_modules=["ppo_entry"],
    install_requires=[],
    python_requires=">=3.10",
)