#!/usr/bin/env python3
"""Generates metrics.languages.svg matching lowlighter/metrics styling.

Queries GitHub GraphQL `user(login: ...)` so it works cleanly with the default
Actions GITHUB_TOKEN across ALL public repositories (no personal access token needed).
"""

from __future__ import annotations

import html
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

USERNAME = os.environ.get("GITHUB_USERNAME", "binodbishwakarama-max")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_PATH = os.environ.get("OUTPUT_PATH", "metrics.languages.svg")
IGNORED_LANGS = {"HTML", "CSS", "Jupyter Notebook"}
MAX_LANGS = 8

QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        description
        stargazerCount
        forkCount
        diskUsage
        pushedAt
        releases { totalCount }
        pullRequests(states: MERGED) { totalCount }
        primaryLanguage { name color }
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      contributionCalendar { totalContributions }
    }
  }
}
"""


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "metrics-languages-card",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {e.code}: {body}") from e

    if "errors" in data and not data.get("data"):
        raise RuntimeError(f"GitHub GraphQL errors: {data['errors']}")
    return data["data"]["user"]


def format_bytes(size: int) -> str:
    if size >= 1_000_000:
        return f"{size / 1_000_000:.2f} MB"
    if size >= 1_000:
        return f"{size / 1_000:.1f} kB"
    return f"{size} B"


def format_kb(kb: int) -> str:
    if kb >= 1_000:
        return f"{kb / 1_000:.1f} MB"
    return f"{kb} kB"


def build_svg(user: dict) -> str:
    repos_info = user["repositories"]
    repos = repos_info["nodes"]
    public_count = repos_info["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repos)
    total_forks = sum(r["forkCount"] for r in repos)
    total_releases = sum(r["releases"]["totalCount"] for r in repos)
    total_merged_prs = sum(r["pullRequests"]["totalCount"] for r in repos)
    total_disk_kb = sum((r["diskUsage"] or 0) for r in repos)
    total_contribs = user["contributionsCollection"]["contributionCalendar"]["totalContributions"]

    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in IGNORED_LANGS:
                continue
            lang_sizes[name] = lang_sizes.get(name, 0) + edge["size"]
            lang_colors[name] = edge["node"]["color"] or "#58a6ff"

    all_langs_sorted = sorted(lang_sizes.items(), key=lambda x: -x[1])
    total_bytes = sum(v for _, v in all_langs_sorted) or 1
    top_langs = all_langs_sorted[:MAX_LANGS]
    top_total = sum(v for _, v in top_langs) or 1

    # Stacked horizontal language bar (444px wide inside 480px SVG)
    bar_x = 18
    bar_y = 60
    bar_w = 444
    bar_h = 10
    cur_x = float(bar_x)
    bar_rects = []
    for idx, (name, size) in enumerate(top_langs):
        seg_w = (size / top_total) * bar_w
        if idx == len(top_langs) - 1:
            seg_w = (bar_x + bar_w) - cur_x
        if seg_w <= 0:
            continue
        col = html.escape(lang_colors[name])
        bar_rects.append(
            f'<rect x="{cur_x:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="{bar_h}" fill="{col}">'
            f'<title>{html.escape(name)}: {size * 100 / total_bytes:.2f}%</title></rect>'
        )
        cur_x += seg_w

    # 2-column language legend
    legend_items = []
    for idx, (name, size) in enumerate(top_langs):
        col_idx = idx % 2
        row_idx = idx // 2
        lx = 22 + col_idx * 226
        ly = 90 + row_idx * 26
        pct = size * 100 / total_bytes
        color = html.escape(lang_colors[name])
        bstr = format_bytes(size)
        legend_items.append(
            f'<g transform="translate({lx},{ly})">'
            f'<circle cx="5" cy="4" r="5" fill="{color}"/>'
            f'<text x="16" y="8" class="label">{html.escape(name)}</text>'
            f'<text x="206" y="8" text-anchor="end" class="meta">{pct:.1f}% · {bstr}</text>'
            f'</g>'
        )

    rows_count = (len(top_langs) + 1) // 2
    repo_section_y = 94 + rows_count * 26 + 10

    # Recently active & starred repos (top 3)
    def repo_score(r: dict) -> tuple:
        return (r["stargazerCount"], r["releases"]["totalCount"], r["pushedAt"] or "")

    top_repos = sorted(
        [r for r in repos if r["name"] != USERNAME],
        key=repo_score,
        reverse=True,
    )[:3]

    top_repo_svg = []
    for i, r in enumerate(top_repos):
        ry = repo_section_y + 90 + i * 24
        pname = html.escape(r["name"])
        plang = r["primaryLanguage"]["name"] if r["primaryLanguage"] else "Multi"
        pcol = html.escape((r["primaryLanguage"]["color"] if r["primaryLanguage"] else None) or "#8b949e")
        stars = r["stargazerCount"]
        rel = r["releases"]["totalCount"]
        badge_parts = [plang]
        if stars > 0:
            badge_parts.append(f"★ {stars}")
        if rel > 0:
            badge_parts.append(f"{rel} rel")
        right_txt = html.escape(" · ".join(badge_parts))
        top_repo_svg.append(
            f'<g transform="translate(22,{ry})">'
            f'<circle cx="5" cy="4" r="4" fill="{pcol}"/>'
            f'<text x="15" y="8" class="repo-name">{pname}</text>'
            f'<text x="434" y="8" text-anchor="end" class="meta">{right_txt}</text>'
            f'</g>'
        )

    updated_str = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    footer_y = repo_section_y + 90 + len(top_repos) * 24 + 22
    height = footer_y + 16

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="480" height="{height}" viewBox="0 0 480 {height}">
  <defs>
    <clipPath id="barClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5" ry="5"/>
    </clipPath>
  </defs>
  <style>
    svg {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      color: #777;
    }}
    .heading {{
      font-size: 16px;
      font-weight: 400;
      fill: #0366d6;
    }}
    .sub {{
      font-size: 13px;
      font-weight: 600;
      fill: #0366d6;
    }}
    .label {{
      font-size: 12.5px;
      font-weight: 600;
      fill: #777;
    }}
    .repo-name {{
      font-size: 12.5px;
      font-weight: 600;
      fill: #777;
    }}
    .stat {{
      font-size: 12.5px;
      fill: #777;
    }}
    .meta {{
      font-size: 11px;
      fill: #8b949e;
    }}
    .icon {{
      fill: #959da5;
    }}
    .bar-bg {{
      fill: rgba(125, 133, 144, 0.2);
    }}
    .divider {{
      stroke: rgba(125, 133, 144, 0.22);
      stroke-width: 1;
    }}
    .footer {{
      font-size: 10px;
      font-style: italic;
      fill: #666;
    }}
    @media (prefers-color-scheme: dark) {{
      .heading, .sub {{ fill: #58a6ff; }}
      .label, .repo-name, .stat {{ fill: #c9d1d9; }}
      .meta {{ fill: #8b949e; }}
      .footer {{ fill: #8b949e; }}
    }}
  </style>

  <!-- Languages Heading -->
  <g transform="translate(18, 14)">
    <path class="icon" fill-rule="evenodd" d="M1.5 2.75a.25.25 0 01.25-.25h12.5a.25.25 0 01.25.25v8.5a.25.25 0 01-.25.25h-6.5a.75.75 0 00-.53.22L4.5 14.44v-2.19a.75.75 0 00-.75-.75h-2a.25.25 0 01-.25-.25v-8.5zM1.75 1A1.75 1.75 0 000 2.75v8.5C0 12.216.784 13 1.75 13H3v1.543a1.457 1.457 0 002.487 1.03L8.061 13h6.189A1.75 1.75 0 0016 11.25v-8.5A1.75 1.75 0 0014.25 1H1.75zm5.03 3.47a.75.75 0 010 1.06L5.31 7l1.47 1.47a.75.75 0 01-1.06 1.06l-2-2a.75.75 0 010-1.06l2-2a.75.75 0 011.06 0zm2.44 0a.75.75 0 000 1.06L10.69 7 9.22 8.47a.75.75 0 001.06 1.06l2-2a.75.75 0 000-1.06l-2-2a.75.75 0 00-1.06 0z"/>
    <text x="24" y="13" class="heading">{len(all_langs_sorted)} Languages ({format_bytes(total_bytes)} code)</text>
  </g>
  <text x="18" y="49" class="meta">Most used languages across {public_count} public repositories (excl. HTML, CSS, Notebooks)</text>

  <!-- Proportional Language Bar -->
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5" ry="5" class="bar-bg"/>
  <g clip-path="url(#barClip)">
    {"".join(bar_rects)}
  </g>

  <!-- 2-Column Legend -->
  {"".join(legend_items)}

  <line x1="18" y1="{repo_section_y - 6}" x2="462" y2="{repo_section_y - 6}" class="divider"/>

  <!-- Public Repositories Summary -->
  <g transform="translate(18, {repo_section_y + 4})">
    <path class="icon" fill-rule="evenodd" d="M2 2.5A2.5 2.5 0 014.5 0h8.75a.75.75 0 01.75.75v12.5a.75.75 0 01-.75.75h-2.5a.75.75 0 110-1.5h1.75v-2h-8a1 1 0 00-.714 1.7.75.75 0 01-1.072 1.05A2.495 2.495 0 012 11.5v-9zm10.5-1V9h-8c-.356 0-.694.074-1 .208V2.5a1 1 0 011-1h8zM5 12.25v3.25a.25.25 0 00.4.2l1.45-1.087a.25.25 0 01.3 0L8.6 15.7a.25.25 0 00.4-.2v-3.25a.25.25 0 00-.25-.25h-3.5a.25.25 0 00-.25.25z"/>
    <text x="24" y="13" class="heading">{public_count} Public Repositories</text>
  </g>

  <g transform="translate(22, {repo_section_y + 34})">
    <text x="0" y="0" class="stat">★ {total_stars} Stars</text>
    <text x="108" y="0" class="stat">⑂ {total_forks} Forks</text>
    <text x="208" y="0" class="stat">◈ {total_releases} Releases</text>
    <text x="322" y="0" class="stat">⎇ {total_merged_prs} Merged PRs</text>
  </g>
  <g transform="translate(22, {repo_section_y + 54})">
    <text x="0" y="0" class="meta">{total_contribs} contributions this year · {format_kb(total_disk_kb)} total public disk usage</text>
  </g>

  <text x="22" y="{repo_section_y + 78}" class="sub">Highlighted Repositories</text>
  {"".join(top_repo_svg)}

  <text x="462" y="{footer_y}" text-anchor="end" class="footer">Last updated {updated_str} via GitHub GraphQL</text>
</svg>
'''


def main() -> int:
    if not TOKEN:
        print("Error: GITHUB_TOKEN environment variable is required.", file=sys.stderr)
        return 1
    user = fetch_github_data(USERNAME, TOKEN)
    svg = build_svg(user)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote {OUTPUT_PATH} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
