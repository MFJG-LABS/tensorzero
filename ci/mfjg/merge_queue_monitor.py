"""Watch the TensorZero merge queue for stuck entries and failed group runs.

Run manually with dry_run=true to print findings without failing the job.
Live runs write a job summary and exit nonzero when findings exist.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TOKEN = os.environ.get("GITHUB_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
OWNER, _, NAME = REPO.partition("/")
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
STUCK_MINUTES = int(os.environ.get("STUCK_MINUTES", "120"))
STUCK_STATES = {"AWAITING_CHECKS", "LOCKED"}
AGGREGATE_GATE_JOBS = {"General Checks", "check-all-general-jobs-passed", "security"}


def api(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}{path}",
        method=method,
        data=data,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            return json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"{method} {path} -> {exc.code} {detail}") from exc


def graphql(query, variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        method="POST",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL error: {payload['errors'][:1]}")
    return payload["data"]


def ts(value):
    return datetime.fromisoformat(value.removesuffix("Z") + "+00:00")


def cancelled_run_findings(run):
    findings = []
    jobs = api("GET", f"/actions/runs/{run['id']}/jobs?per_page=100").get("jobs", [])
    failed_jobs = sorted(
        job["name"]
        for job in jobs
        if job.get("conclusion") in {"failure", "timed_out"} and job["name"] not in AGGREGATE_GATE_JOBS
    )
    if failed_jobs:
        findings.append(
            f"merge_group run {run['id']} ({run['name']}) was cancelled after failed jobs: {', '.join(failed_jobs)}"
        )

    head_sha = run.get("head_sha")
    if head_sha:
        run_created = ts(run["created_at"])
        run_updated = ts(run.get("updated_at") or run["created_at"])
        window_start = run_created - timedelta(minutes=5)
        window_end = run_updated + timedelta(minutes=5)
        statuses = api("GET", f"/commits/{head_sha}/statuses?per_page=100")
        failed_contexts = set()
        for item in statuses if isinstance(statuses, list) else []:
            if item.get("state") not in {"failure", "error"}:
                continue
            stamp = item.get("updated_at") or item.get("created_at")
            if stamp and window_start <= ts(stamp) <= window_end:
                failed_contexts.add(item["context"])
        if failed_contexts:
            findings.append(
                f"merge_group run {run['id']} ({run['name']}) was cancelled after external status failure: "
                f"{', '.join(sorted(failed_contexts))}"
            )
    return findings


def collect_findings(now, stuck_minutes):
    stuck_before = now - timedelta(minutes=stuck_minutes)
    findings = set()

    query = """
    query($owner: String!, $name: String!) {
      repository(owner: $owner, name: $name) {
        pullRequests(first: 100, states: OPEN) {
          nodes {
            number
            updatedAt
            mergeQueueEntry { state enqueuedAt }
          }
        }
      }
    }
    """
    data = graphql(query, {"owner": OWNER, "name": NAME})
    for pr in data["repository"]["pullRequests"]["nodes"]:
        entry = pr.get("mergeQueueEntry")
        if not entry:
            continue
        state = entry.get("state")
        if state == "UNMERGEABLE":
            findings.add(f"PR #{pr['number']} is UNMERGEABLE in the merge queue")
        elif state in STUCK_STATES:
            enqueued = entry.get("enqueuedAt") or pr["updatedAt"]
            if ts(enqueued) < stuck_before:
                findings.add(
                    f"PR #{pr['number']} is {state} after {stuck_minutes} minutes "
                    f"in the merge queue (enqueued {enqueued})"
                )

    runs = api("GET", "/actions/runs?event=merge_group&per_page=100").get("workflow_runs", [])
    for run in runs:
        created = ts(run["created_at"])
        if run["status"] == "in_progress" and created < stuck_before:
            findings.add(f"merge_group run {run['id']} ({run['name']}) still in progress since {run['created_at']}")
        conclusion = run.get("conclusion")
        age = now - created
        if conclusion in {"failure", "timed_out"} and age < timedelta(hours=6):
            findings.add(f"merge_group run {run['id']} ({run['name']}) concluded {conclusion} at {run['updated_at']}")
        elif conclusion == "cancelled" and age < timedelta(hours=6):
            # Stale queue invalidations cancel runs normally, but a cancellation after a
            # failed job or external status indicates a real queue failure.
            findings.update(cancelled_run_findings(run))

    return sorted(findings)


def write_summary(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)


def annotation_escape(value):
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main():
    if not TOKEN or not OWNER or not NAME:
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY are required")
    now = datetime.now(timezone.utc)  # noqa: UP017
    findings = collect_findings(now, STUCK_MINUTES)
    if not findings:
        write_summary("## TensorZero merge queue\n\nMerge queue is clear.\n")
        print("CLEAR")
        return 0

    body = (
        "## TensorZero merge queue findings\n\n"
        + "\n".join(f"- {item}" for item in findings)
        + f"\n\nGenerated {now.isoformat()}."
    )
    if DRY_RUN:
        print(body)
        return 0

    write_summary(body + "\n")
    for item in findings:
        print("::error title=TensorZero merge queue monitor::" + annotation_escape(item))
    return 1


if __name__ == "__main__":
    sys.exit(main())
