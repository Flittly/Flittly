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

FALLBACK_LANG_COLORS = {
    "Java": "#B07219",
    "Python": "#3572A5",
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "Vue": "#41B883",
    "HTML": "#E34C26",
    "CSS": "#563D7C",
    "Shell": "#89E051",
    "Dockerfile": "#384D54",
    "Go": "#00ADD8",
    "C++": "#F34B7D",
    "C": "#555555",
    "SQL": "#E38C00",
    "Other": "#94A3B8",
}

THEMES = {
    "dark": {
        "bg_start": "#0B1120",
        "bg_mid": "#11192E",
        "bg_end": "#0E172A",
        "border": "#24324B",
        "tile_bg": "#152036",
        "tile_border": "#253552",
        "title": "#F8FAFC",
        "subtitle": "#94A3B8",
        "text": "#E2E8F0",
        "muted": "#8B9BB4",
        "pill_bg": "#162238",
        "pill_border": "#2A3B59",
        "pill_text": "#93C5FD",
        "track": "#1E293B",
        "glow": "#38BDF8",
        "glow_opacity": "0.14",
        "accents": ["#FBBF24", "#34D399", "#A78BFA", "#38BDF8", "#FB7185", "#2DD4BF"],
    },
    "light": {
        "bg_start": "#FFFFFF",
        "bg_mid": "#F7FAFF",
        "bg_end": "#EEF5FF",
        "border": "#D5E3F3",
        "tile_bg": "#FFFFFF",
        "tile_border": "#DCE6F2",
        "title": "#0F172A",
        "subtitle": "#64748B",
        "text": "#1E293B",
        "muted": "#64748B",
        "pill_bg": "#EBF5FF",
        "pill_border": "#BFDBFE",
        "pill_text": "#0369A1",
        "track": "#E2E8F0",
        "glow": "#0EA5E9",
        "glow_opacity": "0.10",
        "accents": ["#D97706", "#059669", "#7C3AED", "#0284C7", "#E11D48", "#0D9488"],
    },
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
              color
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
    lang_colors: dict[str, str] = {}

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
                color = node.get("color")
                if not name or size <= 0:
                    continue
                lang_sizes[name] = lang_sizes.get(name, 0) + size
                if color and name not in lang_colors:
                    lang_colors[name] = color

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
                    "color": lang_colors.get(name) or FALLBACK_LANG_COLORS.get(name, "#38BDF8"),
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
                        "color": FALLBACK_LANG_COLORS["Other"],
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


def render_stats_svg(stats: dict[str, Any], mode: str, pending: bool = False) -> str:
    t = THEMES[mode]
    uid = f"st_{mode}"
    username = html.escape(stats["username"])

    tiles = [
        ("Total Stars", "收获星标", "--" if pending else format_num(stats["stars"]), t["accents"][0]),
        ("Yearly Contribs", "近一年贡献", "--" if pending else format_num(stats["yearly_contributions"]), t["accents"][1]),
        ("Pull Requests", "合并请求", "--" if pending else format_num(stats["prs"]), t["accents"][2]),
        ("Owned Repos", "原创仓库", "--" if pending else format_num(stats["repos"]), t["accents"][3]),
        ("Best Streak", "最长连续", "--" if pending else f"{stats['best_streak']}d", t["accents"][4]),
        ("Followers", "关注者", "--" if pending else format_num(stats["followers"]), t["accents"][5]),
    ]

    # 3 columns x 2 rows inside 440 x 252 card
    tile_w = 124
    tile_h = 68
    gap_x = 12
    gap_y = 12
    start_x = 22
    start_y = 66

    tiles_svg = []
    for i, (en_label, zh_label, value, accent) in enumerate(tiles):
        col = i % 3
        row = i // 3
        tx = start_x + col * (tile_w + gap_x)
        ty = start_y + row * (tile_h + gap_y)
        tiles_svg.append(
            f"""    <g transform="translate({tx}, {ty})">
      <rect width="{tile_w}" height="{tile_h}" rx="11" fill="{t['tile_bg']}" stroke="{t['tile_border']}" stroke-width="1"/>
      <rect x="0" y="12" width="3" height="24" rx="1.5" fill="{accent}"/>
      <text x="12" y="24" class="sans" font-size="10.5" font-weight="600" fill="{t['subtitle']}">{html.escape(en_label)}</text>
      <text x="12" y="47" class="mono" font-size="19" font-weight="700" fill="{t['title']}">{html.escape(value)}</text>
      <text x="12" y="61" class="sans" font-size="10" fill="{t['muted']}">{html.escape(zh_label)}</text>
    </g>"""
        )

    footer_left = (
        "Waiting for first GitHub Actions sync..."
        if pending
        else f"Updated {html.escape(stats['updated_at'])}"
    )
    footer_right = (
        "AUTO-SYNC"
        if pending
        else f"Current Streak: {stats['current_streak']}d"
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="440" height="252" viewBox="0 0 440 252" role="img" aria-label="GitHub Overview - {mode}">
  <defs>
    <linearGradient id="{uid}_bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['bg_start']}"/>
      <stop offset="55%" stop-color="{t['bg_mid']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}"/>
    </linearGradient>
    <radialGradient id="{uid}_glow" cx="88%" cy="14%" r="52%">
      <stop offset="0%" stop-color="{t['glow']}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="100%" stop-color="{t['bg_start']}" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="{uid}_clip">
      <rect x="1" y="1" width="438" height="250" rx="16"/>
    </clipPath>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, "JetBrains Mono", Menlo, Consolas, monospace; }}
  </style>

  <g clip-path="url(#{uid}_clip)">
    <rect x="1" y="1" width="438" height="250" fill="url(#{uid}_bg)"/>
    <rect x="1" y="1" width="438" height="250" fill="url(#{uid}_glow)"/>

    <!-- Header -->
    <circle cx="30" cy="31" r="4.5" fill="{t['accents'][3]}"/>
    <text x="42" y="36" class="sans" font-size="15" font-weight="700" fill="{t['title']}">GitHub Overview</text>
    <text x="178" y="35.5" class="sans" font-size="11.5" font-weight="500" fill="{t['subtitle']}">· 开源数据总览</text>

    <rect x="342" y="19" width="76" height="22" rx="11" fill="{t['pill_bg']}" stroke="{t['pill_border']}" stroke-width="1"/>
    <text x="380" y="33.5" text-anchor="middle" class="mono" font-size="10.5" font-weight="600" fill="{t['pill_text']}">@{username}</text>

    <!-- Metric Tiles -->
{chr(10).join(tiles_svg)}

    <!-- Footer Status -->
    <line x1="22" y1="221" x2="418" y2="221" stroke="{t['tile_border']}" stroke-width="1"/>
    <circle cx="27" cy="236" r="3" fill="{t['accents'][1]}"/>
    <text x="36" y="239.5" class="mono" font-size="10" fill="{t['muted']}">{footer_left}</text>
    <text x="418" y="239.5" text-anchor="end" class="mono" font-size="10" font-weight="600" fill="{t['pill_text']}">{footer_right}</text>
  </g>
  <rect x="1" y="1" width="438" height="250" rx="16" fill="none" stroke="{t['border']}" stroke-width="1.2"/>
</svg>
"""


def render_langs_svg(stats: dict[str, Any], mode: str, pending: bool = False) -> str:
    t = THEMES[mode]
    uid = f"lg_{mode}"
    langs = stats.get("languages", [])

    bar_x = 22
    bar_y = 66
    bar_w = 396
    bar_h = 10

    segments = []
    if pending or not langs:
        segments.append(
            f'<rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" fill="{t["track"]}"/>'
        )
    else:
        curr_x = float(bar_x)
        total_pct = sum(item["pct"] for item in langs) or 100.0
        for idx, item in enumerate(langs):
            seg_w = bar_w * (item["pct"] / total_pct)
            if idx == len(langs) - 1:
                seg_w = max(0.0, (bar_x + bar_w) - curr_x)
            segments.append(
                f'<rect x="{curr_x:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="{bar_h}" fill="{html.escape(item["color"])}"/>'
            )
            curr_x += seg_w

    items_svg = []
    if pending or not langs:
        msg_en = "Waiting for first GitHub Actions sync..." if pending else "No public language data found yet."
        msg_zh = "推送到 GitHub 后 Actions 将自动同步真实语言分布" if pending else "暂无公开仓库语言数据"
        items_svg.append(
            f"""    <rect x="22" y="96" width="396" height="106" rx="12" fill="{t['tile_bg']}" stroke="{t['tile_border']}" stroke-width="1"/>
    <text x="220" y="142" text-anchor="middle" class="sans" font-size="13" font-weight="600" fill="{t['text']}">{msg_en}</text>
    <text x="220" y="166" text-anchor="middle" class="sans" font-size="11.5" fill="{t['subtitle']}">{msg_zh}</text>"""
        )
    else:
        col_w = 190
        row_h = 37
        gap_x = 16
        start_x = 22
        start_y = 94
        for idx, item in enumerate(langs[:6]):
            col = idx % 2
            row = idx // 2
            ix = start_x + col * (col_w + gap_x)
            iy = start_y + row * row_h
            name = html.escape(item["name"])
            if len(name) > 15:
                name = name[:14] + "…"
            pct_str = f"{item['pct']:.1f}%"
            color = html.escape(item["color"])
            mini_w = max(4.0, (col_w - 20) * min(item["pct"], 100.0) / 100.0)
            items_svg.append(
                f"""    <g transform="translate({ix}, {iy})">
      <rect width="{col_w}" height="31" rx="8" fill="{t['tile_bg']}" stroke="{t['tile_border']}" stroke-width="1"/>
      <circle cx="13" cy="12" r="4" fill="{color}"/>
      <text x="23" y="15.5" class="sans" font-size="11.5" font-weight="600" fill="{t['text']}">{name}</text>
      <text x="{col_w - 10}" y="15.5" text-anchor="end" class="mono" font-size="10.5" font-weight="600" fill="{t['subtitle']}">{pct_str}</text>
      <rect x="10" y="22" width="{col_w - 20}" height="3.5" rx="1.75" fill="{t['track']}"/>
      <rect x="10" y="22" width="{mini_w:.1f}" height="3.5" rx="1.75" fill="{color}"/>
    </g>"""
            )

    footer_left = (
        "Auto-generated from owned non-fork repos"
        if not pending
        else "GitHub Actions · Daily Scheduled Sync"
    )
    footer_right = (
        f"{stats['repos']} Repos"
        if not pending
        else "READY"
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="440" height="252" viewBox="0 0 440 252" role="img" aria-label="Top Languages - {mode}">
  <defs>
    <linearGradient id="{uid}_bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['bg_start']}"/>
      <stop offset="55%" stop-color="{t['bg_mid']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}"/>
    </linearGradient>
    <radialGradient id="{uid}_glow" cx="15%" cy="15%" r="55%">
      <stop offset="0%" stop-color="{t['accents'][2]}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="100%" stop-color="{t['bg_start']}" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="{uid}_clip">
      <rect x="1" y="1" width="438" height="250" rx="16"/>
    </clipPath>
    <clipPath id="{uid}_barclip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5"/>
    </clipPath>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, "JetBrains Mono", Menlo, Consolas, monospace; }}
  </style>

  <g clip-path="url(#{uid}_clip)">
    <rect x="1" y="1" width="438" height="250" fill="url(#{uid}_bg)"/>
    <rect x="1" y="1" width="438" height="250" fill="url(#{uid}_glow)"/>

    <!-- Header -->
    <circle cx="30" cy="31" r="4.5" fill="{t['accents'][2]}"/>
    <text x="42" y="36" class="sans" font-size="15" font-weight="700" fill="{t['title']}">Top Languages</text>
    <text x="166" y="35.5" class="sans" font-size="11.5" font-weight="500" fill="{t['subtitle']}">· 常用语言分布</text>

    <rect x="334" y="19" width="84" height="22" rx="11" fill="{t['pill_bg']}" stroke="{t['pill_border']}" stroke-width="1"/>
    <text x="376" y="33.5" text-anchor="middle" class="mono" font-size="10" font-weight="600" fill="{t['pill_text']}">BY BYTES</text>

    <!-- Segmented Distribution Bar -->
    <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5" fill="{t['track']}"/>
    <g clip-path="url(#{uid}_barclip)">
      {"".join(segments)}
    </g>

    <!-- Language Breakdown -->
{chr(10).join(items_svg)}

    <!-- Footer Status -->
    <line x1="22" y1="221" x2="418" y2="221" stroke="{t['tile_border']}" stroke-width="1"/>
    <circle cx="27" cy="236" r="3" fill="{t['accents'][5]}"/>
    <text x="36" y="239.5" class="mono" font-size="10" fill="{t['muted']}">{footer_left}</text>
    <text x="418" y="239.5" text-anchor="end" class="mono" font-size="10" font-weight="600" fill="{t['pill_text']}">{footer_right}</text>
  </g>
  <rect x="1" y="1" width="438" height="250" rx="16" fill="none" stroke="{t['border']}" stroke-width="1.2"/>
</svg>
"""


def render_wide_placeholder_svg(title_en: str, title_zh: str, desc_zh: str, mode: str) -> str:
    t = THEMES[mode]
    uid = f"ph_{mode}_{abs(hash(title_en)) % 10000}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="900" height="170" viewBox="0 0 900 170" role="img" aria-label="{html.escape(title_en)} - {mode}">
  <defs>
    <linearGradient id="{uid}_bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['bg_start']}"/>
      <stop offset="55%" stop-color="{t['bg_mid']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}"/>
    </linearGradient>
    <clipPath id="{uid}_clip">
      <rect x="1" y="1" width="898" height="168" rx="16"/>
    </clipPath>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, "JetBrains Mono", Menlo, Consolas, monospace; }}
  </style>
  <g clip-path="url(#{uid}_clip)">
    <rect x="1" y="1" width="898" height="168" fill="url(#{uid}_bg)"/>
    <rect x="330" y="30" width="240" height="24" rx="12" fill="{t['pill_bg']}" stroke="{t['pill_border']}" stroke-width="1"/>
    <text x="450" y="45.5" text-anchor="middle" class="mono" font-size="10.5" font-weight="600" fill="{t['pill_text']}">GITHUB ACTIONS · AUTO GENERATED</text>
    <text x="450" y="92" text-anchor="middle" class="sans" font-size="18" font-weight="700" fill="{t['title']}">{html.escape(title_en)} · {html.escape(title_zh)}</text>
    <text x="450" y="122" text-anchor="middle" class="sans" font-size="13" fill="{t['subtitle']}">{html.escape(desc_zh)}</text>
  </g>
  <rect x="1" y="1" width="898" height="168" rx="16" fill="none" stroke="{t['border']}" stroke-width="1.2"/>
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
                {"name": "Java", "pct": 46.8, "color": "#B07219"},
                {"name": "Python", "pct": 24.5, "color": "#3572A5"},
                {"name": "TypeScript", "pct": 14.2, "color": "#3178C6"},
                {"name": "Vue", "pct": 8.4, "color": "#41B883"},
                {"name": "Shell", "pct": 3.7, "color": "#89E051"},
                {"name": "Other", "pct": 2.4, "color": "#94A3B8"},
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
