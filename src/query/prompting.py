"""Delimit untrusted report text before it goes into a prompt."""

from __future__ import annotations

import re

_TAG = re.compile(r"<\s*/?\s*report\b[^>]*>", re.IGNORECASE)


def wrap_report(report_id: str, text: str) -> str:
    """Wrap report text in <report> tags, defusing any report tags inside the text."""
    safe = _TAG.sub(lambda m: m.group(0).replace("<", "[").replace(">", "]"), text)
    return f'<report id="{report_id}">\n{safe}\n</report>'
