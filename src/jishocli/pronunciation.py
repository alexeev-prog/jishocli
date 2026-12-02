"""Pronunciation helpers: mora counting, minimal pairs and pitch examples.

The module is deliberately small and offline. It does not claim to be a pitch
accent dictionary: it explains the rhythm of Japanese and shows classic pairs
where length, gemination or tone change the meaning.
"""

from __future__ import annotations

from .romaji import reading_romaji

SMALL_KANA = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")
KANA_RANGES = (("\u3041", "\u3096"), ("\u30a1", "\u30fa"))


def is_kana(char: str) -> bool:
    return len(char) == 1 and any(low <= char <= high for low, high in KANA_RANGES)


def morae(text: str) -> list[str]:
    """Split kana text into morae.

    Small ゃゅょ combine with the previous kana (きゃ = one mora), while っ, ん
    and ー always count as their own mora. Non-kana characters pass through
    untouched so mixed text still renders in order.
    """
    out: list[str] = []
    for char in str(text or ""):
        if char in SMALL_KANA and out and is_kana(out[-1][-1]):
            out[-1] += char
        else:
            out.append(char)
    return out


def mora_count(text: str) -> int:
    return len([m for m in morae(text) if is_kana(m[0]) or m[0] == "ー"])


def _kind(mora: str) -> str:
    if mora == "ー":
        return "long"
    if mora in {"っ", "ッ"}:
        return "pause"
    if mora in {"ん", "ン"}:
        return "n"
    if len(mora) > 1 and mora[0] in SMALL_KANA:
        return "small"
    if not is_kana(mora[0]):
        return "other"
    return "mora"


def _romaji(mora: str, previous: str = "") -> str:
    if mora == "ー":
        tail = reading_romaji(previous)[-1:] if previous else ""
        return tail or "—"
    if mora in {"っ", "ッ"}:
        return "·"
    return reading_romaji(mora)


def analyze(text: str) -> dict:
    """Return morae with romanization plus learner-oriented warnings."""
    text = " ".join(str(text or "").split())
    items = []
    previous = ""
    for mora in morae(text):
        items.append(
            {"mora": mora, "romaji": _romaji(mora, previous), "kind": _kind(mora)}
        )
        if is_kana(mora[0]) or mora == "ー":
            previous = mora
    count = mora_count(text)
    warnings = []
    if any(item["kind"] == "long" for item in items):
        warnings.append(
            "ー или долгая гласная: тяните звук на одну мору, иначе смысл меняется."
        )
    if any(item["kind"] == "pause" for item in items):
        warnings.append("っ: короткая пауза перед согласным, а не удвоение звука.")
    if any(item["kind"] == "n" for item in items):
        warnings.append(
            "ん: отдельная мора; перед б/п/м звучит ближе к [m], перед г/к — к [ŋ]."
        )
    return {"text": text, "items": items, "count": count, "warnings": warnings}


MINIMAL_PAIRS = [
    {
        "a": "おばさん",
        "ra": "obasan",
        "ma": "тётя",
        "b": "おばあさん",
        "rb": "obaasan",
        "mb": "бабушка",
        "why": "Долгая あ добавляет мору и меняет слово.",
    },
    {
        "a": "きて",
        "ra": "kite",
        "ma": "приходи",
        "b": "きって",
        "rb": "kitte",
        "mb": "марка",
        "why": "小さい っ — пауза перед согласным.",
    },
    {
        "a": "ここ",
        "ra": "koko",
        "ma": "здесь",
        "b": "こうこう",
        "rb": "koukou",
        "mb": "старшая школа",
        "why": "Долгая お меняет длину и смысл.",
    },
    {
        "a": "ビル",
        "ra": "biru",
        "ma": "здание",
        "b": "ビール",
        "rb": "biiru",
        "mb": "пиво",
        "why": "В катакане долготу показывает знак ー.",
    },
    {
        "a": "かこ",
        "ra": "kako",
        "ma": "прошлое",
        "b": "かっこ",
        "rb": "kakko",
        "mb": "скобка / вид",
        "why": "っ создаёт паузу и меняет слово.",
    },
    {
        "a": "しゅじん",
        "ra": "shujin",
        "ma": "муж (свой)",
        "b": "しゅうじん",
        "rb": "shuujin",
        "mb": "заключённый",
        "why": "Долгота после ゅ — отдельная мора.",
    },
]

PITCH_WORDS = [
    {"word": "雨", "reading": "あめ", "pattern": "HL", "meaning": "дождь"},
    {"word": "飴", "reading": "あめ", "pattern": "LH", "meaning": "конфета"},
    {"word": "箸", "reading": "はし", "pattern": "HL", "meaning": "палочки"},
    {"word": "橋", "reading": "はし", "pattern": "LH", "meaning": "мост"},
    {"word": "日本", "reading": "にほん", "pattern": "LHL", "meaning": "Япония"},
    {"word": "学校", "reading": "がっこう", "pattern": "HLLL", "meaning": "школа"},
    {"word": "桜", "reading": "さくら", "pattern": "HLL", "meaning": "сакура"},
]

TIPS = [
    "Гласные произносятся коротко и чисто: あ — это [a], а не [а:].",
    "Мора — ритмический шаг; ん и っ тоже занимают целую мору.",
    "Японское «ударение» — это высота тона, а не сила голоса.",
    "Долгота важнее скорости: おばあさん и おばさん — разные слова.",
    "Слушайте пары «обычно / медленно» и повторяйте вслух, совпадая с ритмом.",
]
