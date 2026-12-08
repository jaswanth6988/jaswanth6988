#!/usr/bin/env python3
"""Generate a self-hosted contribution comet from the real GitHub calendar.

No third-party image services, no invented activity. Requires GITHUB_TOKEN.
The route connects real non-zero contribution days in chronological order.
"""
import datetime as dt
import html
import json
import math
import os
from pathlib import Path
import urllib.error
import urllib.request

LOGIN = os.getenv("GITHUB_USERNAME", "jaswanth6988")
TOKEN = os.environ.get("GITHUB_TOKEN")
OUTPUT = Path("assets/contribution-comet.svg")
QUERY = """
query($login:String!) {
  user(login:$login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date contributionCount contributionLevel color
          }
        }
      }
    }
  }
}
"""
LEVELS = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}
COLORS = ["#172233", "#0e4429", "#006d32", "#26a641", "#39d353"]
STEP = 18
LEFT = 74
TOP = 79
WIDTH = 1080
HEIGHT = 262


def fetch_calendar():
    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN is required; refusing to invent contribution data")
    payload = json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "jash-contribution-comet",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.load(resp)
    if body.get("errors"):
        raise RuntimeError("GitHub GraphQL errors: " + str(body["errors"]))
    return body["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def bezier_length(p0, control, p1):
    length = 0.0
    prev = p0
    for step in range(1, 31):
        t = step / 30
        u = 1 - t
        point = (
            u*u*p0[0] + 2*u*t*control[0] + t*t*p1[0],
            u*u*p0[1] + 2*u*t*control[1] + t*t*p1[1],
        )
        length += math.dist(prev, point)
        prev = point
    return length


def make_svg(calendar):
    weeks = calendar["weeks"]
    if not weeks:
        raise RuntimeError("No contribution weeks returned")
    colcount = len(weeks)
    width = max(WIDTH, LEFT + colcount*STEP + 45)
    cells = []
    active = []
    labels = []
    last_month = None
    for week_idx, week in enumerate(weeks):
        for day in week["contributionDays"]:
            date = dt.date.fromisoformat(day["date"])
            weekday = (date.weekday() + 1) % 7  # Sunday at top
            count = int(day["contributionCount"])
            level = LEVELS.get(day.get("contributionLevel", "NONE"), 0)
            x = LEFT + week_idx*STEP
            y = TOP + weekday*STEP
            if date.month != last_month:
                if weekday < 5 or last_month is None:
                    labels.append((x, date.strftime("%b")))
                    last_month = date.month
            tooltip = f"{date.isoformat()}: {count} contribution{'s' if count != 1 else ''}"
            cells.append(
                f'<rect x="{x}" y="{y}" width="13" height="13" rx="3" '
                f'fill="{COLORS[level]}" stroke="#314157" stroke-opacity=".35" '
                f'aria-label="{html.escape(tooltip)}"><title>{html.escape(tooltip)}</title></rect>'
            )
            if count:
                active.append({"x": x+6.5, "y": y+6.5, "level": level,
                               "count": count, "date": day["date"]})
    if not active:
        raise RuntimeError("No active contribution days returned: refusing fake comet route")

    # For unusually busy years, visit at most 100 real active days, spread across
    # the year. Every destination remains an actual non-zero contribution cell.
    if len(active) > 100:
        indices = sorted(set(round(i*(len(active)-1)/99) for i in range(100)))
        visited = [active[i] for i in indices]
    else:
        visited = active
    if len(visited) == 1:
        visited = visited + visited

    path = [f'M {visited[0]["x"]:.1f} {visited[0]["y"]:.1f}']
    lengths = []
    points = visited + [visited[0]]
    for idx, (a, b) in enumerate(zip(points, points[1:])):
        x1,y1,x2,y2 = a["x"], a["y"], b["x"], b["y"]
        if idx == len(points)-2:
            # The looping return jumps above the calendar, never touching an empty square.
            control = ((x1+x2)/2, 42.0)
        else:
            rise = min(37, 13 + abs(x2-x1)*0.13)
            control = ((x1+x2)/2, max(49, min(y1,y2)-rise))
        path.append(f'Q {control[0]:.1f} {control[1]:.1f} {x2:.1f} {y2:.1f}')
        lengths.append(bezier_length((x1,y1), control, (x2,y2)))

    total_len = sum(lengths)
    n = len(lengths)
    # One hop every 0.78 sec: short jumps don't race and long jumps don't drag.
    hop = 0.78
    duration = hop*n
    keytimes = [i/n for i in range(n+1)]
    distances = [0.0]
    for length in lengths:
        distances.append(distances[-1]+length/total_len)
    keytimes[-1] = 1.0
    distances[-1] = 1.0
    smil_times = ";".join(f"{t:.6f}" for t in keytimes)
    smil_points = ";".join(f"{t:.6f}" for t in distances)
    levels = [p["level"] for p in points]
    flame_scales = ";".join(f"{0.55 + 0.35*level:.3f} 1" for level in levels)
    glow_radii = ";".join(str(5 + 2*level) for level in levels)
    path_string = " ".join(path)

    rings = []
    # Each landing produces one flash whose size/intensity tracks contributions.
    for idx, p in enumerate(visited):
        impact_at = idx/n
        pre = max(0.0, impact_at - .001)
        post = min(1.0, impact_at + .5/n)
        if idx == 0:
            time_values = "0;0.0001;0.0002;0.0003;1"
        else:
            time_values = f"0;{pre:.6f};{impact_at:.6f};{post:.6f};1"
        radius = 10 + p["level"]*7
        rings.append(
            f'<circle cx="{p["x"]:.1f}" cy="{p["y"]:.1f}" r="{radius}" '
            f'fill="none" stroke="#b9ff75" stroke-width="2" opacity="0">'
            f'<animate attributeName="opacity" values="0;0;.96;0;0" '
            f'keyTimes="{time_values}" dur="{duration:.2f}s" '
            f'calcMode="linear" repeatCount="indefinite"/></circle>'
        )

    month_text = "".join(
        f'<text x="{x}" y="67" font-size="12" fill="#8b949e">{month}</text>'
        for x, month in labels
    )
    days_text = "".join(
        f'<text x="22" y="{TOP+row*STEP+11}" font-size="11" fill="#8b949e">{label}</text>'
        for row, label in [(1,"Mon"), (3,"Wed"), (5,"Fri")]
    )
    stop = " ".join([
        f'<stop offset="{offset}" stop-color="{color}"/>'
        for offset, color in [("0%","#0284c7"),("30%","#38bdf8"),
                              ("70%","#f97316"),("100%","#fff7ad")]
    ])
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{HEIGHT}" viewBox="0 0 {width} {HEIGHT}" role="img" aria-label="Animated contribution comet visiting actual green GitHub contribution days">
  <defs>
    <linearGradient id="fire" x1="0" y1="0" x2="1" y2="0">{stop}</linearGradient>
    <radialGradient id="core"><stop stop-color="#fffde8"/><stop offset=".38" stop-color="#fcd34d"/><stop offset="1" stop-color="#f97316" stop-opacity=".1"/></radialGradient>
    <filter id="glow" x="-300%" y="-300%" width="700%" height="700%"><feGaussianBlur stdDeviation="3.8"/></filter>
  </defs>
  <rect width="{width}" height="{HEIGHT}" rx="15" fill="#0d1117"/>
  <rect x="1" y="1" width="{width-2}" height="{HEIGHT-2}" rx="14" fill="none" stroke="#30363d"/>
  <g font-family="ui-monospace,SFMono-Regular,Consolas,monospace">
    <text x="22" y="32" fill="#e6edf3" font-size="15" font-weight="bold">CONTRIBUTION COMET</text>
    <text x="{width-22}" y="32" text-anchor="end" fill="#8b949e" font-size="11">REAL CONTRIBUTION DAYS / {calendar["totalContributions"]} CONTRIBUTIONS</text>
    {month_text}{days_text}
  </g>
  <g>{''.join(cells)}</g>
  <g>{''.join(rings)}</g>
  <!-- The comet moves only between real nonzero contribution cells. -->
  <g>
    <g filter="url(#glow)"><circle cx="0" cy="0" r="15" fill="#fb923c" opacity=".68"/></g>
    <g>
      <path d="M-50 0 Q-29 -10 0 0 Q-29 10 -50 0" fill="url(#fire)" opacity=".85"/>
      <path d="M-82 0 Q-35 -4 -9 0 Q-35 4 -82 0" fill="url(#fire)" opacity=".48"/>
      <path d="M-35 0 L-8 -3 L-8 3 Z" fill="#fed7aa" opacity=".75"/>
      <animateTransform attributeName="transform" type="scale"
        values="{flame_scales}" keyTimes="{smil_times}" calcMode="linear"
        dur="{duration:.2f}s" repeatCount="indefinite"/>
    </g>
    <circle r="9" fill="url(#core)"/>
    <circle r="3.5" fill="#fffde8"/>
    <circle r="7" fill="none" stroke="#fde68a" opacity=".7">
      <animate attributeName="r" values="{glow_radii}"
        keyTimes="{smil_times}" calcMode="linear" dur="{duration:.2f}s"
        repeatCount="indefinite"/>
    </circle>
    <animateMotion dur="{duration:.2f}s" calcMode="linear"
      keyTimes="{smil_times}" keyPoints="{smil_points}"
      path="{path_string}" rotate="auto" repeatCount="indefinite"/>
  </g>
  <g font-family="ui-monospace,Consolas,monospace" font-size="11" fill="#8b949e">
    <text x="22" y="248">Flame strength follows contribution intensity</text>
    <text x="{width-22}" y="248" text-anchor="end">{len(active)} active days · generated from GitHub GraphQL</text>
  </g>
</svg>
'''


def main():
    calendar = fetch_calendar()
    svg = make_svg(calendar)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(svg, encoding="utf-8")
    print(f"Generated {OUTPUT} ({calendar['totalContributions']} contributions)")


if __name__ == "__main__":
    main()
