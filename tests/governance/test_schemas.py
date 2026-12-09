import copy
import json

import pytest

from tests.schema_helper import (INVALID, REPO_ROOT, SCHEMA_NAMES, VALID, invalid_cases, is_valid, load_fixture,
                                 load_schema, schema_errors, validator)

VALID_MAP = {
    "provenance_v1_0_valid": "provenance_status",
    "validation_summary_valid": "validation_summary",
    "status_checks_valid": "status_checks",
    "merge_gate_result_valid": "merge_gate_result",
}


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_compiles(name):
    validator(name)  # raises SchemaError if malformed


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_is_closed(name):
    s = load_schema(name)
    assert s["additionalProperties"] is False
    assert "governance_version" in s["required"]


def test_every_valid_fixture_is_mapped():
    assert {p.stem for p in VALID.glob("*.json")} == set(VALID_MAP)


@pytest.mark.parametrize("fixture,schema", sorted(VALID_MAP.items()))
def test_valid_fixture_passes(fixture, schema):
    assert schema_errors(schema, load_fixture(VALID / f"{fixture}.json")) == []


CASES = list(invalid_cases())


@pytest.mark.parametrize("case_id,schema,doc", CASES, ids=[c[0] for c in CASES])
def test_invalid_fixture_rejected(case_id, schema, doc):
    assert schema_errors(schema, doc), f"{case_id} should be rejected by {schema}"


def test_invalid_fixture_count():
    assert len(CASES) >= 40


def test_repo_policy_is_valid():
    policy = json.loads((REPO_ROOT / "governance" / "policy.json").read_text())
    assert schema_errors("governance_policy", policy) == []


def _prov():
    return load_fixture(VALID / "provenance_v1_0_valid.json")


@pytest.mark.parametrize("ts,ok", [
    ("2026-12-07T08:00:00Z", True),
    ("2026-12-07T08:00:00.5Z", True),
    ("2026-12-07T08:00:00.123456Z", True),
    ("2024-02-29T00:00:00Z", True),
    ("2026-02-29T00:00:00Z", False),
    ("2026-12-07 08:00:00Z", False),
    ("2026-12-07T08:00Z", False),
    ("2026-12-07T08:00:60Z", False),
    ("2026-13-07T08:00:00Z", False),
    ("2026-12-07T08:00:00z", False),
    ("", False),
])
def test_timestamps(ts, ok):
    d = _prov()
    d["generated_at"] = ts
    assert is_valid("provenance_status", d) is ok


@pytest.mark.parametrize("schema", ["provenance_status", "validation_summary", "status_checks", "merge_gate_result"])
@pytest.mark.parametrize("version,ok", [("1.0", True), ("1.1", False), ("0.9", False), ("", False), (None, False)])
def test_governance_version(schema, version, ok):
    fixture = {v: k for k, v in VALID_MAP.items()}[schema]
    d = load_fixture(VALID / f"{fixture}.json")
    d["governance_version"] = version
    assert is_valid(schema, d) is ok


@pytest.mark.parametrize("path,ok", [
    ("reports/runs/20261207T080000Z-4f2a9c1-1/manifest.json", True),
    ("reports/runs/x/a.b-c_d", True),
    ("../manifest.json", False),
    ("reports/runs/x/../../secrets", False),
    ("reports/runs/x/..", False),
    ("./reports/runs/x", False),
    ("/reports/runs/x", False),
    ("//server/share", False),
    ("C:/x", False),
    ("reports\\runs\\x", False),
    ("reports/runs/x/", False),
    ("reports/runs/x/a b", False),
    ("reports/runs/x/%2e%2e/y", False),
    ("", False),
])
def test_paths(path, ok):
    d = _prov()
    d["manifest"]["path"] = path
    assert is_valid("provenance_status", d) is ok


@pytest.mark.parametrize("schema", SCHEMA_NAMES)
def test_every_required_field_is_enforced(schema):
    fixture = {v: k for k, v in VALID_MAP.items()}.get(schema)
    if fixture:
        base = load_fixture(VALID / f"{fixture}.json")
    else:
        base = json.loads((REPO_ROOT / "governance" / "policy.json").read_text())
    for field in load_schema(schema)["required"]:
        d = copy.deepcopy(base)
        del d[field]
        assert not is_valid(schema, d), f"{schema} accepted a document without {field}"
