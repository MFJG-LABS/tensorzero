# TensorZero maintenance release plan — 2026.6.0-mfjg.2

**Published 2026-12-27 UTC. Live-provider testing is pending. Deployment is
on hold.** Keep existing pins until [fleet adoption](#fleet-adoption) is
approved separately.

The [`2026.6.0-mfjg.2` release](https://github.com/MFJG-LABS/tensorzero/releases/tag/2026.6.0-mfjg.2)
uses the annotated tag at `16a1966af68c29258d728bdfeaf387ad8b4b3a68` on `mfjg/main`.
The published OCI index for the Linux ARM64 gateway is
`ghcr.io/mfjg-labs/tensorzero-gateway@sha256:96428822850d9f7c2e73a1aa721f2f03779c92ae4002b1f6f29f141938c8413b`.
Preserve this tag and image. Any successor needs a new version, fresh
exact-source qualification and separate publication approval.

## Purpose

First maintenance release on `mfjg/main` after the provenance and
vendored-dependency work merged in PR #69. `2026.6.0-mfjg.1` remains immutable
at source `2d02382e6879d1816447da32aa2eb43a1fd81352` and image digest
`sha256:6456fe2b678c3dc1b980421bc993715d024f6beda2f585e63da0f8d0f6a0579b`.
Keep both the Git tag and the image tag immutable.

## Historical release checklist

These steps record how this release was prepared. Do not rerun publication.
Keep qualification evidence outside the repository per [governance](GOVERNANCE.md).

### Preconditions

- PR #69 (`chore/vendor-durable-20261220`, vendored `tensorzero/durable`,
  release provenance docs) is merged into `mfjg/main` and its CI is green.
- All maintenance changes landed on `mfjg/main`. The `main` branch remains
  the frozen upstream mirror.
- Vulnerability/test-quarantine PRs #70, #71, #74, #75, and #76 are merged
  into `mfjg/main` (tip `6e12a575b` or later) and their CI is green.
- `bash ci/check-durable-deps.sh` is green on the proposed release source and
  `git grep -E 'github\.com/tensorzero/(durable|tensorzero)' -- '*Cargo.toml' '*Cargo.lock'`
  returns nothing.
- `crates/vendor/durable` still matches commit
  `b5f2664bc12e154a3ed00281c1a14a8c7406eae1` with its Apache-2.0 LICENSE and
  NOTICE files present.
- Exact-source qualification requires an admitted clean one-job Linux ARM64
  worker. Synthetic tests cover the [protocol contract](README.md#synthetic-contract-gate).

Select the final commit on `mfjg/main` after all release changes land. Recheck
the preconditions there. Private qualification, publication and adoption each
need separate evidence.

### Version bump

Use the same file set as the `2026.6.0-mfjg.1` release commit (`793b40203`):

- `crates/Cargo.toml` workspace version -> `2026.6.0-mfjg.2`
- `crates/tensorzero-python/Cargo.toml`, `crates/Cargo.lock`, and example
  lockfiles as required
- `ui/package.json`
- `examples/production-deployment-k8s-helm/Chart.yaml` and render snapshots
  (`values.yaml` and `README.md` carry only the intentional upstream UI tag
  `2026.6.0`, not the gateway version)
- `for-agents/plugins/tensorzero/.claude-plugin/plugin.json`
- Commit convention: `release: set 2026.6.0-mfjg.2 gateway version (#NN)`
- Landed in #78 (`35d9ac27a`).

### Qualification gates

1. Run `bash ci/check-version-consistency.sh` and `bash ci/check-durable-deps.sh`
   from the repository root. Run `cargo fmt --check` and
   `cargo clippy --all-targets --all-features -- -D warnings` from `crates/`.
2. `cargo test-unit-fast`, with the #70 loopback concurrency test fix
   included; any failure is recorded as a real regression.
3. `ci/mfjg` unittest gate.
4. Build the exact-source Linux/ARM64 gateway image with `--locked` and the
   performance profile; record image ID, architecture, source SHA, labels.
5. Run `ci/mfjg/qualify-gateway.sh` against the immutable local image ID or
   registry digest into a private receipt directory; require 18/18 synthetic
   parity checks and clean teardown.
6. Retain the qualification receipt outside the repository and cite its
   non-secret reference in the publish workflow input.
7. Export the published image archive and SHA-256 receipt outside the
   repository before any fleet adoption.

### Publication and provenance

- Dispatch `.github/workflows/publish-mfjg-gateway.yml` from `mfjg/main`.
  Supply `release_version`, the full qualified `expected_source_sha` and
  a non-secret `qualification_reference`. If the source moves before
  dispatch, qualify the new source before proceeding.
- Check the dispatch and checkout against the qualified SHA. Verify the
  inputs against the accepted private record before approving the protected
  `mfjg-gateway-release` environment. Capture the pushed OCI index digest
  from the run summary.
- Create the annotated release tag at that exact source. Record the source
  SHA, digest and non-secret qualification reference in the GitHub Release.
  Archive any `mfjg/release-*` candidate tip before retiring it. Never
  deploy from a candidate branch.

## Fleet adoption

Complete all five checks before changing the example or runtime pins.

- Verify private GHCR visibility and authenticated pull access to the exact
  digest from each intended runtime account.
- Obtain separate authorization for live-provider tests with test-only
  credentials and record the results, or document an explicit waiver in
  the server/data-handling risk record.
- Confirm the off-host image archive and verify its SHA-256 receipt.
- Record the ClickHouse backup and rollback procedure for each database.
  Keep the prior images available and check that history is recoverable.
  Review any schema change separately.
- Schedule the initial attended rollout and rollback procedure. Identify
  the operator and rollback criteria.

Keep existing pins while adoption is on hold. Review source changes
separately from runtime application. Refresh evidence and obtain explicit
owner approval for each attended deployment. Schedule later deployments
only after accepting the preceding one.

## Rollback

Record each active image, source SHA, tag and digest independently of the
example and configured pins. Preserve a working prior configuration. With
unchanged schema and intact data, restore the recorded prior digest for
both the gateway and migration job, then verify health and history.

If schema or data changed unexpectedly, stop. Preserve the original data,
reconcile intervening writes and agree on the recovery point. Follow the
approved ClickHouse recovery procedure and verify the recovered data
before changing the gateway image.
