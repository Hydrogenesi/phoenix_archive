# GOVERNANCE MERGE GATE

A merge into `main` is approved only when every control passes. The decision is a pure
function of `governance/policy.json`, three run documents and the files in the run directory.

## FLOW
Defined in `.github/workflows/governance-gate.yml`.

1. `schema-tests`, `evaluator-tests` and `integration-suite` (a matrix on py3.11 and py3.12) run with read-only tokens.
2. `prepare` runs this commit's code to build `validation_summary.json` and `status_checks.json`, archive the
   environment and seal `manifest.json` in `reports/runs/<run-id>/`. It has no OIDC token.
3. `sign` holds the OIDC token, so it checks out nothing and runs no repository code. It downloads the
   manifest and signs it with the pinned cosign (keyless). It runs only for same-repo events.
4. `gate` is the required check. On pull requests it takes the evaluator, schemas, policy and locked
   dependencies from the **base commit**, so a PR cannot weaken the gate that judges it. Only while the base
   branch has no gate yet (this bootstrap PR) does it fall back to the PR's own copy, with a warning. It writes
   `provenance_status.json`, evaluates the run, rebuilds the dashboard (pulling earlier `main` results for
   history) and fails unless the decision is APPROVED.

**Branch protection:** make **gate** a required status check on `main`. The gate only judges what it runs,
so also require any other workflow's checks you rely on (for example Integration Validation) once they pass.

---

## CONTRACTS
`schemas/`, JSON Schema 2020-12, `additionalProperties: false` everywhere.

| Schema | Purpose |
|---|---|
| governance_policy | thresholds, required checks, required artifacts |
| provenance_status | run id, commit, workflow URL, manifest hash, signature, history, env archive |
| validation_summary | test counts, P0 counts, warnings, coverage |
| status_checks | per-check PASS/FAIL/SKIPPED with optional matrix legs |
| merge_gate_result | decision, per-control status, reason codes |

Shared rules: `governance_version` must be `"1.0"`; timestamps are RFC 3339 UTC ending in `Z` and
must be real dates; commit SHAs are 40 lowercase hex; workflow URLs are
`https://github.com/<owner>/<repo>/actions/runs/<id>`; artifact paths are relative POSIX paths with no
`.`/`..` segments, no backslashes or drive letters, and must sit inside the run directory.
An APPROVED result must have zero reasons and every control PASS; BLOCKED must have at least one reason.

---

## CONTROLS AND REASON CODES
| Control | Codes |
|---|---|
| schema | SCHEMA_POLICY_INVALID, SCHEMA_PROVENANCE_INVALID, SCHEMA_SUMMARY_INVALID, SCHEMA_STATUS_CHECKS_INVALID, SCHEMA_MERGE_GATE_INVALID |
| contract | GOVERNANCE_VERSION_MISSING, GOVERNANCE_VERSION_INVALID, GOVERNANCE_VERSION_MISMATCH |
| metadata | RUN_ID_MISSING, RUN_ID_INVALID, RUN_ID_MISMATCH, RUN_ID_SHA_MISMATCH, COMMIT_SHA_INVALID, COMMIT_SHA_MISMATCH, WORKFLOW_URL_INVALID |
| validation | TESTS_FAILED, COVERAGE_BELOW_THRESHOLD, P0_INCOMPLETE, WARNING_BUDGET_EXCEEDED, COUNTS_INCONSISTENT, COUNTS_INVALID, NO_TESTS |
| artifact | MANIFEST_MISSING, MANIFEST_INVALID, SHA_MISMATCH, ARTIFACTS_UNVERIFIED |
| provenance | SIGNATURE_MISSING, SIGNATURE_INVALID, HISTORY_INVALID, ENVIRONMENT_ARCHIVE_MISSING |
| status_checks | REQUIRED_CHECK_MISSING, REQUIRED_CHECK_FAILED, REQUIRED_CHECK_SKIPPED, MATRIX_AGGREGATE_FAIL, CHECK_FAILED, DUPLICATE_CHECK |
| paths | PATH_OUTSIDE_RUN_DIR, PATH_TRAVERSAL, PATH_ABSOLUTE, PATH_INVALID, RUN_DIR_INVALID |

---

## EVALUATOR TEST MATRIX
EV-001 to EV-030 are implemented one-to-one in `tests/governance/test_evaluator_matrix.py`
(`test_ev0NN_*`), each starting from a real sealed run directory, plus extra cases for symlink escape,
commit mismatch, missing files and policy-driven thresholds.

---

## RUN LOCALLY
```sh
pip install --only-binary :all: --require-hashes -r requirements-governance.txt
python -m pytest tests/governance --cov=scripts --cov-config=.coveragerc-governance
```

---

## KNOWN LIMITS
- Fork PRs get no OIDC token, so they cannot be signed and are BLOCKED while `require_signature` is true.
- P0 tests are identified by classname (`--p0-pattern`, default the governance suite).
- Third-party actions are pinned to full commit SHAs (tag in a trailing comment).
- Dependencies are hash-locked in `requirements-governance.txt` (edit `requirements-governance.in`, then re-run pip-compile as noted at its top).
- Dashboard history comes from the last 30 unexpired `governance-run-*` artifacts of `main` (kept 90 days).
- Run ids are unique per commit, attempt and UTC second; the run directory refuses reuse, so a collision fails loudly instead of overwriting.

---

**Version**: 1.0.0
**Status**: EXPERIMENTAL
**Lineage**: ROOT::GEN-1
**Sovereignty**: EMERGING
