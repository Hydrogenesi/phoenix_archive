"""Policy-driven merge gate evaluator (Phase 3).

The decision is a pure function of: the governance policy, the three run documents
(provenance_status, validation_summary, status_checks) and the files in the run directory.
APPROVED only when every control passes; any finding blocks.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from governance_schemas import schema_errors
from run_artifacts import GOVERNANCE_VERSION, RUN_ID_RE, SHA_RE, classify_path, resolve_artifact, PathViolation, verify_manifest
from validate_summary_counts import count_problems

CONTROLS = ("schema", "contract", "metadata", "validation", "artifact", "provenance", "status_checks", "paths")
SUPPORTED_VERSIONS = {GOVERNANCE_VERSION}
WORKFLOW_URL_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/\d+(/attempts/\d+)?$", re.ASCII)
ZERO_SHA = "0" * 40
_PLACEHOLDER_SHA256 = "0" * 64


@dataclass
class Inputs:
    policy: object
    provenance: object
    summary: object
    status: object
    root: Path = field(default_factory=Path.cwd)


class _Findings:
    def __init__(self):
        """Start with no findings."""
        self.items: list[dict] = []

    def add(self, control: str, code: str, message: str):
        """Record one finding once; duplicates are dropped."""
        item = {"code": code, "control": control, "message": message[:1024]}
        if item not in self.items:
            self.items.append(item)


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def _check_schemas(inp: Inputs, f: _Findings):
    for name, doc, code in (("governance_policy", inp.policy, "SCHEMA_POLICY_INVALID"),
                            ("provenance_status", inp.provenance, "SCHEMA_PROVENANCE_INVALID"),
                            ("validation_summary", inp.summary, "SCHEMA_SUMMARY_INVALID"),
                            ("status_checks", inp.status, "SCHEMA_STATUS_CHECKS_INVALID")):
        if doc is None:
            f.add("schema", code, f"{name} document missing")
            continue
        errs = schema_errors(name, doc)
        if errs:
            f.add("schema", code, f"{name}: " + "; ".join(errs[:5]))


def _check_contract(inp: Inputs, f: _Findings):
    for label, doc in (("policy", inp.policy), ("provenance", inp.provenance),
                       ("validation_summary", inp.summary), ("status_checks", inp.status)):
        if doc is None:
            continue
        d = _d(doc)
        if "governance_version" not in d:
            f.add("contract", "GOVERNANCE_VERSION_MISSING", f"{label}: governance_version missing")
        elif not isinstance(d["governance_version"], str) or d["governance_version"] not in SUPPORTED_VERSIONS:
            f.add("contract", "GOVERNANCE_VERSION_INVALID",
                  f"{label}: governance_version {d['governance_version']!r} not in {sorted(SUPPORTED_VERSIONS)}")
    versions = {v for x in (inp.policy, inp.provenance, inp.summary, inp.status) if x is not None
                for v in [_d(x).get("governance_version")] if isinstance(v, str)}
    if len(versions) > 1:
        f.add("contract", "GOVERNANCE_VERSION_MISMATCH", f"documents disagree on governance_version: {sorted(map(str, versions))}")


def _doc_ids(label: str, d: dict, f: _Findings) -> tuple[str | None, str | None]:
    """Validate one document's run_id and commit_sha; return the usable values."""
    rid, sha = d.get("run_id"), d.get("commit_sha")
    good_rid = good_sha = None
    if not rid:
        f.add("metadata", "RUN_ID_MISSING", f"{label}: run_id missing")
    elif not isinstance(rid, str) or not RUN_ID_RE.match(rid):
        f.add("metadata", "RUN_ID_INVALID", f"{label}: run_id {rid!r} invalid")
    else:
        good_rid = rid
    if not isinstance(sha, str) or not SHA_RE.match(sha) or sha == ZERO_SHA:
        f.add("metadata", "COMMIT_SHA_INVALID", f"{label}: commit_sha {sha!r} invalid")
    else:
        good_sha = sha
    return good_rid, good_sha


def _check_metadata(inp: Inputs, f: _Findings):
    docs = {"provenance": _d(inp.provenance), "validation_summary": _d(inp.summary), "status_checks": _d(inp.status)}
    pairs = [_doc_ids(label, d, f) for label, d in docs.items()]
    run_ids = {r for r, _ in pairs if r}
    shas = {s for _, s in pairs if s}
    if len(run_ids) > 1:
        f.add("metadata", "RUN_ID_MISMATCH", f"run_id differs across documents: {sorted(run_ids)}")
    if len(shas) > 1:
        f.add("metadata", "COMMIT_SHA_MISMATCH", "commit_sha differs across documents")
    for rid in run_ids:
        for sha in (x for x in shas if rid.split("-")[1] != x[:7]):
            f.add("metadata", "RUN_ID_SHA_MISMATCH", f"run_id {rid} does not embed commit {sha[:7]}")
    url = docs["provenance"].get("workflow_url")
    if not isinstance(url, str) or not WORKFLOW_URL_RE.match(url):
        f.add("metadata", "WORKFLOW_URL_INVALID", f"workflow_url {url!r} invalid")
    run_dir = docs["provenance"].get("run_dir")
    if isinstance(run_dir, str) and run_ids and run_dir.rstrip("/") not in {f"reports/runs/{r}" for r in run_ids}:
        f.add("paths", "RUN_DIR_INVALID", f"run_dir {run_dir!r} is not reports/runs/<run_id>")


def _check_validation(inp: Inputs, f: _Findings):
    if not isinstance(inp.summary, dict):
        f.add("validation", "SUMMARY_MISSING", "validation summary missing")
        return
    # policy thresholds are only trusted once the policy passes its schema (else SCHEMA_POLICY_INVALID blocks)
    policy = inp.policy if isinstance(inp.policy, dict) and not schema_errors("governance_policy", inp.policy) else None
    for code, msg in count_problems(inp.summary, policy):
        f.add("validation", code, msg)


def _artifact_paths(prov: dict) -> list[tuple[str, object]]:
    out = [("manifest.path", _d(prov.get("manifest")).get("path"))]
    env = prov.get("environment_archive")
    if isinstance(env, dict):
        out.append(("environment_archive.path", env.get("path")))
    bundle = _d(prov.get("signature")).get("bundle_path")
    if bundle is not None:
        out.append(("signature.bundle_path", bundle))
    return out


def _check_paths(inp: Inputs, f: _Findings) -> bool:
    prov = _d(inp.provenance)
    run_dir = prov.get("run_dir")
    if not isinstance(run_dir, str) or classify_path(run_dir + "/x", "reports/runs") is not None:
        f.add("paths", "RUN_DIR_INVALID", f"run_dir {run_dir!r} must be reports/runs/<run-id>")
        return False
    ok = True
    for label, p in _artifact_paths(prov):
        code = classify_path(p, run_dir)
        if code:
            f.add("paths", code, f"{label} {p!r}: {code}")
            ok = False
    return ok


def _check_artifacts(inp: Inputs, f: _Findings):
    prov = _d(inp.provenance)
    run_dir = prov["run_dir"]
    man = _d(prov.get("manifest"))
    if not man.get("path"):
        f.add("artifact", "MANIFEST_MISSING", "provenance has no manifest path")
        return
    for code, msg in verify_manifest(inp.root, run_dir, man["path"], man.get("sha256"),
                                     list(_d(inp.policy).get("required_artifacts", []))):
        control = "paths" if code.startswith("PATH_") else "artifact"
        f.add(control, code, msg)


def _signature_findings(inp: Inputs, f: _Findings, paths_ok: bool):
    prov = _d(inp.provenance)
    sig = _d(prov.get("signature"))
    if not sig.get("present") or sig.get("method") in (None, "none"):
        f.add("provenance", "SIGNATURE_MISSING", "run is not signed")
        return
    if sig.get("valid") is not True:
        f.add("provenance", "SIGNATURE_INVALID", "signature verification failed")
        return
    if not sig.get("bundle_path"):
        f.add("provenance", "SIGNATURE_MISSING", "signature claimed valid but no bundle recorded")
        return
    if not paths_ok:
        return
    try:
        if not resolve_artifact(inp.root, sig["bundle_path"], prov["run_dir"]).is_file():
            f.add("provenance", "SIGNATURE_MISSING", f"signature bundle not found: {sig['bundle_path']}")
    except PathViolation as exc:
        f.add("paths", exc.code, str(exc))


def _environment_findings(inp: Inputs, f: _Findings, paths_ok: bool):
    prov = _d(inp.provenance)
    env = prov.get("environment_archive")
    if not isinstance(env, dict):
        f.add("provenance", "ENVIRONMENT_ARCHIVE_MISSING", "environment archive not recorded")
        return
    if not paths_ok:
        return
    try:
        target = resolve_artifact(inp.root, env.get("path", ""), prov["run_dir"])
    except PathViolation as exc:
        f.add("paths", exc.code, str(exc))
        return
    if not target.is_file():
        f.add("provenance", "ENVIRONMENT_ARCHIVE_MISSING", f"environment archive not found: {env.get('path')}")
    elif hashlib.sha256(target.read_bytes()).hexdigest() != env.get("sha256"):
        f.add("artifact", "SHA_MISMATCH", f"sha256 mismatch: {env.get('path')}")


def _check_provenance(inp: Inputs, f: _Findings, paths_ok: bool):
    pol = _d(inp.policy)
    if pol.get("require_signature", True):
        _signature_findings(inp, f, paths_ok)
    if pol.get("require_history_valid", True) and _d(inp.provenance).get("history_valid") is not True:
        f.add("provenance", "HISTORY_INVALID", "history validation failed")
    if pol.get("require_environment_archive", True):
        _environment_findings(inp, f, paths_ok)


def effective_status(check: dict) -> str:
    """A check's status after folding in its matrix legs: any FAIL fails, else any SKIPPED skips."""
    statuses = [check.get("status")] + [_d(m).get("status") for m in check.get("matrix") or []]
    if "FAIL" in statuses or any(s not in ("PASS", "SKIPPED", "FAIL") for s in statuses):
        return "FAIL"
    if "SKIPPED" in statuses:
        return "SKIPPED"
    return "PASS"


def _required_check_findings(name: str, entries: list[dict], skip_ok: bool, f: _Findings):
    if not entries:
        f.add("status_checks", "REQUIRED_CHECK_MISSING", f"required check {name!r} missing")
        return
    if len(entries) > 1:
        f.add("status_checks", "DUPLICATE_CHECK", f"check {name!r} reported {len(entries)} times")
    for c in entries:
        eff = effective_status(c)
        if eff == "FAIL" and c.get("status") == "PASS" and c.get("matrix"):
            f.add("status_checks", "MATRIX_AGGREGATE_FAIL", f"check {name!r} has failing matrix legs")
        elif eff == "FAIL":
            f.add("status_checks", "REQUIRED_CHECK_FAILED", f"required check {name!r} failed")
        elif eff == "SKIPPED" and not skip_ok:
            f.add("status_checks", "REQUIRED_CHECK_SKIPPED", f"required check {name!r} was skipped")


def _check_status(inp: Inputs, f: _Findings):
    pol, st = _d(inp.policy), _d(inp.status)
    checks = [c for c in st.get("checks") or [] if isinstance(c, dict) and isinstance(c.get("name"), str)]
    required = [n for n in pol.get("required_checks") or [] if isinstance(n, str)]
    by_name: dict[str, list[dict]] = {}
    for c in checks:
        by_name.setdefault(c.get("name"), []).append(c)
    for name in required:
        _required_check_findings(name, by_name.get(name, []), pol.get("skipped_counts_as_pass", False), f)
    for c in checks:
        if c.get("name") not in required and effective_status(c) == "FAIL":
            f.add("status_checks", "CHECK_FAILED", f"check {c.get('name')!r} failed")


def policy_sha256(policy: object) -> str:
    if not isinstance(policy, dict):
        return _PLACEHOLDER_SHA256
    return hashlib.sha256(json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def evaluate(inp: Inputs, evaluated_at: str | None = None) -> dict:
    f = _Findings()
    _check_schemas(inp, f)
    _check_contract(inp, f)
    _check_metadata(inp, f)
    _check_validation(inp, f)
    paths_ok = _check_paths(inp, f)
    if paths_ok:
        _check_artifacts(inp, f)
    else:
        f.add("artifact", "ARTIFACTS_UNVERIFIED", "artifact integrity not checked because paths are invalid")
    _check_provenance(inp, f, paths_ok)
    _check_status(inp, f)

    prov, summ = _d(inp.provenance), _d(inp.summary)
    def pick(key, pattern, fallback):
        for d in (prov, summ, _d(inp.status)):
            v = d.get(key)
            if isinstance(v, str) and re.match(pattern, v):
                return v
        return fallback
    result = {
        "governance_version": GOVERNANCE_VERSION,
        "run_id": pick("run_id", RUN_ID_RE.pattern, "00000000T000000Z-0000000-0"),
        "commit_sha": pick("commit_sha", SHA_RE.pattern, ZERO_SHA),
        "workflow_url": prov.get("workflow_url") if isinstance(prov.get("workflow_url"), str)
                        and WORKFLOW_URL_RE.match(prov["workflow_url"]) else "https://github.com/invalid/invalid/actions/runs/0",
        "evaluated_at": evaluated_at or _now(),
        "policy_id": _d(inp.policy).get("policy_id") if isinstance(_d(inp.policy).get("policy_id"), str)
                     and re.match(r"^[a-z0-9][a-z0-9_-]{0,63}$", _d(inp.policy)["policy_id"]) else "invalid",
        "policy_sha256": policy_sha256(inp.policy),
        "decision": "BLOCKED" if f.items else "APPROVED",
        "controls": {c: ("FAIL" if any(i["control"] == c for i in f.items) else "PASS") for c in CONTROLS},
        "reasons": f.items,
    }
    return finalize(result)


def finalize(result: dict) -> dict:
    """Validate the decision against merge_gate_result.schema.json. A malformed result is never APPROVED."""
    errs = schema_errors("merge_gate_result", result)
    if not errs:
        return result
    blocked = dict(result) if isinstance(result, dict) else {}
    blocked["decision"] = "BLOCKED"
    reasons = [r for r in blocked.get("reasons") or [] if isinstance(r, dict)]
    reasons.append({"code": "SCHEMA_MERGE_GATE_INVALID", "control": "schema",
                    "message": "merge gate result failed its schema: " + "; ".join(errs[:5])[:900]})
    blocked["reasons"] = reasons
    controls = blocked.get("controls") if isinstance(blocked.get("controls"), dict) else {}
    blocked["controls"] = {c: controls.get(c, "FAIL") for c in CONTROLS}
    blocked["controls"]["schema"] = "FAIL"
    return blocked
