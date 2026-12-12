"""Offline packaging and installation helpers for the KartSim training environment.

Nothing in this package imports numpy, torch or the trainer: it runs with the
system Python before the training virtual environment exists, and it is also
what the GitHub Actions build uses to assemble the release ZIP.

Sub-commands are reached through `python -m kartsim_offline <command>` with
`offline/` on PYTHONPATH; the shell scripts in scripts/ do exactly that.
"""
from __future__ import annotations

__version__ = "1.0"
