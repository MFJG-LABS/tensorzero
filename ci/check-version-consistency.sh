#!/bin/bash

set -euo pipefail
cd "$(dirname "$0")/.."

python3 ci/mfjg/check_release.py

# Run in the workspace so rustup selects the checked-in toolchain.
(cd crates && cargo tree --locked >/dev/null)

echo "✅ Cargo.lock is up to date"
