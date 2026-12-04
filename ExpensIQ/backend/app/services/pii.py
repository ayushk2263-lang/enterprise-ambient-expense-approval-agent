"""PII minimization for model calls, persistence and logs.

ExpensIQ sends a free-text expense description to a third-party model. The
description may contain the submitter's email, a phone number, a card number or
an account identifier that the model does not need in order to assess risk.

:func:`minimize_for_model` replaces those spans with typed placeholders *before*
the request leaves the process, and returns the categories it removed so the
decision record can show that redaction happened. It is deliberately
conservative: it over-redacts rather than leaking, and it never mutates the
stored expense description (financial records keep the original text).

:func:`scrub_log_text` applies the same patterns to free-text log fields.
"""

from __future__ import annotations

import re

# Ordered most-specific-first: card numbers before generic digit runs, IBAN
# before phone numbers.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "card",
        re.compile(r"\b(?:\d[ -]?){12,18}\d\b"),
    ),
    (
        "iban",
        re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}\b"),
    ),
    (
        "ssn",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "phone",
        re.compile(
            r"(?<![\w.])(?:\+\d{1,3}[ .-]?)?(?:\(\d{1,4}\)[ .-]?)?"
            r"\d{3}[ .-]\d{3}[ .-]\d{4}(?![\w.])"
        ),
    ),
    (
        "secret",
        re.compile(r"\b(?:sk|pk|rk|ghp|glpat|xox[baprs])[-_][A-Za-z0-9_\-]{10,}\b"),
    ),
    (
        "api_key",
        re.compile(r"\b(?:api[_-]?key|token|password|secret)\s*[:=]\s*\S+", re.IGNORECASE),
    ),
)

PLACEHOLDER = "[REDACTED:{category}]"


def redact_text(value: str | None, *, enabled: bool = True) -> tuple[str | None, list[str]]:
    """Return ``(redacted_text, categories)``.

    ``categories`` is empty when nothing matched or redaction is disabled.
    """
    if value is None or not enabled:
        return value, []

    categories: list[str] = []
    redacted = value
    for category, pattern in _PATTERNS:
        if pattern.search(redacted):
            categories.append(category)
            redacted = pattern.sub(PLACEHOLDER.format(category=category), redacted)
    return redacted, sorted(set(categories))


def minimize_for_model(
    *,
    description: str | None,
    submitter: str | None,
    enabled: bool = True,
) -> tuple[str, str, list[str]]:
    """Minimize the model input.

    The submitter is reduced to initials: the model can still reason about
    "a different employee" without receiving a full name. Returns
    ``(description, submitter_label, categories)``.
    """
    redacted_description, categories = redact_text(description or "", enabled=enabled)
    label = submitter_label(submitter)
    return redacted_description or "", label, categories


def submitter_label(submitter: str | None) -> str:
    """Initials-only label, e.g. ``"Ada Lovelace"`` -> ``"A. L."``."""
    if not submitter:
        return "Employee"
    initials = [
        part[0].upper()
        for part in re.split(r"\s+", submitter.strip())
        if part and part[0].isalpha()
    ]
    if not initials:
        return "Employee"
    return ". ".join(initials[:3]) + "."


def scrub_log_text(value: str, *, enabled: bool = True) -> str:
    if not enabled:
        return value
    scrubbed, _ = redact_text(value, enabled=True)
    return scrubbed or ""


__all__ = [
    "PLACEHOLDER",
    "minimize_for_model",
    "redact_text",
    "scrub_log_text",
    "submitter_label",
]
