"""Check the metadata shipped with the MFJG gateway using only Python 3.11+."""

import argparse
import json
import re
from pathlib import Path

import tomllib

PLUGIN = "for-agents/plugins/tensorzero/.claude-plugin/plugin.json"
HELM = "examples/production-deployment-k8s-helm"
CHART = f"{HELM}/Chart.yaml"
SNAPSHOT = f"{HELM}/tests/__snapshot__/snapshots_test.yaml.snap"
EXAMPLE_LOCKS = (
    "examples/integrations/cursor/feedback/Cargo.lock",
    "examples/autopilot/benchmarks/config-applier-cli/Cargo.lock",
)


def expect(path, actual, expected):
    if actual != expected:
        raise ValueError(f"{path}: expected {expected!r}, found {actual!r}")


def check_release(root, requested=None):
    workspace = tomllib.loads((root / "crates/Cargo.toml").read_text())["workspace"]
    version = workspace["package"]["version"]
    if requested is not None:
        expect("crates/Cargo.toml", version, requested)

    for path in ("ui/package.json", PLUGIN):
        expect(path, json.loads((root / path).read_text())["version"], version)

    # Only the gateway is published by the fork. The UI image stays upstream.
    chart = re.findall(r'^appVersion:[ \t]*"([^"]+)"[ \t]*$', (root / CHART).read_text(), re.MULTILINE)
    expect(CHART, chart, [version])
    snapshot = (root / SNAPSHOT).read_text()
    labels = re.findall(r"(?m)^[ \t]*app\.kubernetes\.io/version:[ \t]*(.*)$", snapshot)
    images = re.findall(r"(?m)^[ \t]*image:[ \t]*(.*)$", snapshot)
    expect(SNAPSHOT, set(labels), {version})
    expect(
        SNAPSHOT,
        {image for image in images if "gateway" in image},
        {f"ghcr.io/mfjg-labs/tensorzero-gateway:{version}"},
    )

    # Check local packages only. Registry crates can share their names.
    release_packages = {}
    for member in workspace["members"]:
        manifest = f"crates/{member}/Cargo.toml"
        package = tomllib.loads((root / manifest).read_text())["package"]
        if package["name"] == "tensorzero-python":
            python_version = version.replace("-mfjg.", "+mfjg.")
            expect(manifest, package["version"], python_version)
            release_packages[package["name"]] = python_version
        elif package["version"] == {"workspace": True}:
            release_packages[package["name"]] = version

    if not {"gateway", "tensorzero-python"} <= release_packages.keys():
        raise ValueError(
            "crates/Cargo.toml: missing release packages or gateway does not inherit the workspace version"
        )

    for path in ("crates/Cargo.lock", *EXAMPLE_LOCKS):
        locked = tomllib.loads((root / path).read_text())["package"]
        seen = set()
        for package in locked:
            name = package["name"]
            if name in release_packages and "source" not in package:
                expect(f"{path} ({name})", package["version"], release_packages[name])
                seen.add(name)
        if not seen or (path == "crates/Cargo.lock" and seen != release_packages.keys()):
            raise ValueError(f"{path}: missing local release packages")
    return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-version")
    args = parser.parse_args()
    try:
        print(
            "Verified release metadata for", check_release(Path(__file__).resolve().parents[2], args.expected_version)
        )
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(f"Invalid release metadata: {error}") from error
