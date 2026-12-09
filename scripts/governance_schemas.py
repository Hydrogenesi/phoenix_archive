"""Schema loading and strict validation shared by the evaluator, scripts and tests."""
from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
SCHEMA_NAMES = (
    "governance_policy",
    "provenance_status",
    "validation_summary",
    "status_checks",
    "merge_gate_result",
)

_format_checker = FormatChecker()


@_format_checker.checks("date-time", raises=ValueError)
def _strict_datetime(value: object) -> bool:
    if not isinstance(value, str):
        return True
    if not value.endswith("Z"):
        raise ValueError("timestamp must be UTC and end in Z")
    datetime.fromisoformat(value[:-1] + "+00:00")  # rejects impossible dates such as 2026-02-30
    return True


@_format_checker.checks("uri", raises=ValueError)
def _strict_uri(value: object) -> bool:
    if not isinstance(value, str):
        return True
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc or any(c.isspace() for c in value):
        raise ValueError("URI must be an absolute https URL without whitespace")
    return True


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict:
    if name not in SCHEMA_NAMES:
        raise KeyError(f"unknown schema {name!r}")
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def validator(name: str) -> Draft202012Validator:
    schema = load_schema(name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=_format_checker)


def schema_errors(name: str, document: object) -> list[str]:
    """Return human-readable errors, empty when the document is valid."""
    errs = sorted(validator(name).iter_errors(document), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errs]


def is_valid(name: str, document: object) -> bool:
    return not schema_errors(name, document)
