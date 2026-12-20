ARG GATEWAY_TAG=latest

# Stage 1: Build config-applier-cli (build context is the repository root)
FROM rust:1.94.0 AS rust-builder

WORKDIR /src
COPY crates/ crates/
COPY examples/autopilot/benchmarks/config-applier-cli/ examples/autopilot/benchmarks/config-applier-cli/
WORKDIR /src/examples/autopilot/benchmarks/config-applier-cli
RUN cargo build --release

# Stage 2: Eval container
FROM tensorzero/gateway:${GATEWAY_TAG}

USER root

# Install git (needed by uv for git dependencies)
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

# Install Python via uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python
RUN uv python install 3.13

# Copy config-applier CLI from builder
COPY --from=rust-builder /src/examples/autopilot/benchmarks/config-applier-cli/target/release/config-applier-cli /usr/local/bin/config-applier-cli

# Set up Python project
WORKDIR /app
RUN chown -R gateway:gateway /app

USER gateway

COPY --chown=gateway:gateway examples/autopilot/benchmarks/pyproject.toml examples/autopilot/benchmarks/uv.lock* ./
RUN uv sync --frozen --no-dev --no-install-project || uv sync --no-dev --no-install-project

COPY --chown=gateway:gateway examples/autopilot/benchmarks/src/ src/
RUN uv sync --frozen --no-dev || uv sync --no-dev
COPY --chown=gateway:gateway examples/autopilot/benchmarks/interlocutor_config/ interlocutor_config/
COPY --chown=gateway:gateway examples/autopilot/benchmarks/configs/ configs/

ENTRYPOINT ["uv", "run", "autopilot-benchmark"]
CMD ["run", "--config", "configs/ner.yaml", "--work-dir", "/app/output", "--verbose"]
