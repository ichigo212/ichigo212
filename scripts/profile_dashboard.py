"""Render a compact SVG dashboard with public GitHub data."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape


WEEK_COUNT = 52
CARD = "#111c29"
LINE = "#223244"
TEXT = "#e6edf5"
MUTED = "#a3b4c8"
MINT = "#65e5bf"
GRID = ("#213244", "#1b5a50", "#208b70", "#35bc94", MINT)
LANGUAGES = ("#58dcb7", "#818cf8", "#e9b666", "#ed819b")


def utc_day(timestamp):
    return datetime.fromisoformat(timestamp).astimezone(timezone.utc).date()


def first_activity_day(today):
    return today - timedelta(weeks=WEEK_COUNT - 1, days=today.weekday())


def streaks(days, today):
    longest = run = 0
    previous = None
    for day in sorted(days):
        run = run + 1 if (day - timedelta(days=1)) == previous else 1
        longest = max(longest, run)
        previous = day
    current = run if previous in (today, today - timedelta(days=1)) else 0
    return current, longest


def text(x, y, value, size=13, color=TEXT, weight=400, anchor="start"):
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
        f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>'
    )


def rect(x, y, width, height, fill, radius=0, stroke="none"):
    return (
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" '
        f'fill="{fill}" stroke="{stroke}"/>'
    )


def panel(x, y, width, height, heading):
    return [rect(x, y, width, height, CARD, 13, LINE), text(x + 16, y + 26, heading, 15, TEXT, 650)]


def tile(x, y, count):
    height = min(count, 5) * 4
    top = y - height
    cap = GRID[min(count, len(GRID) - 1)]
    svg = [f'<path d="M{x},{top} l7,-3 l7,3 l-7,3 z" fill="{cap}"/>']
    if height:
        svg.extend((
            f'<path d="M{x},{top} l7,3 v{height} l-7,-3 z" fill="#1b6d5b"/>',
            f'<path d="M{x+7},{top+3} l7,-3 v{height} l-7,3 z" fill="#2a9278"/>',
        ))
    return svg


def render_dashboard(today, repositories, pull_requests, commits, languages):
    start = first_activity_day(today)
    events = [commit.time.astimezone(timezone.utc).date() for commit in commits]
    events.extend(utc_day(item["created_at"]) for item in pull_requests)
    days = Counter(day for day in events if start <= day <= today)
    current, longest = streaks(days, today)
    stars = sum(repo["stargazers_count"] for repo in repositories)
    merged = sum(bool(item["pull_request"]["merged_at"]) for item in pull_requests)
    stats = (
        ("Public repositories", len(repositories)),
        ("Public pull requests", len(pull_requests)),
        ("Merged pull requests", merged),
        ("Repository stars", stars),
    )

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="840" height="393" viewBox="0 0 840 393" '
        'role="img" aria-labelledby="title description">',
        '<title id="title">StarChaser public GitHub dashboard</title>',
        f'<desc id="description">{len(repositories)} public repositories, {len(pull_requests)} public pull requests, '
        f'{merged} merged, {stars} repository stars. {len(days)} active days over the last 52 weeks. '
        'Charts use public pull requests and indexed commits on my public projects.</desc>',
        '<defs><linearGradient id="header"><stop stop-color="#172744"/><stop offset="1" '
        'stop-color="#13272b"/></linearGradient></defs>',
        '<g font-family="Inter, Segoe UI, Arial, sans-serif">',
        rect(0.5, 0.5, 839, 392, "#0c141f", 17, LINE),
        rect(14, 14, 812, 65, "url(#header)", 12),
        '<path d="M38 47l8-2 2-8 2 8 8 2-8 2-2 8-2-8z" fill="#65e5bf"/>',
        text(67, 54, "StarChaser", 23, TEXT, 700),
        text(199, 53, "@ichigo212", 13, MUTED),
        text(806, 53, "PUBLIC GITHUB ACTIVITY", 12, MINT, 650, "end"),
    ]

    svg.extend(panel(14, 91, 252, 141, "GitHub stats"))
    for i, (label, value) in enumerate(stats):
        y = 141 + i * 22
        svg.extend((text(30, y, label, 13, MUTED), text(250, y, f"{value:,}", 14, TEXT, 650, "end")))

    svg.extend(panel(278, 91, 230, 141, "Activity streak"))
    svg.extend((
        text(294, 151, f"{current}d", 27, MINT, 700),
        text(382, 151, f"{longest}d", 27, TEXT, 700),
        text(294, 173, "Current", 13, MUTED),
        text(382, 173, "Longest", 13, MUTED),
        text(294, 207, f"{len(days)} active days in 52 weeks", 13, MUTED),
    ))

    svg.extend(panel(520, 91, 306, 141, "Project languages"))
    if languages:
        top = languages.most_common(3)
        others = languages.total() - sum(size for _, size in top)
        entries = top + ([("Other", others)] if others else [])
        total = languages.total()
        x = 536
        for i, (name, size) in enumerate(entries):
            width = round(274 * size / total, 2)
            color = LANGUAGES[i]
            svg.append(rect(x, 127, width, 6, color, 2))
            y = 153 + 19 * i
            svg.extend((
                rect(536, y - 8, 8, 8, color, 2),
                text(551, y, name, 13, MUTED),
                text(810, y, f"{100 * size / total:.1f}%", 12, TEXT, 550, "end"),
            ))
            x += width
    else:
        svg.append(text(536, 150, "No public project language data", 13, MUTED))

    svg.extend(panel(14, 244, 494, 135, "Public activity"))
    svg.append(text(492, 270, "52 weeks", 12, MUTED, 400, "end"))
    for week in range(WEEK_COUNT):
        week_start = start + timedelta(weeks=week)
        x = 31 + week * 8.98
        if week == 0 or week_start.month != (week_start - timedelta(weeks=1)).month:
            svg.append(text(round(x, 1), 290, week_start.strftime("%b"), 8.5, MUTED))
        for day in range(7):
            count = days[week_start + timedelta(days=day)]
            svg.append(rect(round(x, 1), 298 + 9 * day, 7, 7, GRID[min(count, len(GRID) - 1)], 1.5))

    svg.extend(panel(520, 244, 306, 135, "Activity in 3D"))
    svg.append(text(810, 270, "12 weeks", 12, MUTED, 400, "end"))
    for week in range(WEEK_COUNT - 12, WEEK_COUNT):
        for day in range(7):
            count = days[start + timedelta(weeks=week, days=day)]
            x = 595 + (week - WEEK_COUNT + 12) * 12 - day * 7
            y = 304 + (week - WEEK_COUNT + 12) * 3 + day * 3
            svg.extend(tile(x, y, count))

    return "\n".join((*svg, "</g>", "</svg>", ""))
