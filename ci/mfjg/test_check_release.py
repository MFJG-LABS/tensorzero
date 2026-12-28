"""Regression tests for the MFJG release metadata gate."""

import json
import tempfile
import unittest
from pathlib import Path

from check_release import CHART, EXAMPLE_LOCKS, PLUGIN, SNAPSHOT, check_release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.version = "2026.6.0-mfjg.3"
        py_version = "2026.6.0+mfjg.3"
        self.write(
            "crates/Cargo.toml",
            f'[workspace]\nmembers = ["gateway", "tensorzero-python"]\n[workspace.package]\nversion = "{self.version}"',
        )
        self.write("crates/gateway/Cargo.toml", '[package]\nname = "gateway"\nversion.workspace = true')
        self.write(
            "crates/tensorzero-python/Cargo.toml", f'[package]\nname = "tensorzero-python"\nversion = "{py_version}"'
        )
        lock = f'[[package]]\nname = "gateway"\nversion = "{self.version}"\n'
        self.write("crates/Cargo.lock", lock + f'[[package]]\nname = "tensorzero-python"\nversion = "{py_version}"')
        for path in EXAMPLE_LOCKS:
            self.write(path, lock)
        for path in ("ui/package.json", PLUGIN):
            self.write(path, json.dumps({"version": self.version}))
        self.write(CHART, f'appVersion: "{self.version}"')
        self.write(
            SNAPSHOT,
            f"  app.kubernetes.io/version: {self.version}\n"
            f"  image: ghcr.io/mfjg-labs/tensorzero-gateway:{self.version}\n"
            "  image: tensorzero/ui:2026.6.0\n",
        )

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def test_matching_metadata_preserves_python_local_version_and_upstream_ui(self):
        self.assertEqual(check_release(self.root), self.version)
        self.assertEqual(check_release(self.root, self.version), self.version)

    def test_dispatch_version_must_match(self):
        with self.assertRaises(ValueError):
            check_release(self.root, "2026.6.0-mfjg.2")

    def test_each_stale_file_fails(self):
        for path in (
            "ui/package.json",
            PLUGIN,
            CHART,
            "crates/tensorzero-python/Cargo.toml",
            "crates/Cargo.lock",
            *EXAMPLE_LOCKS,
        ):
            with self.subTest(path=path):
                original = (self.root / path).read_text()
                self.write(path, original.replace("mfjg.3", "mfjg.2"))
                with self.assertRaisesRegex(ValueError, str(path)):
                    check_release(self.root)
                self.write(path, original)

    def test_missing_or_mixed_snapshots_fail(self):
        original = (self.root / SNAPSHOT).read_text()
        for change in ("app.kubernetes.io/version: 2026.6.0", "image: ghcr.io/mfjg-labs/tensorzero-gateway:2026.6.0"):
            with self.subTest(change=change):
                self.write(SNAPSHOT, original + change)
                with self.assertRaises(ValueError):
                    check_release(self.root)
        self.write(SNAPSHOT, "")
        with self.assertRaises(ValueError):
            check_release(self.root)
