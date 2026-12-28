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
  2 `pyo3`, 1 `thrift`, 2 `glob`, 1 `@babel/core`). All of those were
  subsequently remediated on `mfjg/main` in #71 (`glob` 14.0.6,
  `@babel/core` 7.29.6), #74 (arrow/parquet 58.4.2, thrift 0.23.0), #75
  (`rmcp` =2.1.0), and #76 (`pyo3` 0.29.3). The default branch `main` alert
  count remains until the owner-gated default-branch reconciliation occurs.
- Merged the dependency and test remediation batch into `mfjg/main`: #70 paces
  the macOS `test_concurrent_requests_helper` connection burst (10 ms every 50
  spawns) to avoid `kern.ipc.somaxconn=128` accept-queue exhaustion; #71 adds
  npm overrides `glob` 14.0.6 and `@babel/core` 7.29.6; #72 carries the
  main-only mlflow lock refresh and records branch reconciliation; #73 adds
  the `2026.6.0-mfjg.2` release preparation plan; #74 upgrades arrow/parquet
  to 58.4.2 with `thrift` 0.23.0; #75 upgrades `rmcp` to exactly 2.1.0
  (`rmcp` 2.2.0 needs an `sse-stream` API absent from the workspace 0.2.3 pin)
  and migrates `Content` to `ContentBlock`; #76 upgrades `pyo3` to 0.29.3 and
  `pyo3-async-runtimes` to 0.29.0, updates the `FromPyObject` / `__init__` /
  `cast` APIs, adds `from_py_object` to 61 pyclasses, and keeps `GEPAConfig`
  keyword-only with `evaluation_name=None`.
- CI on the final #76 revision (`287382146`) passed `validate-python`
  (including stubtest), all four `lint-rust` shards, `rust-test`,
  `rust-build`, and `validate-node`. Merged revisions on `mfjg/main` are #70
  `a525cf31d`, #71 `bddc8eecf`, #72 `4609a6cb5`, #73 `a20844c8e`, #74
  `ecef17838`, #75 `c714b9a18`, and #76 `6e12a575b`.

## 2026-12-21

- Merged #80 (`chore(fork): finish standalone fork governance`): detached the
  repository from the upstream fork network after upstream
  `tensorzero/tensorzero` was archived, switched the default branch from
  `main` to `mfjg/main`, kept `main` as the frozen upstream mirror, added
  Renovate configuration, trimmed Dependabot to security-only non-Cargo
  ecosystems, and replaced inherited CODEOWNERS handles with `@MFJG-dev`.
- The default-branch switch caused Dependabot to re-evaluate against
  `mfjg/main`: open alerts dropped from 140 to 2, both low-severity npm
  `minimatch` GHSA-3924-r96c-gp9w in the root and `clients/openai-node`
  lockfiles (`11.0.8`; patched `11.0.10`). PR #81 merged (`46d0d6b4e`);
  Dependabot re-evaluated the default branch and closed both alerts; 0 open
  alerts remain on `mfjg/main`.

## Known open items

- Full E2E/UI suites remain blocked by upstream fixture bucket access
  (HTTP 401 on the public R2 fixtures); seeded-database test results await
  restored access or an authorized snapshot.
- The private exact-source qualification carrier cannot run until a clean
  one-job Linux ARM64 worker is admitted per `docs/tensorzero-qualification.md`
  in the private runners repository.
- Live-provider testing requires an authorized environment with test-only
  credentials; no real-provider coverage is claimed by this log.
- `tensorzero-http tests::test_concurrent_requests_helper`: the macOS loopback
  burst was paced in #70 (10 ms every 50 spawns); treat any recurrence as a
  regression.
- No open Dependabot alerts remain on `mfjg/main` as of 2026-12-21: #81
  merged (`46d0d6b4e`) and Dependabot re-evaluated the default branch. `main`
  is the frozen upstream mirror; no default-branch reset is pending.
- TensorZero release adoption blockers remain outside this log: authenticated
  GHCR pull/visibility verification, live-provider testing, ClickHouse
  backup/rollback note, and the off-host image archive plus SHA-256 receipt.
  `2026.6.0-mfjg.2` is not tagged or published; follow the preconditions in
  `ci/mfjg/RELEASE-PLAN-2026.6.0-mfjg.2.md`.

## 2026-12-27 (UTC)

- This entry supersedes the release status in “Known open items” above,
  which records the 2026-12-21 snapshot. Recheck dependency alerts on
  `mfjg/main`. Each future release needs its own worker admission and
  [exact-source qualification](README.md#build-and-release-boundary).
- Merged #87 (vendored gateway build and release input checks) and #86
  (rate limiting when actual usage exceeds the estimate). The supplemental
  routing tests in #84 are outside this release.
- Published [`2026.6.0-mfjg.2`](https://github.com/MFJG-LABS/tensorzero/releases/tag/2026.6.0-mfjg.2)
  for Linux ARM64 after exact-source synthetic qualification. The annotated
  tag points to `16a1966af68c29258d728bdfeaf387ad8b4b3a68` on `mfjg/main`.
- [Publish run 52058866277](https://github.com/MFJG-LABS/tensorzero/actions/runs/52058866277)
  pushed `ghcr.io/mfjg-labs/tensorzero-gateway:2026.6.0-mfjg.2` at OCI index digest
  `sha256:96428822850d9f7c2e73a1aa721f2f03779c92ae4002b1f6f29f141938c8413b`.
- Live-provider testing remains pending. Deployment is on hold. Keep existing
  pins until the [adoption gates](RELEASE-PLAN-2026.6.0-mfjg.2.md#fleet-adoption)
  are met and the owner approves rollout.
