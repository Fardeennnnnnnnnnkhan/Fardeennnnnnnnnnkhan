"""Draws the activity cards in assets/ from public GitHub data.

Runs daily from .github/workflows/snake.yml. Uses only the standard library.
Letters are drawn as paths from glyphs.json so the cards look the same everywhere.
"""
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = json.loads((ROOT / "scripts/glyphs.json").read_text())
INK, NAVY, ROYAL, IVORY, MIST, APRICOT = "#0A1128", "#18265C", "#2D4391", "#F1EDE4", "#B9C0DA", "#E8B98A"
THEMES = {
    "light": dict(card=IVORY, text=INK, muted=ROYAL, stroke=INK, bar=ROYAL, tile="#E0DACC", empty="#D5CFC1",
                  langs=[APRICOT, ROYAL, MIST, NAVY, "#8A93B5"]),
    "dark": dict(card=NAVY, text=IVORY, muted=MIST, stroke=ROYAL, bar=MIST, tile=INK, empty=ROYAL,
                 langs=[APRICOT, IVORY, MIST, ROYAL, "#7585C0"]),
}
# Notebook files store their output, which would swamp the language chart.
SKIP_LANGUAGES = {"Jupyter Notebook"}


# ---------- data ----------

def request(url, token, body=None):
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "profile-stats", "Accept": "application/vnd.github+json"}
    data = json.dumps(body).encode() if body else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=30) as response:
        return json.load(response)


def graphql(token, query, **variables):
    result = request("https://api.github.com/graphql", token, {"query": query, "variables": variables})
    if result.get("errors"):
        raise RuntimeError(result["errors"])
    return result["data"]["user"]


CALENDAR = "contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}"


def fetch(user, token):
    main = graphql(token, """query($u:String!){user(login:$u){createdAt
      contributionsCollection{contributionYears totalCommitContributions totalPullRequestContributions
        totalPullRequestReviewContributions totalIssueContributions %s}
      repositories(first:100,ownerAffiliations:OWNER,privacy:PUBLIC,isFork:false,orderBy:{field:PUSHED_AT,direction:DESC}){
        totalCount nodes{name description pushedAt primaryLanguage{name} languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}}
    }}""" % CALENDAR, u=user)
    collection = main["contributionsCollection"]

    history = {}
    for year in collection["contributionYears"]:
        data = graphql(token, "query($u:String!,$a:DateTime!,$b:DateTime!){user(login:$u){contributionsCollection(from:$a,to:$b){%s}}}" % CALENDAR,
                       u=user, a=f"{year}-01-01T00:00:00Z", b=f"{year}-12-31T23:59:59Z")
        history.update(days_of(data["contributionsCollection"]))
    recent = days_of(collection)
    history.update(recent)

    since = datetime.now(timezone.utc) - timedelta(days=30)
    pushes = 0
    for page in (1, 2, 3):
        events = request(f"https://api.github.com/users/{user}/events/public?per_page=100&page={page}", token)
        pushes += sum(e["type"] == "PushEvent" and datetime.fromisoformat(e["created_at"].replace("Z", "+00:00")) >= since for e in events)
        if len(events) < 100:
            break

    sizes = {}
    for repo in main["repositories"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            if edge["node"]["name"] not in SKIP_LANGUAGES:
                sizes[edge["node"]["name"]] = sizes.get(edge["node"]["name"], 0) + edge["size"]

    return dict(commits=collection["totalCommitContributions"], pulls=collection["totalPullRequestContributions"],
                repos=main["repositories"]["totalCount"], pushes=pushes, languages=sizes,
                reviews=collection["totalPullRequestReviewContributions"], issues=collection["totalIssueContributions"],
                joined=main["createdAt"][:4], recent=recent, history=history, today=max(recent),
                latest=[r for r in main["repositories"]["nodes"] if r["name"].lower() != user.lower()][:5])


def days_of(collection):
    return {date.fromisoformat(d["date"]): d["contributionCount"]
            for week in collection["contributionCalendar"]["weeks"] for d in week["contributionDays"]}


def streaks(history, today):
    """Return (current, longest) as (length, first day, last day)."""
    runs, start, previous = [], None, None
    for day in sorted(d for d, count in history.items() if count and d <= today):
        if previous != day - timedelta(days=1):
            start = day
            runs.append(None)
        runs[-1] = ((day - start).days + 1, start, day)
        previous = day
    none = (0, None, None)
    longest = max(runs, key=lambda r: r[0], default=none)
    # Today still counts as open, so a streak ending yesterday is alive.
    current = runs[-1] if runs and runs[-1][2] >= today - timedelta(days=1) else none
    return current, longest


# ---------- drawing ----------

def width(text, size, font):
    glyphs = FONTS[font]
    return sum(glyphs[c][0] for c in text) * size / glyphs["upem"]


def text(value, x, y, size, fill, font="text", align="left"):
    value = str(value)
    x -= {"left": 0, "center": .5, "right": 1}[align] * width(value, size, font)
    glyphs, scale, out = FONTS[font], size / FONTS[font]["upem"], ""
    for c in value:
        advance, path = glyphs[c]
        if path:
            out += f'<path transform="translate({x:.1f} {y}) scale({scale:.4f} -{scale:.4f})" d="{path}"/>'
        x += advance * scale
    return f'<g fill="{fill}">{out}</g>'


def card(w, h, title, note, draw):
    """Return the finished card for each theme."""
    cards = {}
    for theme, t in THEMES.items():
        body, css = draw(t)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img"><title>{title}</title>'
               f'<style>.up{{transform-box:fill-box;transform-origin:bottom;animation:up 1s cubic-bezier(.2,.8,.2,1) backwards}}@keyframes up{{from{{transform:scaleY(0)}}}}{css}'
               '@media (prefers-reduced-motion:reduce){*{animation:none!important}}</style>'
               f'<rect x="2" y="2" width="{w-4}" height="{h-4}" rx="20" fill="{t["card"]}" stroke="{t["stroke"]}" stroke-width="2.5"/>'
               f'{text(title, 26, 46, 24, t["text"], "bold")}{text(note, w-26, 45, 16, t["muted"], align="right")}{body}</svg>')
        cards[theme] = svg
    return cards


def save(name, cards):
    for theme, svg in cards.items():
        (ROOT / f"assets/{name}-{theme}.svg").write_text(svg)


def save_pair(name, height, left, right):
    """Put two 430-wide cards side by side, plus a stacked version for phones."""
    root = '<svg xmlns="http://www.w3.org/2000/svg"'
    for theme in THEMES:
        first = left[theme].replace(root, '<svg x="0" y="0"', 1)
        for suffix, w, h, x, y in (("", 880, height, 450, 0), ("-mobile", 430, 2 * height + 16, 0, height + 16)):
            second = right[theme].replace(root, f'<svg x="{x}" y="{y}"', 1)
            (ROOT / f"assets/{name}{suffix}-{theme}.svg").write_text(
                f'{root} width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">{first}{second}</svg>')


def short(day):
    return f"{day:%b} {day.day}" if day else ""


def span(run):
    return "No active streak" if not run[0] else short(run[1]) if run[0] == 1 else f"{short(run[1])} - {short(run[2])}"


ICONS = {  # 24 x 24 line icons
    "Commits": "M1 12h6M17 12h6M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0",
    "Pushes": "M12 16V3M6 9l6-6 6 6M4 21h16",
    "Pull requests": "M6 9v12M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6M18 15V9a4 4 0 0 0-4-4h-3M18 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6",
    "Public repos": "M5 3h14v18H8a3 3 0 0 1-3-3zM5 18a3 3 0 0 1 3-3h11",
}


def draw_activity(d):
    items = [("Commits", d["commits"], "past year"), ("Pushes", d["pushes"], "past 30 days"),
             ("Pull requests", d["pulls"], "past year"), ("Public repos", d["repos"], "in total")]

    def draw(t):
        out = ""
        for i, (label, value, period) in enumerate(items):
            x, y = 24 + i % 2 * 195, 66 + i // 2 * 98
            out += f'<rect x="{x}" y="{y}" width="187" height="90" rx="14" fill="{t["tile"]}"/>'
            out += f'<g transform="translate({x+145} {y+14})"><path class="ic" style="animation-delay:{i*.5}s" pathLength="100" stroke-dasharray="100" d="{ICONS[label]}" fill="none" stroke="{APRICOT if t["tile"] == INK else ROYAL}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></g>'
            out += text(f"{value:,}" if isinstance(value, int) else value, x + 16, y + 40, 33, t["text"], "bold")
            out += text(label, x + 16, y + 62, 17, t["text"]) + text(period, x + 16, y + 80, 14.5, t["muted"])
        return out, ".ic{animation:ic 8s infinite}@keyframes ic{0%{stroke-dashoffset:100}14%,100%{stroke-dashoffset:0}}"
    return draw


def tiles(items, t):
    out = ""
    for i, (label, value, note) in enumerate(items):
        x, y = 24 + i % 2 * 195, 66 + i // 2 * 98
        out += f'<rect x="{x}" y="{y}" width="187" height="90" rx="14" fill="{t["tile"]}"/>'
        out += text(value, x + 16, y + 40, 33, t["text"], "bold")
        out += text(label, x + 16, y + 62, 17, t["text"]) + text(note, x + 16, y + 80, 14.5, t["muted"])
    return out


def draw_all_time(d):
    history = {day: c for day, c in d["history"].items() if c}
    best = max(history, key=history.get, default=None)
    items = [("Contributions", f"{sum(history.values()):,}" if history else "-", "all time"),
             ("Active days", f"{len(history):,}" if history else "-", "all time"),
             ("Best day", history[best] if best else "-", f"{short(best)}, {best.year}" if best else ""),
             ("Joined GitHub", d["joined"], "")]
    return lambda t: (tiles(items, t), "")


def draw_mix(d):
    items = [("Commits", d["commits"]), ("Pull requests", d["pulls"]), ("Code reviews", d["reviews"]), ("Issues opened", d["issues"])]
    top = max((v for _, v in items if isinstance(v, int)), default=0)

    def draw(t):
        out = ""
        for i, (label, value) in enumerate(items):
            y = 84 + i * 47
            out += text(label, 26, y, 17.5, t["text"]) + text(value, 404, y, 18, t["text"], "bold", "right")
            out += f'<rect x="26" y="{y+9}" width="378" height="10" rx="5" fill="{t["empty"]}"/>'
            if top and value:
                out += f'<rect class="gr" style="animation-delay:{i*.15:.2f}s" x="26" y="{y+9}" width="{max(378*value/top, 10):.1f}" height="10" rx="5" fill="{APRICOT if value == top else t["bar"]}"/>'
        return out, GROW
    return draw


GROW = ".gr{transform-box:fill-box;transform-origin:left;animation:gr 1.6s cubic-bezier(.3,0,.2,1) backwards}@keyframes gr{from{transform:scaleX(0)}}"


def clip(value, size, limit, font="text"):
    """Keep printable ASCII (the only drawn characters) and shorten to fit."""
    value = " ".join("".join(c if " " <= c <= "~" else " " for c in value or "").split())
    if width(value, size, font) <= limit:
        return value
    while value and width(value + "...", size, font) > limit:
        value = value[:-1]
    return value.rstrip(" ,.-") + "..."


def draw_recent(d):
    def draw(t):
        out = "" if d["latest"] else text("Fills in after the first update on GitHub", 440, 170, 19, t["muted"], align="center")
        for i, repo in enumerate(d["latest"]):
            y = 92 + i * 44
            if i:
                out += f'<path d="M26 {y-28}H854" stroke="{t["empty"]}" stroke-width="1.5"/>'
            out += f'<circle class="dt" style="animation-delay:{i*.4:.1f}s" cx="34" cy="{y-6}" r="6" fill="{APRICOT if i == 0 else t["bar"]}"/>'
            out += text(clip(repo["name"], 18.5, 218, "bold"), 54, y, 18.5, t["text"], "bold")
            out += text(clip(repo["description"], 16.5, 330), 290, y, 16.5, t["muted"])
            out += text(clip((repo["primaryLanguage"] or {}).get("name", ""), 16.5, 120), 646, y, 16.5, t["text"])
            out += text(short(date.fromisoformat(repo["pushedAt"][:10])), 854, y, 16, t["muted"], "mono", "right")
        return out, ".dt{transform-box:fill-box;transform-origin:center;animation:dt 2.4s ease-in-out infinite}@keyframes dt{50%{transform:scale(.55)}}"
    return draw


def draw_streak(d):
    current, longest = streaks(d["history"], d["today"]) if d["today"] else (("-", None, None),) * 2

    def draw(t):
        out = ('<g transform="translate(26 74)"><g class="fl"><path fill="%s" d="M30 0c4 14 24 22 24 46a26 26 0 0 1-52 0c0-12 7-18 11-27 4 4 5 8 6 12C27 24 31 13 30 0z"/>'
               '<path fill="%s" d="M29 38c2 7 10 11 10 20a11 11 0 0 1-22 0c0-8 9-11 12-20z"/></g></g>') % (APRICOT, t["card"])
        out += text(current[0], 98, 122, 58, t["text"], "bold")
        if d["today"]:
            for run, x in ((current, 98), (longest, 256)):
                out += text("day" if run[0] == 1 else "days", x + width(str(run[0]), 58, "bold") + 8, 122, 18, t["muted"])
        out += text("Current streak", 26, 178, 17, t["text"]) + text(span(current) if d["today"] else "", 26, 200, 15.5, t["muted"])
        out += f'<path d="M232 74V200" stroke="{t["empty"]}" stroke-width="2"/>'
        out += text(longest[0], 256, 122, 58, t["text"], "bold")
        out += text("Longest streak", 256, 178, 17, t["text"]) + text(span(longest) if d["today"] else "", 256, 200, 15.5, t["muted"])
        for i in range(21):
            on = d["today"] and d["history"].get(d["today"] - timedelta(days=20 - i), 0)
            out += f'<rect class="dy" style="animation-delay:{i*.07:.2f}s" x="{26+i*18.1:.1f}" y="222" width="14" height="18" rx="4" fill="{APRICOT if on else t["empty"]}"/>'
        return out, (".fl{transform-box:fill-box;transform-origin:bottom;animation:fl 1.8s ease-in-out infinite}@keyframes fl{50%{transform:scale(.95,1.06) skewX(-2deg)}}"
                     ".dy{animation:dy 5s infinite}@keyframes dy{0%{opacity:.25}12%,100%{opacity:1}}")
    return draw


def draw_contributions(d):
    days = sorted(d["recent"].items())
    weeks = [days[i:i + 7] for i in range(0, len(days), 7)][-53:]
    totals = [sum(c for _, c in week) for week in weeks]
    top = max(totals, default=0)

    def draw(t):
        base, out, seen, last = 200, "", None, -99
        out += f'<path d="M26 {base+1}H854" stroke="{t["empty"]}" stroke-width="2"/>'
        if not days:
            return out + text("Fills in after the first update on GitHub", 440, 140, 19, t["muted"], align="center"), ""
        step = 828 / len(weeks)
        for i, (week, total) in enumerate(zip(weeks, totals)):
            x, tall = 26 + i * step, 104 * total / top if top else 0
            if total:
                peak = total == top
                out += f'<rect class="up" style="animation-delay:{i*.025:.2f}s" x="{x+1.5:.1f}" y="{base-max(tall,4):.1f}" width="{step-4:.1f}" height="{max(tall,4):.1f}" rx="3.5" fill="{APRICOT if peak else t["bar"]}"/>'
            month = week[0][0].month
            if month != seen and i - last >= 3 and i <= len(weeks) - 3:
                out += text(f"{week[0][0]:%b}", x + 1, base + 24, 15, t["muted"])
                last = i
            seen = month
        if top:
            i = totals.index(top)
            x = min(max(26 + (i + .5) * step, 90), 790)
            out += text(f"Best week: {top}", x, base - 114, 16, t["text"], align="center")
        return out, ""
    return draw


def draw_languages(d):
    total = sum(d["languages"].values())
    ranked = sorted(d["languages"].items(), key=lambda kv: -kv[1])
    items = ranked[:5] if len(ranked) <= 5 else ranked[:4] + [("Other", sum(v for _, v in ranked[4:]))]

    def draw(t):
        out, x = '<clipPath id="c"><rect class="gr" x="26" y="70" width="378" height="20" rx="10"/></clipPath>', 26
        out += f'<rect x="26" y="70" width="378" height="20" rx="10" fill="{t["empty"]}"/><g clip-path="url(#c)">'
        rows = ""
        for i, (name, size) in enumerate(items):
            share = size / total
            out += f'<rect x="{x:.1f}" y="70" width="{378*share+.5:.1f}" height="20" fill="{t["langs"][i]}"/>'
            x += 378 * share
            y = 124 + i * 26
            rows += (f'<rect x="26" y="{y-13}" width="15" height="15" rx="4" fill="{t["langs"][i]}" stroke="{t["stroke"]}" stroke-width="1.5"/>'
                     + text(name, 52, y, 18, t["text"]) + text(f"{share*100:.1f}%", 404, y, 17, t["muted"], "mono", "right"))
        if not items:
            rows = text("Fills in after the first update", 215, 160, 18, t["muted"], align="center")
        return out + "</g>" + rows, ".gr{transform-box:fill-box;transform-origin:left;animation:gr 1.6s cubic-bezier(.3,0,.2,1) backwards}@keyframes gr{from{transform:scaleX(0)}}"
    return draw


def draw_weekdays(d):
    totals = [0] * 7
    for day, count in d["recent"].items():
        totals[day.weekday()] += count
    top = max(totals)

    def draw(t):
        out = f'<path d="M26 205H404" stroke="{t["empty"]}" stroke-width="2"/>'
        if not top:
            return out + text("Fills in after the first update", 215, 140, 18, t["muted"], align="center"), ""
        for i, total in enumerate(totals):
            x, tall = 30 + i * 54, max(104 * total / top, 3)
            out += f'<rect class="up" style="animation-delay:{i*.08:.2f}s" x="{x}" y="{204-tall:.1f}" width="42" height="{tall:.1f}" rx="7" fill="{APRICOT if total == top else t["bar"]}"/>'
            out += text(total, x + 21, round(195 - tall), 16, t["text"], "bold", "center")
            out += text(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i], x + 21, 229, 16, t["muted"], align="center")
        return out, ""
    return draw


def render(d):
    active = sum(1 for c in d["recent"].values() if c)
    note = f"{sum(d['recent'].values()):,} in the past year, {active} active days" if d["today"] else "Past year"
    save_pair("overview", 268, card(430, 268, "Overview", "", draw_activity(d)),
              card(430, 268, "Streaks", "Last 21 days below", draw_streak(d)))
    save_pair("totals", 268, card(430, 268, "All time", "", draw_all_time(d)),
              card(430, 268, "Contribution mix", "Past year", draw_mix(d)))
    save_pair("habits", 250, card(430, 250, "Top languages", "By code size", draw_languages(d)),
              card(430, 250, "Busiest days", "Past year", draw_weekdays(d)))
    save("contributions", card(880, 246, "Contributions per week", note, draw_contributions(d)))
    save("recent", card(880, 296, "Latest work", "Most recently updated repositories", draw_recent(d)))


EMPTY = dict(commits="-", pushes="-", pulls="-", repos="-", reviews="-", issues="-", joined="-", latest=[], languages={}, recent={}, history={}, today=None)

if __name__ == "__main__":
    if "--empty" in sys.argv:
        render(EMPTY)
    else:
        render(fetch(os.environ["GITHUB_REPOSITORY_OWNER"], os.environ["GITHUB_TOKEN"]))
