"""Vercel Serverless Function entrypoint wrapping src/app.py Handler."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from app import Handler as handler  # noqa: E402, F401
