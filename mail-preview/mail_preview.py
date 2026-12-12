#!/usr/bin/env python3
"""Render customer mail previews, or send the rendered files."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import checks
import gallery
import ses_send


def main() -> int:
    to_address = os.environ.get("MAIL_PREVIEW_TO", "")
    if to_address:
        print(f"::add-mask::{to_address}", flush=True)
    mode = os.environ.get("MAIL_PREVIEW_MODE", "").strip()
    if mode not in {"render", "send"}:
        print("mode must be render or send", file=sys.stderr)
        return 1
    directory = _directory()
    senders = _lines(os.environ.get("MAIL_PREVIEW_SENDERS", ""))
    allowed = _lines(os.environ.get("MAIL_PREVIEW_ALLOWED_ADDRESSES", ""))
    link_hosts = _lines(os.environ.get("MAIL_PREVIEW_LINK_HOSTS", ""))
    if mode == "render":
        code = _export(directory)
        if code != 0:
            return code
    elif not directory.is_dir():
        print("directory is missing", file=sys.stderr)
        return 1
    expected = os.environ.get("MAIL_PREVIEW_EXPECTED_IDS", "").strip()
    only = _csv(os.environ.get("MAIL_PREVIEW_ONLY", ""))
    result = checks.evaluate(
        directory,
        senders=set(senders),
        allowed=set(allowed),
        link_hosts=set(link_hosts),
        expected_path=Path(expected) if expected else None,
        only=only,
        apply_expected=mode == "render",
        apply_only=mode == "render",
    )
    for warning in result.warnings:
        print(f"::warning::{_redact(warning, to_address)}")
    for finding in result.findings:
        print(_redact(finding, to_address), file=sys.stderr)
    if result.findings or result.manifest is None:
        _write_outputs(mode, 0, directory, failed=0)
        return 1
    if mode == "render" and only:
        _keep_only(directory, result)
    count = len(result.selected)
    if mode == "render":
        messages = [
            (row, checks.read_message((directory / row["file"]).read_bytes()))
            for row in result.selected
        ]
        gallery_path = directory / "index.html"
        gallery.write_gallery(gallery_path, messages)
        _write_outputs(mode, count, directory, failed=0)
        return 0
    return _send(directory, result, to_address, count)


def _export(directory: Path) -> int:
    command = os.environ.get("MAIL_PREVIEW_EXPORT_COMMAND", "").strip()
    if not command:
        print("export-command is empty", file=sys.stderr)
        return 1
    directory.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("MAIL_PREVIEW_TO", None)
    env["MAIL_PREVIEW_OUT"] = str(directory)
    env["MAIL_PREVIEW_PLACEHOLDER"] = checks.PLACEHOLDER
    workspace = os.environ.get("GITHUB_WORKSPACE", "").strip() or str(Path.cwd())
    completed = subprocess.run(
        command,
        shell=True,
        check=False,
        cwd=workspace,
        env=env,
    )
    if completed.returncode != 0:
        print("export command failed", file=sys.stderr)
        return completed.returncode
    return 0


def _send(directory: Path, result: checks.Result, to_address: str, count: int) -> int:
    if not to_address:
        print("to is empty", file=sys.stderr)
        _write_outputs("send", count, directory, failed=0)
        return 1
    region = os.environ.get("MAIL_PREVIEW_REGION", "").strip()
    if not region:
        print("region is empty", file=sys.stderr)
        _write_outputs("send", count, directory, failed=0)
        return 1
    try:
        interval = int(os.environ.get("MAIL_PREVIEW_INTERVAL_MS", "1100"))
    except ValueError:
        print("interval-ms is not an integer", file=sys.stderr)
        return 1
    if interval < 0:
        print("interval-ms is not an integer", file=sys.stderr)
        return 1
    dry_run = os.environ.get("MAIL_PREVIEW_DRY_RUN", "false").lower() == "true"
    from_headers = []
    for row in result.selected:
        message = checks.read_message((directory / row["file"]).read_bytes())
        from_headers.append(str(message.get("From", "")))
    runner = os.environ.get("RUNNER_TEMP", "").strip() or str(directory)
    sent = ses_send.send_all(
        directory=directory,
        rows=result.selected,
        messages_from=from_headers,
        to_address=to_address,
        region=region,
        configuration_set=os.environ.get("MAIL_PREVIEW_CONFIGURATION_SET", "").strip(),
        interval_ms=interval,
        dry_run=dry_run,
        runner_temp=Path(runner),
    )
    text = ses_send.summary(sent)
    _summary(_redact(text, to_address))
    failed = sum(1 for row in sent if row.result.startswith("refused"))
    _write_outputs("send", count, directory, failed=failed)
    if failed:
        return 1
    return 0


def _keep_only(directory: Path, result: checks.Result) -> None:
    keep = {row["file"] for row in result.selected}
    for path in directory.glob("*.eml"):
        if path.name not in keep:
            path.unlink()
    manifest = dict(result.manifest or {})
    manifest["messages"] = result.selected
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )


def _directory() -> Path:
    raw = os.environ.get("MAIL_PREVIEW_DIRECTORY", "").strip()
    if not raw:
        runner = os.environ.get("RUNNER_TEMP", "").strip() or "."
        raw = str(Path(runner) / "mail-preview")
    path = Path(raw)
    if not path.is_absolute():
        workspace = os.environ.get("GITHUB_WORKSPACE", "").strip() or str(Path.cwd())
        path = Path(workspace) / path
    return path


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _csv(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "***")
    return text


def _write_outputs(mode: str, count: int, directory: Path, *, failed: int) -> None:
    manifest = directory / "manifest.json"
    page = directory / "index.html"
    _output("count", str(count))
    _output("manifest", str(manifest) if manifest.is_file() else "")
    _output("gallery", str(page) if page.is_file() else "")
    if mode == "send":
        _output("failed", str(failed))


def _output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{name}={value}\n")


def _summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


if __name__ == "__main__":
    raise SystemExit(main())
