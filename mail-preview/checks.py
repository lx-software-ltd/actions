#!/usr/bin/env python3
"""Validate a directory of customer-mail preview files.

A failure names the file and the rule. It does not include an address,
a link, or the test inbox.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

PLACEHOLDER = "preview@example.com"
_ELLIPSIS = "…"
CUSTOMER_TEMPLATES = frozenset({"account", "transactional", "letter", "newsletter"})
HTML_LIMIT = 100 * 1024
FILE_LIMIT = 10 * 1024 * 1024
TOTAL_LIMIT = 25 * 1024 * 1024
SUBJECT_LIMIT = 120
_STAGING_PREFIX = "[staging] "
_ROW_KEYS = (
    "file",
    "catalogue_id",
    "variant",
    "locale",
    "template",
    "production_subject",
)
_ADDRESS = re.compile(
    r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9._%+\-]+@(?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,})"
)
_URL = re.compile(r"https?://[^\s<>\"']+")
_IMG = re.compile(r"(?is)<img\b[^>]*>")
_ALT = re.compile(r"""(?i)\balt\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""")
_REF = re.compile(
    r"""(?i)\b(?:href|src)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))"""
)
_MAIL_HEADER = re.compile(
    r"^\s*(?P<catalogue>\S+)\s*;\s*env=(?P<env>\S+?)"
    r"(?:\s*;\s*id=(?P<msgid>\S+))?\s*$"
)
_MSGID = re.compile(r"^<[^<>\s]+>$")
_ID_HEADERS = frozenset({"message-id", "in-reply-to", "references"})
_RESERVED_HOSTS = frozenset(
    {"example.com", "example.org", "example.net", "example", "test", "invalid"}
)
_RESERVED_SUFFIXES = (
    ".example.com",
    ".example.org",
    ".example.net",
    ".example",
    ".test",
    ".invalid",
)


@dataclass
class Result:
    manifest: dict | None = None
    selected: list[dict] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def read_message(payload: bytes) -> EmailMessage:
    return BytesParser(policy=policy.default).parsebytes(payload)


def size_findings(named_sizes: list[tuple[str, int]]) -> list[str]:
    """Apply the per-file and total size rules. Sizes are bytes."""
    findings: list[str] = []
    total = 0
    for name, size in named_sizes:
        total += size
        if size > FILE_LIMIT:
            findings.append(f"{name}: file is larger than 10 MB")
    if total > TOTAL_LIMIT:
        findings.append("manifest.json: files are larger than 25 MB")
    return findings


def evaluate(
    directory: Path,
    *,
    senders: set[str],
    allowed: set[str],
    link_hosts: set[str],
    expected_path: Path | None,
    only: list[str],
    apply_expected: bool,
    apply_only: bool,
) -> Result:
    """Check ``directory`` and return the rows render or send should keep."""
    result = Result()
    manifest, structural = _load_manifest(directory)
    result.findings.extend(structural)
    if manifest is None:
        return result
    result.manifest = manifest
    rows = manifest["messages"]
    listed = {row["file"] for row in rows}
    present = sorted(path.name for path in directory.glob("*.eml") if path.is_file())
    for name in present:
        if name not in listed:
            result.findings.append(f"{name}: file is not listed")
    sizes: list[tuple[str, int]] = []
    parsed: dict[str, EmailMessage] = {}
    for row in rows:
        path = directory / row["file"]
        if not path.is_file():
            result.findings.append(f"{row['file']}: file is missing")
            continue
        payload = path.read_bytes()
        sizes.append((row["file"], len(payload)))
        try:
            parsed[row["file"]] = read_message(payload)
        except Exception:
            result.findings.append(f"{row['file']}: file does not parse")
    if apply_expected and expected_path is not None:
        result.findings.extend(_expected_findings(expected_path, rows, result.warnings))
    if apply_only and only:
        known = {row["catalogue_id"] for row in rows}
        for catalogue_id in only:
            if catalogue_id not in known:
                result.findings.append(f"only: {catalogue_id} has no preview")
    selected = rows
    if apply_only and only:
        wanted = set(only)
        selected = [row for row in rows if row["catalogue_id"] in wanted]
    result.selected = selected
    selected_names = {row["file"] for row in selected}
    result.findings.extend(
        size_findings([item for item in sizes if item[0] in selected_names])
    )
    allowed_senders = {sender.lower() for sender in senders}
    allowed_addresses = {item.lower() for item in allowed}
    hosts = {host.lower() for host in link_hosts}
    for row in selected:
        message = parsed.get(row["file"])
        if message is None:
            continue
        result.findings.extend(
            _message_findings(row, message, allowed_senders, allowed_addresses, hosts)
        )
    return result


def _load_manifest(directory: Path) -> tuple[dict | None, list[str]]:
    path = directory / "manifest.json"
    if not path.is_file():
        return None, ["manifest.json: file is missing"]
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None, ["manifest.json: does not parse"]
    if not isinstance(payload, dict):
        return None, ["manifest.json: does not parse"]
    version = payload.get("version")
    findings: list[str] = []
    if type(version) is not int or version != 1:
        findings.append("manifest.json: version is not 1")
    product = payload.get("product")
    if not isinstance(product, str) or not product:
        findings.append("manifest.json: product is missing")
    raw_rows = payload.get("messages")
    if not isinstance(raw_rows, list):
        findings.append("manifest.json: messages is missing")
        return None, findings
    rows: list[dict] = []
    for raw in raw_rows:
        row = _row(raw)
        if row is None:
            findings.append("manifest.json: row is incomplete")
            continue
        rows.append(row)
    if findings:
        return None, findings
    payload["messages"] = rows
    return payload, []


def _row(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    row: dict[str, str] = {}
    for key in _ROW_KEYS:
        value = raw.get(key)
        if not isinstance(value, str):
            return None
        row[key] = value
    name = row["file"]
    if not name or Path(name).name != name:
        return None
    return row


def _expected_findings(
    path: Path,
    rows: list[dict],
    warnings: list[str],
) -> list[str]:
    if not path.is_file():
        return [f"{path.name}: file is missing"]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return [f"{path.name}: file is missing"]
    present = {row["catalogue_id"] for row in rows}
    findings: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("pending "):
            catalogue_id = line[len("pending ") :].strip()
            if catalogue_id:
                warnings.append(f"{catalogue_id} is pending")
            continue
        if line not in present:
            findings.append(f"expected-ids: {line} has no preview")
    return findings


def _message_findings(
    row: dict,
    message: EmailMessage,
    senders: set[str],
    allowed: set[str],
    link_hosts: set[str],
) -> list[str]:
    name = row["file"]
    findings: list[str] = []
    if row["template"] not in CUSTOMER_TEMPLATES:
        findings.append(f"{name}: template is not a customer template")
    header = str(message.get("X-LX-Mail", ""))
    match = _MAIL_HEADER.match(header)
    if (
        match is None
        or match.group("catalogue") != row["catalogue_id"]
        or match.group("env") != "staging"
    ):
        findings.append(f"{name}: X-LX-Mail is not the catalogue id with env=staging")
    findings.extend(_message_id_findings(name, message, match))
    if not _to_is_placeholder(message):
        findings.append(f"{name}: To is not the placeholder")
    if "Cc" in message:
        findings.append(f"{name}: Cc is set")
    if "Bcc" in message:
        findings.append(f"{name}: Bcc is set")
    if any(key.lower().startswith("list-unsubscribe") for key in message):
        findings.append(f"{name}: List-Unsubscribe is set")
    subject = str(message.get("Subject", ""))
    if not subject.startswith(_STAGING_PREFIX):
        findings.append(f"{name}: subject does not start with {_STAGING_PREFIX}")
    else:
        if len(subject) > SUBJECT_LIMIT:
            findings.append(f"{name}: subject is longer than 120 characters")
        if subject != _staging_subject(row["production_subject"]):
            findings.append(f"{name}: production subject does not match the message")
    bare = _bare_address(str(message.get("From", "")))
    if bare.lower() not in senders:
        findings.append(f"{name}: From is not a sender")
    bodies = _bodies(message)
    if not any(kind == "text/plain" for kind, _text in bodies):
        findings.append(f"{name}: text part is missing")
    for kind, text in bodies:
        if kind == "text/html" and len(text.encode("utf-8")) >= HTML_LIMIT:
            findings.append(f"{name}: HTML part is 100 KB or larger")
            break
    for kind, text in bodies:
        if kind != "text/html":
            continue
        if any(_ALT.search(tag) is None for tag in _IMG.findall(text)):
            findings.append(f"{name}: image has no alt")
            break
    if _bad_address(message, bodies, senders, allowed):
        findings.append(f"{name}: address is not fictional")
    link_rule = _link_rule(message, bodies, link_hosts, senders, allowed)
    if link_rule:
        findings.append(f"{name}: {link_rule}")
    return findings


def _message_id_findings(
    name: str,
    message: EmailMessage,
    match: re.Match[str] | None,
) -> list[str]:
    """Message ids are not addresses. A present id must look like one."""
    findings: list[str] = []
    for key in ("Message-ID", "In-Reply-To"):
        raw = message.get(key)
        if raw is None:
            continue
        if _MSGID.fullmatch(str(raw).strip()) is None:
            findings.append(f"{name}: {key} is not a message id")
    references = message.get("References")
    if references is not None:
        tokens = str(references).split()
        if not tokens or any(_MSGID.fullmatch(token) is None for token in tokens):
            findings.append(f"{name}: References is not a message id")
    if match is not None and match.group("msgid") is not None:
        if _MSGID.fullmatch(match.group("msgid")) is None:
            findings.append(f"{name}: X-LX-Mail id is not a message id")
    return findings


def _to_is_placeholder(message: EmailMessage) -> bool:
    values = message.get_all("To", [])
    if len(values) != 1:
        return False
    addresses = _addresses(str(values[0]))
    return addresses == [PLACEHOLDER.lower()]


def _staging_subject(production: str) -> str:
    """The subject the kit writes: the prefix, then a clip to 120 characters."""
    staged = _STAGING_PREFIX + production
    if len(staged) <= SUBJECT_LIMIT:
        return staged
    return staged[: SUBJECT_LIMIT - 1] + _ELLIPSIS


def _bare_address(value: str) -> str:
    addresses = _addresses(value)
    if len(addresses) != 1:
        return ""
    return addresses[0]


def _addresses(value: str) -> list[str]:
    return [item.lower() for item in _ADDRESS.findall(value)]


def _bodies(message: EmailMessage) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        if part.get_content_maintype() == "multipart":
            continue
        kind = part.get_content_type()
        if kind not in {"text/plain", "text/html"}:
            continue
        try:
            content = part.get_content()
        except Exception:
            content = ""
        if isinstance(content, bytes):
            content = content.decode("utf-8", "replace")
        found.append((kind, content))
    return found


def _bad_address(
    message: EmailMessage,
    bodies: list[tuple[str, str]],
    senders: set[str],
    allowed: set[str],
) -> bool:
    chunks = _header_chunks(message)
    chunks.extend(text for _kind, text in bodies)
    for chunk in chunks:
        for address in _addresses(chunk):
            if not _address_allowed(address, senders, allowed):
                return True
    return False


def _header_chunks(message: EmailMessage) -> list[str]:
    """Header text that may contain an address.

    Message-ID, In-Reply-To, References, and the id= part of X-LX-Mail
    are message ids. Their domains are not scanned as addresses.
    """
    chunks: list[str] = []
    for key, value in message.items():
        lowered = key.lower()
        if lowered in _ID_HEADERS:
            continue
        text = str(value)
        if lowered == "x-lx-mail":
            text = re.sub(r";\s*id=\S+", "", text)
        chunks.append(text)
    return chunks


def _address_allowed(address: str, senders: set[str], allowed: set[str]) -> bool:
    if address == PLACEHOLDER.lower() or address in senders or address in allowed:
        return True
    domain = address.rsplit("@", 1)[-1].rstrip(".")
    if domain in _RESERVED_HOSTS:
        return True
    return domain.endswith(_RESERVED_SUFFIXES)


def _reserved_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    if host in _RESERVED_HOSTS:
        return True
    return host.endswith(_RESERVED_SUFFIXES)


def _link_rule(
    message: EmailMessage,
    bodies: list[tuple[str, str]],
    link_hosts: set[str],
    senders: set[str],
    allowed: set[str],
) -> str:
    values: list[str] = []
    for _key, value in message.items():
        values.extend(_URL.findall(str(value)))
    for _kind, text in bodies:
        values.extend(_URL.findall(text))
        for match in _REF.finditer(text):
            raw = next(group for group in match.groups() if group is not None)
            values.append(raw)
    seen: set[str] = set()
    for raw in values:
        rule = _one_link(raw.strip(), link_hosts, senders, allowed)
        if rule and rule not in seen:
            seen.add(rule)
    if "link is not https" in seen:
        return "link is not https"
    if "mailto is not fictional" in seen:
        return "mailto is not fictional"
    if "link host is not allowed" in seen:
        return "link host is not allowed"
    if "link query is signed" in seen:
        return "link query is signed"
    return ""


def _one_link(
    value: str,
    link_hosts: set[str],
    senders: set[str],
    allowed: set[str],
) -> str:
    trimmed = value.rstrip(".,);]>")
    if not trimmed or trimmed.startswith(("#", "cid:", "data:")):
        return ""
    if trimmed.lower().startswith("mailto:"):
        address = unquote(urlsplit(trimmed).path).strip().lower()
        if not _address_allowed(address, senders, allowed):
            return "mailto is not fictional"
        return ""
    if "://" not in trimmed:
        return ""
    parts = urlsplit(trimmed)
    if parts.scheme != "https":
        return "link is not https"
    host = (parts.hostname or "").lower()
    if not _reserved_host(host) and host not in link_hosts:
        return "link host is not allowed"
    if "X-Amz-" in parts.query or "Signature=" in parts.query:
        return "link query is signed"
    return ""
