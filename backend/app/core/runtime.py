"""Process-level runtime constants shared without circular imports."""

from __future__ import annotations

import time

STARTED_AT = time.time()


def uptime_seconds() -> float:
    return round(time.time() - STARTED_AT, 1)
