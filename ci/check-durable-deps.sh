#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "Checking vendored tensorzero/durable dependency..."

FOUND_ISSUES=0

if [ ! -f crates/vendor/durable/Cargo.toml ]; then
    echo "❌ ERROR: crates/vendor/durable/Cargo.toml is missing"
    FOUND_ISSUES=1
elif ! grep -q '^name = "durable"$' crates/vendor/durable/Cargo.toml; then
    echo "❌ ERROR: crates/vendor/durable does not declare the durable crate"
    FOUND_ISSUES=1
else
    echo "✓ crates/vendor/durable crate present"
fi

if ! grep -q 'durable = { path = "vendor/durable" }' crates/Cargo.toml; then
    echo "❌ ERROR: crates/Cargo.toml must depend on the vendored durable crate"
    FOUND_ISSUES=1
else
    echo "✓ workspace durable dependency points at vendor/durable"
fi

if [ -f crates/Cargo.lock ] && grep -q 'github.com/tensorzero/durable' crates/Cargo.lock; then
    echo "❌ ERROR: crates/Cargo.lock still references the archived tensorzero/durable git repository"
    FOUND_ISSUES=1
else
    echo "✓ lockfile has no archived durable git reference"
fi

while IFS= read -r toml; do
    [ -n "$toml" ] || continue
    if grep -q 'github.com/tensorzero/durable' "$toml"; then
        echo "❌ ERROR: $toml still depends on github.com/tensorzero/durable"
        FOUND_ISSUES=1
    fi
done < <(find . -name "Cargo.toml" \
    -not -path "*/node_modules/*" \
    -not -path "*/target/*" \
    -not -path "./crates/vendor/durable/*")

if [ "$FOUND_ISSUES" -eq 0 ]; then
    echo "✅ tensorzero/durable is vendored and no Cargo.toml references the archived repository"
    exit 0
else
    echo "❌ Found issues with the vendored tensorzero/durable dependency"
    exit 1
fi
