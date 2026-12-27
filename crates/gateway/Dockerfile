# Global build args
ARG CARGO_BUILD_FLAGS=""
ARG PROFILE="performance"

# ========== builder ==========

FROM lukemathwalker/cargo-chef:latest-rust-1.94-trixie@sha256:d5a1cca12f21de999e5b221b5c6ff5635080f4b8d5e58053241ff169e0fc60f6 AS chef

WORKDIR /src

FROM chef AS planner
WORKDIR /app/crates
COPY crates/ .
RUN cargo chef prepare --recipe-path recipe.json

FROM chef AS builder
ARG CARGO_BUILD_FLAGS
ARG PROFILE
WORKDIR /tensorzero
ENV CARGO_INCREMENTAL=0
RUN apt-get update && apt-get install -y clang libc++-dev && rm -rf /var/lib/apt/lists/*
COPY --from=planner /app/crates/recipe.json /tensorzero/crates/recipe.json
COPY crates/rust-toolchain.toml /tensorzero/crates/rust-toolchain.toml
WORKDIR /tensorzero/crates
# cargo-chef omits this path dependency because it is excluded from the workspace.
COPY crates/vendor/durable/ vendor/durable/
RUN cargo chef cook --profile ${PROFILE} -p gateway ${CARGO_BUILD_FLAGS}
COPY crates/ /tensorzero/crates/
RUN cargo build --profile ${PROFILE} -p gateway ${CARGO_BUILD_FLAGS}
RUN if [ "${PROFILE}" = "dev" ]; then cp -r /tensorzero/crates/target/debug /release; else cp -r /tensorzero/crates/target/${PROFILE} /release; fi

# ========== base ==========

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS base

RUN apt-get update && apt-get install -y ca-certificates openssl wget && rm -rf /var/lib/apt/lists/*

# ========== gateway ==========

FROM base AS gateway

RUN useradd -m -s /bin/bash gateway

USER gateway

COPY --from=builder /release/gateway /usr/local/bin/gateway

WORKDIR /app

EXPOSE 3000

ENTRYPOINT ["gateway"]
