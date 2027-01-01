"""Refresh the profile from anonymous GitHub search results."""

import json
import re
from collections import Counter
from dataclasses import dataclass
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
RECENT_LIMIT = 4
BENCH_DAYS = 30
BENCH_PROJECTS = 3
BENCH_ITEMS_PER_PROJECT = 2
PULL_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")
COMMIT_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/commit/[0-9a-f]{40}")


@dataclass(frozen=True)
class Activity:
    time: datetime
    repository: str
    title: str
    url: str
    label: str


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


def recent_commits(since):
    query = (
        f"author:{AUTHOR} user:{AUTHOR} is:public -repo:{PROFILE_REPO} "
        f"committer-date:>={since:%Y-%m-%dT%H:%M:%SZ}"
    )
    result = search("commits", query, "committer-date")
    count = min(result["total_count"], SEARCH_LIMIT)
    items = result["items"]
    for page in range(2, (count + PAGE_SIZE - 1) // PAGE_SIZE + 1):
        items.extend(search("commits", query, "committer-date", page)["items"])
    activities = []
    for item in items:
        repo = item["repository"]
        if repo["private"] is not False or repo["fork"] or repo["full_name"] == PROFILE_REPO:
            continue
        url = item["html_url"]
        match = COMMIT_URL.fullmatch(url)
        if not match or match[1] != repo["full_name"]:
            raise ValueError(f"Unexpected commit URL: {url}")
        commit = item["commit"]
        time = datetime.fromisoformat(commit["committer"]["date"])
        if time >= since:
            activities.append(Activity(time, match[1], commit["message"].split("\n", 1)[0], url, "Commit"))
    return activities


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


def bench(items, commits, today):
    first_day = today - timedelta(days=BENCH_DAYS - 1)
    since = datetime.combine(first_day, datetime.min.time(), tzinfo=timezone.utc)
    activities = [commit for commit in commits if commit.time >= since]
    for item in items:
        state = status(item)
        if state == "Closed":
            continue
        timestamp = item["pull_request"]["merged_at"] or item["updated_at"]
        time = datetime.fromisoformat(timestamp)
        if time < since:
            continue
        url = item["html_url"]
        match = PULL_URL.fullmatch(url)
        if not match:
            raise ValueError(f"Unexpected pull request URL: {url}")
        repository, number = match.groups()
        if repository != PROFILE_REPO:
            activities.append(Activity(time, repository, item["title"], url, f"PR #{number} · {state}"))

    if not activities:
        return f"No recent public commits or active pull requests in the last {BENCH_DAYS} days."

    projects = {}
    for activity in sorted(activities, key=lambda entry: (entry.time, entry.url), reverse=True):
        projects.setdefault(activity.repository, []).append(activity)

    lines = [f"Recent public work from the last {BENCH_DAYS} days.", ""]
    for repository, updates in list(projects.items())[:BENCH_PROJECTS]:
        lines.append(f"- **[{markdown_text(repository)}](https://github.com/{repository})**")
        for activity in updates[:BENCH_ITEMS_PER_PROJECT]:
            title = markdown_text(activity.title) or activity.label
            lines.append(f"  - [{title}]({activity.url}) · {activity.label}")
    return "\n".join(lines)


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


def replace_section(readme, name, content):
    start = f"<!-- {name}:start -->"
    end = f"<!-- {name}:end -->"
    before, _, rest = readme.partition(start)
    _, found_end, after = rest.partition(end)
    if readme.count(start) != 1 or readme.count(end) != 1 or not found_end:
        raise ValueError(f"README must contain one pair of {name} markers.")
    return f"{before}{start}\n\n{content}\n\n{end}{after}"


def main():
    today = datetime.now(timezone.utc).date()
    items = sorted(
        pull_requests(ACCOUNT_CREATED, today),
        key=lambda item: (item["created_at"], item["id"]),
        reverse=True,
    )
    since = datetime.combine(first_activity_day(today), datetime.min.time(), tzinfo=timezone.utc)
    commits = recent_commits(since)
    repositories, languages = public_projects()
    readme = ROOT / "README.md"
    recent = table(items[:RECENT_LIMIT]) if items else "No public pull requests found."
    profile = replace_section(readme.read_text(encoding="utf-8"), "pull-requests", recent)
    profile = replace_section(profile, "bench", bench(items, commits, today))
    full_archive = archive(items, today)
    dashboard = render_dashboard(today, repositories, items, commits, languages)
    readme.write_text(profile, encoding="utf-8", newline="\n")
    (ROOT / "PULL_REQUESTS.md").write_text(full_archive, encoding="utf-8", newline="\n")
    (ROOT / "assets" / "github-dashboard.svg").write_text(dashboard, encoding="utf-8", newline="\n")
    print(f"Indexed {len(items)} public pull requests.")


if __name__ == "__main__":
    main()
