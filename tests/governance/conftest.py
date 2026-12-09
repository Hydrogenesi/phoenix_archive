"""Builds a real, sealed run directory in tmp_path for evaluator tests."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests import schema_helper  # noqa: F401  (puts scripts/ on sys.path)
from evaluator import Inputs
from run_artifacts import create_run_dir, generate_run_id, seal_run, sha256_file, write_artifact

REPO_ROOT = Path(__file__).resolve().parents[2]
SHA = "4f2a9c1e8b7d6a5f4e3d2c1b0a9f8e7d6c5b4a39"
URL = "https://github.com/Hydrogenesi/phoenix_archive/actions/runs/123456789"
TS = "2026-12-07T08:00:00Z"


class Run:
    def __init__(self, root: Path):
        self.root = root
        self.policy = json.loads((REPO_ROOT / "governance" / "policy.json").read_text())
        self.run_id = generate_run_id(SHA, 1, datetime(2026, 12, 7, 8, 0, 0, tzinfo=timezone.utc))
        self.run_dir = str(create_run_dir(root, self.run_id))
        head = {"governance_version": "1.0", "run_id": self.run_id, "commit_sha": SHA, "generated_at": TS}
        self.summary = {**head, "total_tests": 120, "passed": 120, "failed": 0, "p0_total": 12, "p0_passed": 12,
                        "warnings": 3, "coverage_percent": 91.5}
        self.status = {**head, "checks": [
            {"name": "schema-tests", "status": "PASS"},
            {"name": "evaluator-tests", "status": "PASS"},
            {"name": "integration-suite", "status": "PASS",
             "matrix": [{"key": "py3.11", "status": "PASS"}, {"key": "py3.12", "status": "PASS"}]}]}
        paths = [write_artifact(root, self.run_dir, "validation_summary.json", self.summary),
                 write_artifact(root, self.run_dir, "status_checks.json", self.status),
                 write_artifact(root, self.run_dir, "environment.tar.gz", b"\x1f\x8b fake env archive")]
        mpath, msha = seal_run(root, self.run_dir, self.run_id, paths)
        bundle = write_artifact(root, self.run_dir, "manifest.json.sigstore", b"{}")
        self.provenance = {"governance_version": "1.0", "run_id": self.run_id, "commit_sha": SHA,
                           "workflow_url": URL, "generated_at": TS, "run_dir": self.run_dir,
                           "manifest": {"path": mpath, "sha256": msha},
                           "signature": {"present": True, "valid": True, "method": "cosign-keyless", "bundle_path": bundle},
                           "history_valid": True,
                           "environment_archive": {"path": paths[2], "sha256": sha256_file(root / paths[2])}}

    def file(self, name: str) -> Path:
        return self.root / self.run_dir / name

    def tamper(self, name: str, data: bytes):
        f = self.file(name)
        f.chmod(0o644)
        f.write_bytes(data)

    def inputs(self) -> Inputs:
        return Inputs(policy=copy.deepcopy(self.policy), provenance=copy.deepcopy(self.provenance),
                      summary=copy.deepcopy(self.summary), status=copy.deepcopy(self.status), root=self.root)


@pytest.fixture
def run(tmp_path) -> Run:
    return Run(tmp_path)


@pytest.fixture(autouse=True)
def _cwd_in_tmp(tmp_path, monkeypatch):
    """CLI scripts confine their path arguments to the working directory; run them from tmp_path."""
    monkeypatch.chdir(tmp_path)
