# TensorZero maintenance release plan — 2026.6.0-mfjg.2

[`2026.6.0-mfjg.2`](https://github.com/MFJG-LABS/tensorzero/releases/tag/2026.6.0-mfjg.2)
was published on 2026-12-27. The [maintenance log](MAINTENANCE-LOG.md#2026-12-27)
records the tagged source, publish run and registry digest. The preparation
and publication steps below are historical. Do not repeat them or overwrite
the tag or image. Keep existing pins until the
[fleet adoption gate](#fleet-adoption-gate-separate-decision) is satisfied.

## Purpose

First maintenance release on `mfjg/main` after the provenance and
vendored-dependency work merged in PR #69. `2026.6.0-mfjg.1` remains immutable
at source `2d02382e6879d1816447da32aa2eb43a1fd81352` and image digest
`sha256:6456fe2b678c3dc1b980421bc993715d024f6beda2f585e63da0f8d0f6a0579b`;
never overwrite its tag or image tag.

## Preconditions

- PR #69 (`chore/vendor-durable-20261220`, vendored `tensorzero/durable`,
  release provenance docs) is merged into `mfjg/main` and its CI is green.
- Branch-model decision recorded; if `main` stays the frozen upstream mirror,
  all maintenance changes for this release are on `mfjg/main` only.
- Vulnerability/test-quarantine PRs #70, #71, #74, #75, and #76 are merged
  into `mfjg/main` (tip `6e12a575b` or later) and their CI is green.
- `bash ci/check-durable-deps.sh` is green on the proposed release source and
  `git grep -E 'github\.com/tensorzero/(durable|tensorzero)' -- '*Cargo.toml' '*Cargo.lock'`
  returns nothing.
- `crates/vendor/durable` still matches commit
  `b5f2664bc12e154a3ed00281c1a14a8c7406eae1` with its Apache-2.0 LICENSE and
  NOTICE files present.
- Exact-source qualification is arranged with an admitted clean one-job Linux
  ARM64 worker per the private
  `MFJG-LABS/github-runners-config/docs/tensorzero-qualification.md`; no
  live-provider coverage is claimed without an authorized
  test-only-credential environment.

Select the final commit on `mfjg/main` after all release changes land. Recheck
the preconditions there. Private qualification, publication and adoption each
need separate evidence.

## Version bump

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

## Qualification gates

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

## Publish and provenance

- Dispatch `.github/workflows/publish-mfjg-gateway.yml` from `mfjg/main` with
  `release_version=2026.6.0-mfjg.2`, `expected_source_sha=<full qualified commit>`
  and `qualification_reference=<non-secret reference>`. The reviewer must
  verify both inputs against the accepted private record. If the branch moved,
  qualify the new source before dispatching again.
- Approve the protected `mfjg-gateway-release` environment; capture the pushed
  digest from the run log/summary.
- Create an annotated tag `2026.6.0-mfjg.2` at the exact source SHA and a
  GitHub Release containing source SHA, image digest, and qualification
  reference. Release branches remain candidate snapshots, not provenance.
- Do not rely on a `mfjg/release-*` branch; if one is created for a candidate,
  archive its tip before retiring and never deploy from it.

## Fleet adoption gate (separate decision)

Do not update `mfjg-workstation-stack/templates/tensorzero/docker-compose.example.yml`
or dotfiles compose pins until:

- authenticated GHCR pull/visibility policy is verified with a
  `read:packages`-capable credential or host docker login;
- authorized live-provider testing is complete, or explicitly waived in the
  server/data-handling risk record;
- a ClickHouse backup/rollback note is recorded;
- the off-host image archive and SHA-256 receipt are confirmed;
- the attended rollout and rollback procedure is scheduled.

Until then, retain each deployment's existing pin. Record the active digest
and the rollback target separately for each deployment. The example template
and a running gateway may use different releases.

## Rollback

Retain the prior source SHA, tag and pinned image digest. Roll back by
restoring the recorded previous digest and template pin. If a stateful schema
change ever accompanies a release, restore the ClickHouse backup per the
operator backup note before changing the gateway image.
