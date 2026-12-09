"""Test helpers for governance schemas and fixtures."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from governance_schemas import SCHEMA_NAMES, is_valid, load_schema, schema_errors, validator  # noqa: E402,F401

FIXTURES = Path(__file__).resolve().parent / "fixtures"
VALID = FIXTURES / "valid"
INVALID = FIXTURES / "invalid"


def load_fixture(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def invalid_cases():
    """Yield (case_id, schema_name, document) for every invalid fixture.

    Each file in fixtures/invalid/ is {"schema": ..., "description": ..., "document": {...}}.
    """
    for path in sorted(INVALID.glob("*.json")):
        data = load_fixture(path)
        yield path.stem, data["schema"], data["document"]
