"""Deploy templates take the role name from an empty set block."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates" / "workflows"
ROLE_FILES = (
    "cdk-diff.yml",
    "deploy-admin-web.yml",
    "deploy-backend.yml",
    "deploy-public-www.yml",
)
_PATH = ROOT / "workflow-conformance" / "check_workflows.py"
_SPEC = importlib.util.spec_from_file_location("check_workflows", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
checker = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(checker)

_EMPTY_ROLE = (
    "  DEPLOY_ROLE_FALLBACK: GitHubActionsRole\n  # template:set\n  # template:end\n"
)
_OWN_ROLE = (
    "  DEPLOY_ROLE_FALLBACK: GitHubActionsRole\n"
    "  # template:set\n"
    "  DEPLOY_ROLE_NAME: RunCxoGitHubActionsRole\n"
    "  # template:end\n"
)


def _refuse(diff_role: str, deploy_role: str, fallback: str) -> int:
    script = """
deploy_role="${DEPLOY_ROLE_NAME:-${DEPLOY_ROLE_FALLBACK:-GitHubActionsRole}}"
if [ -z "${DIFF_ROLE_NAME}" ]; then
  exit 0
fi
if [ "${DIFF_ROLE_NAME}" = "GitHubActionsRole" ] || [ "${DIFF_ROLE_NAME}" = "${deploy_role}" ]; then
  echo "::error::AWS_DIFF_ROLE_NAME must name a read-only role. A pull request does not assume ${deploy_role}."
  exit 1
fi
"""
    env = os.environ.copy()
    env["DIFF_ROLE_NAME"] = diff_role
    env["DEPLOY_ROLE_NAME"] = deploy_role
    env["DEPLOY_ROLE_FALLBACK"] = fallback
    completed = subprocess.run(
        ["bash", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode


def _product_with_own_role(template: str) -> str:
    """Fill the empty role block and diverge every other set block."""
    if _EMPTY_ROLE not in template:
        raise AssertionError("template is missing the empty deploy-role block")
    product = template.replace(_EMPTY_ROLE, _OWN_ROLE, 1)
    lines = product.splitlines()
    out: list[str] = []
    index = 0
    role_seen = False
    while index < len(lines):
        if lines[index].strip() != "# template:set":
            out.append(lines[index])
            index += 1
            continue
        block = [lines[index]]
        index += 1
        while index < len(lines) and lines[index].strip() != "# template:end":
            block.append(lines[index])
            index += 1
        block.append(lines[index])
        index += 1
        body = "\n".join(block[1:-1]).strip()
        if body == "DEPLOY_ROLE_NAME: RunCxoGitHubActionsRole":
            role_seen = True
            out.extend(block)
            continue
        indent = block[0][: len(block[0]) - len(block[0].lstrip())]
        out.extend(
            [
                block[0],
                f"{indent}product-field: product-value",
                block[-1],
            ]
        )
    if not role_seen:
        raise AssertionError("product role block was not preserved")
    return "\n".join(out) + "\n"


class DeployRoleTemplateTest(unittest.TestCase):
    def test_templates_default_the_role_without_a_sample_name(self) -> None:
        for name in ROLE_FILES:
            text = (TEMPLATES / name).read_text(encoding="utf-8")
            self.assertNotIn("ExampleDeployRole", text, name)
            self.assertIn(_EMPTY_ROLE, text, name)
            self.assertIn(
                "role-name: ${{ env.DEPLOY_ROLE_NAME || env.DEPLOY_ROLE_FALLBACK }}",
                text,
                name,
            )

    def test_a_product_may_set_its_own_role_inside_the_block(self) -> None:
        for name in ROLE_FILES:
            template = (TEMPLATES / name).read_text(encoding="utf-8")
            product = _product_with_own_role(template)
            found = checker.compare_template(name, template, product)
            self.assertEqual(found, [], name)

    def test_a_quoted_expression_inside_a_value_is_allowed(self) -> None:
        template = "# template:set\n# template:end\n"
        product = (
            "# template:set\n"
            "CDK_STACKS: ${{ github.event.inputs.cdk_stacks || 'staging' }}\n"
            "# template:end\n"
        )
        self.assertEqual(
            checker.compare_template("deploy-backend.yml", template, product), []
        )
        quoted = "# template:set\nCDK_STACKS: 'staging'\n# template:end\n"
        found = checker.compare_template("deploy-backend.yml", template, quoted)
        self.assertTrue(any("cannot contain" in item for item in found), found)

    def test_deploy_backend_asks_for_a_production_confirmation(self) -> None:
        text = (TEMPLATES / "deploy-backend.yml").read_text(encoding="utf-8")
        self.assertIn("deploy_confirm:", text)
        self.assertIn("Type prod when deploying a production stack", text)

    def test_a_pull_request_cannot_assume_the_deploy_role(self) -> None:
        script = (TEMPLATES / "cdk-diff.yml").read_text(encoding="utf-8")
        self.assertIn('[ "${DIFF_ROLE_NAME}" = "GitHubActionsRole" ]', script)
        self.assertIn('[ "${DIFF_ROLE_NAME}" = "${deploy_role}" ]', script)
        self.assertEqual(_refuse("", "RunCxoGitHubActionsRole", "GitHubActionsRole"), 0)
        self.assertEqual(
            _refuse("ReadOnlyDiffRole", "RunCxoGitHubActionsRole", "GitHubActionsRole"),
            0,
        )
        self.assertEqual(_refuse("GitHubActionsRole", "", "GitHubActionsRole"), 1)
        self.assertEqual(
            _refuse(
                "RunCxoGitHubActionsRole",
                "RunCxoGitHubActionsRole",
                "GitHubActionsRole",
            ),
            1,
        )


if __name__ == "__main__":
    unittest.main()
