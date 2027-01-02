"""Code scanning uploads must close a suppressed result and the old Semgrep category."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CodeScanningUploadTest(unittest.TestCase):
    def test_codeql_filters_before_upload(self) -> None:
        text = (ROOT / "codeql" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("upload: never", text)
        self.assertIn("filter_results.sh", text)
        self.assertIn("upload-sarif@", text)
        self.assertNotIn("upload: always", text)

    def test_codeql_upload_is_a_switch(self) -> None:
        text = (ROOT / "codeql" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("  upload:\n", text)
        self.assertIn('default: "true"', text)
        steps = text.split("\n    - name: ")
        uploads = [step for step in steps if "upload-sarif@" in step]
        self.assertEqual(len(uploads), 2)
        for step in uploads:
            self.assertIn("inputs.upload == 'true'", step)
        reports = [step for step in steps if "report_sarif.py" in step]
        self.assertEqual(len(reports), 1)
        self.assertIn("inputs.upload == 'false'", reports[0])
        checks = [
            step for step in steps if step.startswith("Require a known upload value")
        ]
        self.assertEqual(len(checks), 1)

    def test_semgrep_keeps_the_previous_category(self) -> None:
        text = (ROOT / "semgrep" / "action.yml").read_text(encoding="utf-8")
        self.assertIn('category: ".github/workflows/security.yml:semgrep"', text)
        self.assertEqual(text.count("upload-sarif@"), 2)

    def test_codeql_database_upload_follows_the_switch(self) -> None:
        text = (ROOT / "codeql" / "action.yml").read_text(encoding="utf-8")
        steps = [
            step
            for step in text.split("\n    - name: ")
            if "codeql-action/analyze@" in step
        ]
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertIn("upload-database: ${{ inputs.upload }}", step)

    def test_semgrep_fails_on_findings_only_when_asked(self) -> None:
        text = (ROOT / "semgrep" / "action.yml").read_text(encoding="utf-8")
        block = text.split("  fail-on-findings:\n", 1)[1].split("  category:", 1)[0]
        self.assertIn('default: "false"', block)
        reports = [
            step for step in text.split("\n    - name: ") if "report_sarif.py" in step
        ]
        self.assertEqual(len(reports), 1)
        self.assertIn("inputs.fail-on-findings == 'true'", reports[0])
        self.assertLess(text.index("upload-sarif@"), text.index("report_sarif.py"))

    def test_security_template_lets_a_product_turn_uploads_off(self) -> None:
        spec = importlib.util.spec_from_file_location(
            "check_workflows", ROOT / "workflow-conformance" / "check_workflows.py"
        )
        assert spec is not None and spec.loader is not None
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        template = (ROOT / "templates" / "workflows" / "security.yml").read_text(
            encoding="utf-8"
        )
        empty = "          # template:set\n          # template:end\n"
        off = '          upload: "false"\n'
        gate = '          fail-on-findings: "true"\n'
        product = template.replace("example-field: example-value", "product-field: product-value")
        for anchor, body in (
            ("          config-file: backend/infrastructure/.checkov.yaml\n", off),
            (
                "          exclude-rules: yaml.github-actions.security."
                "gha-curl-pipe-shell.gha-curl-pipe-shell\n",
                off + gate,
            ),
        ):
            self.assertIn(anchor + empty, template)
            product = product.replace(
                anchor + empty,
                f"{anchor}          # template:set\n{body}          # template:end\n",
            )
        found = checker.compare_template("security.yml", template, product)
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
