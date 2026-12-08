"""Automated regression eval of POST /api/suggest against the test documents.

Runs from the host against a live backend (default http://localhost:8000):

    python backend/scripts/eval_documents.py [--url http://localhost:8000]

Every document in ``documents/KLE documents/`` is uploaded as-is (multipart,
so the backend's own PDF extraction is part of what is measured). The expected
emne comes from the filename convention ``... Forventet KLE 01.02.03 ...``
(ticket 0014); documents without an expectation are evaluated against the
accept list below. A document passes when the expected emne is among the
suggestion list (the retrieval top-5, ADR-0009). Exit code 0 only when every
document passes.

Note: the two PDFs carry legacy-encoded text (mojibake on extraction). That is
deliberate testdata (ticket 0014) — real municipal documents look like that,
and the eval then also measures how much the semantic path carries when the
keyword path is degraded.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "documents" / "KLE documents"

# Filenames without a "Forventet KLE xx.xx.xx" marker are genuinely ambiguous
# (a strategy document spanning planning, climate and digitalisation) and are
# evaluated against this accept list instead of a single number.
ACCEPT_LISTS: dict[str, list[str]] = {
    "smart city strategi endelig.pdf": [
        "01.02.03",  # Kommuneplanlægning
        "01.00.05",  # Byudvikling
        "01.30.00",  # Klimaindsats og fremme af vedvarende energi
        "85.13.00",  # Grundlaget for digitalisering
    ]
}

EXPECTATION_RE = re.compile(r"Forventet KLE\s*([0-9]{2}\.[0-9]{2}\.[0-9]{2})", re.IGNORECASE)


def expected_numbers(path: Path) -> list[str] | None:
    """The emne(s) this document should hit, from its filename or an accept list."""
    match = EXPECTATION_RE.search(path.name)
    if match:
        return [match.group(1)]
    return ACCEPT_LISTS.get(path.name)


def upload(url: str, path: Path, timeout: float = 900.0) -> dict:
    """POST one file to /api/suggest as multipart and return the JSON payload."""
    boundary = f"----kle-eval-{uuid.uuid4().hex}"
    filename_ascii = path.name.encode("ascii", errors="replace").decode("ascii")
    body = b"".join(
        [
            f"--{boundary}\r\n".encode("utf-8"),
            f'Content-Disposition: form-data; name="file"; filename="{filename_ascii}"\r\n'.encode("utf-8"),
            b"Content-Type: application/octet-stream\r\n\r\n",
            path.read_bytes(),
            f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
    )
    request = urllib.request.Request(
        f"{url.rstrip('/')}/api/suggest",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8000", help="backend base URL")
    args = parser.parse_args()

    if not DOCS_DIR.is_dir():
        print(f"No test-document directory at {DOCS_DIR}", file=sys.stderr)
        return 2

    documents = sorted(p for p in DOCS_DIR.iterdir() if p.is_file() and not p.name.startswith("."))
    if not documents:
        print(f"No documents found in {DOCS_DIR}", file=sys.stderr)
        return 2

    failures = 0
    for path in documents:
        expected = expected_numbers(path)
        if expected is None:
            print(f"SKIP  {path.name} — no expectation in filename or accept list")
            continue

        try:
            payload = upload(args.url, path)
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            print(f"FAIL  {path.name} — backend error: {exc}")
            failures += 1
            continue

        if payload.get("notice"):
            print(f"      ({payload['notice']})")

        suggestions = payload.get("suggestions", [])
        numbers = [item.get("kle_nummer", "") for item in suggestions]
        hit = next(
            (index for index, nr in enumerate(numbers) if nr in expected),
            None,
        )

        top = suggestions[0] if suggestions else {}
        top_desc = f"{top.get('kle_nummer', '—')} {top.get('emne_titel', '')}".strip()
        if hit is not None:
            print(
                f"PASS  {path.name} — {'/'.join(expected)} rangert #{hit + 1} "
                f"(top-1: {top_desc})"
            )
        else:
            print(
                f"FAIL  {path.name} — {'/'.join(expected)} ikke i top-{len(numbers) or '—'} "
                f"(top-1: {top_desc})"
            )
            failures += 1

    print()
    print("Eval fuldført: alle dokumenter ramte deres forventede KLE-nummer."
          if failures == 0
          else f"Eval fuldført: {failures} dokument(er) missede deres forventede KLE-nummer.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
