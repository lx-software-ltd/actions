#!/usr/bin/env python3
"""Write an HTML gallery from preview ``.eml`` files."""

from __future__ import annotations

import base64
import html
import re
from email.message import EmailMessage
from pathlib import Path

_CID_SRC = re.compile(r"""(?i)(\bsrc\s*=\s*)(["'])cid:([^"']+)\2""")
_CID_URL = re.compile(r"(?i)url\(\s*cid:([^)]+?)\s*\)")
_HTML_TAG = re.compile(r"(?i)<html\b[^>]*>")
_CLASS_ATTR = re.compile(r"""(?i)\bclass\s*=\s*(["'])(.*?)\1""")


def write_gallery(path: Path, entries: list[tuple[dict, EmailMessage]]) -> None:
    """Write ``path``. ``cid:`` images become ``data:`` URIs. Text is escaped."""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>Mail preview</title>",
        "<style>",
        "body{font:16px/1.4 sans-serif;margin:1.5rem}",
        "iframe{width:100%;height:420px;border:1px solid #ccc}",
        ".piece iframe.dark{display:none}",
        '.piece:has(input[value="dark"]:checked) iframe.light{display:none}',
        '.piece:has(input[value="dark"]:checked) iframe.dark{display:block}',
        "pre{white-space:pre-wrap}",
        "</style>",
        "</head>",
        "<body>",
        "<h1>Mail preview</h1>",
    ]
    for index, (row, message) in enumerate(entries):
        parts.append(_article(index, row, message))
    parts.append("</body></html>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def _article(index: int, row: dict, message: EmailMessage) -> str:
    name, address = _from_parts(message)
    html_body = _html_body(message)
    rewritten = _rewrite_cid(html_body, message)
    light = html.escape(rewritten, quote=True)
    dark = html.escape(_with_lx_dark(rewritten), quote=True)
    text = html.escape(_text_body(message))
    attachments = _attachments(message)
    items = "".join(
        f"<li>{html.escape(filename)} ({size} bytes)</li>"
        for filename, size in attachments
    )
    if not items:
        items = "<li>None</li>"
    return "\n".join(
        [
            '<article class="piece">',
            f"<h2>{html.escape(row['catalogue_id'])}</h2>",
            "<dl>",
            f"<dt>Variant</dt><dd>{html.escape(row['variant'])}</dd>",
            f"<dt>Locale</dt><dd>{html.escape(row['locale'])}</dd>",
            f"<dt>Template</dt><dd>{html.escape(row['template'])}</dd>",
            f"<dt>From</dt><dd>{html.escape(name)} &lt;{html.escape(address)}&gt;</dd>",
            f"<dt>Subject</dt><dd>{html.escape(row['production_subject'])}</dd>",
            "</dl>",
            '<div class="mode">',
            f'<label><input type="radio" name="mode-{index}" value="light" checked> Light</label>',
            f'<label><input type="radio" name="mode-{index}" value="dark"> Dark</label>',
            "</div>",
            f'<iframe class="light" sandbox style="color-scheme:light" srcdoc="{light}"></iframe>',
            f'<iframe class="dark" sandbox style="color-scheme:dark" srcdoc="{dark}"></iframe>',
            "<h3>Text</h3>",
            f"<pre>{text}</pre>",
            "<h3>Attachments</h3>",
            f"<ul>{items}</ul>",
            "</article>",
        ]
    )


def _with_lx_dark(document: str) -> str:
    """Add the kit's dark class on the html element. Leave the doctype first."""
    match = _HTML_TAG.search(document)
    if match is None:
        return document
    tag = match.group(0)
    class_match = _CLASS_ATTR.search(tag)
    if class_match:
        classes = class_match.group(2).split()
        if "lx-dark" not in classes:
            classes.append("lx-dark")
        quote = class_match.group(1)
        replacement = f"class={quote}{' '.join(classes)}{quote}"
        tag = tag[: class_match.start()] + replacement + tag[class_match.end() :]
    else:
        tag = tag[:-1] + ' class="lx-dark">'
    return document[: match.start()] + tag + document[match.end() :]


def _from_parts(message: EmailMessage) -> tuple[str, str]:
    raw = str(message.get("From", ""))
    match = re.search(r"^(.*?)<([^>]+)>$", raw.strip())
    if match:
        return match.group(1).strip().strip('"'), match.group(2).strip()
    return "", raw.strip()


def _html_body(message: EmailMessage) -> str:
    for part in _parts(message):
        if part.get_content_type() == "text/html":
            return _content(part)
    return ""


def _text_body(message: EmailMessage) -> str:
    chunks = [
        _content(part)
        for part in _parts(message)
        if part.get_content_type() == "text/plain"
    ]
    return "\n".join(chunks)


def _parts(message: EmailMessage) -> list[EmailMessage]:
    if message.is_multipart():
        return [
            part
            for part in message.walk()
            if part.get_content_maintype() != "multipart"
        ]
    return [message]


def _content(part: EmailMessage) -> str:
    try:
        content = part.get_content()
    except Exception:
        return ""
    if isinstance(content, bytes):
        return content.decode("utf-8", "replace")
    return content


def _rewrite_cid(body: str, message: EmailMessage) -> str:
    mapping = _cid_map(message)

    def src(match: re.Match[str]) -> str:
        data = mapping.get(match.group(3))
        if data is None:
            return match.group(0)
        return f"{match.group(1)}{match.group(2)}{data}{match.group(2)}"

    def url(match: re.Match[str]) -> str:
        data = mapping.get(match.group(1).strip())
        if data is None:
            return match.group(0)
        return f"url({data})"

    return _CID_URL.sub(url, _CID_SRC.sub(src, body))


def _cid_map(message: EmailMessage) -> dict[str, str]:
    found: dict[str, str] = {}
    for part in _parts(message):
        raw = part.get("Content-ID")
        if not raw:
            continue
        cid = str(raw).strip().lstrip("<").rstrip(">")
        payload = part.get_payload(decode=True) or b""
        encoded = base64.b64encode(payload).decode("ascii")
        found[cid] = f"data:{part.get_content_type()};base64,{encoded}"
    return found


def _attachments(message: EmailMessage) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    for part in _parts(message):
        kind = part.get_content_type()
        disposition = (part.get_content_disposition() or "").lower()
        if kind in {"text/plain", "text/html"} and disposition != "attachment":
            continue
        filename = part.get_filename() or "attachment"
        payload = part.get_payload(decode=True) or b""
        found.append((filename, len(payload)))
    return found
