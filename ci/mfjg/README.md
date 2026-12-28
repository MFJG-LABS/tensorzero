# MFJG fork qualification

This standalone fork preserves upstream history and the original `2026.6.0`
source at `62eb8f63e8ec62018d70420dbf1a8c5d1c026315`. It was detached from the
GitHub fork network on 2026-12-21 after the upstream `tensorzero/tensorzero`
repository was archived (last pushed 2026-06-11). It is an independently
maintained downstream fork, not affiliated with or endorsed by the upstream
project. Develop on `mfjg/*` branches. `baseline.json` records the original
image digest and the seven function names plus one synthetic exhaustion route
(`exhausted`) with their routing widths used for parity. It contains no
private runtime configuration or credentials.

The [2026.6.0-mfjg.2 release](https://github.com/MFJG-LABS/tensorzero/releases/tag/2026.6.0-mfjg.2)
is published. Live-provider testing remains pending and deployment is on
hold. Review the [adoption checklist](RELEASE-PLAN-2026.6.0-mfjg.2.md#fleet-adoption)
before changing any pin.

Release provenance is the annotated git tag `2026.6.0-mfjg.N` at the exact
source commit plus the published registry digest. Branches named
`mfjg/release-*` are protected candidate snapshots and are not authoritative
release sources.

Branch model (updated 2026-12-21): the default branch is `mfjg/main`; all
maintenance and release work lands there through pull requests. `main` is the
frozen upstream mirror and is not a maintenance target. Do not open maintenance
PRs against `main`. A content audit on 2026-12-20 found the 36 commits that
`main` carried beyond the upstream baseline were all fork-authored, with 34
already present or superseded on `mfjg/main`; only the missing `#66` mlflow
lock refresh was carried into `mfjg/main`. After detaching from the fork
network, the default branch was switched from `main` to `mfjg/main`; the
`Frozen upstream mirror (main)` repository ruleset blocks deletion and
non-fast-forward updates on `main`, and the `Main required checks` ruleset is
scoped to `refs/heads/main`. `mfjg/main` is gated by rulesets `28038780`
(required contexts `General Checks` and `security`) and `29716941` (squash-only
merges, resolved review threads). Retiring or resetting `main` remains an
owner decision requiring a ruleset change.

Archived upstream dependencies must be mirrored inside this repository before
they are consumed (see `crates/vendor/README.md` and `ci/check-durable-deps.sh`).

Before changes are promoted, retain an image archive and its SHA-256 receipt
outside the repository. `docker load --input <verified-archive>` can restore
image availability; it does not change a running deployment. Runtime rollback
remains a separately qualified owner operation.

## Synthetic contract gate

```sh
python3 -m unittest discover -s ci/mfjg -p 'test_*.py'
bash ci/mfjg/qualify-gateway.sh '<image>@sha256:<digest>' /new/receipt-directory
```

Both commands require Python 3.11 or newer. The second command needs a Docker
test host with capacity for its bounded synthetic containers and the exact
gateway/provider images already present. It creates its own internal network
and three resource-bounded disposable containers; it binds no host port and
passes no environment credentials. The generated configuration replaces all
real providers with an HTTP fixture, disables database observability and never
mounts production data. Cleanup is limited to the container/network IDs it
created; `cleanup.json` records whether removal succeeded. A synthetic request
cannot reach a cloud provider from that network.

The local wrapper records the gateway identity, architecture, OS and labels
in `image.txt`. Retain the pinned provider identity and Docker daemon version
alongside these receipts when comparing runs.

The gate exercises chat and SSE streaming for all seven functions, ordered
fallbacks through each routing slot, usage, a tool call, JSON output, and
terminal exhaustion of a route with no success provider. It
checks the actual provider request sequence, not just the final response.
This proves protocol behavior against a controlled provider. It does not
qualify live model quality, production secrets, effective context limits,
provider-specific behavior, cost accounting, or historical database ingestion.
No real-provider test should inherit credentials from an operator shell.

Run the same gate against the preserved image and the exact rebuilt candidate;
retain both image identities, logs and `parity.json`. Compare the receipts.
Neither a passing harness unit test nor an unexecuted workflow is rebuild
qualification.

## Build and release boundary

Synthetic rebuild qualification is carried by the private
[`MFJG-LABS/github-runners-config/.github/workflows/tensorzero-qualification.yml`](https://github.com/MFJG-LABS/github-runners-config/blob/main/.github/workflows/tensorzero-qualification.yml).
Its [operator requirements](https://github.com/MFJG-LABS/github-runners-config/blob/main/docs/tensorzero-qualification.md)
are private; public readers may not have access. The dormant public workflow
has been removed. `mfjg/main` is the default branch and MFJG development stays
on `mfjg/*` branches; the archived upstream repository is read-only and is not
a merge target.

The manual private carrier binds the exact reviewed source SHA and full
`refs/heads/mfjg/...` branch to its separately reviewed carrier SHA on private
`main`. It anonymously fetches the fixed public repository and fails if the
branch no longer resolves to that exact source. Review/admission references
are operator-supplied claims requiring independent verification. Source changes
do not activate execution: private default-branch workflow registration,
restricted runner-group access, a unique placement label, a qualified clean
one-job Linux ARM64 worker with its own disposable Docker daemon and enforced
resource limits, and existing owner authority remain separate prerequisites.

The carrier reuses this reviewed synthetic harness for the original image and
an exact-source candidate built with Cargo `--locked` and the performance
profile. It retains source/build identities, parity and bounded cleanup
receipts in the private run for 14 days; the owner must export accepted
evidence before expiry and supply external deregistration/daemon teardown
proof. A timeout, failed cleanup or missing evidence leaves qualification
incomplete. The release Dockerfile pins both `FROM` images by digest, but apt
repositories remain mutable, so this is source traceability without a
bit-identical rebuild claim. The temporary CI image is never pushed and is not
a release. Before publishing a release, update the workspace/package versions
consistently to `2026.6.0-mfjg.N`, run the upstream required Rust checks and
the synthetic gate on the exact revision, and review the final diff. Publish
to `ghcr.io/mfjg-labs/tensorzero-gateway`; deployment must use its registry
digest. Supply the full qualified commit as `expected_source_sha` at dispatch.
The workflow compares it with the dispatch and checkout. The reviewer must
verify the reference and SHA against the accepted private qualification.
Never overwrite or publish under upstream TensorZero tags. Retain the
digest-pinned base-image identities in release provenance.

Keep existing ClickHouse `ModelInference` history intact. A gateway rebuild
does not authorize a schema migration, table rewrite, credential change or
fleet deployment. Historical ingestion compatibility needs a separate
disposable-database test before any database-affecting change.
