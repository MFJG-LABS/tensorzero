# TensorZero maintenance release plan — 2026.6.0-mfjg.2

**Published 2026-12-27 UTC. Live-provider testing is pending. Deployment is
on hold.** Keep existing pins until [fleet adoption](#fleet-adoption) is
approved separately.

The [`2026.6.0-mfjg.2` release](https://github.com/MFJG-LABS/tensorzero/releases/tag/2026.6.0-mfjg.2)
uses the annotated tag at `16a1966af68c29258d728bdfeaf387ad8b4b3a68` on `mfjg/main`.
The published OCI index for the Linux ARM64 gateway is
`ghcr.io/mfjg-labs/tensorzero-gateway@sha256:96428822850d9f7c2e73a1aa721f2f03779c92ae4002b1f6f29f141938c8413b`.
The [maintenance log](MAINTENANCE-LOG.md#2026-12-27-utc) links the publication
run to the image tag and digest. Preserve this tag and image.
Any successor needs a new version, fresh
exact-source qualification and separate publication approval.

## Purpose

This is the first maintenance release on `mfjg/main` since the provenance
and vendored-dependency work in PR #69. `2026.6.0-mfjg.1` remains immutable
at source `2d02382e6879d1816447da32aa2eb43a1fd81352` and image digest
`sha256:6456fe2b678c3dc1b980421bc993715d024f6beda2f585e63da0f8d0f6a0579b`.
Keep both the Git tag and the image tag immutable.

## Historical release checklist

These steps record how this release was prepared. Do not rerun publication.
For a successor, require passing CI and repeat qualification on the final
merged source. Keep separate evidence for qualification, publication and
adoption outside the repository per [governance](GOVERNANCE.md).

### Preconditions

- The vendored dependency and release documentation (#69), loopback test
  fix (#70) and dependency fixes (#71, #74, #75 and #76) landed on
  `mfjg/main`. The `main` branch remains the frozen upstream mirror.
- The release includes the vendored gateway build fix and release input
  checks (#87), followed by the rate-limit fix (#86). Qualification used
  the final merged commit above.
- The vendored `crates/vendor/durable` source is pinned to
  `b5f2664bc12e154a3ed00281c1a14a8c7406eae1` with its Apache-2.0 LICENSE and
  NOTICE. The recorded check
  `git grep -E 'github\.com/tensorzero/(durable|tensorzero)' -- '*Cargo.toml' '*Cargo.lock'`
  found no archived dependencies.

### Version bump

PR #78 (`35d9ac27a`) updated the following files. The release metadata check
in `ci/mfjg/check_release.py` verifies their consistency.

- `crates/Cargo.toml` sets the workspace version to `2026.6.0-mfjg.2`.
- `crates/tensorzero-python/Cargo.toml` uses `2026.6.0+mfjg.2`. The workspace
  and both example lockfiles reflect the local package versions.
- `ui/package.json` and `for-agents/plugins/tensorzero/.claude-plugin/plugin.json`
  use the workspace version.
- `examples/production-deployment-k8s-helm/Chart.yaml` and render snapshots
  use the new gateway version. The chart retains the upstream UI image
  tag `2026.6.0`.

### Qualification gates

1. The repository checks included `bash ci/check-version-consistency.sh`,
   `bash ci/check-durable-deps.sh` and the Python tests in the
   [synthetic contract gate](README.md#synthetic-contract-gate).
2. Rust validation from `crates/` included `cargo fmt --check`,
   `cargo clippy --all-targets --all-features -- -D warnings` and
   `cargo test-unit-fast`. Treat any recurrence of the #70 failure as a
   regression.
3. A separately admitted, clean one-job Linux ARM64 worker built the exact
   source with `--locked` and the performance profile. The
   `ci/mfjg/qualify-gateway.sh` gate required all 18 checks on both the
   original image and that candidate, matching results and verified
   teardown. Retain the source SHA, immutable image identities,
   architecture, labels and receipts privately.

### Publication and provenance

- The dispatch of `.github/workflows/publish-mfjg-gateway.yml` from
  `mfjg/main` required `release_version`, the full qualified
  `expected_source_sha` and a non-secret `qualification_reference`.
  The reviewer must compare the dispatch SHA and inputs with the accepted
  private record before approving the protected `mfjg-gateway-release`
  environment. A changed source needs fresh qualification.
- After approval the job checked the dispatch and checkout against the
  qualified SHA, validated the version and checked that the image tag was
  unused. It built a fresh image. Synthetic qualification covered the
  private build. Offline verification of the published image did not
  exercise the gateway.
- The published OCI index digest matched the workflow summary. The
  provenance and SBOM identify the Linux ARM64 manifest within that
  index. The annotated tag and GitHub Release record the exact source,
  index digest and non-secret qualification reference.
- Archive any `mfjg/release-*` candidate tip before retiring it. Never
  deploy from a candidate branch.

## Fleet adoption

Complete all five checks before changing the example or runtime pins.

- Verify private GHCR visibility and a complete authenticated Docker pull
  by the exact index digest under each intended runtime account. GitHub
  CLI access or a cached image alone leaves this check open.
- Obtain separate authorization for live-provider tests with test-only
  credentials and record the results, or document an explicit waiver in
  the server/data-handling risk record.
- Retrieve the off-host image archive and verify its SHA-256 receipt.
  Confirm its contents match the published index.
- Record the ClickHouse backup and rollback procedure for each database.
  Check recovery of the migration ledger, schema and history, including
  `ModelInference`. Keep prior images available. A gateway image archive
  cannot restore database history. Review any schema change separately.
- Schedule the initial attended rollout and rollback procedure. Identify
  the operator and rollback criteria.

Keep existing pins while adoption is on hold. Review source changes
separately from runtime application. Refresh evidence and obtain explicit
owner approval for each attended deployment. Schedule later deployments
only after accepting the preceding one.

## Rollback

Record each active image, source SHA, tag and digest independently of the
example and configured pins. Resolve any mismatch with the owner before
recreating a service. Preserve a working prior configuration.

With unchanged schema and intact data, restore that configuration and the
recorded prior digest for both the gateway and migration job. Check the
migration result, ledger and history before starting the gateway. Verify
health and history again afterwards.

If the schema changed or the data is suspect, stop writers. Preserve the
original data, reconcile intervening writes and agree on the recovery point.
Follow the approved ClickHouse recovery procedure and verify the recovered
data before changing the gateway image.
