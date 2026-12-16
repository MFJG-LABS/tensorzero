"""Watch the TensorZero merge queue for stuck entries and failed group runs.

Run manually with dry_run=true to print findings without touching issues.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]
OWNER, NAME = REPO.split("/", 1)
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
STUCK_MINUTES = int(os.environ.get("STUCK_MINUTES", "120"))
TITLE = "TensorZero merge queue monitor"
LABEL = "merge-queue-monitor"
STUCK_STATES = {"AWAITING_CHECKS", "LOCKED"}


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


def open_monitor_issue():
    issues = api("GET", "/issues?state=open&labels=" + LABEL + "&per_page=100") or []
    # The labels filter is a plain substring; pull requests also match /issues.
    return [i for i in issues if "pull_request" not in i]


def main():
    now = datetime.now(timezone.utc)  # noqa: UP017
    stuck_before = now - timedelta(minutes=STUCK_MINUTES)
    findings = set()

    query = """
    query($owner: String!, $name: String!) {
      repository(owner: $owner, name: $name) {
        pullRequests(first: 100, states: OPEN) {
          nodes {
            number
            updatedAt
            mergeQueueEntry { state }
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
        elif state in STUCK_STATES and ts(pr["updatedAt"]) < stuck_before:
            findings.add(f"PR #{pr['number']} has been {state} since {pr['updatedAt']}")

    runs = api("GET", "/actions/runs?event=merge_group&per_page=100").get("workflow_runs", [])
    for run in runs:
        created = ts(run["created_at"])
        if run["status"] == "in_progress" and created < stuck_before:
            findings.add(f"merge_group run {run['id']} ({run['name']}) still in progress since {run['created_at']}")
        if run["conclusion"] in {"failure", "cancelled", "timed_out"}:
            age = now - created
            if age < timedelta(hours=6):
                findings.add(
                    f"merge_group run {run['id']} ({run['name']}) concluded {run['conclusion']} at {run['updated_at']}"
                )

    findings = sorted(findings)
    if not findings:
        if not DRY_RUN:
            for issue in open_monitor_issue():
                api(
                    "POST",
                    f"/issues/{issue['number']}/comments",
                    {"body": "Merge queue is clear; closing the monitor issue."},
                )
                api("PATCH", f"/issues/{issue['number']}", {"state": "closed"})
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

    issues = open_monitor_issue()
    if issues:
        api("PATCH", f"/issues/{issues[0]['number']}", {"body": body})
    else:
        api("POST", "/issues", {"title": TITLE, "body": body, "labels": [LABEL]})
    print(f"POSTED {len(findings)} finding(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
