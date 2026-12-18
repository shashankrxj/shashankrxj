"""Refresh the public open-source contribution table in README.md."""

from __future__ import annotations

import json
import html
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen


USERNAME = os.environ.get("GITHUB_USERNAME", "shashankrxj")
TOKEN = os.environ.get("GITHUB_TOKEN")
README = Path(__file__).resolve().parents[1] / "README.md"
START = "<!-- OPEN_SOURCE_CONTRIBUTIONS:START -->"
END = "<!-- OPEN_SOURCE_CONTRIBUTIONS:END -->"
MAX_ITEMS = 6

QUERY = """
query($searchQuery: String!) {
  search(query: $searchQuery, type: ISSUE, first: 100) {
    nodes {
      __typename
      ... on Issue {
        number
        title
        url
        state
        updatedAt
        repository { nameWithOwner }
      }
      ... on PullRequest {
        number
        title
        url
        state
        merged
        updatedAt
        repository { nameWithOwner }
        closingIssuesReferences(first: 3) {
          nodes { number title url state }
        }
      }
    }
  }
}
"""


def fetch_contributions() -> list[dict]:
    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN is required to query GitHub GraphQL.")

    payload = json.dumps(
        {
            "query": QUERY,
            "variables": {"searchQuery": f"author:{USERNAME} sort:updated-desc"},
        }
    ).encode("utf-8")
    request = Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "profile-open-source-contributions",
        },
        method="POST",
    )

    with urlopen(request, timeout=30) as response:
        result = json.load(response)

    if result.get("errors"):
        messages = "; ".join(error.get("message", "GraphQL error") for error in result["errors"])
        raise RuntimeError(messages)

    nodes = result.get("data", {}).get("search", {}).get("nodes", [])
    contributions = []
    for item in nodes:
        repository = item.get("repository", {}).get("nameWithOwner", "")
        owner = repository.split("/", 1)[0]
        if (
            not repository
            or owner.casefold() == USERNAME.casefold()
            or (
                item["__typename"] == "Issue"
                and status_for(item) == "Closed"
            )
        ):
            continue
        contributions.append(item)

    contributions.sort(key=lambda item: item.get("updatedAt", ""), reverse=True)
    return contributions[:MAX_ITEMS]


def html_text(value: str) -> str:
    return html.escape(re.sub(r"\s+", " ", value).strip(), quote=True)


def status_for(item: dict) -> str:
    if item.get("__typename") == "PullRequest" and item.get("merged"):
        return "Merged"
    return "Open" if item.get("state") == "OPEN" else "Closed"


def status_badge(status: str) -> str:
    colors = {"Open": "2F81F7", "Merged": "238636", "Closed": "6E7681"}
    color = colors[status]
    image_url = (
        f"https://img.shields.io/badge/status-{status}-{color}"
        "?style=flat-square&labelColor=0F172A"
    )
    return f'<img src="{image_url}" alt="{status}" />'


def contribution_cell(item: dict) -> str:
    number = item["number"]
    title = html_text(item["title"])
    value = f'<a href="{html.escape(item["url"], quote=True)}">#{number} {title}</a>'

    if item["__typename"] == "PullRequest":
        linked_issues = item.get("closingIssuesReferences", {}).get("nodes", [])
        if linked_issues:
            links = ", ".join(
                f'<a href="{html.escape(issue["url"], quote=True)}">'
                f'#{issue["number"]} {html_text(issue["title"])}</a> '
                f'({html.escape(status_for(issue))})'
                for issue in linked_issues
            )
            value += f"<br><sub>Linked issue: {links}</sub>"
        else:
            value += "<br><sub>No linked issue</sub>"

    return value


def render_table(items: list[dict]) -> str:
    rows = [
        '<table align="center" width="92%">',
        '  <thead><tr><th align="center">Type</th><th align="center">Repository</th><th align="center">Contribution / linked issue</th><th align="center">Status</th></tr></thead>',
        "  <tbody>",
    ]

    if not items:
        rows.append(
            '    <tr><td align="center">-</td><td align="center">-</td>'
            '<td align="center">No public contributions found yet.</td>'
            '<td align="center">-</td></tr>'
        )
        rows.extend(["  </tbody>", "</table>"])
        return "\n".join(rows)

    for item in items:
        is_pull_request = item["__typename"] == "PullRequest"
        kind = "PR" if is_pull_request else "Issue"
        repository = html_text(item["repository"]["nameWithOwner"])
        repository_link = f'<a href="https://github.com/{repository}">{repository}</a>'
        status = status_for(item)
        rows.append(
            "    <tr>"
            f'<td align="center">{kind}</td>'
            f'<td align="center">{repository_link}</td>'
            f'<td align="center">{contribution_cell(item)}</td>'
            f'<td align="center">{status_badge(status)}</td>'
            "</tr>"
        )

    rows.extend(["  </tbody>", "</table>"])
    return "\n".join(rows)


def update_readme(table: str) -> None:
    content = README.read_text(encoding="utf-8")
    pattern = re.compile(f"{re.escape(START)}.*?{re.escape(END)}", re.DOTALL)
    replacement = f"{START}\n{table}\n{END}"
    updated, count = pattern.subn(replacement, content, count=1)
    if count != 1:
        raise RuntimeError("Contribution markers were not found exactly once in README.md.")
    if updated != content:
        README.write_text(updated, encoding="utf-8", newline="\n")


def main() -> int:
    try:
        update_readme(render_table(fetch_contributions()))
    except Exception as error:  # surfaced in the Actions log for troubleshooting
        print(f"Unable to update contribution card: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
