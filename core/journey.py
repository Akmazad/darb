"""Points, ranks, badges and streaks, all worked out from the list of finished conversations ("attempts")."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

RIYADH = timezone(timedelta(hours=3))

# (points needed, English, Arabic)
RANKS = [
    (0, "Newcomer", "مُسْتَجِدّ"),
    (100, "Explorer", "مُسْتَكْشِف"),
    (300, "Speaker", "مُتَحَدِّث"),
    (600, "Conversationalist", "مُحَاوِر"),
    (1000, "Fluent", "طَلِق"),
    (1600, "Ambassador", "سَفِير"),
]

CATEGORY_BADGES = {
    "offices": ("Paperwork pro", "3 situations in offices & paperwork"),
    "teaching": ("Class act", "3 situations in class & study"),
    "health": ("Health-ready", "3 health situations"),
    "people": ("Good company", "3 situations with people"),
    "daily": ("At home here", "3 daily-life situations"),
    "around": ("Finds the way", "3 getting-around situations"),
}


@dataclass(frozen=True)
class Badge:
    id: str
    name: str
    how: str
    earned: bool


def n(value) -> int:
    """A whole number from a stored field, treating missing or damaged values as 0."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def day_of(iso: str) -> date:
    try:
        moment = datetime.fromisoformat(str(iso))
    except ValueError:
        return date.min
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(RIYADH).date()


def today() -> date:
    return datetime.now(RIYADH).date()


def points_for(attempt: dict, previous: list[dict]) -> tuple[int, list[tuple[str, int]]]:
    """Points for one finished conversation, with the reasons, given everything before it."""
    parts = [("Missions done", 10 * n(attempt.get("missions_done"))),
             ("Review score", max(0, min(100, n(attempt.get("overall")))) // 5)]
    if n(attempt.get("missions_total")) and n(attempt.get("missions_done")) >= n(attempt.get("missions_total")):
        parts.append(("All missions", 10))
    if all(p.get("scene_id") != attempt.get("scene_id") for p in previous):
        parts.append(("New situation", 15))
    if attempt.get("custom"):
        parts.append(("Your own situation", 5))
    if attempt.get("spoken"):
        parts.append(("Spoke out loud", min(10, 2 * n(attempt["spoken"]))))
    if all(day_of(p.get("created")) != day_of(attempt.get("created")) for p in previous):
        parts.append(("First practice today", 5))
    parts = [(name, n) for name, n in parts if n > 0]
    return sum(n for _, n in parts), parts


def total_points(attempts: list[dict]) -> int:
    return sum(n(a.get("points")) for a in attempts)


def rank(points: int) -> tuple[tuple[int, str, str], tuple[int, str, str] | None]:
    """(current rank, next rank or None)."""
    current = RANKS[0]
    for r in RANKS:
        if points >= r[0]:
            current = r
    i = RANKS.index(current)
    return current, RANKS[i + 1] if i + 1 < len(RANKS) else None


def streak(attempts: list[dict], on: date | None = None) -> int:
    """Consecutive days with practice, ending today (or yesterday, so it isn't lost before today's session)."""
    days = {day_of(a.get("created")) for a in attempts}
    d = on or today()
    if d not in days:
        d -= timedelta(days=1)
    n = 0
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


def best_scores(attempts: list[dict]) -> dict[str, int]:
    best: dict[str, int] = {}
    for a in attempts:
        best[a.get("scene_id")] = max(best.get(a.get("scene_id"), 0), n(a.get("overall")))
    return best


def longest_streak(attempts: list[dict]) -> int:
    days = sorted({day_of(a.get("created")) for a in attempts} - {date.min})
    best = run = 0
    prev = None
    for d in days:
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        best, prev = max(best, run), d
    return best


def badges(attempts: list[dict]) -> list[Badge]:
    scenes = {a.get("scene_id") for a in attempts}
    by_cat: dict[str, set[str]] = {}
    for a in attempts:
        by_cat.setdefault(a.get("category"), set()).add(a.get("scene_id"))
    spoken = sum(n(a.get("spoken")) for a in attempts)
    words = sum(n(a.get("words")) for a in attempts)
    longest = longest_streak(attempts)
    out = [
        Badge("first", "First conversation", "Finish any situation", bool(attempts)),
        Badge("full", "Mission complete", "Tick off every mission in a situation",
              any(n(a.get("missions_total")) and n(a.get("missions_done")) >= n(a.get("missions_total")) for a in attempts)),
        Badge("high", "High marks", "Score 85 or more in a review", any(n(a.get("overall")) >= 85 for a in attempts)),
        Badge("voice", "Spoke up", "Say 10 things out loud with the microphone", spoken >= 10),
        Badge("explorer", "Explorer", "Practise 5 different situations", len(scenes) >= 5),
        Badge("seasoned", "Seasoned", "Practise 15 different situations", len(scenes) >= 15),
        Badge("author", "Scene writer", "Practise a situation you described yourself", any(a.get("custom") for a in attempts)),
        Badge("words", "Word collector", "Pick up 40 new words", words >= 40),
        Badge("streak3", "Three days running", "Practise three days in a row", longest >= 3),
        Badge("streak7", "A week of Arabic", "Practise seven days in a row", longest >= 7),
    ]
    out += [Badge(f"cat_{c}", name, how, len(by_cat.get(c, ())) >= 3) for c, (name, how) in CATEGORY_BADGES.items()]
    return out
