#!/usr/bin/env python3
"""Copy the prepared previews into MAIL_PREVIEW_OUT."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    raw = os.environ.get("MAIL_PREVIEW_OUT", "").strip()
    if not raw:
        print("MAIL_PREVIEW_OUT is empty", file=sys.stderr)
        return 1
    destination = Path(raw)
    destination.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent
    for name in (
        "lx.newsletter.issue--en.eml",
        "es.booking.confirmed--en.eml",
        "manifest.json",
    ):
        shutil.copy2(source / name, destination / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
