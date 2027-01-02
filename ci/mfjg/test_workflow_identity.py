"""Offline contract tests for the MFJG job and step conditions. No Actions dispatch."""

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
OLD = "MFJG-LABS/tensorzero"
NEW = "MFJG-LABS/katoptron"
REPO_ID = "1441403827"
OWNER_ID = "318054108"

# Match the complete conjunction, including the grouping of the two names.
IDENTITY = re.compile(
    r"github\.repository_id == '([0-9]+)' && github\.repository_owner_id == '([0-9]+)' && "
    r"\(github\.repository == '([^']+)' \|\| github\.repository == '([^']+)'\)"
)

# The surrounding expressions must still limit both names in exactly the same way.
CONDITIONS = {
    "auto-approve-trusted-pr-workflows": ["IDENTITY"],
    "cancel-merge-queue-on-job-failure": ["IDENTITY"],
    "cancel-stale-merge-queue": ["IDENTITY && github.event.reason != 'merged'"],
    "cancel-on-status-failure": [
        "IDENTITY && ( (github.event_name == 'status' && "
        "(github.event.state == 'failure' || github.event.state == 'error')) )"
    ],
    "publish-mfjg-gateway": ["IDENTITY"],
    "general": [
        "(github.repository == 'tensorzero/tensorzero' && needs.detect-changes.outputs.code == 'true') || "
        "(IDENTITY && (github.base_ref == 'mfjg/main' || "
        "github.event.merge_group.base_ref == 'refs/heads/mfjg/main' || github.ref == 'refs/heads/mfjg/main'))",
        "IDENTITY",
        "IDENTITY",
    ],
}


def conditions(source):
    # Read plain and block if scalars in these workflows without extra Python dependencies.
    for match in re.finditer(r"^( +)if: (.*)$", source, re.MULTILINE):
        value = match[2]
        if value in ("|", ">-", ">", "|-"):
            lines = []
            for line in source[match.end() + 1 :].splitlines():
                if line.strip() and not line.startswith(match[1] + " "):
                    break
                lines.append(line)
            value = " ".join(lines)
        if "MFJG-LABS/" in value or "github.repository_id" in value:
            yield " ".join(value.split())


class WorkflowIdentityTests(unittest.TestCase):
    def test_job_and_step_conditions(self):
        for workflow, expected in CONDITIONS.items():
            with self.subTest(workflow=workflow):
                source = (WORKFLOWS / f"{workflow}.yml").read_text()
                actual = list(conditions(source))
                self.assertEqual([IDENTITY.sub("IDENTITY", expr) for expr in actual], expected)
                for expr in actual:
                    repo_id, owner_id, first, second = IDENTITY.search(expr).groups()
                    for name in (OLD, NEW, "MFJG-LABS/other", "other/katoptron", ""):
                        for repo in (REPO_ID, "1", ""):
                            for owner in (OWNER_ID, "2", ""):
                                with self.subTest(name=name, repo=repo, owner=owner):
                                    self.assertEqual(
                                        repo == repo_id and owner == owner_id and name in (first, second),
                                        (name, repo, owner) in ((OLD, REPO_ID, OWNER_ID), (NEW, REPO_ID, OWNER_ID)),
                                    )

    def test_release_contract(self):
        source = (WORKFLOWS / "publish-mfjg-gateway.yml").read_text()
        self.assertIn("environment: mfjg-gateway-release", source)
        self.assertIn("Refuse to overwrite an existing release tag", source)
        self.assertIn("tags: ghcr.io/mfjg-labs/tensorzero-gateway:${{ inputs.release_version }}", source)
        self.assertIn("org.opencontainers.image.source=https://github.com/${{ github.repository }}", source)
