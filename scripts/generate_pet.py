#!/usr/bin/env python3
"""Generate theme-aware animated pixel cat SVGs for tanvirCF's GitHub profile README.

Uses live GitHub stats from the GraphQL API when GITHUB_TOKEN/GH_TOKEN is present,
or falls back to scraping the public GitHub contributions calendar HTML.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_USERNAME = "tanvirCF"
# Earliest known commit in tanvirCF/tanvirCF; overridden by GitHub API createdAt when available.
DEFAULT_CREATED_AT = dt.date(2023, 1, 27)


THEMES = {
    "dark": {
        "card_bg": "#0A182F",
        "card_border": "#1F2E4A",
        "sky_top": "#091746",
        "sky_mid": "#132D72",
        "sky_bot": "#1E4396",
        "star": "#6D9EF2",
        "star_dim": "#3558A8",
        "cloud": "#294D9E",
        "cloud_hi": "#3A64BD",
        "ground": "#081228",
        "ground_top": "#1E3A78",
        "ground_dot": "#152A5E",
        "accent": "#6D9EF2",
        "text": "#DBE6F5",
        "muted": "#8C9DBA",
        "meter_empty": "#2C3D5E",
        "bubble_bg": "#F5F8FD",
        "bubble_border": "#101829",
        "bubble_text": "#0A182F",
        "collar": "#4C8DF6",
        "collar_hi": "#8DB9FF",
    },
    "light": {
        "card_bg": "#F5F8FD",
        "card_border": "#DBE6F5",
        "sky_top": "#123278",
        "sky_mid": "#1E499E",
        "sky_bot": "#3164C4",
        "star": "#C8DDFF",
        "star_dim": "#6E99E6",
        "cloud": "#487AD1",
        "cloud_hi": "#6A96E0",
        "ground": "#0E224F",
        "ground_top": "#4A78CC",
        "ground_dot": "#1D3B7A",
        "accent": "#0562EF",
        "text": "#0A182F",
        "muted": "#5B6B86",
        "meter_empty": "#9FBFF5",
        "bubble_bg": "#FFFFFF",
        "bubble_border": "#0A182F",
        "bubble_text": "#0A182F",
        "collar": "#0562EF",
        "collar_hi": "#6DA6FF",
    },
}


def compute_streak(day_counts: list[tuple[dt.date, int]], today: dt.date) -> int:
    """Compute current consecutive contribution streak ending today (or yesterday)."""
    if not day_counts:
        return 0
    counts = dict(day_counts)
    cursor = today
    if counts.get(cursor, 0) == 0:
        cursor = today - dt.timedelta(days=1)
    streak = 0
    while counts.get(cursor, 0) > 0:
        streak += 1
        cursor -= dt.timedelta(days=1)
    return streak


def fetch_stats_graphql(username: str, token: str) -> dict | None:
    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        contributionsCollection {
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
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "tanvirCF-pet-generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None

    user = (data.get("data") or {}).get("user")
    if not user:
        return None

    created_date = dt.date.fromisoformat(user["createdAt"][:10])
    cal = user["contributionsCollection"]["contributionCalendar"]
    day_counts: list[tuple[dt.date, int]] = []
    for week in cal["weeks"]:
        for day in week["contributionDays"]:
            day_counts.append((dt.date.fromisoformat(day["date"]), int(day["contributionCount"])))

    today = dt.date.today()
    week_cutoff = today - dt.timedelta(days=6)
    week_contribs = sum(c for d, c in day_counts if week_cutoff <= d <= today)
    streak = compute_streak(day_counts, today)
    age_days = max(1, (today - created_date).days)
    return {
        "week_contribs": week_contribs,
        "year_contribs": int(cal["totalContributions"]),
        "streak_days": streak,
        "age_days": age_days,
        "created_at": created_date.isoformat(),
        "source": "graphql",
    }


def fetch_stats_html(username: str) -> dict | None:
    url = f"https://github.com/users/{username}/contributions"
    req = urllib.request.Request(url, headers={"User-Agent": "tanvirCF-pet-generator"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
    except (urllib.error.URLError, TimeoutError):
        return None

    # Map tool-tip id -> count from "12 contributions on December 5th." or "No contributions on ..."
    tip_counts: dict[str, int] = {}
    for m in re.finditer(r'for="(contribution-day-component-[^"]+)"[^>]*>\s*(No|\d+)\s+contribution', body):
        raw = m.group(2)
        tip_counts[m.group(1)] = 0 if raw == "No" else int(raw)

    day_counts: list[tuple[dt.date, int]] = []
    for m in re.finditer(
        r'id="(contribution-day-component-[^"]+)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="([0-4])"',
        body,
    ):
        cid, dstr, level = m.group(1), m.group(2), int(m.group(3))
        count = tip_counts.get(cid, level)
        day_counts.append((dt.date.fromisoformat(dstr), count))

    if not day_counts:
        # Fallback alternate attribute ordering
        for m in re.finditer(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="([0-4])"', body):
            day_counts.append((dt.date.fromisoformat(m.group(1)), int(m.group(2))))

    today = dt.date.today()
    week_cutoff = today - dt.timedelta(days=6)
    week_contribs = sum(c for d, c in day_counts if week_cutoff <= d <= today)
    year_contribs = sum(c for _, c in day_counts)
    streak = compute_streak(day_counts, today)
    age_days = max(1, (today - DEFAULT_CREATED_AT).days)
    return {
        "week_contribs": week_contribs,
        "year_contribs": year_contribs,
        "streak_days": streak,
        "age_days": age_days,
        "created_at": DEFAULT_CREATED_AT.isoformat(),
        "source": "html",
    }


def pixels_to_rects(rows: list[str], palette: dict[str, str], ox: int, oy: int, px: int) -> str:
    """Convert an ASCII pixel grid into run-length-merged crisp SVG <rect> elements."""
    out: list[str] = []
    for r, row in enumerate(rows):
        c = 0
        n = len(row)
        while c < n:
            ch = row[c]
            if ch not in palette:
                c += 1
                continue
            start = c
            while c < n and row[c] == ch:
                c += 1
            out.append(
                f'<rect x="{ox + start * px}" y="{oy + r * px}" '
                f'width="{(c - start) * px}" height="{px}" fill="{palette[ch]}"/>'
            )
    return "".join(out)


def build_cat_layers(t: dict[str, str], ox: int = 198, oy: int = 146, px: int = 6) -> dict[str, str]:
    cat_pal = {
        "O": "#11192C",  # outline
        "W": "#FAF6F0",  # cream-white fur
        "S": "#E2DACE",  # belly/limb shading
        "G": "#F59E42",  # ginger patch
        "D": "#D97822",  # ginger stripe
        "P": "#F6A5B7",  # pink inner ear / blush
        "B": t["collar"],
        "L": t["collar_hi"],
        "Y": "#F8CE52",  # collar bell
        "E": "#D49B1E",  # bell shadow
    }

    # 20x20 grid (centered optically in the 470px sky stage: x=198..318, y=146..266)
    body_rows = [
        "....O..........O....",
        "...OGO........OGO...",
        "...OGPO......OPGO...",
        "...OGPGOOOOOOGPGO...",
        "..OWWGGDDGGDDGGWWO..",
        "..OWWWGGGGGGGGWWWO..",
        "..OWWWWWWGGWWWWWWO..",
        "..OWWWWWWWWWWWWWWO..",
        "..OWWWWWWWWWWWWWWO..",
        "..OWWWWWWWWWWWWWWO..",
        "..OWPWWWWWWWWWWPWO..",
        "...OWWWWWWWWWWWWO...",
        "...OOBBBBYYBBBBOO...",
        "..OWWSSWWYEWWSSWWO..",
        "..OWWWSWWWWWWWSWWO..",
        "..OWWWSWWWWWWWSWWO..",
        "..OWWWSWWWWWWWSWWO..",
        "...OOWSWWWWWWWWSO...",
        "....OOWOO..OOWOO....",
        ".....OO......OO.....",
    ]

    # Small whiskers extending subtly from cheeks
    whisker_rows = [
        "....................",
        "....................",
        "....................",
        "....................",
        "....................",
        "....................",
        "....................",
        "....................",
        "OO................OO",
        "....................",
        "OO................OO",
    ]

    # Curled ginger-and-cream tail attached smoothly to right lower hip
    tail_rows = [
        "...OO.",
        "..OGGO",
        "..OGDO",
        "..OGGO",
        ".OGDO.",
        "OGO...",
    ]

    # Normal awake eyes with white pixel sparkle + tiny pink nose + cute w-mouth
    eyes_open_rows = [
        "......OO....OO......",  # row 7
        "......WO....WO......",  # row 8 — wait: let's render crisp black eyes with top-left shine!
    ]
    # Better: draw eyes directly for exact sparkle placement
    eyes_open = (
        f'<rect x="{ox + 6 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{2 * px}" fill="#11192C"/>'
        f'<rect x="{ox + 12 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{2 * px}" fill="#11192C"/>'
        f'<rect x="{ox + 6 * px}" y="{oy + 7 * px}" width="{px}" height="{px}" fill="#FFFFFF"/>'
        f'<rect x="{ox + 12 * px}" y="{oy + 7 * px}" width="{px}" height="{px}" fill="#FFFFFF"/>'
    )
    del eyes_open_rows

    # Happy ^ ^ squint eyes
    eyes_happy = (
        f'<rect x="{ox + 6 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{px}" fill="#11192C"/>'
        f'<rect x="{ox + 5 * px}" y="{oy + 8 * px}" width="{px}" height="{px}" fill="#11192C"/>'
        f'<rect x="{ox + 8 * px}" y="{oy + 8 * px}" width="{px}" height="{px}" fill="#11192C"/>'
        f'<rect x="{ox + 12 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{px}" fill="#11192C"/>'
        f'<rect x="{ox + 11 * px}" y="{oy + 8 * px}" width="{px}" height="{px}" fill="#11192C"/>'
        f'<rect x="{ox + 14 * px}" y="{oy + 8 * px}" width="{px}" height="{px}" fill="#11192C"/>'
    )

    # Sleepy closed - - eyes
    eyes_sleep = (
        f'<rect x="{ox + 6 * px}" y="{oy + 8 * px}" width="{2 * px}" height="{px}" fill="#11192C"/>'
        f'<rect x="{ox + 12 * px}" y="{oy + 8 * px}" width="{2 * px}" height="{px}" fill="#11192C"/>'
    )

    # Tiny pink nose + cute pixel mouth
    nose_mouth = (
        f'<rect x="{ox + 9 * px}" y="{oy + 9 * px}" width="{2 * px}" height="{px}" fill="#EA7B95"/>'
        f'<rect x="{ox + 8 * px}" y="{oy + 10 * px}" width="{px}" height="{px // 2}" fill="#11192C"/>'
        f'<rect x="{ox + 9 * px}" y="{oy + 10 * px + px // 2}" width="{2 * px}" height="{px // 2}" fill="#11192C"/>'
        f'<rect x="{ox + 11 * px}" y="{oy + 10 * px}" width="{px}" height="{px // 2}" fill="#11192C"/>'
    )

    # Cool dark pixel sunglasses
    glasses = (
        f'<rect x="{ox + 3 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{px}" fill="#0D1526"/>'
        f'<rect x="{ox + 15 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{px}" fill="#0D1526"/>'
        f'<rect x="{ox + 5 * px}" y="{oy + 7 * px}" width="{4 * px}" height="{2 * px}" fill="#0D1526"/>'
        f'<rect x="{ox + 11 * px}" y="{oy + 7 * px}" width="{4 * px}" height="{2 * px}" fill="#0D1526"/>'
        f'<rect x="{ox + 9 * px}" y="{oy + 7 * px}" width="{2 * px}" height="{px}" fill="#0D1526"/>'
        f'<rect x="{ox + 5 * px}" y="{oy + 7 * px}" width="{px}" height="{px}" fill="#6D9EF2"/>'
        f'<rect x="{ox + 6 * px}" y="{oy + 8 * px}" width="{px}" height="{px // 2}" fill="#9FC3FF"/>'
        f'<rect x="{ox + 11 * px}" y="{oy + 7 * px}" width="{px}" height="{px}" fill="#6D9EF2"/>'
        f'<rect x="{ox + 12 * px}" y="{oy + 8 * px}" width="{px}" height="{px // 2}" fill="#9FC3FF"/>'
    )

    # Raised tiny waving paw (left side, shown when saying hi)
    paw_wave = (
        f'<rect x="{ox + 1 * px}" y="{oy + 11 * px}" width="{2 * px}" height="{3 * px}" fill="#11192C"/>'
        f'<rect x="{ox + 1 * px + 2}" y="{oy + 11 * px + 2}" width="{2 * px - 4}" height="{3 * px - 4}" fill="#FAF6F0"/>'
        f'<rect x="{ox + 1 * px + 3}" y="{oy + 12 * px}" width="{px - 2}" height="{px - 2}" fill="#F6A5B7"/>'
    )

    return {
        "body": pixels_to_rects(body_rows, cat_pal, ox, oy, px),
        "whiskers": pixels_to_rects(whisker_rows, {"O": "#7FA2E0"}, ox, oy, px),
        "tail": pixels_to_rects(tail_rows, cat_pal, ox + 17 * px, oy + 12 * px, px),
        "eyes_open": eyes_open,
        "eyes_happy": eyes_happy,
        "eyes_sleep": eyes_sleep,
        "nose_mouth": nose_mouth,
        "glasses": glasses,
        "paw_wave": paw_wave,
    }


def build_pixel_heart(x: int, y: int, px: int = 4, color: str = "#F4729B") -> str:
    rows = [
        ".OO.OO.",
        "OOOOOOO",
        "OOOOOOO",
        ".OOOOO.",
        "..OOO..",
        "...O...",
    ]
    return pixels_to_rects(rows, {"O": color}, x, y, px)


def build_cloud(x: int, y: int, fill: str, hi: str) -> str:
    return (
        f'<rect x="{x + 12}" y="{y}" width="18" height="6" fill="{hi}"/>'
        f'<rect x="{x + 6}" y="{y + 6}" width="36" height="6" fill="{fill}"/>'
        f'<rect x="{x}" y="{y + 12}" width="48" height="6" fill="{fill}"/>'
        f'<rect x="{x + 12}" y="{y + 6}" width="18" height="3" fill="{hi}"/>'
    )


def build_speech_bubble(
    x: int,
    y: int,
    w: int,
    h: int,
    text: str,
    t: dict[str, str],
    tail_x: int,
) -> str:
    escaped = html.escape(text)
    tx = x + w / 2
    ty = y + h / 2 + 4.5
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" '
        f'fill="{t["bubble_bg"]}" stroke="{t["bubble_border"]}" stroke-width="2.5"/>'
        f'<rect x="{tail_x}" y="{y + h - 1}" width="8" height="6" fill="{t["bubble_bg"]}"/>'
        f'<rect x="{tail_x - 2}" y="{y + h}" width="2" height="6" fill="{t["bubble_border"]}"/>'
        f'<rect x="{tail_x + 8}" y="{y + h}" width="2" height="6" fill="{t["bubble_border"]}"/>'
        f'<rect x="{tail_x}" y="{y + h + 6}" width="8" height="2" fill="{t["bubble_border"]}"/>'
        f'<text x="{tx}" y="{ty}" text-anchor="middle" class="bbl" fill="{t["bubble_text"]}">{escaped}</text>'
    )


def render_svg(theme_name: str, stats: dict) -> str:
    t = THEMES[theme_name]
    week = int(stats["week_contribs"])
    streak = int(stats["streak_days"])
    age = int(stats["age_days"])
    year = int(stats.get("year_contribs", 0))

    contrib_word = "contribution" if week == 1 else "contributions"
    streak_word = "day" if streak == 1 else "days"
    age_word = "day" if age == 1 else "days"

    # Love meter (0..10): fills smoothly with recent & yearly activity, base 4 so it always feels cozy.
    if week > 0 or streak > 0:
        love_filled = min(10, max(5, 4 + (week // 8) + min(3, streak // 5)))
    elif year > 0:
        love_filled = min(8, max(4, 3 + year // 50))
    else:
        love_filled = 4

    mood_idle = "sleepy" if week == 0 else "cozy"
    aria = (
        f"a tiny pixel cat that eats my commits. it hops up, says hi, i'm tanvir, "
        f"then puts on its sunglasses for cse student at aiub. "
        f"it ate {week} {contrib_word} this week and is on a {streak} {streak_word} streak"
    )

    cat = build_cat_layers(t, ox=198, oy=146, px=6)
    heart = build_pixel_heart(300, 128, px=4, color="#F4729B")

    # Pixel stars scattered gently across sky
    stars = [
        (58, 78, 4, t["star"], 0.0),
        (112, 118, 3, t["star_dim"], 0.7),
        (182, 72, 3, t["star"], 1.3),
        (292, 92, 4, t["star"], 0.4),
        (338, 128, 3, t["star_dim"], 1.9),
        (430, 82, 4, t["star"], 1.0),
        (456, 134, 3, t["star_dim"], 2.3),
        (74, 174, 3, t["star_dim"], 1.5),
        (398, 182, 3, t["star"], 0.8),
        (452, 224, 3, t["star_dim"], 2.0),
    ]
    star_svg = "".join(
        f'<rect x="{sx}" y="{sy}" width="{ss}" height="{ss}" fill="{sc}" '
        f'style="animation:twinkle 3.2s ease-in-out {delay:.1f}s infinite"/>'
        for sx, sy, ss, sc, delay in stars
    )

    # Pixel grass/ground tufts on the bottom ledge
    ground_dots = "".join(
        f'<rect x="{gx}" y="{gy}" width="6" height="4" fill="{t["ground_dot"]}"/>'
        for gx, gy in [(48, 276), (92, 286), (138, 274), (298, 284), (356, 276), (412, 288), (454, 274)]
    )

    # Love meter squares (10 total)
    meter_parts: list[str] = []
    for i in range(10):
        mx = 656 + i * 15
        my = 194
        meter_parts.append(
            f'<rect x="{mx + 0.5}" y="{my + 0.5}" width="11" height="11" fill="none" stroke="{t["meter_empty"]}"/>'
        )
        if i < love_filled:
            meter_parts.append(f'<rect x="{mx}" y="{my}" width="12" height="12" fill="{t["accent"]}"/>')
        elif i == love_filled and love_filled < 10:
            meter_parts.append(
                f'<rect x="{mx}" y="{my}" width="12" height="12" fill="{t["accent"]}" '
                f'style="opacity:0;animation:meterPop 12s linear infinite"/>'
            )
    meter_svg = "".join(meter_parts)

    bubble_hi = build_speech_bubble(180, 76, 156, 36, "hi, i'm tanvir!", t, tail_x=254)
    bubble_role = build_speech_bubble(160, 76, 196, 36, "cse student @ aiub", t, tail_x=254)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="830" height="330" viewBox="0 0 830 330" role="img" aria-label="{html.escape(aria)}">
  <title>{html.escape(aria)}</title>
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{t['sky_top']}"/>
      <stop offset="55%" stop-color="{t['sky_mid']}"/>
      <stop offset="100%" stop-color="{t['sky_bot']}"/>
    </linearGradient>
    <clipPath id="stageClip">
      <rect x="28" y="54" width="470" height="250" rx="10"/>
    </clipPath>
    <pattern id="pixGrid" width="24" height="24" patternUnits="userSpaceOnUse">
      <rect width="2" height="2" fill="{t['star_dim']}" opacity="0.22"/>
    </pattern>
  </defs>
  <style>
    .lbl{{font:700 11px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;letter-spacing:.14em;fill:{t['accent']}}}
    .k{{font:600 10.5px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;letter-spacing:.1em;fill:{t['accent']}}}
    .v{{font:500 13px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;fill:{t['text']}}}
    .cap{{font:400 13.5px -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;fill:{t['muted']}}}
    .bbl{{font:700 12.5px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;letter-spacing:.02em}}
    .zzz{{font:700 13px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;fill:{t['star']}}}

    @keyframes twinkle{{0%,100%{{opacity:1}}50%{{opacity:.25}}}}
    @keyframes drift{{from{{transform:translateX(-14px)}}to{{transform:translateX(14px)}}}}
    @keyframes tailWag{{0%,100%{{transform:rotate(0deg)}}50%{{transform:rotate(10deg)}}}}
    @keyframes breathe{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-3px)}}}}

    @keyframes catHop{{
      0%,16%{{transform:translateY(0)}}
      20%{{transform:translateY(-18px)}}
      24%{{transform:translateY(0)}}
      26%{{transform:translateY(-6px)}}
      29%{{transform:translateY(0)}}
      35%{{transform:translateY(-4px)}}
      38%{{transform:translateY(0)}}
      58%{{transform:translateY(-6px)}}
      61%{{transform:translateY(0)}}
      82%,92%{{transform:translateY(4px)}}
      96%,100%{{transform:translateY(0)}}
    }}
    @keyframes commitDrop{{
      0%,12%{{opacity:0;transform:translate(185px,-120px)}}
      14%{{opacity:1;transform:translate(185px,-110px)}}
      21%{{opacity:1;transform:translate(0px,0px)}}
      23%{{opacity:0;transform:translate(0px,10px) scale(.5)}}
      100%{{opacity:0;transform:translate(0px,10px)}}
    }}
    @keyframes crumbL{{
      0%,21%{{opacity:0;transform:translate(0,0)}}
      22%{{opacity:1;transform:translate(0,0)}}
      27%{{opacity:0;transform:translate(-26px,-18px)}}
      100%{{opacity:0}}
    }}
    @keyframes crumbR{{
      0%,21%{{opacity:0;transform:translate(0,0)}}
      22%{{opacity:1;transform:translate(0,0)}}
      27%{{opacity:0;transform:translate(24px,-22px)}}
      100%{{opacity:0}}
    }}
    @keyframes heartPop{{
      0%,23%{{opacity:0;transform:translateY(8px) scale(.6)}}
      26%{{opacity:1;transform:translateY(-6px) scale(1)}}
      34%{{opacity:0;transform:translateY(-28px) scale(1.05)}}
      100%{{opacity:0}}
    }}
    @keyframes eyesOpen{{
      0%,19%{{opacity:1}}
      20%,34%{{opacity:0}}
      35%,55%{{opacity:1}}
      56%,76%{{opacity:0}}
      77%,93%{{opacity:0}}
      94%,100%{{opacity:1}}
    }}
    @keyframes eyesHappy{{
      0%,19%{{opacity:0}}
      20%,34%{{opacity:1}}
      35%,100%{{opacity:0}}
    }}
    @keyframes eyesSleep{{
      0%,76%{{opacity:0}}
      77%,93%{{opacity:1}}
      94%,100%{{opacity:0}}
    }}
    @keyframes glassesOn{{
      0%,53%{{opacity:0;transform:translateY(-36px)}}
      57%,74%{{opacity:1;transform:translateY(0)}}
      77%,100%{{opacity:0;transform:translateY(-28px)}}
    }}
    @keyframes pawWave{{
      0%,33%{{opacity:0;transform:rotate(0deg)}}
      35%,53%{{opacity:1}}
      38%,44%,50%{{transform:rotate(-14deg)}}
      41%,47%{{transform:rotate(10deg)}}
      55%,100%{{opacity:0;transform:rotate(0deg)}}
    }}
    @keyframes bubbleHi{{
      0%,32%{{opacity:0;transform:translateY(8px)}}
      35%,52%{{opacity:1;transform:translateY(0)}}
      55%,100%{{opacity:0;transform:translateY(-4px)}}
    }}
    @keyframes bubbleRole{{
      0%,54%{{opacity:0;transform:translateY(8px)}}
      57%,74%{{opacity:1;transform:translateY(0)}}
      77%,100%{{opacity:0;transform:translateY(-4px)}}
    }}
    @keyframes zzz1{{
      0%,77%{{opacity:0;transform:translate(0,0)}}
      81%{{opacity:1}}
      92%,100%{{opacity:0;transform:translate(16px,-34px)}}
    }}
    @keyframes zzz2{{
      0%,81%{{opacity:0;transform:translate(0,0)}}
      85%{{opacity:1}}
      94%,100%{{opacity:0;transform:translate(20px,-40px)}}
    }}
    @keyframes moodHappy{{
      0%,76%{{opacity:1}}
      77%,93%{{opacity:0}}
      94%,100%{{opacity:1}}
    }}
    @keyframes moodSleepy{{
      0%,76%{{opacity:0}}
      77%,93%{{opacity:1}}
      94%,100%{{opacity:0}}
    }}
    @keyframes meterPop{{
      0%,22%{{opacity:0}}
      25%,75%{{opacity:1}}
      80%,100%{{opacity:0}}
    }}

    .cloud1{{animation:drift 7s ease-in-out infinite alternate}}
    .cloud2{{animation:drift 8.5s ease-in-out infinite alternate-reverse}}
    .catWrap{{animation:catHop 12s cubic-bezier(.3,.9,.4,1) infinite;transform-origin:258px 266px}}
    .tailWrap{{animation:tailWag 2.2s ease-in-out infinite;transform-origin:300px 248px}}
    .breathe{{animation:breathe 2.6s steps(1,end) infinite}}
    .commitDrop{{animation:commitDrop 12s linear infinite;transform-origin:258px 190px}}
    .crumbL{{animation:crumbL 12s linear infinite}}
    .crumbR{{animation:crumbR 12s linear infinite}}
    .heartPop{{animation:heartPop 12s ease-out infinite;transform-origin:314px 140px}}
    .eyesOpen{{animation:eyesOpen 12s step-end infinite}}
    .eyesHappy{{animation:eyesHappy 12s step-end infinite}}
    .eyesSleep{{animation:eyesSleep 12s step-end infinite}}
    .glassesOn{{animation:glassesOn 12s cubic-bezier(.25,1.3,.4,1) infinite}}
    .pawWave{{animation:pawWave 12s ease-in-out infinite;transform-origin:210px 226px}}
    .bubbleHi{{animation:bubbleHi 12s ease-out infinite}}
    .bubbleRole{{animation:bubbleRole 12s ease-out infinite}}
    .zzz1{{animation:zzz1 12s ease-out infinite}}
    .zzz2{{animation:zzz2 12s ease-out infinite}}
    .moodHappy{{animation:moodHappy 12s step-end infinite}}
    .moodSleepy{{animation:moodSleepy 12s step-end infinite}}

    @media (prefers-reduced-motion:reduce){{
      *{{animation:none!important}}
      .eyesHappy,.eyesSleep,.glassesOn,.pawWave,.bubbleHi,.bubbleRole,.zzz1,.zzz2,.heartPop,.commitDrop,.crumbL,.crumbR,.moodSleepy{{opacity:0!important}}
    }}
  </style>

  <!-- Card frame -->
  <rect x=".5" y=".5" width="829" height="329" rx="16" fill="{t['card_bg']}" stroke="{t['card_border']}"/>
  <text class="lbl" x="28" y="38">TINY CAT</text>

  <!-- Left pixel stage -->
  <g clip-path="url(#stageClip)" shape-rendering="crispEdges">
    <rect x="28" y="54" width="470" height="250" fill="url(#sky)"/>
    <rect x="28" y="54" width="470" height="250" fill="url(#pixGrid)"/>
    {star_svg}

    <g class="cloud1">{build_cloud(56, 72, t['cloud'], t['cloud_hi'])}</g>
    <g class="cloud2">{build_cloud(372, 66, t['cloud'], t['cloud_hi'])}</g>

    <!-- Ground ledge -->
    <rect x="28" y="264" width="470" height="40" fill="{t['ground']}"/>
    <rect x="28" y="264" width="470" height="4" fill="{t['ground_top']}"/>
    {ground_dots}

    <!-- Subtle ground shadow under cat -->
    <rect x="210" y="262" width="96" height="4" fill="#060E20" opacity="0.55"/>

    <!-- Tiny pixel cat -->
    <g class="catWrap">
      <g class="tailWrap">{cat['tail']}</g>
      <g class="breathe">
        {cat['body']}
        {cat['whiskers']}
        <g class="eyesOpen">{cat['eyes_open']}</g>
        <g class="eyesHappy" style="opacity:0">{cat['eyes_happy']}</g>
        <g class="eyesSleep" style="opacity:0">{cat['eyes_sleep']}</g>
        {cat['nose_mouth']}
        <g class="glassesOn" style="opacity:0">{cat['glasses']}</g>
        <g class="pawWave" style="opacity:0">{cat['paw_wave']}</g>
      </g>
    </g>

    <!-- Falling GitHub commit block -->
    <g class="commitDrop" style="opacity:0">
      <rect x="251" y="183" width="16" height="16" fill="#26A641"/>
      <rect x="253" y="185" width="12" height="12" fill="#39D353"/>
      <rect x="255" y="187" width="6" height="3" fill="#7EE787"/>
    </g>

    <!-- Tiny pixel crumbs after munching -->
    <rect class="crumbL" x="248" y="196" width="5" height="5" fill="#39D353" style="opacity:0"/>
    <rect class="crumbR" x="266" y="196" width="5" height="5" fill="#7EE787" style="opacity:0"/>

    <!-- Floating pixel heart -->
    <g class="heartPop" style="opacity:0">{heart}</g>

    <!-- Speech bubbles -->
    <g class="bubbleHi" style="opacity:0">{bubble_hi}</g>
    <g class="bubbleRole" style="opacity:0">{bubble_role}</g>

    <!-- Sleepy floating zzz -->
    <text class="zzz zzz1" x="310" y="168" style="opacity:0">z</text>
    <text class="zzz zzz2" x="324" y="152" style="opacity:0">Z</text>
  </g>

  <!-- Right stats panel -->
  <text class="k" x="532" y="92">MOOD</text>
  <text class="v moodHappy" x="656" y="92">happy</text>
  <text class="v moodSleepy" x="656" y="92" style="opacity:0">{mood_idle}</text>

  <text class="k" x="532" y="120">FED THIS WEEK</text>
  <text class="v" x="656" y="120">{week} {contrib_word}</text>

  <text class="k" x="532" y="148">STREAK</text>
  <text class="v" x="656" y="148">{streak} {streak_word}</text>

  <text class="k" x="532" y="176">AGE</text>
  <text class="v" x="656" y="176">{age} {age_word}</text>

  <text class="k" x="532" y="204">LOVE</text>
  <g shape-rendering="crispEdges">{meter_svg}</g>

  <text class="cap" x="532" y="270">it purrs for my commits</text>
  <text class="cap" x="532" y="292">no commits, it naps</text>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate animated pixel cat SVGs for GitHub profile README.")
    parser.add_argument("--username", default=os.environ.get("GITHUB_USERNAME", DEFAULT_USERNAME))
    parser.add_argument("--out-dir", default="pet")
    parser.add_argument("--offline", action="store_true", help="Skip network requests and use fallback/override stats.")
    parser.add_argument("--week", type=int, default=None, help="Override weekly contributions count.")
    parser.add_argument("--streak", type=int, default=None, help="Override streak days.")
    parser.add_argument("--age", type=int, default=None, help="Override age days.")
    args = parser.parse_args()

    stats: dict | None = None
    if not args.offline:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            stats = fetch_stats_graphql(args.username, token)
        if stats is None:
            stats = fetch_stats_html(args.username)

    if stats is None:
        today = dt.date.today()
        stats = {
            "week_contribs": 0,
            "year_contribs": 0,
            "streak_days": 0,
            "age_days": max(1, (today - DEFAULT_CREATED_AT).days),
            "created_at": DEFAULT_CREATED_AT.isoformat(),
            "source": "fallback",
        }

    if args.week is not None:
        stats["week_contribs"] = args.week
    if args.streak is not None:
        stats["streak_days"] = args.streak
    if args.age is not None:
        stats["age_days"] = args.age

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for theme_name in ("dark", "light"):
        svg = render_svg(theme_name, stats)
        (out_dir / f"pet-{theme_name}.svg").write_text(svg, encoding="utf-8")

    print(
        f"Generated pet-dark.svg and pet-light.svg in {out_dir} "
        f"(source={stats['source']}, week={stats['week_contribs']}, "
        f"streak={stats['streak_days']}, age={stats['age_days']})"
    )


if __name__ == "__main__":
    main()
