"""Explicit source-workspace packaging; never import Isaac or change Torch here.

The simulator continues to execute the captured source tree with the bootstrap's
explicit PYTHONPATH. Robot assets/checkpoints are separate verified inputs, not
Python distribution data. Runtime dependencies belong to the selected image.
"""
from setuptools import find_namespace_packages, find_packages, setup

setup(
    name="flux-feet10500-workspace",
    version="0.1.0",
    description="Source workspace for the bounded simulator-only feet10500 pilot",
    packages=(
        find_namespace_packages(
            where="source/limx_rl_forge",
            include=["limx_rl_forge", "limx_rl_forge.*"],
            exclude=["*.__pycache__", "*.__pycache__.*"],
        )
        + find_packages(where="rsl_rl_lib", include=["rsl_rl", "rsl_rl.*"])
    ),
    package_dir={
        "limx_rl_forge": "source/limx_rl_forge/limx_rl_forge",
        "rsl_rl": "rsl_rl_lib/rsl_rl",
    },
    py_modules=[],
    include_package_data=False,
    install_requires=[],
    python_requires=">=3.10",
    zip_safe=False,
)
