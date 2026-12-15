"""npm audit retries a killed process and still fails a finding at once."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "npm-audit" / "run.sh"

_CLEAN = 'echo "found 0 vulnerabilities"\nexit 0\n'
_FINDING = 'echo "Severity: high"\necho "1 high severity vulnerability"\nexit 1\n'
_KILLED = "exit 135\n"
_KILLED_THEN_CLEAN = """\
if [ "$count" -eq 1 ]; then
  exit 135
fi
echo "found 0 vulnerabilities"
exit 0
"""
_UNAVAILABLE_THEN_CLEAN = """\
if [ "$count" -eq 1 ]; then
  echo "503 Service Unavailable"
  exit 1
fi
echo "found 0 vulnerabilities"
exit 0
"""


class NpmAuditRetryTest(unittest.TestCase):
    def test_a_clean_audit_runs_once(self) -> None:
        result, count, _env = self._run(_CLEAN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(count, 1)
        self.assertIn("found 0 vulnerabilities", result.stdout)

    def test_a_severity_finding_is_not_retried(self) -> None:
        result, count, _env = self._run(_FINDING)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(count, 1)
        self.assertNotIn("retrying", result.stdout)

    def test_a_killed_audit_is_retried(self) -> None:
        result, count, env = self._run(_KILLED_THEN_CLEAN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(count, 2)
        self.assertIn("retrying in 8s", result.stdout)
        self.assertEqual(env, "0")

    def test_four_kills_fail(self) -> None:
        result, count, _env = self._run(_KILLED)
        self.assertEqual(result.returncode, 135, result.stdout)
        self.assertEqual(count, 4)

    def test_a_registry_503_is_retried(self) -> None:
        result, count, _env = self._run(_UNAVAILABLE_THEN_CLEAN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(count, 2)

    def _run(self, body: str) -> tuple[subprocess.CompletedProcess[str], int, str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            app = root / "app"
            app.mkdir()
            (app / "package.json").write_text("{}\n", encoding="utf-8")
            bin_dir = root / "bin"
            bin_dir.mkdir()
            count_file = root / "count"
            env_file = root / "env"
            npm = bin_dir / "npm"
            script = "\n".join(
                [
                    "#!/bin/bash",
                    "count=0",
                    f'if [ -f "{count_file}" ]; then',
                    f'  count="$(cat "{count_file}")"',
                    "fi",
                    "count=$((count + 1))",
                    f'printf "%s" "$count" > "{count_file}"',
                    f'printf "%s" "$UV_USE_IO_URING" > "{env_file}"',
                    body.rstrip(),
                    "",
                ]
            )
            npm.write_text(script, encoding="utf-8")
            npm.chmod(npm.stat().st_mode | stat.S_IEXEC)
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
            env["NPM_AUDIT_DIRECTORIES"] = "app"
            env["NPM_AUDIT_SLEEP"] = "true"
            result = subprocess.run(
                ["bash", str(SCRIPT)],
                cwd=root,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            count = int(count_file.read_text(encoding="utf-8"))
            recorded = env_file.read_text(encoding="utf-8")
            return result, count, recorded


if __name__ == "__main__":
    unittest.main()
