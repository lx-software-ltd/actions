"""With upload off, the CodeQL report lists remaining results and fails on any."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "codeql" / "report_results.py"


def _result(rule: str, uri: str, line: int) -> dict:
    return {
        "ruleId": rule,
        "message": {"text": f"{rule} message\nsecond line"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": line},
                }
            }
        ],
    }


def _report(results: list[dict] | None) -> tuple[subprocess.CompletedProcess[str], str]:
    with tempfile.TemporaryDirectory() as tmp:
        sarif_dir = Path(tmp) / "sarif"
        if results is not None:
            sarif_dir.mkdir()
            payload = {"version": "2.1.0", "runs": [{"results": results}]}
            (sarif_dir / "python.sarif").write_text(
                json.dumps(payload), encoding="utf-8"
            )
        summary = Path(tmp) / "summary.md"
        env = os.environ.copy()
        env.update({"SARIF_DIR": str(sarif_dir), "GITHUB_STEP_SUMMARY": str(summary)})
        completed = subprocess.run(
            [sys.executable, str(SCRIPT)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        text = summary.read_text(encoding="utf-8") if summary.exists() else ""
        return completed, text


class CodeqlReportTest(unittest.TestCase):
    def test_no_results_passes(self) -> None:
        completed, summary = _report([])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("0 CodeQL results", summary)

    def test_results_fail_and_are_listed(self) -> None:
        completed, summary = _report(
            [
                _result("py/sql-injection", "app/db.py", 12),
                _result("js/xss", "web/a.ts", 3),
            ]
        )
        self.assertEqual(completed.returncode, 1)
        for text in (completed.stdout, summary):
            self.assertIn("py/sql-injection", text)
            self.assertIn("app/db.py:12", text)
            self.assertIn("web/a.ts:3", text)
        self.assertNotIn("second line", summary)
        self.assertIn("2 CodeQL results", summary)

    def test_missing_directory_fails(self) -> None:
        completed, _summary = _report(None)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("SARIF", completed.stderr)


if __name__ == "__main__":
    unittest.main()
