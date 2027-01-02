# Contributing to KATOPTRON

KATOPTRON is the MFJG-LABS maintenance fork of TensorZero. It is not affiliated with or endorsed by the upstream project.

## License

This project is licensed under the [Apache 2.0 license](LICENSE).
By contributing to this repository, you agree to license your contributions under the same license.
There is no contributor license agreement to sign.

## Pull requests

Open pull requests against `mfjg/main`. `main` is the frozen upstream mirror and is not a maintenance target.

See [`ci/mfjg/README.md`](ci/mfjg/README.md) for the branch model and release process.
[`ci/mfjg/GOVERNANCE.md`](ci/mfjg/GOVERNANCE.md) has the rules that bind all `mfjg/*` branches.
For building and testing, see the Technical Guide below.

## Security

Report vulnerabilities privately as described in [`SECURITY.md`](SECURITY.md).

---

## Technical Guide

### Setup

- Install Rust (1.80+) [→](https://www.rust-lang.org/tools/install)
- Install `cargo-deny` [→](https://github.com/EmbarkStudios/cargo-deny)
- Install `cargo-nextest` [→](https://nexte.st/docs/installation/pre-built-binaries/)
- Install `pre-commit` [→](https://pre-commit.com/#install)
- Enable `pre-commit` in your repository: `pre-commit install`
- Install Docker [→](https://docs.docker.com/get-docker/)
- Install `uv` [→](https://docs.astral.sh/uv/)
- Install Python (3.10+) (e.g. `uv python install 3.10` + )
- Install Node.js (we use v24.13.0) and `npm` [→](https://nodejs.org/en)
- Install pnpm `npm install -g pnpm@10.15.0` [→](https://pnpm.io/installation)

**macOS users:** If you see Rust build errors about missing dynamic libraries for Python, set up a Python virtual environment at `tensorzero/.venv` (e.g. `uv venv` from the `tensorzero` directory)
This ensures the correct Python libraries are available for the build.

### Tests

#### Rust Unit Tests

```bash
cargo test-unit
```

#### Rust E2E Tests with ClickHouse

1. Launch the test containers

   ```bash
   docker compose -f crates/tensorzero-core/tests/e2e/docker-compose.yml up --wait
   ```

2. Set the relevant environment variables (`TENSORZERO_CLICKHOUSE_URL` and model provider API keys like `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, etc.). See the [credential docs](https://www.tensorzero.com/docs/deployment/tensorzero-gateway#set-up-model-provider-credentials) for the full list.

3. Launch the gateway in testing mode

   ```bash
   cargo run-e2e
   ```

4. Run the E2E tests
   ```bash
   cargo test-e2e
   ```

> [!TIP]
>
> The E2E tests involve every supported model provider, so you need every possible credential to run the entire test suite.
>
> If your changes don't affect every provider, you can run a subset of tests with `cargo test-e2e xyz`, which will only run tests with `xyz` in their name.

#### Rust E2E Tests with Postgres

1. Launch the test containers

   ```bash
   docker compose -f crates/tensorzero-core/tests/e2e/docker-compose.yml up --wait
   ```

2. Set the relevant environment variables (`TENSORZERO_CLICKHOUSE_URL` and model provider API keys like `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, etc.). See the [credential docs](https://www.tensorzero.com/docs/deployment/tensorzero-gateway#set-up-model-provider-credentials) for the full list.

3. Launch the gateway in testing mode

   ```bash
   cargo run-e2e-postgres
   ```

4. Run the E2E tests
   ```bash
   TENSORZERO_INTERNAL_TEST_OBSERVABILITY_BACKEND=postgres cargo test-e2e
   ```

#### Python

1. Launch ClickHouse and the gateway in E2E testing mode (see above).

2. Go to the relevant directory (e.g. `cd clients/python`)

3. Install the Python dependencies. We recommend using [`uv`](https://github.com/astral-sh/uv).

   ```bash
   uv sync
   ```

4. Run the tests

   ```bash
   uv run pytest
   ```

5. Run the type checker

   ```bash
   uv pip install pyright
   uv run pyright
   ```

6. Run the formatter

   ```bash
   uv pip install ruff
   uv run ruff format --check .
   uv run ruff check --output-format=github --extend-select I .
   ```

#### TensorZero UI

The UI depends on ClickHouse and other TensorZero components.
For development, we recommend running the TensorZero Gateway and ClickHouse as containers.
We also provide fixtures in `ui/fixtures/`.

To set it up, follow these steps from the repository's root directory:

1. Install dependencies: `pnpm install`
2. Build the internal N-API client for TensorZero using `pnpm -r build`. If you have changed your Rust code, you may also have to run `pnpm build-bindings`.
3. Create a `ui/fixtures/.env` following the `ui/fixtures/.env.example`.
4. Create a `ui/.env` following the `ui/.env.example`, or set the environment variables from that file in your shell before running the dev script.
5. Launch the dependencies:

   ```bash
   # For local development without R2 credentials (downloads via public HTTP):
   TENSORZERO_DOWNLOAD_FIXTURES_WITHOUT_CREDENTIALS=1 docker compose -f ui/fixtures/docker-compose.yml up --build --force-recreate

   # With R2 credentials (faster S3 sync, used in CI):
   docker compose -f ui/fixtures/docker-compose.yml up --build --force-recreate
   ```

   You can omit the `--build --force-recreate` flags to skip the build step, but they ensure you're using the latest gateway.

6. Launch the development server: `pnpm ui:dev`

Separately, you can run headless tests with `pnpm ui:test` and Playwright tests with `pnpm ui:test:e2e` (the latter will require a `pnpm exec playwright install`).

We also maintain a Docker Compose for e2e tests `ui/fixtures/docker-compose.e2e.yml` that is used in CI for the Playwright tests. This file uses a different configuration that mandates credentials for image fetching.

##### Autopilot Tests (Internal Only)

> [!NOTE]
>
> The Autopilot feature depends on a closed-source internal API. The tests in `ui/e2e_tests/autopilot/` require access to the private `autopilot` repository and cannot be run by external contributors. These tests are excluded by default and run in CI via repository dispatch from the autopilot repo.

For internal contributors with access to the autopilot repository, see `ui/AGENTS.md` for detailed instructions on running the autopilot development environment and tests.

### Advanced

- To test batch and optimization workflows without real provider APIs, spin up the `mock-provider-api` and set `TENSORZERO_INTERNAL_MOCK_PROVIDER_API=http://localhost:3030` when running the gateway.
- If your code affects the serialization of stored data, batch tests might fail because they'll rely on an older serialization of the request. In such cases, you might need to clear the database and re-run the tests. The TensorZero Team can clean up the cache by running `TRUNCATE TABLE tensorzero_e2e_tests.BatchModelInference; TRUNCATE TABLE tensorzero_e2e_tests.BatchRequest;` in the ClickHouse Cloud cluster `dev-tensorzero-e2e-tests`.

---

Thanks again for your interest in contributing to TensorZero! We're excited to see what you build.
