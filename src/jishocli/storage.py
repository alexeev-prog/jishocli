"""Local, transparent study database with a quadratic-free SM-2 scheduler."""

from __future__ import annotations

import csv
import io
import json
import os
from datetime import date, timedelta
from pathlib import Path

from .util import data_dir

EXPORT_FIELDS = (
    "word",
    "reading",
    "romaji",
    "meaning",
    "example",
    "tags",
    "box",
    "due",
    "reviews",
)


def default_path() -> Path:
    return data_dir() / "cards.json"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class Store:
    """JSON-backed card collection.

    The file stays human readable: every schedule decision is a plain number,
    so a learner can inspect or edit it without special tools.
    """

    def __init__(self, path: Path | None = None):
        self.path = path or default_path()
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            loaded = {}
        if not isinstance(loaded, dict):
            loaded = {}
        loaded.setdefault("cards", [])
        if not isinstance(loaded["cards"], list):
            loaded["cards"] = []
        self.data = loaded
        self._index: dict[str, dict] | None = None

    # --- persistence ---------------------------------------------------------

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            tmp.replace(self.path)
        except OSError:
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        self._index = None

    def reload(self) -> None:
        """Re-read the file so web requests see changes made by the CLI."""
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return
        if isinstance(loaded, dict) and isinstance(loaded.get("cards"), list):
            self.data = loaded
            self.data.setdefault("cards", [])
            self._index = None

    def _by_word(self) -> dict[str, dict]:
        if self._index is None:
            self._index = {c.get("word", ""): c for c in self.data["cards"]}
        return self._index

    # --- cards ---------------------------------------------------------------

    def add(self, card: dict) -> bool:
        word = str(card.get("word") or "").strip()
        if not word:
            return False
        if word in self._by_word():
            return False
        today = date.today().isoformat()
        tags = card.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.replace(",", " ").split() if t.strip()]
        entry = {
            "word": word,
            "reading": str(card.get("reading") or "").strip(),
            "meaning": str(card.get("meaning") or "").strip(),
            "notes": str(card.get("notes") or ""),
            "example": str(card.get("example") or ""),
            "romaji": str(card.get("romaji") or ""),
            "source": card.get("source", "manual"),
            "tags": list(dict.fromkeys(tags)),
            "box": 0,
            "ease": 2.5,
            "interval": 0,
            "lapses": 0,
            "due": card.get("due") or today,
            "reviews": 0,
            "created": today,
        }
        self.data["cards"].append(entry)
        self.save()
        return True

    def remove(self, word: str) -> bool:
        before = len(self.data["cards"])
        self.data["cards"] = [c for c in self.data["cards"] if c.get("word") != word]
        if len(self.data["cards"]) != before:
            self.save()
            return True
        return False

    def get(self, word: str) -> dict | None:
        return self._by_word().get(word)

    @property
    def cards(self) -> list[dict]:
        return self.data["cards"]

    def search(self, query: str) -> list[dict]:
        needle = (query or "").strip().lower()
        if not needle:
            return list(self.cards)
        return [
            c
            for c in self.cards
            if needle in str(c.get("word", "")).lower()
            or needle in str(c.get("reading", "")).lower()
            or needle in str(c.get("meaning", "")).lower()
            or needle in str(c.get("romaji", "")).lower()
            or any(needle in t.lower() for t in c.get("tags", []))
        ]

    def tags(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for card in self.cards:
            for tag in card.get("tags", []):
                counts[tag] = counts.get(tag, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))

    def by_tag(self, tag: str) -> list[dict]:
        return [c for c in self.cards if tag in c.get("tags", [])]

    # --- scheduling ----------------------------------------------------------

    def due(self) -> list[dict]:
        today = date.today().isoformat()
        return [c for c in self.cards if c.get("due", today) <= today]

    def due_count(self) -> int:
        today = date.today().isoformat()
        return sum(1 for c in self.cards if c.get("due", today) <= today)

    def upcoming(self, days: int = 7) -> dict[str, int]:
        """How many cards become due on each of the next N days."""
        today = date.today()
        out = {(today + timedelta(days=i)).isoformat(): 0 for i in range(days)}
        for card in self.cards:
            due = card.get("due", today.isoformat())
            if due in out:
                out[due] += 1
        return out

    def review(self, card: dict, quality: int) -> None:
        """SM-2 style review.

        ``quality`` 0–5 follows the classic scale: below 3 the card lapses and
        returns tomorrow; higher grades grow the interval by the card's ease.
        The legacy ``box`` field is kept in sync for old exports and filters.
        """
        quality = int(_clamp(int(quality), 0, 5))
        ease = float(card.get("ease", 2.5))
        interval = int(card.get("interval", 0) or 0)
        reviews = int(card.get("reviews", 0) or 0)
        ease = _clamp(
            ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)), 1.3, 2.8
        )
        if quality < 3:
            interval = 1
            card["lapses"] = int(card.get("lapses", 0)) + 1
            card["box"] = 0
        else:
            if reviews == 0 or interval <= 0:
                interval = 1
            elif interval == 1:
                interval = 3
            else:
                interval = max(2, round(interval * ease))
            card["box"] = min(
                5,
                max(int(card.get("box", 0)), (2, 2, 3, 4, 5, 5)[min(5, interval // 4)]),
            )
        card["ease"] = round(ease, 2)
        card["interval"] = int(interval)
        card["due"] = (date.today() + timedelta(days=int(interval))).isoformat()
        card["reviews"] = reviews + 1
        card["last"] = date.today().isoformat()
        today = date.today().isoformat()
        history = self.data.setdefault("history", [])
        if today not in history:
            history.append(today)
        daily = self.data.setdefault("daily", {})
        daily[today] = daily.get(today, 0) + 1
        self.save()

    # --- goals and streaks ---------------------------------------------------

    def set_goal(self, value: int) -> None:
        self.data["goal"] = int(_clamp(int(value), 1, 200))
        self.save()

    @property
    def goal(self) -> int:
        return int(self.data.get("goal", 10))

    def today_count(self) -> int:
        return int(self.data.get("daily", {}).get(date.today().isoformat(), 0))

    def daily_counts(self, days: int = 14) -> list[tuple[str, int]]:
        """Activity per day, oldest first, including empty days."""
        daily = self.data.get("daily", {}) or {}
        today = date.today()
        return [
            (
                (today - timedelta(days=offset)).isoformat(),
                int(daily.get((today - timedelta(days=offset)).isoformat(), 0)),
            )
            for offset in range(days - 1, -1, -1)
        ]

    def streak(self) -> int:
        days = set(self.data.get("history", []))
        if not days:
            return 0
        cursor = date.today()
        if cursor.isoformat() not in days:
            cursor -= timedelta(days=1)
        count = 0
        while cursor.isoformat() in days:
            count += 1
            cursor -= timedelta(days=1)
        return count

    def best_streak(self) -> int:
        days = sorted(
            {date.fromisoformat(d) for d in self.data.get("history", []) if d}
        )
        best = current = 0
        previous: date | None = None
        for day in days:
            current = current + 1 if previous and (day - previous).days == 1 else 1
            best = max(best, current)
            previous = day
        return best

    def total_reviews(self) -> int:
        return sum(int(c.get("reviews", 0)) for c in self.cards)

    # --- lesson notes --------------------------------------------------------

    def lesson_note(self, lesson_id: str) -> str:
        return str((self.data.get("lesson_notes") or {}).get(lesson_id, ""))

    def set_lesson_note(self, lesson_id: str, text: str) -> None:
        notes = self.data.setdefault("lesson_notes", {})
        if text.strip():
            notes[lesson_id] = text.strip()
        else:
            notes.pop(lesson_id, None)
        self.save()

    # --- mistake journal -----------------------------------------------------

    def add_mistake(
        self, prompt: str, answer: str, chosen: str = "", source: str = "quiz"
    ) -> None:
        """Keep a short journal of wrong answers so they can be reviewed later."""
        entry = {
            "prompt": str(prompt)[:300],
            "answer": str(answer)[:120],
            "chosen": str(chosen)[:120],
            "source": source,
            "date": date.today().isoformat(),
        }
        mistakes = self.data.setdefault("mistakes", [])
        if any(
            m.get("prompt") == entry["prompt"] and m.get("answer") == entry["answer"]
            for m in mistakes
        ):
            return
        mistakes.append(entry)
        del mistakes[:-200]
        self.save()

    def mistakes(self, limit: int = 20, newest_first: bool = True) -> list[dict]:
        items = list(self.data.get("mistakes", []))
        if newest_first:
            items.reverse()
        return items[:limit]

    def clear_mistakes(self) -> int:
        removed = len(self.data.get("mistakes", []))
        self.data["mistakes"] = []
        self.save()
        return removed

    def mistake_stats(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.data.get("mistakes", []):
            counts[item.get("source", "quiz")] = (
                counts.get(item.get("source", "quiz"), 0) + 1
            )
        return counts

    # --- summaries -----------------------------------------------------------

    def stats(self) -> dict:
        cards = self.cards
        learned = sum(1 for c in cards if int(c.get("box", 0)) >= 3)
        return {
            "total": len(cards),
            "due": self.due_count(),
            "learned": learned,
            "new": sum(1 for c in cards if int(c.get("reviews", 0)) == 0),
            "streak": self.streak(),
            "best_streak": self.best_streak(),
            "reviews": self.total_reviews(),
            "today": self.today_count(),
            "goal": self.goal,
            "tags": self.tags(),
            "lessons": len(self.data.get("lessons", [])),
            "mistakes": len(self.data.get("mistakes", [])),
        }

    # --- export / import -----------------------------------------------------

    def export_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(EXPORT_FIELDS)
        for card in self.cards:
            writer.writerow([self._field(card, key) for key in EXPORT_FIELDS])
        return buf.getvalue()

    @staticmethod
    def _field(card: dict, key: str) -> str:
        value = card.get(key, "")
        if key == "tags":
            return ", ".join(value or [])
        return str(value)

    def export_json(self) -> str:
        return json.dumps(self.data, ensure_ascii=False, indent=2)

    def export_markdown(self) -> str:
        lines = [
            "# Мои карточки jishocli",
            "",
            (
                f"Всего: {len(self.cards)} · к повторению: {self.due_count()} · "
                f"серия: {self.streak()} дн."
            ),
            "",
        ]
        if not self.cards:
            lines.append("_Пока пусто._")
        for card in sorted(self.cards, key=lambda c: c.get("word", "")):
            reading = f" ({card['reading']})" if card.get("reading") else ""
            lines.append(
                f"- **{card.get('word', '')}**{reading} — {card.get('meaning') or '—'}"
                + (f" · `{' '.join(card.get('tags', []))}`" if card.get("tags") else "")
            )
        return "\n".join(lines) + "\n"

    def import_json(self, text: str) -> int:
        data = json.loads(text)
        cards = data.get("cards") if isinstance(data, dict) else data
        if not isinstance(cards, list):
            raise ValueError("Ожидается список карточек")
        added = 0
        for card in cards:
            if isinstance(card, dict) and self.add(card):
                added += 1
        if isinstance(data, dict) and isinstance(data.get("lessons"), list):
            lessons = self.data.setdefault("lessons", [])
            lessons.extend(x for x in data["lessons"] if x not in lessons)
            self.save()
        return added

    def import_csv(self, text: str) -> int:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "word" not in reader.fieldnames:
            raise ValueError("В CSV нужна колонка word")
        added = 0
        for row in reader:
            tags = [
                t.strip() for t in str(row.get("tags") or "").split(",") if t.strip()
            ]
            if self.add(
                {
                    "word": row.get("word", ""),
                    "reading": row.get("reading", ""),
                    "romaji": row.get("romaji", ""),
                    "meaning": row.get("meaning", ""),
                    "example": row.get("example", ""),
                    "source": "csv",
                    "tags": tags,
                }
            ):
                added += 1
        return added

    def export_anki(self) -> str:
        lines = [
            "#separator:tab",
            "#html:false",
            "#tags column:4",
            "#columns:Front\tBack\tReading\tTags",
        ]
        for card in self.cards:
            front = card["word"] + (
                f" ({card['reading']})" if card.get("reading") else ""
            )
            back = card.get("meaning", "") + (
                f"\n{card['example']}" if card.get("example") else ""
            )
            tags = " ".join(f"jishocli::{t}" for t in card.get("tags", []))
            lines.append(
                "\t".join(
                    part.replace("\t", " ").replace("\n", "<br>")
                    for part in (front, back, card.get("reading", ""), tags)
                )
            )
        return "\n".join(lines) + "\n"

    def cache_size(self) -> int:
        from .util import dir_size

        return dir_size(Path(os.path.expanduser(str(self.path))).parent / "cache")
