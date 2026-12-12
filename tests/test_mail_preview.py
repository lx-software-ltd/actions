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
        allowed=set(kwargs.get("allowed", ())),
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
    mail_header: str | None = None,
) -> bytes:
    message = EmailMessage()
    message["From"] = from_header
    message["To"] = to
    message["Subject"] = subject
    message["X-LX-Mail"] = mail_header or f"{catalogue_id}; env={env}"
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


def _completed(
    stdout: str = "",
    code: int = 0,
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=[], returncode=code, stdout=stdout, stderr=stderr
    )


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

    def test_kit_header_message_ids_and_allowed_addresses(self) -> None:
        msgid = "<kit-preview@preview-mail.com>"
        payload = _message(
            mail_header=f"lx.newsletter.issue; env=staging; id={msgid}",
            extra=[
                ("Message-ID", msgid),
                ("In-Reply-To", "<earlier@preview-mail.com>"),
                ("References", "<earlier@preview-mail.com> <older@preview-mail.com>"),
                ("Reply-To", "Support <support@preview-mail.com>"),
            ],
            text="Questions: support@preview-mail.com\nhttps://example.com/issue\n",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_case(root, payload)
            refused = _evaluate(root)
            passed = _evaluate(root, allowed={"support@preview-mail.com"})
            as_from = _message(from_header="Support <support@preview-mail.com>")
            _write_case(root, as_from)
            from_refused = _evaluate(root, allowed={"support@preview-mail.com"})
        self.assertTrue(
            any("address is not fictional" in finding for finding in refused.findings),
            refused.findings,
        )
        self.assertEqual(passed.findings, [], passed.findings)
        self.assertTrue(
            any("From is not a sender" in finding for finding in from_refused.findings),
            from_refused.findings,
        )
        self.assertFalse(
            any("address is not fictional" in finding for finding in from_refused.findings)
        )

    def test_a_message_id_must_look_like_one(self) -> None:
        payload = _message(extra=[("Message-ID", "not-an-id")])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_case(root, payload)
            result = _evaluate(root)
        self.assertTrue(
            any("Message-ID is not a message id" in finding for finding in result.findings),
            result.findings,
        )

    def test_mailto_is_an_address_not_an_https_link(self) -> None:
        fictional = _message(
            html='<html><body><a href="mailto:news@example.com">Write</a></body></html>'
        )
        other = _message(
            html='<html><body><a href="mailto:support@preview-mail.com">Write</a></body></html>'
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_case(root, fictional)
            passed = _evaluate(root)
            _write_case(root, other)
            refused = _evaluate(root)
            allowed = _evaluate(root, allowed={"support@preview-mail.com"})
        self.assertEqual(passed.findings, [], passed.findings)
        self.assertTrue(
            any("mailto is not fictional" in finding for finding in refused.findings),
            refused.findings,
        )
        self.assertFalse(
            any("link is not https" in finding for finding in refused.findings)
        )
        self.assertEqual(allowed.findings, [])

    def test_production_subject_matches_the_message(self) -> None:
        payload = _message(subject="[staging] Issue 12")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_case(root, payload, _row(production_subject="Other subject"))
            result = _evaluate(root)
        self.assertTrue(
            any(
                "production subject does not match the message" in finding
                for finding in result.findings
            ),
            result.findings,
        )

    def test_a_clipped_staging_subject_keeps_the_customer_subject(self) -> None:
        full = "A" * 118
        staged = "[staging] " + ("A" * 109) + "…"
        payload = _message(subject=staged)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_case(root, payload, _row(production_subject=full))
            result = _evaluate(root)
        self.assertEqual(len(staged), 120)
        self.assertEqual(result.findings, [], result.findings)

    def test_a_kit_sample_passes_the_checks(self) -> None:
        """The file is mail_kit.send output, not a hand-written message."""
        directory = FIXTURES / "kit"
        payload = next(directory.glob("*.eml")).read_bytes()
        message = checks.read_message(payload)
        header = str(message["X-LX-Mail"])
        self.assertRegex(header, r"; env=staging; id=<[^<>\s]+>")
        sender = checks._bare_address(str(message.get("From", "")))
        reply = checks._bare_address(str(message.get("Reply-To", "")))
        msgid = str(message["Message-ID"]).strip().strip("<>").lower()
        self.assertNotEqual(sender, reply)
        self.assertFalse(checks._address_allowed(msgid, {sender}, {reply}))
        passed = _evaluate(directory, senders={sender}, allowed={reply})
        refused = _evaluate(directory, senders={sender})
        self.assertEqual(passed.findings, [], passed.findings)
        self.assertTrue(
            any("address is not fictional" in finding for finding in refused.findings),
            refused.findings,
        )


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
        self.assertIn('style="color-scheme:dark"', page)
        self.assertNotIn("html,body{background:#111", page)

    def test_dark_frame_keeps_the_doctype_and_uses_kit_dark_styles(self) -> None:
        document = (
            "<!DOCTYPE html>"
            '<html lang="en"><head><style>'
            "@media (prefers-color-scheme: dark) { .lx-page { background:#121212 } }"
            "html.lx-dark .lx-page { background:#121212 }"
            "</style></head>"
            '<body class="lx-page">Hi</body></html>'
        )
        message = EmailMessage()
        message["From"] = "News <news@example.com>"
        message["To"] = checks.PLACEHOLDER
        message["Subject"] = "[staging] Issue 12"
        message.set_content("Hi\n")
        message.add_alternative(document, subtype="html")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.html"
            gallery.write_gallery(path, [(_row(), message)])
            page = path.read_text(encoding="utf-8")
        light, dark = page.split('class="dark"', 1)
        light = light.split('class="light"', 1)[1]
        self.assertIn("color-scheme:light", light)
        self.assertIn("&lt;html lang=&quot;en&quot;&gt;", light)
        self.assertNotIn("class=&quot;lx-dark&quot;", light)
        self.assertIn("color-scheme:dark", dark)
        srcdoc = dark.split('srcdoc="', 1)[1]
        self.assertTrue(srcdoc.startswith("&lt;!DOCTYPE html&gt;"))
        self.assertIn("&lt;html lang=&quot;en&quot; class=&quot;lx-dark&quot;&gt;", srcdoc)
        self.assertIn("prefers-color-scheme: dark", srcdoc)
        self.assertIn("html.lx-dark", srcdoc)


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

    def _capture_requests(self):
        written: list[str] = []
        original = Path.write_text

        def capture(self, data, *args, **kwargs):
            if self.suffix == ".json":
                written.append(data)
            return original(self, data, *args, **kwargs)

        return written, capture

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
            written, capture = self._capture_requests()
            with mock.patch("ses_send.subprocess.run", side_effect=run):
                with mock.patch("ses_send.time.sleep") as sleep:
                    with mock.patch("ses_send.Path.write_text", capture):
                        code, stdout, stderr = self._run(env)
            first = json.loads(written[0])
            raw = base64.b64decode(first["Content"]["Raw"]["Data"])
            self.assertFalse((runner / "mail-preview-requests").exists())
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
            stderr = ""
            if code:
                stderr = (
                    "An error occurred (AccessDeniedException) when calling "
                    f"the SendEmail operation: User {INBOX} is not authorized"
                )
            return _completed(stdout, code, stderr)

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
            written, capture = self._capture_requests()
            with mock.patch("ses_send.subprocess.run", side_effect=run) as patched:
                with mock.patch("ses_send.time.sleep"):
                    with mock.patch("ses_send.Path.write_text", capture):
                        code, stdout, stderr = self._run(env)
            summary_text = summary.read_text(encoding="utf-8")
            outputs = output.read_text(encoding="utf-8")
            self.assertFalse((runner / "mail-preview-requests").exists())
            self.assertEqual(len(written), 2)
        self.assertEqual(code, 1)
        self.assertEqual(patched.call_count, 2)
        self.assertIn("refused: AccessDeniedException", summary_text)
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
            written, capture = self._capture_requests()
            with mock.patch("ses_send.subprocess.run") as patched:
                with mock.patch("ses_send.time.sleep") as sleep:
                    with mock.patch("ses_send.Path.write_text", capture):
                        code, _stdout, stderr = self._run(env)
            body = json.loads(written[0])
            self.assertFalse((runner / "mail-preview-requests").exists())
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

    def test_send_rejects_a_file_changed_after_render(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preview = root / "preview"
            preview.mkdir()
            self._prepare(preview)
            target = preview / "lx.newsletter.issue--en.eml"
            target.write_bytes(
                target.read_bytes().replace(
                    b"To: preview@example.com",
                    b"To: other@example.com",
                )
            )
            output = root / "output.txt"
            summary = root / "summary.md"
            env = self._env(preview, root / "runner", output, summary)
            with mock.patch("ses_send.subprocess.run") as patched:
                code, _stdout, stderr = self._run(env)
        self.assertEqual(code, 1)
        patched.assert_not_called()
        self.assertIn("To is not the placeholder", stderr)
        self.assertFalse((root / "runner" / "mail-preview-requests").exists())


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
