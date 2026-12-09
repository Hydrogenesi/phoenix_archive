"""Create reports/runs/<run-id>/, copy run inputs in, seal a SHA-256 manifest, write provenance.

Steps (each is a subcommand so CI can sign between them):
  init       print a new run id and create its directory
  seal       copy artifacts into the run dir and write manifest.json (read-only afterwards)
  provenance write provenance_status.json once signing and history checks are done
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_artifacts as ra  # noqa: E402
from governance_schemas import schema_errors  # noqa: E402


def cmd_init(a) -> int:
    rid = ra.generate_run_id(a.commit_sha, a.attempt)
    print(ra.create_run_dir(ra.confine(a.root), rid).name)
    return 0


def cmd_seal(a) -> int:
    root = ra.confine(a.root)
    run_dir = str(ra.run_dir_for(a.run_id))
    paths = []
    for src in a.artifact:
        src_path = ra.confine(src, root)
        rel = f"{run_dir}/{src_path.name}"
        target = ra.resolve_artifact(root, rel, run_dir)
        with open(src_path, "rb") as s, open(target, "xb") as d:
            shutil.copyfileobj(s, d)
        paths.append(rel)
    mpath, msha = ra.seal_run(root, run_dir, a.run_id, paths)
    print(json.dumps({"manifest": mpath, "sha256": msha}))
    return 0


def cmd_provenance(a) -> int:
    root = ra.confine(a.root)
    run_dir = str(ra.run_dir_for(a.run_id))
    mpath = f"{run_dir}/{ra.MANIFEST_NAME}"
    env = None
    if a.environment_archive:
        env_path = f"{run_dir}/{a.environment_archive}"
        f = ra.resolve_artifact(root, env_path, run_dir)
        if f.is_file():
            env = {"path": env_path, "sha256": ra.sha256_file(f)}
    sig = {"present": bool(a.signature_bundle), "valid": a.signature_valid == "true",
           "method": a.signature_method if a.signature_bundle else "none"}
    if a.signature_bundle:
        sig["bundle_path"] = f"{run_dir}/{a.signature_bundle}"
    doc = {"governance_version": "1.0", "run_id": a.run_id, "commit_sha": a.commit_sha,
           "workflow_url": a.workflow_url,
           "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "run_dir": run_dir, "manifest": {"path": mpath, "sha256": ra.sha256_file(root / mpath)},
           "signature": sig, "history_valid": a.history_valid == "true", "environment_archive": env}
    errs = schema_errors("provenance_status", doc)
    if errs:
        print("provenance_status.json failed its schema (written anyway so the gate records why):\n  "
              + "\n  ".join(errs), file=sys.stderr)
    ra.write_artifact(root, run_dir, "provenance_status.json", doc)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--commit-sha", required=True)
    i.add_argument("--attempt", type=int, default=1)
    s = sub.add_parser("seal")
    s.add_argument("--run-id", required=True)
    s.add_argument("--artifact", action="append", default=[])
    p = sub.add_parser("provenance")
    p.add_argument("--run-id", required=True)
    p.add_argument("--commit-sha", required=True)
    p.add_argument("--workflow-url", required=True)
    p.add_argument("--signature-bundle", default="")
    p.add_argument("--signature-method", default="cosign-keyless")
    p.add_argument("--signature-valid", choices=["true", "false"], default="false")
    p.add_argument("--history-valid", choices=["true", "false"], default="false")
    p.add_argument("--environment-archive", default="environment.tar.gz")
    a = ap.parse_args(argv)
    return {"init": cmd_init, "seal": cmd_seal, "provenance": cmd_provenance}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
