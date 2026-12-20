# Vendored dependencies

This directory mirrors dependencies whose upstream repositories live in
archived or unmaintained organizations, so this fork does not depend on their
availability. It sits under `crates/` so existing container build stages that
copy `crates/` include it automatically.

## durable

- Location: `crates/vendor/durable/`
- Upstream: https://github.com/tensorzero/durable (archived)
- Commit: `b5f2664bc12e154a3ed00281c1a14a8c7406eae1`
- License: Apache-2.0 (see `durable/LICENSE` and `durable/NOTICE`)
- Consumed as: `durable = { path = "vendor/durable" }` in `crates/Cargo.toml`
  (excluded from workspace membership in `crates/Cargo.toml`)

Refresh only by replacing the files with a reviewed upstream snapshot and
updating the commit above; keep `ci/check-durable-deps.sh` green.
