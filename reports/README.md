# REPORTS

CI writes one immutable directory per gate run: `reports/runs/<run-id>/`, where
run-id = `<UTC YYYYMMDDTHHMMSSZ>-<7-char commit>-<attempt>`. Contents:

| File | Written by |
|---|---|
| validation_summary.json | build_validation_summary.py |
| status_checks.json | collect_status_checks.py |
| environment.tar.gz | gate job (python, pip freeze, runner info) |
| manifest.json | seal_run.py seal (SHA-256 of every file above; files made read-only) |
| manifest.json.sigstore | cosign sign-blob (keyless) |
| provenance_status.json | seal_run.py provenance |
| merge_gate_result.json | evaluate_merge_gate.py (the decision) |

`reports/dashboard/` is rebuilt from `merge_gate_result.json` files only.
Both folders are CI output and are git-ignored; they are kept as workflow artifacts (90 days).

---

**Version**: 1.0.0
**Status**: EXPERIMENTAL
**Lineage**: ROOT::GEN-1
**Sovereignty**: EMERGING
