"""Immutable run directories, artifact paths and SHA-256 manifests (Phase 4).

Contract
- Every run writes under reports/runs/<run-id>/ and never rewrites a file there.
- run-id = <UTC YYYYMMDDTHHMMSSZ>-<7-char sha>-<attempt>.
- Artifact paths are repo-root-relative POSIX paths that must live inside the run directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

RUNS_ROOT = PurePosixPath("reports/runs")
RUN_ID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{7}-\d{1,6}$", re.ASCII)
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
MANIFEST_NAME = "manifest.json"
GOVERNANCE_VERSION = "1.0"


class PathViolation(ValueError):
    """Raised when an artifact path is absolute, traverses, or escapes the run directory."""

    def __init__(self, code: str, message: str):
        """Keep a machine-readable reason code alongside the message."""
        super().__init__(message)
        self.code = code


def generate_run_id(commit_sha: str, attempt: int = 1, now: datetime | None = None) -> str:
    if not SHA_RE.match(commit_sha or ""):
        raise ValueError("commit_sha must be a 40-char lowercase hex SHA")
    if not isinstance(attempt, int) or not 1 <= attempt <= 999999:
        raise ValueError("attempt must be an integer between 1 and 999999")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return f"{now:%Y%m%dT%H%M%SZ}-{commit_sha[:7]}-{attempt}"


def run_dir_for(run_id: str) -> PurePosixPath:
    if not RUN_ID_RE.match(run_id or ""):
        raise ValueError(f"invalid run id {run_id!r}")
    return RUNS_ROOT / run_id


def classify_path(path: object, run_dir: str) -> str | None:
    """Return a violation code for an artifact path, or None if it is acceptable."""
    if not isinstance(path, str) or not path:
        return "PATH_INVALID"
    if "\\" in path or "\x00" in path:
        return "PATH_INVALID"
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path) or path.startswith("~"):
        return "PATH_ABSOLUTE"
    parts = path.split("/")
    if any(p in ("..", ".") for p in parts) or "" in parts:
        return "PATH_TRAVERSAL"
    prefix = str(run_dir).rstrip("/") + "/"
    if not path.startswith(prefix):
        return "PATH_OUTSIDE_RUN_DIR"
    return None


def resolve_artifact(root: Path, path: str, run_dir: str) -> Path:
    """Resolve an artifact path to a real file location, refusing anything outside the run dir."""
    code = classify_path(path, run_dir)
    if code:
        raise PathViolation(code, f"{code}: {path!r}")
    real_run = (root / run_dir).resolve()
    expected = Path(os.path.realpath(root)) / run_dir
    if real_run != expected:  # reports/, reports/runs or the run dir itself is a symlink
        raise PathViolation("PATH_OUTSIDE_RUN_DIR", f"PATH_OUTSIDE_RUN_DIR: run dir {run_dir!r} resolves to {real_run}")
    target = (root / path).resolve()
    if real_run != target and real_run not in target.parents:  # catches symlink escapes
        raise PathViolation("PATH_OUTSIDE_RUN_DIR", f"PATH_OUTSIDE_RUN_DIR: {path!r} resolves outside run dir")
    return target


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_run_dir(root: Path, run_id: str) -> PurePosixPath:
    """Create reports/runs/<run-id>/. Fails if it already exists (runs are immutable)."""
    rel = run_dir_for(run_id)
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    real_root = Path(os.path.realpath(root))
    if Path(os.path.realpath(root / rel.parent)) != real_root / rel.parent:
        raise PathViolation("PATH_OUTSIDE_RUN_DIR", f"PATH_OUTSIDE_RUN_DIR: {rel.parent} is a symlink out of the checkout")
    os.mkdir(root / rel)  # FileExistsError if reused
    return rel


def write_artifact(root: Path, run_dir: str, name: str, data: bytes | str | dict) -> str:
    """Write a new artifact under the run dir; never overwrites. Returns its repo-relative path."""
    rel = f"{str(run_dir).rstrip('/')}/{name}"
    target = resolve_artifact(root, rel, str(run_dir))
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, dict):
        data = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if isinstance(data, str):
        data = data.encode("utf-8")
    with open(target, "xb") as fh:
        fh.write(data)
    return rel


def build_manifest(root: Path, run_dir: str, run_id: str, paths: list[str]) -> dict:
    entries = []
    for p in sorted(set(paths)):
        entries.append({"path": p, "sha256": sha256_file(resolve_artifact(root, p, run_dir))})
    return {"governance_version": GOVERNANCE_VERSION, "run_id": run_id, "artifacts": entries}


def seal_run(root: Path, run_dir: str, run_id: str, paths: list[str]) -> tuple[str, str]:
    """Write manifest.json, make every listed file and the manifest read-only.

    Returns (manifest_path, manifest_sha256).
    """
    manifest = build_manifest(root, run_dir, run_id, paths)
    mpath = write_artifact(root, run_dir, MANIFEST_NAME, manifest)
    for p in [*paths, mpath]:
        f = root / p
        f.chmod(f.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return mpath, sha256_file(root / mpath)


def verify_manifest(root: Path, run_dir: str, manifest_path: str, expected_sha256: str | None,
                    required: list[str]) -> list[tuple[str, str]]:
    """Return (code, message) problems. Codes: MANIFEST_MISSING, MANIFEST_INVALID, SHA_MISMATCH."""
    problems: list[tuple[str, str]] = []
    try:
        mfile = resolve_artifact(root, manifest_path, run_dir)
    except PathViolation as exc:
        return [(exc.code, str(exc))]
    if not mfile.is_file():
        return [("MANIFEST_MISSING", f"manifest not found at {manifest_path}")]
    if expected_sha256 and sha256_file(mfile) != expected_sha256:
        problems.append(("MANIFEST_INVALID", "manifest hash does not match provenance record"))
    try:
        manifest = json.loads(mfile.read_text(encoding="utf-8"))
        entries = manifest["artifacts"]
        listed = {e["path"]: e["sha256"] for e in entries}
    except (ValueError, KeyError, TypeError) as exc:
        return problems + [("MANIFEST_INVALID", f"manifest unreadable: {exc}")]
    missing = [r for r in required if f"{str(run_dir).rstrip('/')}/{r}" not in listed]
    if missing:
        problems.append(("MANIFEST_INVALID", f"required artifacts not in manifest: {', '.join(missing)}"))
    for path, digest in listed.items():
        try:
            target = resolve_artifact(root, path, run_dir)
        except PathViolation as exc:
            problems.append((exc.code, str(exc)))
            continue
        if not target.is_file():
            problems.append(("SHA_MISMATCH", f"artifact missing: {path}"))
        elif sha256_file(target) != digest:
            problems.append(("SHA_MISMATCH", f"sha256 mismatch: {path}"))
    return problems


def confine(path: str | os.PathLike, base: str | os.PathLike | None = None) -> Path:
    """Resolve a CLI-supplied path and refuse it unless it lies inside base (default: cwd).

    Every script that opens a path given on its command line passes it through here, so a
    crafted argument cannot read or write outside the checkout.
    """
    base_real = os.path.realpath(base if base is not None else os.getcwd())
    real = os.path.realpath(os.path.join(base_real, os.fspath(path)))
    if real != base_real and not real.startswith(base_real + os.sep):
        raise PathViolation("PATH_OUTSIDE_ROOT", f"PATH_OUTSIDE_ROOT: {os.fspath(path)!r} is outside {base_real}")
    return Path(real)
