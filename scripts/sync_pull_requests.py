"""Publish the account's public pull requests using anonymous GitHub search."""

import json
import re
from datetime import date, datetime, timedelta, timezone
from html import escape
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
AUTHOR = "ichigo212"
ACCOUNT_CREATED = date(2023, 7, 7)
PAGE_SIZE = 100
SEARCH_LIMIT = 1000
RECENT_LIMIT = 4
START = "<!-- pull-requests:start -->"
END = "<!-- pull-requests:end -->"
PULL_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")


def search(first_day, last_day, page):
    params = urlencode({
        "q": f"author:{AUTHOR} is:pr is:public created:{first_day}..{last_day}",
        "sort": "created",
        "order": "desc",
        "per_page": PAGE_SIZE,
        "page": page,
    })
    request = Request(
        f"https://api.github.com/search/issues?{params}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{AUTHOR}-public-pr-log",
        },
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)
    if result["incomplete_results"]:
        raise RuntimeError("GitHub returned incomplete search results.")
    return result


def pull_requests(first_day, last_day):
    first_page = search(first_day, last_day, 1)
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
        result = search(first_day, last_day, page)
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
    readme = ROOT / "README.md"
    before, start, rest = readme.read_text(encoding="utf-8").partition(START)
    _, end, after = rest.partition(END)
    if not start or not end or START in after or END in after:
        raise ValueError("README must contain one pair of pull request log markers.")

    recent = table(items[:RECENT_LIMIT]) if items else "No public pull requests found."
    full_archive = archive(items, today)
    readme.write_text(f"{before}{start}\n\n{recent}\n\n{end}{after}", encoding="utf-8", newline="\n")
    (ROOT / "PULL_REQUESTS.md").write_text(full_archive, encoding="utf-8", newline="\n")
    print(f"Indexed {len(items)} public pull requests.")


if __name__ == "__main__":
    main()
