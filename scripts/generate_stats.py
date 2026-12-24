#!/usr/bin/env python3
"""
Generate cohesive Dark & Light GitHub Profile SVG cards locally via GitHub Actions.
Zero external dependencies (Python 3 standard library only).

Outputs in --output-dir (default: assets/generated):
  - stats-dark.svg / stats-light.svg
  - langs-dark.svg / langs-light.svg
  (And in --init mode, also creates clean placeholder SVGs for contrib-3d & snake
   so the README has zero broken images before the first GitHub Actions run completes.)
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

GRAPHQL_ENDPOINT = "https://api.github.com/graphql"

THEMES = {
    "dark": {"bg": "#101c1c", "ink": "#f6f5df", "muted": "#a4c8b9", "accent": "#ff6334"},
    "light": {"bg": "#f4f2e5", "ink": "#112825", "muted": "#365f53", "accent": "#ec4611"},
}

USER_OVERVIEW_QUERY = """
query($username: String!, $cursor: String) {
  user(login: $username) {
    login
    name
    followers {
      totalCount
    }
    pullRequests {
      totalCount
    }
    issues {
      totalCount
    }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    repositories(
      first: 100
      after: $cursor
      ownerAffiliations: OWNER
      isFork: false
      orderBy: {field: STARGAZERS, direction: DESC}
    ) {
      totalCount
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        name
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""


def graphql_request(token: str, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_ENDPOINT,
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Flittly-Profile-Stats-Generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {body}") from exc

    if "errors" in data and not data.get("data"):
        raise RuntimeError(f"GitHub GraphQL error: {data['errors']}")
    return data["data"]


def compute_streaks(days: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (best_streak, current_streak) from chronological contribution days."""
    if not days:
        return 0, 0
    best = 0
    run = 0
    for day in days:
        if day.get("contributionCount", 0) > 0:
            run += 1
            if run > best:
                best = run
        else:
            run = 0

    # Current streak: allow today to have 0 commits so an active streak isn't reset mid-day
    idx = len(days) - 1
    if idx >= 0 and days[idx].get("contributionCount", 0) == 0:
        idx -= 1
    current = 0
    while idx >= 0 and days[idx].get("contributionCount", 0) > 0:
        current += 1
        idx -= 1
    return best, current


def fetch_github_stats(username: str, token: str) -> dict[str, Any]:
    cursor = None
    total_stars = 0
    owned_repos = 0
    followers = 0
    total_prs = 0
    yearly_contribs = 0
    best_streak = 0
    current_streak = 0
    lang_sizes: dict[str, int] = {}

    first_page = True
    while True:
        data = graphql_request(token, USER_OVERVIEW_QUERY, {"username": username, "cursor": cursor})
        user = data.get("user")
        if not user:
            raise RuntimeError(f"GitHub user '{username}' not found.")

        if first_page:
            followers = user["followers"]["totalCount"]
            total_prs = user["pullRequests"]["totalCount"]
            cal = user["contributionsCollection"]["contributionCalendar"]
            yearly_contribs = cal["totalContributions"]
            days = [
                day
                for week in cal.get("weeks", [])
                for day in week.get("contributionDays", [])
            ]
            best_streak, current_streak = compute_streaks(days)
            owned_repos = user["repositories"]["totalCount"]
            first_page = False

        repos = user["repositories"]
        for repo in repos.get("nodes", []):
            if not repo:
                continue
            total_stars += repo.get("stargazerCount", 0)
            for edge in repo.get("languages", {}).get("edges", []):
                size = edge.get("size", 0)
                node = edge.get("node") or {}
                name = node.get("name")
                if not name or size <= 0:
                    continue
                lang_sizes[name] = lang_sizes.get(name, 0) + size

        page_info = repos.get("pageInfo", {})
        if page_info.get("hasNextPage") and page_info.get("endCursor"):
            cursor = page_info["endCursor"]
        else:
            break

    total_bytes = sum(lang_sizes.values())
    sorted_langs = sorted(lang_sizes.items(), key=lambda item: item[1], reverse=True)
    top_languages: list[dict[str, Any]] = []
    if total_bytes > 0:
        primary = sorted_langs[:5] if len(sorted_langs) > 6 else sorted_langs[:6]
        used_bytes = 0
        for name, size in primary:
            used_bytes += size
            pct = (size / total_bytes) * 100.0
            top_languages.append(
                {
                    "name": name,
                    "pct": pct,
                }
            )
        if len(sorted_langs) > 6:
            other_bytes = total_bytes - used_bytes
            other_pct = (other_bytes / total_bytes) * 100.0
            if other_pct >= 0.1:
                top_languages.append(
                    {
                        "name": "Other",
                        "pct": other_pct,
                    }
                )

    cst = dt.timezone(dt.timedelta(hours=8))
    updated_at = dt.datetime.now(cst).strftime("%Y-%m-%d %H:%M UTC+8")

    return {
        "username": username,
        "stars": total_stars,
        "yearly_contributions": yearly_contribs,
        "prs": total_prs,
        "repos": owned_repos,
        "best_streak": best_streak,
        "current_streak": current_streak,
        "followers": followers,
        "languages": top_languages,
        "updated_at": updated_at,
    }


def format_num(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 10_000:
        return f"{value / 1_000:.1f}k"
    return f"{value:,}"


def panel(mode: str, title: str, note: str, content: str) -> str:
    t = THEMES[mode]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="480" height="260" viewBox="0 0 480 260" role="img" aria-label="{title}">
  <rect width="480" height="260" fill="{t['bg']}"/>
  <path d="M24 38L32 22L40 38L32 35Z" fill="{t['accent']}"/>
  <path d="M24 55H456M24 51V59M456 51V59" stroke="{t['muted']}" opacity=".55"/>
  <g font-family="Consolas, 'Courier New', monospace" font-size="16" fill="{t['ink']}">
    <text x="51" y="37" font-weight="bold" letter-spacing="2">{title}</text>
    <text x="456" y="36" text-anchor="end" font-size="14" fill="{t['muted']}">{html.escape(note)}</text>
{content}
  </g>
</svg>
"""


def render_stats_svg(stats: dict[str, Any], mode: str, pending: bool = False) -> str:
    t = THEMES[mode]
    annual = "--" if pending else format_num(stats["yearly_contributions"])
    rows = [
        f'    <text x="22" y="117" font-family="Arial, sans-serif" font-size="60" font-weight="900" font-style="italic">{annual}</text>',
        f'    <text x="456" y="112" text-anchor="end">Contributions / year</text>',
        f'    <path d="M24 132H456" stroke="{t["muted"]}" opacity=".3"/>',
    ]
    metrics = [
        ("Stars", "stars"), ("Repos", "repos"), ("Pull requests", "prs"),
        ("Followers", "followers"), ("Streak", "current_streak"), ("Best streak", "best_streak"),
    ]
    for i, (label, key) in enumerate(metrics):
        x, y = 24 + 150 * (i % 3), 166 + 55 * (i // 3)
        value = "--" if pending else format_num(stats[key])
        if not pending and key.endswith("_streak"):
            value += "d"
        rows.append(f'    <text x="{x}" y="{y}" font-size="26" font-weight="bold">{value}</text>')
        rows.append(f'    <text x="{x}" y="{y+18}" fill="{t["muted"]}" font-size="15">{label}</text>')
    return panel(mode, "GITHUB", stats["updated_at"][:10], "\n".join(rows))


def render_langs_svg(stats: dict[str, Any], mode: str, pending: bool = False) -> str:
    t = THEMES[mode]
    langs = stats.get("languages", [])
    rows = []
    if pending or not langs:
        message = "Awaiting first sync" if pending else "No language data"
        rows.append(f'    <text x="24" y="155">{message}</text>')
    else:
        # Scale all bars to the leading language so small shares remain visible.
        peak = max(item["pct"] for item in langs) or 1
        for i, item in enumerate(langs):
            y = 88 + i * 30
            name = item["name"]
            label = html.escape(name if len(name) <= 15 else name[:14] + "…")
            pct = item["pct"]
            width = 208 * pct / peak
            color = t["accent"] if i == 0 else t["muted"]
            rows.append(f'    <text x="24" y="{y}">{label}</text>')
            rows.append(f'    <rect x="176" y="{y-11}" width="{width:.2f}" height="9" fill="{color}"/>')
            rows.append(f'    <text x="456" y="{y}" text-anchor="end">{pct:.1f}%</text>')
    return panel(mode, "LANGUAGES", "BY BYTES", "\n".join(rows))


def render_wide_placeholder_svg(title_en: str, title_zh: str, desc_zh: str, mode: str) -> str:
    t = THEMES[mode]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="170" viewBox="0 0 900 170" role="img" aria-label="{html.escape(title_en)}">
  <rect width="900" height="170" fill="{t['bg']}"/>
  <g font-family="sans-serif" text-anchor="middle">
    <text x="450" y="78" font-size="20" fill="{t['ink']}">{html.escape(title_zh)}</text>
    <text x="450" y="110" font-size="15" fill="{t['muted']}">{html.escape(desc_zh)}</text>
  </g>
</svg>
"""


def write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Dark & Light GitHub profile stat SVG cards.")
    parser.add_argument("--username", default=os.environ.get("GITHUB_USERNAME", "Flittly"))
    parser.add_argument("--output-dir", default="assets/generated")
    parser.add_argument("--init", action="store_true", help="Write clean initial placeholder SVGs without API call.")
    parser.add_argument("--demo", action="store_true", help="Write sample preview SVGs (for local visual QA only).")
    args = parser.parse_args()

    out = args.output_dir
    os.makedirs(out, exist_ok=True)

    if args.init:
        empty_stats = {
            "username": args.username,
            "stars": 0,
            "yearly_contributions": 0,
            "prs": 0,
            "repos": 0,
            "best_streak": 0,
            "current_streak": 0,
            "followers": 0,
            "languages": [],
            "updated_at": "",
        }
        for mode in ("dark", "light"):
            write_text(os.path.join(out, f"stats-{mode}.svg"), render_stats_svg(empty_stats, mode, pending=True))
            write_text(os.path.join(out, f"langs-{mode}.svg"), render_langs_svg(empty_stats, mode, pending=True))
            write_text(
                os.path.join(out, f"contrib-3d-{mode}.svg"),
                render_wide_placeholder_svg(
                    "3D Contribution Terrain",
                    "3D 全年贡献地形图",
                    "推送到 main 分支或手动触发 Actions 后将自动生成 3D 贡献地形图",
                    mode,
                ),
            )
            write_text(
                os.path.join(out, f"snake-{mode}.svg"),
                render_wide_placeholder_svg(
                    "Contribution Snake",
                    "提交记录贪吃蛇动画",
                    "推送到 main 分支或手动触发 Actions 后将自动生成动态贪吃蛇 SVG",
                    mode,
                ),
            )
        print(f"Initialized clean placeholder SVGs in {out}")
        return 0

    if args.demo:
        demo_stats = {
            "username": args.username,
            "stars": 128,
            "yearly_contributions": 842,
            "prs": 36,
            "repos": 24,
            "best_streak": 19,
            "current_streak": 6,
            "followers": 42,
            "languages": [
                {"name": "Java", "pct": 46.8},
                {"name": "Python", "pct": 24.5},
                {"name": "TypeScript", "pct": 14.2},
                {"name": "Vue", "pct": 8.4},
                {"name": "Shell", "pct": 3.7},
                {"name": "Other", "pct": 2.4},
            ],
            "updated_at": "2026-12-24 15:00 UTC+8",
        }
        for mode in ("dark", "light"):
            write_text(os.path.join(out, f"stats-{mode}.svg"), render_stats_svg(demo_stats, mode, pending=False))
            write_text(os.path.join(out, f"langs-{mode}.svg"), render_langs_svg(demo_stats, mode, pending=False))
        print(f"Generated demo preview SVGs in {out}")
        return 0

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        print("Error: GITHUB_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    stats = fetch_github_stats(args.username, token)
    for mode in ("dark", "light"):
        write_text(os.path.join(out, f"stats-{mode}.svg"), render_stats_svg(stats, mode, pending=False))
        write_text(os.path.join(out, f"langs-{mode}.svg"), render_langs_svg(stats, mode, pending=False))

    print(
        f"Updated stats SVGs for @{args.username}: "
        f"{stats['stars']} stars, {stats['yearly_contributions']} yearly contribs, "
        f"{stats['repos']} owned repos, {len(stats['languages'])} languages."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
