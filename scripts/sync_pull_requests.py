"""Refresh the profile from anonymous GitHub search results."""

import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from profile_dashboard import first_activity_day, render_dashboard


ROOT = Path(__file__).resolve().parents[1]
AUTHOR = "ichigo212"
PROFILE_REPO = f"{AUTHOR}/{AUTHOR}"
ACCOUNT_CREATED = date(2023, 7, 7)
PAGE_SIZE = 100
SEARCH_LIMIT = 1000
PULL_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")


def github_json(path, **params):
    query = urlencode(params)
    request = Request(
        f"https://api.github.com/{path}" + (f"?{query}" if query else ""),
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{AUTHOR}-public-profile",
        },
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def search(resource, query, sort, page=1):
    result = github_json(
        f"search/{resource}", q=query, sort=sort, order="desc", per_page=PAGE_SIZE, page=page
    )
    if result["incomplete_results"]:
        raise RuntimeError(f"GitHub returned incomplete {resource} search results.")
    return result


def pull_requests(first_day, last_day):
    query = f"author:{AUTHOR} is:pr is:public created:{first_day}..{last_day}"
    first_page = search("issues", query, "created")
    total = first_page["total_count"]
    if total > SEARCH_LIMIT:
        if first_day == last_day:
            raise RuntimeError(f"GitHub search exceeded its limit for {first_day}.")
        midpoint = first_day + (last_day - first_day) // 2
        return (
            pull_requests(midpoint + timedelta(days=1), last_day)
            + pull_requests(first_day, midpoint)
        )

    items = first_page["items"]
    for page in range(2, (total + PAGE_SIZE - 1) // PAGE_SIZE + 1):
        result = search("issues", query, "created", page)
        if result["total_count"] != total:
            raise RuntimeError("The GitHub search changed during pagination.")
        items.extend(result["items"])
    if len(items) != total or len({item["id"] for item in items}) != total:
        raise RuntimeError("GitHub search pagination did not return every result.")
    return items


def status(item):
    if item["pull_request"]["merged_at"]:
        return "Merged"
    if item["state"] == "closed":
        return "Closed"
    return "Draft" if item.get("draft") else "Open"


def markdown_text(value):
    value = escape(" ".join(value.split()), quote=False).replace("|", "&#124;")
    return re.sub(r"([\\`*_\[\]~])", r"\\\1", value)


def public_commit_timestamps(since):
    query = (
        f"author:{AUTHOR} user:{AUTHOR} is:public -repo:{PROFILE_REPO} "
        f"committer-date:>={since:%Y-%m-%dT%H:%M:%SZ}"
    )
    result = search("commits", query, "committer-date")
    count = min(result["total_count"], SEARCH_LIMIT)
    items = result["items"]
    for page in range(2, (count + PAGE_SIZE - 1) // PAGE_SIZE + 1):
        items.extend(search("commits", query, "committer-date", page)["items"])
    timestamps = []
    for item in items:
        repo = item["repository"]
        if repo["private"] is not False or repo["fork"] or repo["full_name"] == PROFILE_REPO:
            continue
        timestamps.append(item["commit"]["committer"]["date"])
    return timestamps


def public_projects():
    repositories = []
    for page in range(1, SEARCH_LIMIT // PAGE_SIZE + 1):
        batch = github_json(f"users/{AUTHOR}/repos", type="owner", per_page=PAGE_SIZE, page=page)
        repositories.extend(repo for repo in batch if repo["private"] is False)
        if len(batch) < PAGE_SIZE:
            break

    languages = Counter()
    for repo in repositories:
        if not repo["fork"] and repo["full_name"] != PROFILE_REPO:
            languages.update(github_json(f"repos/{repo['full_name']}/languages"))
    return repositories, languages


def table(items):
    lines = [
        "| Opened (UTC) | Pull request | Status |",
        "| --- | --- | --- |",
    ]
    for item in items:
        url = item["html_url"]
        match = PULL_URL.fullmatch(url)
        if match is None:
            raise ValueError(f"Unexpected pull request URL: {url}")
        repository, number = match.groups()
        title = markdown_text(item["title"])
        lines.append(
            f"| {item['created_at'][:10]} | [{title}]({url}) "
            f"<br><sub>{markdown_text(repository)} #{number}</sub> | {status(item)} |"
        )
    return "\n".join(lines)


def archive(items, today):
    sections = [
        "# Public pull request archive",
        (
            f"Public pull requests authored by [@{AUTHOR}](https://github.com/{AUTHOR}), "
            "including drafts, open, closed, and merged PRs across repositories."
        ),
        f"**Total:** {len(items)} · **Last verified month (UTC):** {today:%Y-%m}",
        (
            "GitHub Actions checks the public search index every six hours. "
            "New pull requests and status changes appear after GitHub indexes them."
        ),
    ]
    for year, group in groupby(items, key=lambda item: item["created_at"][:4]):
        sections.append(f"## {year}\n\n{table(group)}")
    if not items:
        sections.append("No public pull requests found.")
    sections.append("[Back to the profile](README.md)")
    return "\n\n".join(sections) + "\n"


def main():
    today = datetime.now(timezone.utc).date()
    items = sorted(
        pull_requests(ACCOUNT_CREATED, today),
        key=lambda item: (item["created_at"], item["id"]),
        reverse=True,
    )
    since = datetime.combine(first_activity_day(today), datetime.min.time(), tzinfo=timezone.utc)
    commits = public_commit_timestamps(since)
    repositories, languages = public_projects()
    full_archive = archive(items, today)
    dashboard = render_dashboard(today, repositories, items, commits, languages)
    (ROOT / "PULL_REQUESTS.md").write_text(full_archive, encoding="utf-8", newline="\n")
    (ROOT / "assets" / "github-dashboard.svg").write_text(dashboard, encoding="utf-8", newline="\n")
    print(f"Indexed {len(items)} public pull requests.")


if __name__ == "__main__":
    main()
