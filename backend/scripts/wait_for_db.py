"""Entrypoint helper: block until Postgres accepts connections (ADR-0002).

Compose already waits for the db healthcheck, but a restarted db or a direct
`docker run` can still race the backend. Exits 0 as soon as `SELECT 1` works,
1 after ``DB_WAIT_TIMEOUT`` seconds (default 180) — the entrypoint starts the
API either way so `/api/health` can report `degraded` instead of the container
dying.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# `python scripts/wait_for_db.py` puts backend/scripts on sys.path; db.py lives
# one level up (same handling as scripts/ingest_kle.py).
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import db  # noqa: E402  (path set up above)


def wait_for_db(
    timeout_seconds: float = 180.0,
    interval_seconds: float = 2.0,
    log=print,
) -> int:
    deadline = time.monotonic() + timeout_seconds
    attempt = 0
    last_error: Exception | None = None

    while True:
        attempt += 1
        try:
            with db.connect(connect_timeout=3) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            log(f"[entrypoint] database reachable after {attempt} attempt(s)")
            return 0
        except Exception as exc:  # noqa: BLE001 - any driver/network error means "not ready"
            last_error = exc
            if time.monotonic() >= deadline:
                log(
                    f"[entrypoint] database not reachable after {timeout_seconds:.0f}s: "
                    f"{type(last_error).__name__}: {last_error}"
                )
                return 1
            log(f"[entrypoint] waiting for database (attempt {attempt}): {type(exc).__name__}")
            time.sleep(interval_seconds)


if __name__ == "__main__":
    sys.exit(wait_for_db(timeout_seconds=float(os.getenv("DB_WAIT_TIMEOUT", "180"))))
