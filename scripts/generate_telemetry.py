#!/usr/bin/env python3
"""Generate self-hosted FIG.03 GitHub telemetry SVGs (dark & light) using stdlib only.

Reads live data from GitHub's GraphQL API via GITHUB_TOKEN so the README never
depends on flaky third-party stats proxies.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GH_USERNAME", "0xakhii")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT_DIR = Path(__file__).resolve().parent.parent / "assets"

FONT_MONO = "ui-monospace, 'SFMono-Regular', 'JetBrains Mono', 'Menlo', 'Liberation Mono', 'Consolas', monospace"

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "surface": "#12171f",
        "line": "#242d38",
        "line_strong": "#374454",
        "ink": "#e6edf3",
        "ink_muted": "#8b949e",
        "ink_dim": "#768390",
        "accent": "#56d4dd",
        "warm": "#e3a857",
        "heat": ["#161b22", "#133a42", "#1d606a", "#2f95a1", "#56d4dd"],
        "lang": ["#56d4dd", "#e3a857", "#6f8fa8", "#486173", "#32424f", "#242d38"],
    },
    "light": {
        "bg": "#ffffff",
        "surface": "#f6f8fa",
        "line": "#d6dde5",
        "line_strong": "#b2becb",
        "ink": "#14191f",
        "ink_muted": "#57606a",
        "ink_dim": "#66707a",
        "accent": "#09717c",
        "warm": "#a86411",
        "heat": ["#edf1f5", "#bfe4e7", "#74c2c9", "#2c9aa4", "#09717c"],
        "lang": ["#09717c", "#a86411", "#4b6d85", "#7a95a8", "#a4b6c4", "#cbd5de"],
    },
}

QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 6, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name }
          }
        }
      }
    }
    pullRequests(states: [OPEN, MERGED, CLOSED]) { totalCount }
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
  }
}
"""


def fetch_github_stats(username: str, token: str) -> dict:
    payload = json.dumps({"query": QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{username}-telemetry/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "errors" in body:
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    return body["data"]["user"]


def compute_streaks(weeks: list[dict]) -> tuple[int, int]:
    days = [d for w in weeks for d in w["contributionDays"]]
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            longest = max(longest, run)
        else:
            run = 0

    current = 0
    # Allow today to be 0 if day isn't over yet
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1
    return current, longest


def heat_level(count: int) -> int:
    if count <= 0:
        return 0
    if count <= 2:
        return 1
    if count <= 5:
        return 2
    if count <= 9:
        return 3
    return 4


def crop_mark(x: float, y: float, color: str) -> str:
    return (
        f'<g stroke="{color}" stroke-width="1">'
        f'<line x1="{x - 5}" y1="{y}" x2="{x + 5}" y2="{y}"/>'
        f'<line x1="{x}" y1="{y - 5}" x2="{x}" y2="{y + 5}"/>'
        f'</g>'
    )


def render_svg(data: dict, t: dict) -> str:
    W, H = 880, 278
    x0, x1 = 24, W - 24
    y0, y1 = 16, H - 16

    repos = data["repositories"]
    public_repos = repos["totalCount"]
    stars = sum(n["stargazerCount"] for n in repos["nodes"])
    prs = data["pullRequests"]["totalCount"]
    cc = data["contributionsCollection"]
    cal = cc["contributionCalendar"]
    total_contribs = cal["totalContributions"]
    commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    weeks = cal["weeks"][-52:]
    curr_streak, max_streak = compute_streaks(weeks)

    # Aggregate byte-weighted language distribution
    lang_bytes: dict[str, int] = {}
    for repo in repos["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
    total_bytes = sum(lang_bytes.values()) or 1
    top_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5]
    other_bytes = total_bytes - sum(b for _, b in top_langs)
    if other_bytes > 0:
        top_langs.append(("Other", other_bytes))

    # Metric strip
    metrics = [
        ("CONTRIBUTIONS (1Y)", f"{total_contribs:,}"),
        ("COMMITS (1Y)", f"{commits:,}"),
        ("CURRENT STREAK", f"{curr_streak}d"),
        ("LONGEST STREAK", f"{max_streak}d"),
        ("PUBLIC REPOS", f"{public_repos}"),
        ("STARS / PRS", f"{stars} / {prs}"),
    ]
    col_w = (x1 - x0) / len(metrics)
    metrics_svg = []
    for i, (label, val) in enumerate(metrics):
        mx = x0 + i * col_w
        if i > 0:
            metrics_svg.append(f'<line x1="{mx:.1f}" y1="48" x2="{mx:.1f}" y2="100" stroke="{t["line"]}" stroke-width="1"/>')
        val_color = t["accent"] if i == 0 else t["ink"]
        metrics_svg.append(
            f'<text x="{mx + 14:.1f}" y="68" font-family="{FONT_MONO}" font-size="8.4" letter-spacing="0.8" fill="{t["ink_dim"]}">{html.escape(label)}</text>'
            f'<text x="{mx + 14:.1f}" y="90" font-family="{FONT_MONO}" font-size="16" font-weight="700" fill="{val_color}">{html.escape(val)}</text>'
        )

    # 52-week heatmap grid (centered cleanly)
    cell = 11
    gap = 3
    grid_w = len(weeks) * (cell + gap) - gap
    gx0 = (W - grid_w) / 2
    gy0 = 116
    cells = []
    for wi, week in enumerate(weeks):
        for di, day in enumerate(week["contributionDays"]):
            lvl = heat_level(day["contributionCount"])
            cx = gx0 + wi * (cell + gap)
            cy = gy0 + di * (cell + gap)
            title = html.escape(f'{day["date"]}: {day["contributionCount"]} contributions')
            cells.append(
                f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="1.5" fill="{t["heat"][lvl]}">'
                f'<title>{title}</title></rect>'
            )

    # Language hairline bar aligned flush with heatmap grid
    bar_x = gx0
    bar_w = grid_w
    bar_y = 224
    lang_rects = []
    lang_legend = []
    cursor = bar_x
    legend_step = bar_w / max(len(top_langs), 1)
    for i, (lname, size) in enumerate(top_langs):
        seg_w = (size / total_bytes) * bar_w
        color = t["lang"][i % len(t["lang"])]
        lang_rects.append(
            f'<rect x="{cursor:.2f}" y="{bar_y}" width="{max(seg_w - 1.5, 0.5):.2f}" height="5" fill="{color}"/>'
        )
        cursor += seg_w
        pct = (size / total_bytes) * 100
        lx = bar_x + i * legend_step
        lang_legend.append(
            f'<rect x="{lx:.1f}" y="236" width="6" height="6" fill="{color}"/>'
            f'<text x="{lx + 11:.1f}" y="242.5" font-family="{FONT_MONO}" font-size="8.8" fill="{t["ink_muted"]}">'
            f'{html.escape(lname)} <tspan fill="{t["ink_dim"]}">{pct:.1f}%</tspan></text>'
        )

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="GitHub Activity Telemetry for {html.escape(USERNAME)}">
  <title>Live Telemetry — {html.escape(USERNAME)}</title>
  <rect width="{W}" height="{H}" fill="{t['bg']}"/>
  <rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="none" stroke="{t['line']}" stroke-width="1"/>
  {crop_mark(x0, y0, t['line_strong'])}
  {crop_mark(x1, y0, t['line_strong'])}
  {crop_mark(x0, y1, t['line_strong'])}
  {crop_mark(x1, y1, t['line_strong'])}

  <line x1="{x0}" y1="48" x2="{x1}" y2="48" stroke="{t['line']}" stroke-width="1"/>
  <rect x="42" y="29" width="5" height="5" fill="{t['accent']}"/>
  <text x="54" y="36" font-family="{FONT_MONO}" font-size="10" font-weight="600" letter-spacing="1.4" fill="{t['ink']}">FIG.03</text>
  <line x1="108" y1="26" x2="108" y2="38" stroke="{t['line_strong']}" stroke-width="1"/>
  <text x="120" y="36" font-family="{FONT_MONO}" font-size="10" letter-spacing="1.1" fill="{t['ink_muted']}">LIVE TELEMETRY — GITHUB GRAPHQL</text>
  <text x="{x1 - 18}" y="36" text-anchor="end" font-family="{FONT_MONO}" font-size="9" letter-spacing="0.8" fill="{t['ink_dim']}">UPDATED {html.escape(stamp)}</text>

  {"".join(metrics_svg)}
  <line x1="{x0}" y1="100" x2="{x1}" y2="100" stroke="{t['line']}" stroke-width="1"/>

  {"".join(cells)}

  {"".join(lang_rects)}
  {"".join(lang_legend)}
</svg>
'''


def main() -> int:
    if not TOKEN:
        print("GITHUB_TOKEN is required to query the GitHub GraphQL API.", file=sys.stderr)
        return 1
    try:
        data = fetch_github_stats(USERNAME, TOKEN)
    except urllib.error.HTTPError as exc:
        print(f"GitHub API HTTP error {exc.code}: {exc.reason}", file=sys.stderr)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme_name, palette in THEMES.items():
        svg = render_svg(data, palette)
        out = OUT_DIR / f"telemetry-{theme_name}.svg"
        out.write_text(svg, encoding="utf-8")
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
