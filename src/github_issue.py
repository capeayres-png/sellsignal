"""Deliver the report as a GitHub issue and close last week's."""
from __future__ import annotations

import requests

API = "https://api.github.com"


def publish_issue(repo: str, token: str, title: str, body: str, label: str) -> str:
    """Create the new issue, then close every older open issue with `label`.

    Returns the new issue's URL.
    """
    s = requests.Session()
    s.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })

    # GitHub caps issue bodies at 65,536 characters.
    if len(body) > 65000:
        body = body[:65000] + "\n\n…(truncated; see the full report in reports/)"

    resp = s.post(f"{API}/repos/{repo}/issues",
                  json={"title": title, "body": body, "labels": [label]}, timeout=30)
    resp.raise_for_status()
    new_issue = resp.json()

    resp = s.get(f"{API}/repos/{repo}/issues",
                 params={"state": "open", "labels": label, "per_page": 100}, timeout=30)
    resp.raise_for_status()
    for issue in resp.json():
        if issue["number"] == new_issue["number"] or "pull_request" in issue:
            continue
        s.post(f"{API}/repos/{repo}/issues/{issue['number']}/comments",
               json={"body": f"Superseded by #{new_issue['number']}."}, timeout=30)
        s.patch(f"{API}/repos/{repo}/issues/{issue['number']}",
                json={"state": "closed", "state_reason": "completed"}, timeout=30).raise_for_status()

    return new_issue["html_url"]
