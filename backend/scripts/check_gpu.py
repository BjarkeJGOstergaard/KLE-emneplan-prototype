"""Host-side GPU verification for the two-file compose start (ticket 0017).

Run this ON THE HOST from the project root (or anywhere — it locates the compose
files relative to itself); it never runs inside a container. No dependencies
beyond the `docker` CLI:

    python backend/scripts/check_gpu.py

Why this exists: one ``up --build -d`` invocation (2026-12-09, Compose v5.5.1)
silently created every container from the base file alone, so ollama fell back
to CPU with no error — the overlay's "mandatory" device reservation did not
fail loudly as docker/compose#12514 predicts. The reservation must therefore be
**verified after every GPU start** (AGENTS.md, README "GPU (optional)").

Two independent checks, both reported:

1. **Device reservation** — ``docker inspect`` of the project's ollama
   container: ``HostConfig.DeviceRequests`` must carry the nvidia driver from
   ``docker-compose.gpu.yml``. Missing => the container was created WITHOUT the
   overlay; ollama is CPU-only no matter what the logs look like, and the fix
   is stop + two-file ``up`` (Compose then recreates only ollama).
2. **Compute line** — ``docker compose logs ollama``: ``inference compute
   id=cuda`` (GPU) vs ``id=cpu``. Freshly started containers take a few seconds
   to discover GPUs, so the log is re-read for up to 60 s before giving up.

Exit codes: 0 = GPU confirmed, 1 = CPU fallback / reservation missing /
inconclusive, 2 = stack not running or docker unavailable.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

# backend/scripts/check_gpu.py -> parents[0]=scripts, [1]=backend, [2]=repo root.
REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = ("docker-compose.yml", "docker-compose.gpu.yml")

# GPU discovery after a fresh start took ~12 s on the dev machine; 60 s is a
# generous margin without making a healthy check feel slow (the line usually
# appears on the first read of an already-running container).
LOG_WAIT_SECONDS = 60.0
LOG_POLL_SECONDS = 3.0

INFERENCE_RE = re.compile(r"inference compute\b[^\n]*", re.IGNORECASE)

# The remedy printed on failure — identical to ticket 0017's resolution.
FIX_COMMANDS = (
    "docker compose -f docker-compose.yml -f docker-compose.gpu.yml down",
    "docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d",
)


class CheckError(RuntimeError):
    """Stack not running, docker unavailable, or an unreadable inspect payload."""


def run_docker(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    """Run a ``docker`` CLI command in the repo root and capture its output."""
    try:
        result = subprocess.run(
            ["docker", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        raise CheckError(f"could not run docker: {exc}") from exc
    if check and result.returncode != 0:
        raise CheckError(f"docker {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def compose(*args: str) -> subprocess.CompletedProcess:
    """Run ``docker compose`` with the documented two-file flags."""
    file_flags: list[str] = []
    for name in COMPOSE_FILES:
        file_flags += ["-f", name]
    return run_docker(["compose", *file_flags, *args])


def ollama_container() -> dict:
    """Return the inspect payload of the project's ollama container, if any.

    ``ps --all`` also finds a stopped container (a stopped stack can still be
    diagnosed for the reservation; the log check is skipped then).
    """
    result = compose("ps", "--all", "--quiet", "ollama")
    container_id = result.stdout.strip().splitlines()[0].strip() if result.stdout.strip() else ""
    if not container_id:
        raise CheckError(
            "no ollama container in this compose project: the stack is not running."
        )
    inspect = run_docker(["inspect", container_id])
    try:
        return json.loads(inspect.stdout)[0]
    except (ValueError, IndexError) as exc:
        raise CheckError(f"could not parse docker inspect output: {exc}") from exc


def has_nvidia_reservation(info: dict) -> bool:
    requests = (info.get("HostConfig") or {}).get("DeviceRequests") or []
    return any(request.get("Driver") == "nvidia" for request in requests)


def created_from(info: dict) -> str:
    labels = (info.get("Config") or {}).get("Labels") or {}
    return labels.get("com.docker.compose.project.config_files", "<unknown>")


def inference_line(running: bool) -> tuple[str, bool]:
    """Return ``(line, conclusive)`` — the compute line and whether it was found.

    ``conclusive`` is False when no line exists yet after LOG_WAIT_SECONDS;
    a fresh container may still be discovering GPUs.
    """
    deadline = time.monotonic() + (LOG_WAIT_SECONDS if running else 0.0)
    while True:
        logs = compose("logs", "--no-log-prefix", "ollama").stdout
        match = INFERENCE_RE.search(logs)
        if match:
            return match.group(0).strip(), True
        if time.monotonic() >= deadline:
            return "", False
        time.sleep(LOG_POLL_SECONDS)


def classify(line: str) -> str:
    """GPU / CPU / UNKNOWN from the compute line's ids."""
    lowered = line.lower()
    if "id=cpu" in lowered or "library=cpu" in lowered:
        return "CPU"
    if "id=0" in lowered or "cuda" in lowered:
        return "GPU"
    return "UNKNOWN"


def main() -> int:
    try:
        info = ollama_container()
    except CheckError as exc:
        print(f"NOT RUNNING: {exc}")
        print("Start the stack first:")
        print(f"  {FIX_COMMANDS[1]}")
        return 2

    name = info.get("Name", "?")
    status = (info.get("State") or {}).get("Status", "?")
    print(f"ollama container: {name} ({status})")
    print(f"created from:    {created_from(info)}")

    if not has_nvidia_reservation(info):
        print(
            "\nFAIL: no nvidia device reservation - the GPU overlay was NOT in effect\n"
            "when this container was created; ollama runs CPU-only (ticket 0017).\n"
            "Fix (stop, then start with the overlay):"
        )
        for command in FIX_COMMANDS:
            print(f"  {command}")
        return 1
    print("ok: nvidia device reservation present")

    if status != "running":
        print("NOTE: container is not running - skipping the compute-line check.")
        print("RESULT: reservation OK, runtime unknown (start the stack to check the log).")
        return 1

    line, found = inference_line(running=True)
    if not found:
        print(
            "UNKNOWN: no `inference compute` line in the logs yet after "
            f"{LOG_WAIT_SECONDS:.0f}s: ollama may still be discovering GPUs; retry shortly."
        )
        return 1

    verdict = classify(line)
    print(f"compute line:    {line}")
    if verdict == "GPU":
        print("RESULT: GPU CONFIRMED.")
        return 0
    print(f"RESULT: {verdict} - ollama is NOT using the GPU despite the reservation.")
    print("Check driver/runtime health (nvidia-smi, docker info runtimes); if broken, the")
    print("reservation can fail container creation - stop and start with the overlay:")
    for command in FIX_COMMANDS:
        print(f"  {command}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
