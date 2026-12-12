"""Customer mail preview: checks, gallery, and the SES request."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mail-preview"))

import checks  # noqa: E402
import gallery  # noqa: E402
import mail_preview  # noqa: E402

FIXTURES = ROOT / "fixtures" / "mail-preview"
SENDERS = {"news@example.com"}
INBOX = "inbox@example.com"
FAIL_RULES = {
    "internal-template": "template is not a customer template",
    "cc-header": "Cc is set",
    "real-recipient": "To is not the placeholder",
    "production-env": "X-LX-Mail is not the catalogue id with env=staging",
    "no-staging-prefix": "subject does not start with [staging] ",
    "unsubscribe-header": "List-Unsubscribe is set",
    "unknown-sender": "From is not a sender",
    "real-address-in-body": "address is not fictional",
    "http-link": "link is not https",
    "presigned-link": "link query is signed",
    "missing-expected-id": "expected-ids: lx.billing.invoice has no preview",
    "unlisted-file": "es.booking.confirmed--en.eml: file is not listed",
    "oversize-html": "HTML part is 100 KB or larger",
}


def _evaluate(directory: Path, **kwargs) -> checks.Result:
    expected = kwargs.get("expected")
    only = kwargs.get("only", [])
    return checks.evaluate(
        directory,
        senders=set(kwargs.get("senders", SENDERS)),
        link_hosts=set(kwargs.get("link_hosts", ())),
        expected_path=expected,
        only=only,
        apply_expected=expected is not None,
        apply_only=bool(only) or kwargs.get("apply_only", False),
    )


def _message(
    *,
    to: str = checks.PLACEHOLDER,
    subject: str = "[staging] Issue 12",
    catalogue_id: str = "lx.newsletter.issue",
    env: str = "staging",
    from_header: str = "News <news@example.com>",
    text: str = "Hello from news@example.com.\nhttps://example.com/issue\n",
    html: str | None = None,
    extra: list[tuple[str, str]] | None = None,
) -> bytes:
    message = EmailMessage()
    message["From"] = from_header
    message["To"] = to
    message["Subject"] = subject
    message["X-LX-Mail"] = f"{catalogue_id}; env={env}"
    for key, value in extra or []:
        message[key] = value
    message.set_content(text)
    if html is not None:
        message.add_alternative(html, subtype="html")
    return bytes(message)


def _row(filename: str = "lx.newsletter.issue--en.eml", **overrides) -> dict:
    row = {
        "file": filename,
        "catalogue_id": "lx.newsletter.issue",
        "variant": "en",
        "locale": "en",
        "template": "newsletter",
        "production_subject": "Issue 12",
    }
    row.update(overrides)
    return row


def _write_case(directory: Path, payload: bytes, row: dict | None = None) -> None:
    chosen = row or _row()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / chosen["file"]).write_bytes(payload)
    manifest = {"version": 1, "product": "Example", "messages": [chosen]}
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )


def _completed(stdout: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr="")


class CheckTest(unittest.TestCase):
    def test_pass_fixture_matches_every_rule(self) -> None:
        result = _evaluate(FIXTURES / "pass", expected=FIXTURES / "pass" / "expected-ids.txt")
        self.assertEqual(result.findings, [])
        self.assertEqual(result.warnings, [])
        self.assertEqual(len(result.selected), 2)

    def test_each_fail_fixture_names_its_rule(self) -> None:
        for name, needle in FAIL_RULES.items():
            with self.subTest(name=name):
                expected = None
                if name == "missing-expected-id":
                    expected = FIXTURES / "fail" / name / "expected-ids.txt"
                result = _evaluate(FIXTURES / "fail" / name, expected=expected)
                self.assertTrue(
                    any(needle in finding for finding in result.findings),
                    result.findings,
                )
                self.assertFalse(
                    any("example-mail" in finding or INBOX in finding for finding in result.findings)
                )

    def test_bcc_subject_length_text_part_and_alt(self) -> None:
        html_only = EmailMessage()
        html_only["From"] = "News <news@example.com>"
        html_only["To"] = checks.PLACEHOLDER
        html_only["Subject"] = "[staging] Issue 12"
        html_only["X-LX-Mail"] = "lx.newsletter.issue; env=staging"
        html_only.set_content("<html><body><p>Hello</p></body></html>", subtype="html")
        cases = (
            (_message(extra=[("Bcc", "other@example.com")]), "Bcc is set"),
            (
                _message(subject="[staging] " + ("x" * 120)),
                "subject is longer than 120 characters",
            ),
            (bytes(html_only), "text part is missing"),
            (
                _message(html='<html><body><img src="https://example.com/a.png"></body></html>'),
                "image has no alt",
            ),
        )
        for payload, needle in cases:
            with self.subTest(needle=needle):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    _write_case(root, payload)
                    result = _evaluate(root)
                self.assertTrue(
                    any(needle in finding for finding in result.findings),
                    result.findings,
                )

    def test_size_limits(self) -> None:
        self.assertEqual(
            checks.size_findings([("one.eml", checks.FILE_LIMIT + 1)]),
            ["one.eml: file is larger than 10 MB"],
        )
        self.assertEqual(
            checks.size_findings(
                [
                    ("one.eml", 9 * 1024 * 1024),
                    ("two.eml", 9 * 1024 * 1024),
                    ("three.eml", 9 * 1024 * 1024),
                ]
            ),
            ["manifest.json: files are larger than 25 MB"],
        )
        self.assertEqual(checks.size_findings([("one.eml", checks.FILE_LIMIT)]), [])

    def test_only_must_name_an_id_that_exists(self) -> None:
        result = _evaluate(FIXTURES / "pass", only=["lx.missing"])
        self.assertIn("only: lx.missing has no preview", result.findings)

    def test_pending_warns_and_does_not_fail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = (FIXTURES / "pass" / "lx.newsletter.issue--en.eml").read_bytes()
            # A one-message manifest, plus a pending id.
            row = _row()
            _write_case(root, payload, row)
            expected = root / "ids.txt"
            expected.write_text(
                "lx.newsletter.issue\npending std.auth.sign-in\n",
                encoding="utf-8",
            )
            result = _evaluate(root, expected=expected)
        self.assertEqual(result.findings, [])
        self.assertEqual(result.warnings, ["std.auth.sign-in is pending"])

    def test_a_link_host_outside_the_list_fails(self) -> None:
        payload = _message(
            html='<html><body><a href="https://files.preview-mail.com/a">A</a></body></html>'
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_case(root, payload)
            refused = _evaluate(root)
            allowed = _evaluate(root, link_hosts={"files.preview-mail.com"})
        self.assertTrue(
            any("link host is not allowed" in finding for finding in refused.findings),
            refused.findings,
        )
        self.assertEqual(allowed.findings, [])


class GalleryTest(unittest.TestCase):
    def test_gallery_rewrites_cid_and_escapes(self) -> None:
        message = EmailMessage()
        message["From"] = "News <news@example.com>"
        message["To"] = checks.PLACEHOLDER
        message["Subject"] = "[staging] Issue 12"
        message["X-LX-Mail"] = "lx.newsletter.issue; env=staging"
        message.set_content("Hello\n")
        message.add_alternative(
            '<html><body><script>alert(1)</script><img src="cid:logo" alt="mark"></body></html>',
            subtype="html",
        )
        image = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        html_part = message.get_body(preferencelist=("html",))
        assert html_part is not None
        html_part.add_related(image, maintype="image", subtype="png", cid="<logo>")
        message.add_attachment(
            b"note",
            maintype="application",
            subtype="octet-stream",
            filename="note.txt",
        )
        row = _row(production_subject="<script>alert(1)</script>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.html"
            gallery.write_gallery(path, [(row, message)])
            page = path.read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("data:image/png;base64,", page)
        self.assertNotIn("cid:logo", page)
        self.assertIn('sandbox', page)
        self.assertIn("Light", page)
        self.assertIn("Dark", page)
        self.assertIn("note.txt", page)
        self.assertIn("News", page)
        self.assertIn("news@example.com", page)
        self.assertIn("lx.newsletter.issue", page)


class SendTest(unittest.TestCase):
    def _env(self, directory: Path, runner: Path, output: Path, summary: Path) -> dict[str, str]:
        return {
            "MAIL_PREVIEW_MODE": "send",
            "MAIL_PREVIEW_DIRECTORY": str(directory),
            "MAIL_PREVIEW_SENDERS": "news@example.com",
            "MAIL_PREVIEW_TO": INBOX,
            "MAIL_PREVIEW_REGION": "ap-east-1",
            "MAIL_PREVIEW_INTERVAL_MS": "1100",
            "MAIL_PREVIEW_DRY_RUN": "false",
            "MAIL_PREVIEW_CONFIGURATION_SET": "mail-preview",
            "RUNNER_TEMP": str(runner),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
            "PATH": os.environ.get("PATH", ""),
        }

    def _prepare(self, directory: Path) -> None:
        shutil_copy = FIXTURES / "pass"
        for name in (
            "lx.newsletter.issue--en.eml",
            "es.booking.confirmed--en.eml",
            "manifest.json",
        ):
            (directory / name).write_bytes((shutil_copy / name).read_bytes())

    def _run(self, env: dict[str, str]):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                code = mail_preview.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_request_shape_mask_interval_and_no_address_leak(self) -> None:
        calls: list[list[str]] = []

        def run(argv, **kwargs):
            calls.append(list(argv))
            return _completed('{"MessageId": "msg-1"}\n')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preview = root / "preview"
            preview.mkdir()
            runner = root / "runner"
            runner.mkdir()
            self._prepare(preview)
            output = root / "output.txt"
            summary = root / "summary.md"
            env = self._env(preview, runner, output, summary)
            with mock.patch("ses_send.subprocess.run", side_effect=run):
                with mock.patch("ses_send.time.sleep") as sleep:
                    code, stdout, stderr = self._run(env)
            requests = sorted((runner / "mail-preview-requests").glob("*.json"))
            first = json.loads(requests[0].read_text(encoding="utf-8"))
            raw = base64.b64decode(first["Content"]["Raw"]["Data"])
            summary_text = summary.read_text(encoding="utf-8")
            kept = (preview / "lx.newsletter.issue--en.eml").read_text(encoding="utf-8")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(sleep.call_args_list, [mock.call(1.1)])
        self.assertEqual(len(calls), 2)
        for argv in calls:
            self.assertEqual(argv[:4], ["aws", "sesv2", "send-email", "--cli-input-json"])
            self.assertTrue(argv[4].startswith("file://"))
            self.assertNotIn(INBOX, " ".join(argv))
        self.assertEqual(first["FromEmailAddress"], "news@example.com")
        self.assertEqual(first["Destination"], {"ToAddresses": [INBOX]})
        self.assertEqual(first["ConfigurationSetName"], "mail-preview")
        self.assertEqual(
            first["EmailTags"],
            [
                {"Name": "purpose", "Value": "mail-preview"},
                {"Name": "catalogue", "Value": "lx_newsletter_issue"},
            ],
        )
        self.assertTrue(raw.startswith(b"From:"))
        self.assertEqual(stdout, f"::add-mask::{INBOX}\n")
        self.assertNotIn(INBOX, summary_text)
        self.assertNotIn(INBOX, stderr)
        self.assertIn("msg-1", summary_text)
        self.assertIn("Issue 12", summary_text)
        self.assertNotIn(INBOX, kept)

    def test_a_refusal_keeps_going_and_fails_at_the_end(self) -> None:
        codes = iter((1, 0))

        def run(argv, **kwargs):
            code = next(codes)
            stdout = "" if code else '{"MessageId": "msg-2"}\n'
            return _completed(stdout, code)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preview = root / "preview"
            preview.mkdir()
            runner = root / "runner"
            runner.mkdir()
            self._prepare(preview)
            output = root / "output.txt"
            summary = root / "summary.md"
            env = self._env(preview, runner, output, summary)
            with mock.patch("ses_send.subprocess.run", side_effect=run) as patched:
                with mock.patch("ses_send.time.sleep"):
                    code, stdout, stderr = self._run(env)
            summary_text = summary.read_text(encoding="utf-8")
            outputs = output.read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertEqual(patched.call_count, 2)
        self.assertIn("refused", summary_text)
        self.assertIn("sent", summary_text)
        self.assertIn("failed=1", outputs)
        self.assertNotIn(INBOX, summary_text)
        self.assertNotIn(INBOX, stderr)
        self.assertTrue(stdout.startswith(f"::add-mask::{INBOX}\n"))

    def test_dry_run_writes_requests_and_does_not_call_aws(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preview = root / "preview"
            preview.mkdir()
            runner = root / "runner"
            runner.mkdir()
            self._prepare(preview)
            output = root / "output.txt"
            summary = root / "summary.md"
            env = self._env(preview, runner, output, summary)
            env["MAIL_PREVIEW_DRY_RUN"] = "true"
            env["MAIL_PREVIEW_CONFIGURATION_SET"] = ""
            with mock.patch("ses_send.subprocess.run") as patched:
                with mock.patch("ses_send.time.sleep") as sleep:
                    code, _stdout, stderr = self._run(env)
            body = json.loads(
                next((runner / "mail-preview-requests").glob("*.json")).read_text(
                    encoding="utf-8"
                )
            )
            summary_text = summary.read_text(encoding="utf-8")
        self.assertEqual(code, 0, stderr)
        patched.assert_not_called()
        sleep.assert_not_called()
        self.assertNotIn("ConfigurationSetName", body)
        self.assertIn("dry-run", summary_text)
        self.assertNotIn(INBOX, summary_text)

    def test_render_hides_the_inbox_from_the_export(self) -> None:
        seen: dict = {}

        def run(command, **kwargs):
            seen["command"] = command
            seen["env"] = kwargs["env"]
            seen["cwd"] = kwargs["cwd"]
            return _completed(code=7)

        with tempfile.TemporaryDirectory() as directory:
            env = {
                "MAIL_PREVIEW_MODE": "render",
                "MAIL_PREVIEW_DIRECTORY": directory,
                "MAIL_PREVIEW_EXPORT_COMMAND": "python3 export.py",
                "MAIL_PREVIEW_SENDERS": "news@example.com",
                "MAIL_PREVIEW_TO": INBOX,
                "GITHUB_WORKSPACE": str(ROOT),
            }
            with mock.patch("mail_preview.subprocess.run", side_effect=run):
                with mock.patch.dict(os.environ, env, clear=True):
                    with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                        code = mail_preview.main()
        self.assertEqual(code, 7)
        self.assertEqual(seen["command"], "python3 export.py")
        self.assertEqual(seen["cwd"], str(ROOT))
        self.assertEqual(seen["env"]["MAIL_PREVIEW_OUT"], directory)
        self.assertEqual(seen["env"]["MAIL_PREVIEW_PLACEHOLDER"], checks.PLACEHOLDER)
        self.assertNotIn("MAIL_PREVIEW_TO", seen["env"])
        self.assertNotIn(INBOX, seen["env"].values())


class RenderIntegrationTest(unittest.TestCase):
    def test_pass_fixture_renders_and_dry_run_sends(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preview = root / "mail-preview"
            output = root / "output.txt"
            summary = root / "summary.md"
            render_env = {
                "MAIL_PREVIEW_MODE": "render",
                "MAIL_PREVIEW_DIRECTORY": str(preview),
                "MAIL_PREVIEW_EXPORT_COMMAND": "python3 fixtures/mail-preview/pass/export.py",
                "MAIL_PREVIEW_SENDERS": "news@example.com",
                "MAIL_PREVIEW_EXPECTED_IDS": "fixtures/mail-preview/pass/expected-ids.txt",
                "MAIL_PREVIEW_ONLY": "lx.newsletter.issue",
                "GITHUB_WORKSPACE": str(ROOT),
                "GITHUB_OUTPUT": str(output),
                "PATH": os.environ.get("PATH", ""),
            }
            with mock.patch.dict(os.environ, render_env, clear=True):
                with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                    code = mail_preview.main()
            self.assertEqual(code, 0)
            self.assertTrue((preview / "index.html").is_file())
            self.assertFalse((preview / "es.booking.confirmed--en.eml").exists())
            self.assertTrue((preview / "lx.newsletter.issue--en.eml").is_file())
            page = (preview / "index.html").read_text(encoding="utf-8")
            self.assertIn("lx.newsletter.issue", page)
            self.assertNotIn("es.booking.confirmed", page)
            send_env = {
                "MAIL_PREVIEW_MODE": "send",
                "MAIL_PREVIEW_DIRECTORY": str(preview),
                "MAIL_PREVIEW_SENDERS": "news@example.com",
                "MAIL_PREVIEW_TO": INBOX,
                "MAIL_PREVIEW_REGION": "ap-east-1",
                "MAIL_PREVIEW_DRY_RUN": "true",
                "RUNNER_TEMP": str(root),
                "GITHUB_OUTPUT": str(output),
                "GITHUB_STEP_SUMMARY": str(summary),
                "PATH": os.environ.get("PATH", ""),
            }
            with mock.patch.dict(os.environ, send_env, clear=True):
                with mock.patch("ses_send.subprocess.run") as patched:
                    with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                        code = mail_preview.main()
            self.assertEqual(code, 0)
            patched.assert_not_called()
            self.assertIn("failed=0", output.read_text(encoding="utf-8"))
            self.assertNotIn(INBOX, summary.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
