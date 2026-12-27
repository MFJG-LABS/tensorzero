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

for file in src/lib.rs LICENSE NOTICE; do
    if [ ! -s "crates/vendor/durable/$file" ]; then
        echo "❌ ERROR: missing or empty crates/vendor/durable/$file"
        FOUND_ISSUES=1
    fi
done

# The full workspace recipe excludes durable. The builder needs the path
# dependency before cook, even though the full source is copied afterwards.
for dockerfile in crates/gateway/Dockerfile crates/tensorzero-core/tests/e2e/Dockerfile.live; do
    if ! awk '
        $1 == "FROM" { copied = 0 }
        $1 == "COPY" && $2 == "crates/vendor/durable/" && $3 == "vendor/durable/" { copied = 1 }
        /^RUN cargo chef cook / { seen = 1; if (!copied) missing = 1 }
        END { exit (!seen || missing) }
    ' "$dockerfile"; then
        echo "❌ ERROR: $dockerfile must copy crates/vendor/durable/ to vendor/durable/ before cargo chef cook"
        FOUND_ISSUES=1
    fi
done

while IFS= read -r lock; do
    [ -n "$lock" ] || continue
    if grep -q -E 'github\.com/tensorzero/(durable|tensorzero)' "$lock"; then
        echo "❌ ERROR: $lock still references the archived tensorzero organization"
        FOUND_ISSUES=1
    fi
done < <(find . -name "Cargo.lock" \
    -not -path "*/node_modules/*" \
    -not -path "*/target/*" \
    -not -path "./crates/vendor/durable/*")

while IFS= read -r toml; do
    [ -n "$toml" ] || continue
    if grep -q -E 'github\.com/tensorzero/(durable|tensorzero)' "$toml"; then
        echo "❌ ERROR: $toml still depends on the archived tensorzero organization"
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
