# MFJG maintenance log

Append-only record of fork maintenance and release-qualification activity.
Registry digests and commit SHAs are portable identities; evidence receipts
and archive hashes live outside the repository per `GOVERNANCE.md`.

## 2026-12-17

- Merged #18 (`ci/mfjg/local-e2e/`): isolated local E2E configuration,
  launcher entry point, and the E2E access runbook for fixture recovery and
  live-provider prerequisites.
- Verified the pinned fresh-install snapshot (`0b12d6757`, then the
  `main` tip) is fetchable from the public fork and archives bit-identically
  via `git get-tar-commit-id`.

## 2026-12-18

- Merged #58/#59 (tooling hardening, workflow triggers, docs),
  #60/#61 (`aws-smithy-json` 0.62.7 patch), #62 (required general-checks
  gate on the default branch), #63 (targeted npm security updates),
  #64 (release version set to `2026.6.0-mfjg.1`), and #65 (zod 4 migration).

## 2026-12-19

- Release `2026.6.0-mfjg.1` qualified and published.
  - Source: `2d02382e` on `refs/heads/mfjg/main` (fmt reflow merged as #67).
  - Version consistency verified across workspace, UI package, and Helm chart.
  - Upstream checks on the exact source: `cargo fmt --check` pass,
    `cargo clippy --all-targets --all-features -- -D warnings` pass,
    `cargo test-unit-fast` 3119 passed / 1 failed / 596 skipped,
    `ci/mfjg` unittest gate 12 passed. The single failure
    (`tensorzero-http tests::test_concurrent_requests_helper`) is a
    pre-existing, machine-specific loopback burst issue observed on older
    revisions as well; it is not a release regression.
  - Synthetic parity gate (`ci/mfjg/qualify-gateway.sh`, unmodified) run
    against both the preserved upstream `2026.6.0` baseline image and the
    rebuilt locked `performance`-profile candidate: 18/18 checks passed on
    both with identical check sequences (8 functions x chat/stream fallbacks
    plus usage, tool call, JSON, and terminal exhaustion).
  - Publish run: `publish-mfjg-gateway.yml` dispatched from `mfjg/main`,
    approved in the protected `mfjg-gateway-release` environment.
    Published `ghcr.io/mfjg-labs/tensorzero-gateway:2026.6.0-mfjg.1`
    at digest `sha256:6456fe2b678c3dc1b980421bc993715d024f6beda2f585e63da0f8d0f6a0579b`
    (provenance mode=max, SBOM, revision label = source SHA).
- Merged #66 (mlflow 3.18.0 bump) into the upstream-tracking `main` branch.
- Repository hygiene: removed merged/superseded branches and stale
  temporary worktrees after verifying each branch's changes were absorbed;
  the base-pins backup branch is retained.

## 2026-12-20

- Release provenance made explicit: annotated tag `2026.6.0-mfjg.1` points at
  the published source `2d02382e6879d1816447da32aa2eb43a1fd81352` on
  `mfjg/main`. `mfjg/release-2026.6.0-mfjg.1` is a protected historical
  candidate snapshot at `debed6f3c` (preserved by the archive tag
  `archive/2026-12-20/mfjg/release-2026.6.0-mfjg.1`); it is not the release
  source and must not be deployed.
- Vendored the archived `tensorzero/durable` crate at commit
  `b5f2664bc12e154a3ed00281c1a14a8c7406eae1` under `crates/vendor/durable/`
  (included in the existing `COPY crates/` container build stages) and switched
  `crates/Cargo.toml` to the path dependency `vendor/durable`, excluded from
  workspace membership to keep the lockfile closure unchanged.
  `ci/check-durable-deps.sh` verifies the vendored copy and rejects git
  references to the archived repository.
- Replaced the archived-repository git dependency in
  `examples/autopilot/benchmarks/config-applier-cli/Cargo.toml` with the
  in-repo `crates/config-applier` path dependency; regenerated both example
  Cargo.locks (`cursor/feedback` and the benchmark CLI) and updated the
  benchmark Docker build context to the repository root so `crates/` is
  available. Also removed the two disabled autopilot workflows that referenced
  the absent `tensorzero/autopilot` repository. `ci/check-durable-deps.sh` now
  scans every Cargo.toml/Cargo.lock for archived `tensorzero` org references.
- Confirmed the 2026-12-19 publish run `50504608486` succeeded for source
  `2d02382e6879d1816447da32aa2eb43a1fd81352`, and created the annotated tag
  `2026.6.0-mfjg.1` plus the GitHub release entry. The protected release
  branch could not be deleted (repository rule `29868657`), so its archive tag
  and warning are recorded above. GHCR package metadata read is blocked for
  the current operator token without `read:packages`; an anonymous registry
  request was refused (401), so the package visibility/pull policy still needs
  authenticated verification.
- Branch-model reconciliation: `main` is 36 commits ahead of `mfjg/main` at
  the upstream baseline `62eb8f63e`; all 36 are fork-authored, 34 are already
  present or superseded on `mfjg/main`, and the one real gap — the `#66`
  mlflow 3.18.0 fixture lock refresh (`fef35ee7c`) — was cherry-picked here.
  Added the archived-upstream sentence to `README.md`. Resetting `main` to the
  upstream mirror requires an owner decision to adjust the default branch
  and/or rulesets `27807161` and `28024338` (no bypass actors); until then
  maintenance lands only on `mfjg/main`.
- Dependabot baseline: default branch `main` reports 140 open alerts (npm 121,
  Rust 19); 118 are already fixed on `mfjg/main`, leaving 22 there (16 `rmcp`,
  2 `pyo3`, 1 `thrift`, 2 `glob`, 1 `@babel/core`). The npm `glob`/
  `@babel/core` bumps are in a separate PR; the `rmcp` 2.1.0, `pyo3` 0.29.0,
  and `thrift` 0.23.0 majors still need a compatibility pass.

## Known open items

- Full E2E/UI suites remain blocked by upstream fixture bucket access
  (HTTP 401 on the public R2 fixtures); seeded-database test results await
  restored access or an authorized snapshot.
- The private exact-source qualification carrier cannot run until a clean
  one-job Linux ARM64 worker is admitted per `docs/tensorzero-qualification.md`
  in the private runners repository.
- Live-provider testing requires an authorized environment with test-only
  credentials; no real-provider coverage is claimed by this log.
- `tensorzero-http tests::test_concurrent_requests_helper` is a pre-existing
  machine-specific loopback burst failure (observed on older revisions as
  well); track/quarantine it so it cannot mask a later regression.
- TensorZero release adoption blockers remain outside this log: authenticated
  GHCR pull/visibility verification, live-provider testing, ClickHouse
  backup/rollback note, and the off-host image archive plus SHA-256 receipt.
