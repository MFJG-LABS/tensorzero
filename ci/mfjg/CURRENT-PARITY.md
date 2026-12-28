# Synthetic gateway routing profiles

This optional comparison supplements the 18 required checks in
`qualify-gateway.sh`. Each profile models eight functions using isolated
synthetic chat providers. Review the widths against the intended routing
shape before each new comparison.

| Functions | `current` (default) | `historical` |
| --- | ---: | ---: |
| mechanical, mechanical-batch, integration, classifier | 2 each | 2 each |
| bigread | 1 | 2 |
| judgment, deep | 3 each | 3 each |
| compression | 1 | 1 |
| First-success cases | 16 | 17 |
| Total cases | 40 | 41 |

The current `bigread` function has one gateway position. Downstream
fallback is outside this fixture's scope. Use `--profile historical` to
retain the second position and its `bigread:first_success_2` case.
Exhaustion and lost-reply handling also follow the selected width.

## What gets exercised

- **One first-success case per position.** Earlier positions return 503.
  The client checks the winning model marker, integer token counts, stop
  reason and exact request order. The same usage and stop checks apply to
  successful lost-reply fallbacks.
- **Eight exhaustion cases.** Every position returns 503. The gateway must
  return a terminal error after trying every position exactly once.
- **Eight lost replies.** The first provider records acceptance and closes
  before sending an HTTP status. A single-position route must return a
  terminal error. A wider route can also succeed at the next position.
  Repeating the first position fails validation. Both terminal errors and
  recoveries retain `unknown_effect`.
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

Run the standard Python 3.11+ tests with Bash available. The test adapter
exercises both profiles from generated TOML on loopback-only ephemeral
ports. A command recorder exercises the wrapper and a simulated cleanup
failure without Docker. Inspect either synthetic configuration without
starting a gateway.

```sh
python3 -B ci/mfjg/current_parity.py --config
python3 -B ci/mfjg/current_parity.py --profile historical --config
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
uv run --no-project --with tensorzero==2026.6.0 python -B ci/mfjg/rehearse_current.py --profile current /new/upstream.json
```

The rehearsal result is marked `image_qualification: false`. Neither local
exercise qualifies a container image.

## Comparing two preloaded images

Use an admitted disposable Docker test host. Prepare the two immutable
gateway references and the pinned Python fixture image separately.
Use new output directories outside the repo for each image and profile.
Select the same profile for both images and for comparison.

```sh
profile=current  # or historical
bash ci/mfjg/qualify-current.sh --profile "$profile" "$BASELINE_IMAGE" "$BASELINE_OUTPUT"
bash ci/mfjg/qualify-current.sh --profile "$profile" "$CANDIDATE_IMAGE" "$CANDIDATE_OUTPUT"
python3 -B ci/mfjg/current_parity.py --profile "$profile" --compare "$BASELINE_OUTPUT" "$CANDIDATE_OUTPUT"
```

The v2 receipt names the profile. The suite digest binds that profile,
the generated TOML and both Python sources. The comparator rejects mixed
profiles and earlier v1 receipts. Preserve v1 evidence with the original
harness for replay. Run both images afresh for a v2 comparison.

The wrapper uses an internal network, no published ports, no image pulls,
no operator credentials and three disposable resource-bounded containers.
It stages copies of `current_parity.py` and `current_fixture.py` alongside
`tensorzero.toml` in the private output directory. Only those three files
are mounted read-only so the containers can read them even with a private
host umask. Keep them with `images.json`, `current.json`, both logs and
`cleanup.json`.

The comparator rejects duplicate JSON keys. It checks the staged Python
files and configuration against the harness, successful cleanup with one
network and three container IDs, distinct gateway IDs, a common Linux
architecture for both gateways and the fixture, the same fixture image,
observed outcomes and provider traces. Verify native host execution
separately. A difference exits nonzero.
Transport timing can affect stream observations. Investigate differences
before drawing conclusions. Verify source and image provenance separately.

This test does not exercise nested relay fallbacks, real providers, monetary
accounting, actual operator keys, historical storage or cloud traffic.
Never promote an image solely on this result.
