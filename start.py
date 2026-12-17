#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Startet den Quelltext aus src/, damit `python start.py` im Projektordner weiter gilt."""

import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "src" / "start.py"), run_name="__main__")
