#!/usr/bin/env python3
"""Hand each preview file to SES v2. The address stays off the command line."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

_COMMAND = ("aws", "sesv2", "send-email", "--cli-input-json")
_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@(?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,}"
)
_AWS_CODE = re.compile(r"\(([A-Za-z][A-Za-z0-9]*)\)")


@dataclass
class Sent:
    catalogue_id: str
    variant: str
    production_subject: str
    message_id: str
    result: str


def build_request(
    *,
    raw: bytes,
    from_address: str,
    to_address: str,
    catalogue_id: str,
    configuration_set: str,
) -> dict:
    body: dict = {
        "FromEmailAddress": from_address,
        "Destination": {"ToAddresses": [to_address]},
        "Content": {"Raw": {"Data": base64.b64encode(raw).decode("ascii")}},
        "EmailTags": [
            {"Name": "purpose", "Value": "mail-preview"},
            {"Name": "catalogue", "Value": catalogue_id.replace(".", "_")},
        ],
    }
    if configuration_set:
        body["ConfigurationSetName"] = configuration_set
    return body


def bare_from(message_from: str) -> str:
    """Return the bare address in ``From``. Display names are dropped."""
    text = message_from.strip()
    if "<" in text and text.endswith(">"):
        return text[text.rfind("<") + 1 : -1].strip()
    return text


def send_all(
    *,
    directory: Path,
    rows: list[dict],
    messages_from: list[str],
    to_address: str,
    region: str,
    configuration_set: str,
    interval_ms: int,
    dry_run: bool,
    runner_temp: Path,
) -> list[Sent]:
    """Write one request per row. Call ``aws`` unless ``dry_run`` is set."""
    folder = runner_temp / "mail-preview-requests"
    folder.mkdir(parents=True, exist_ok=True)
    sent: list[Sent] = []
    for index, (row, from_header) in enumerate(zip(rows, messages_from, strict=True)):
        if index and not dry_run:
            time.sleep(interval_ms / 1000)
        raw = (directory / row["file"]).read_bytes()
        body = build_request(
            raw=raw,
            from_address=bare_from(from_header),
            to_address=to_address,
            catalogue_id=row["catalogue_id"],
            configuration_set=configuration_set,
        )
        path = folder / f"{index:04d}.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        try:
            if dry_run:
                sent.append(_row(row, "", "dry-run"))
                continue
            result = "refused"
            message_id = ""
            completed = subprocess.run(
                [*_COMMAND, f"file://{path}"],
                check=False,
                capture_output=True,
                text=True,
                env=_env(region),
            )
            if completed.returncode == 0:
                result = "sent"
                message_id = _message_id(completed.stdout)
            else:
                reason = _refusal_reason(completed.stderr, completed.stdout, to_address)
                if reason:
                    result = f"refused: {reason}"
            sent.append(_row(row, message_id, result))
        finally:
            path.unlink(missing_ok=True)
    try:
        folder.rmdir()
    except OSError:
        pass
    return sent


def summary(rows: list[Sent]) -> str:
    """Markdown table. It has no address."""
    lines = [
        "| Catalogue | Variant | Subject | Message id | Result |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        cells = (
            row.catalogue_id,
            row.variant,
            row.production_subject,
            row.message_id,
            row.result,
        )
        lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def _row(row: dict, message_id: str, result: str) -> Sent:
    return Sent(
        catalogue_id=row["catalogue_id"],
        variant=row["variant"],
        production_subject=row["production_subject"],
        message_id=message_id,
        result=result,
    )


def _env(region: str) -> dict[str, str]:
    env = os.environ.copy()
    env["AWS_REGION"] = region
    env["AWS_DEFAULT_REGION"] = region
    return env


def _refusal_reason(stderr: str, stdout: str, secret: str) -> str:
    """SES error code, with the test address removed."""
    text = f"{stderr}\n{stdout}"
    if secret:
        text = text.replace(secret, "")
    text = _EMAIL.sub("", text)
    match = _AWS_CODE.search(text)
    if match:
        return match.group(1)
    line = " ".join(text.split())
    return line[:120]


def _message_id(stdout: str) -> str:
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return ""
    value = payload.get("MessageId", "")
    if not isinstance(value, str):
        return ""
    return value


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")
