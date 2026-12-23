# Synthetic current-width gateway comparison

This optional suite complements the historical `qualify-gateway.sh` gate.
It uses eight synthetic chat functions and 17 ordered provider positions.
The original baseline and its release requirements stay intact. Treat this
matrix as a reviewed shape snapshot. Reconcile it with current routing
widths before using it for a new candidate.

| Functions | Positions per function |
| --- | ---: |
| mechanical, mechanical-batch, integration, bigread, classifier | 2 |
| judgment, deep | 3 |
| compression | 1 |

## What gets exercised

- **17 first-success cases.** Earlier positions return 503. The client checks
  the winning model marker, usage, stop reason and exact request order.
- **Eight exhaustion cases.** Every position returns 503. The gateway must
  return a terminal error after trying every position exactly once.
- **Eight lost replies.** The first provider records acceptance and closes
  before sending an HTTP status. The probe allows a terminal error or a
  success at the next position. Both outcomes retain `unknown_effect`.
  A successful fallback cannot settle the first request.
- **Eight stream cancellations.** The client reads the first content delta
  and closes the transport. A separate fixture signal then releases the
  remaining frames. The provider records either `peer_closed` or
  `all_frames_written`. A completed socket write cannot establish remote
  consumption, cancellation, or zero residual billing.

Case IDs travel in synthetic prompts. These IDs correlate fixture attempts
within a single run. They do not replace production inference lineage.
Each probe starts with an empty provider log and checks all observed calls
through its final snapshot. The scope ends at that snapshot.

## Rehearsal

Run the standard Python 3.11+ tests. The test adapter independently routes
HTTP requests from generated TOML using loopback-only ephemeral ports.

```sh
python3 -B -m unittest discover -s ci/mfjg -p 'test_*.py'
uvx ruff@0.14.0 check --extend-select I ci/mfjg
uvx ruff@0.14.0 format --check ci/mfjg
```

For a separate upstream-engine exercise, install the pinned Python package
in a disposable environment. Use a new output path outside the repository.
The helper uses the package's private local HTTP gateway entrypoint, which
does not expose the Docker health endpoint. It binds only to loopback and
disables usage analytics and database observability. Exit status and the
new JSON file carry the result. Gateway logs may also appear on stdout.

```sh
uv run --no-project --with tensorzero==2026.6.0 python -B ci/mfjg/rehearse_current.py /new/upstream.json
```

The rehearsal result is marked `image_qualification: false`. Neither local
exercise qualifies a container image.

## Comparing two preloaded images

Use an admitted disposable Docker test host. Prepare the two immutable
gateway references and the pinned Python fixture image separately.
Run each command with a distinct new output directory outside the repo.

```sh
bash ci/mfjg/qualify-current.sh "$BASELINE_IMAGE" "$BASELINE_OUTPUT"
bash ci/mfjg/qualify-current.sh "$CANDIDATE_IMAGE" "$CANDIDATE_OUTPUT"
python3 -B ci/mfjg/current_parity.py --compare "$BASELINE_OUTPUT" "$CANDIDATE_OUTPUT"
```

The wrapper uses an internal network, no published ports, no image pulls,
no operator credentials and three disposable resource-bounded containers.
Keep `images.json`, `tensorzero.toml`, `current.json`, both logs and
`cleanup.json` together. The comparator checks the suite and configuration,
cleanup, distinct gateway IDs, compatible platforms, common fixture image,
observed outcomes and provider traces. A difference exits nonzero.
Transport timing can affect stream observations. Investigate differences
before drawing conclusions. Verify source and image provenance separately.

This test does not exercise nested relay fallbacks, real providers, monetary
accounting, actual operator keys, historical storage or cloud traffic.
Never promote an image solely on this result.
