#!/usr/bin/env python3
"""List CodeQL results left after the suppression filter, and fail on any.

Used when the caller turns the upload off. The message's first line is shown,
not the matched source.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _location(result: dict) -> str:
    for location in result.get("locations") or []:
        physical = location.get("physicalLocation") or {}
        uri = (physical.get("artifactLocation") or {}).get("uri") or "?"
        line = (physical.get("region") or {}).get("startLine")
        return f"{uri}:{line}" if line else uri
    return "?"


def _rows(directory: Path) -> list[tuple[str, str, str]]:
    rows = []
    for path in sorted(directory.glob("*.sarif")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for run in payload.get("runs") or []:
            for result in run.get("results") or []:
                rule = result.get("ruleId") or "?"
                text = ((result.get("message") or {}).get("text") or "").splitlines()
                rows.append((rule, _location(result), text[0] if text else ""))
    return rows


def main() -> int:
    directory = Path(os.environ.get("SARIF_DIR", ""))
    if not str(directory) or not directory.is_dir():
        print("codeql: SARIF directory is missing", file=sys.stderr)
        return 1
    rows = _rows(directory)
    lines = [f"{len(rows)} CodeQL results after suppressions. Upload is off."]
    if rows:
        lines += ["", "| Rule | Location | Message |", "| --- | --- | --- |"]
        lines += [
            f"| `{rule}` | `{where}` | {message} |" for rule, where, message in rows
        ]
    for rule, where, message in rows:
        print(f"::error file={where.rsplit(':', 1)[0]}::{rule} at {where}: {message}")
    print(lines[0])
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    return 1 if rows else 0


if __name__ == "__main__":
    raise SystemExit(main())
