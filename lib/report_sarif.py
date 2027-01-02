#!/usr/bin/env python3
"""List SARIF results left after the suppression filter, and fail on any.

Used when the caller gates on findings without an upload. The message's
first line is shown, not the matched source. ``SARIF_DIR`` reads every
``*.sarif`` in a directory. ``SARIF_FILE`` reads one file.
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


def _rows(paths: list[Path]) -> list[tuple[str, str, str]]:
    rows = []
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        for run in payload.get("runs") or []:
            for result in run.get("results") or []:
                rule = result.get("ruleId") or "?"
                text = ((result.get("message") or {}).get("text") or "").splitlines()
                rows.append((rule, _location(result), text[0] if text else ""))
    return rows


def main() -> int:
    tool = os.environ.get("SARIF_TOOL", "CodeQL")
    note = os.environ.get("SARIF_NOTE", "Upload is off.")
    single = os.environ.get("SARIF_FILE", "")
    if single:
        if not Path(single).is_file():
            print(f"{tool.lower()}: SARIF file is missing", file=sys.stderr)
            return 1
        paths = [Path(single)]
    else:
        directory = Path(os.environ.get("SARIF_DIR", ""))
        if not str(directory) or not directory.is_dir():
            print(f"{tool.lower()}: SARIF directory is missing", file=sys.stderr)
            return 1
        paths = sorted(directory.glob("*.sarif"))
    rows = _rows(paths)
    lines = [f"{len(rows)} {tool} results after suppressions. {note}"]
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
