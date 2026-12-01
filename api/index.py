"""Vercel entrypoint: exposes the DisasterIQ FastAPI application.

Vercel's Python runtime loads the ``app`` variable from this file. The
application itself stays in ``backend/app`` so the deployed code is exactly the
code exercised locally; the backend directory is just put on ``sys.path``.

On Vercel the filesystem is read-only apart from ``/tmp``, so
``app.core.config`` points the SQLite database and the media store there, and
processing jobs run inline instead of on worker threads.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402  (import after sys.path setup)

__all__ = ["app"]
