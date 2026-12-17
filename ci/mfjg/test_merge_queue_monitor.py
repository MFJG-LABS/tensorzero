"""Tests for the TensorZero merge queue monitor."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from unittest import mock

import merge_queue_monitor as monitor

NOW = datetime(2026, 12, 17, 3, 0, tzinfo=UTC)


class MergeQueueMonitorTest(unittest.TestCase):
    def setUp(self):
        self.patch = mock.patch.multiple(
            monitor,
            TOKEN="test-token",
            REPO="owner/repo",
            OWNER="owner",
            NAME="repo",
            STUCK_MINUTES=120,
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_collect_findings_uses_queue_enqueue_time(self):
        stale = (NOW - timedelta(minutes=150)).isoformat().replace("+00:00", "Z")
        recent = (NOW - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
        data = {
            "repository": {
                "pullRequests": {
                    "nodes": [
                        {
                            "number": 12,
                            "updatedAt": recent,
                            "mergeQueueEntry": {"state": "AWAITING_CHECKS", "enqueuedAt": stale},
                        },
                        {
                            "number": 13,
                            "updatedAt": stale,
                            "mergeQueueEntry": {"state": "AWAITING_CHECKS", "enqueuedAt": recent},
                        },
                    ]
                }
            }
        }
        with (
            mock.patch.object(monitor, "graphql", return_value=data),
            mock.patch.object(monitor, "api", return_value={"workflow_runs": []}),
        ):
            findings = monitor.collect_findings(NOW, 120)
        self.assertEqual(len(findings), 1)
        self.assertIn("PR #12", findings[0])
        self.assertIn("enqueued", findings[0])

    def test_collect_findings_reports_unmergeable_and_failed_runs_but_not_cancelled(self):
        created = (NOW - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
        old = (NOW - timedelta(minutes=150)).isoformat().replace("+00:00", "Z")
        data = {
            "repository": {
                "pullRequests": {
                    "nodes": [
                        {
                            "number": 14,
                            "updatedAt": created,
                            "mergeQueueEntry": {"state": "UNMERGEABLE", "enqueuedAt": created},
                        }
                    ]
                }
            }
        }
        runs = {
            "workflow_runs": [
                {
                    "id": 100,
                    "name": "General Checks",
                    "status": "completed",
                    "conclusion": "failure",
                    "created_at": created,
                    "updated_at": created,
                },
                {
                    "id": 101,
                    "name": "Security",
                    "status": "in_progress",
                    "conclusion": None,
                    "created_at": old,
                    "updated_at": old,
                },
                {
                    "id": 102,
                    "name": "General Checks",
                    "status": "completed",
                    "conclusion": "cancelled",
                    "created_at": created,
                    "updated_at": created,
                    "head_sha": "abc123",
                },
            ]
        }

        def api_for(method, path, payload=None):
            if path.startswith("/actions/runs?"):
                return runs
            if path == "/actions/runs/102/jobs?per_page=100":
                return {
                    "jobs": [
                        {"name": "General Checks", "conclusion": "failure"},
                        {"name": "security", "conclusion": "failure"},
                    ]
                }
            if path == "/commits/abc123/statuses?per_page=100":
                return []
            raise AssertionError(path)

        with (
            mock.patch.object(monitor, "graphql", return_value=data),
            mock.patch.object(monitor, "api", side_effect=api_for),
        ):
            findings = monitor.collect_findings(NOW, 120)
        self.assertEqual(len(findings), 3)
        self.assertTrue(any("UNMERGEABLE" in finding for finding in findings))
        self.assertTrue(any("run 100" in finding for finding in findings))
        self.assertTrue(any("run 101" in finding for finding in findings))
        self.assertFalse(any("run 102" in finding for finding in findings))

    def test_collect_findings_reports_cancelled_run_with_real_failure(self):
        created = (NOW - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
        before = (NOW - timedelta(minutes=31)).isoformat().replace("+00:00", "Z")
        after = (NOW - timedelta(minutes=29)).isoformat().replace("+00:00", "Z")
        data = {"repository": {"pullRequests": {"nodes": []}}}
        runs = {
            "workflow_runs": [
                {
                    "id": 200,
                    "name": "General Checks",
                    "status": "completed",
                    "conclusion": "cancelled",
                    "created_at": created,
                    "updated_at": created,
                    "head_sha": "deadbeef",
                }
            ]
        }

        def api_for(method, path, payload=None):
            if path.startswith("/actions/runs?"):
                return runs
            if path == "/actions/runs/200/jobs?per_page=100":
                return {
                    "jobs": [
                        {"name": "General Checks", "conclusion": "failure"},
                        {"name": "lint-rust (1)", "conclusion": "failure"},
                    ]
                }
            if path == "/commits/deadbeef/statuses?per_page=100":
                return [
                    {
                        "context": "buildkite",
                        "state": "failure",
                        "created_at": created,
                        "updated_at": created,
                    },
                    {
                        "context": "buildkite",
                        "state": "success",
                        "created_at": created,
                        "updated_at": created,
                    },
                    {
                        "context": "early-check",
                        "state": "failure",
                        "created_at": before,
                        "updated_at": before,
                    },
                    {
                        "context": "late-check",
                        "state": "failure",
                        "created_at": after,
                        "updated_at": after,
                    },
                ]
            raise AssertionError(path)

        with (
            mock.patch.object(monitor, "graphql", return_value=data),
            mock.patch.object(monitor, "api", side_effect=api_for),
        ):
            findings = monitor.collect_findings(NOW, 120)
        self.assertEqual(len(findings), 2)
        self.assertTrue(any("failed jobs: lint-rust (1)" in finding for finding in findings))
        self.assertTrue(any("external status failure: buildkite" in finding for finding in findings))
        self.assertFalse(any("early-check" in finding for finding in findings))
        self.assertFalse(any("late-check" in finding for finding in findings))

    def test_main_fails_with_summary_and_annotation_on_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = os.path.join(directory, "summary.md")
            stdout = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": summary}),
                mock.patch.object(monitor, "DRY_RUN", False),
                mock.patch.object(monitor, "collect_findings", return_value=["PR #12 is stuck"]),
                redirect_stdout(stdout),
            ):
                status = monitor.main()
            self.assertEqual(status, 1)
            self.assertIn("::error title=TensorZero merge queue monitor::PR #12 is stuck", stdout.getvalue())
            with open(summary, encoding="utf-8") as handle:
                self.assertIn("PR #12 is stuck", handle.read())

    def test_main_dry_run_prints_without_failing_or_writing_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = os.path.join(directory, "summary.md")
            stdout = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": summary}),
                mock.patch.object(monitor, "DRY_RUN", True),
                mock.patch.object(monitor, "collect_findings", return_value=["PR #12 is stuck"]),
                redirect_stdout(stdout),
            ):
                status = monitor.main()
            self.assertEqual(status, 0)
            self.assertIn("PR #12 is stuck", stdout.getvalue())
            self.assertFalse(os.path.exists(summary))

    def test_main_succeeds_and_writes_clear_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = os.path.join(directory, "summary.md")
            stdout = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": summary}),
                mock.patch.object(monitor, "collect_findings", return_value=[]),
                redirect_stdout(stdout),
            ):
                status = monitor.main()
            self.assertEqual(status, 0)
            self.assertEqual(stdout.getvalue().strip(), "CLEAR")
            with open(summary, encoding="utf-8") as handle:
                self.assertIn("Merge queue is clear.", handle.read())


if __name__ == "__main__":
    unittest.main()
