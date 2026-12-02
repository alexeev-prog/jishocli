"""Build a portable fan site about an anime, a manga or a Japan fact.

The generator collects metadata from AniList (titles, synopsis, characters,
staff, links) and Wikipedia (long intros and lead images in Japanese, Russian
and English), then renders three fully localized pages with local images and
Japanese voice-over. The result is a plain folder that opens from disk.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from .api import (
    ApiError,
    anilist_cast,
    anilist_detail,
    cached_image,
    detect_language,
    is_allowed_image_url,
    search_media,
    search_topics,
    translate,
    tts_audio,
    wiki_subject,
)
from .util import data_dir, normalize_query, parallel_map

LANGS = ("ru", "en", "ja")
LANG_LABEL = {"ru": "RU", "en": "EN", "ja": "JA"}
LANG_TITLE = {"ru": "Русский", "en": "English", "ja": "日本語"}
PAGE_FILE = {"ru": "index.html", "en": "en.html", "ja": "ja.html"}
KIND_LABEL = {"anime": "anime", "manga": "manga", "fact": "fact"}
SEAL = {"anime": "語", "manga": "画", "fact": "和"}

ACCENTS = [
    ("shu", "#b23a2e"),
    ("ai", "#3b5bdb"),
    ("matcha", "#4f7a4a"),
    ("sakura", "#c2557a"),
    ("gold", "#9a7b33"),
    ("ocean", "#2b6cb0"),
    ("plum", "#7b4b7a"),
    ("forest", "#2f6b4f"),
    ("slate", "#4a5568"),
    ("amber", "#b26a1f"),
]

ACCENT_NAMES = {
    "shu": {"ru": "Красный", "en": "Red", "ja": "赤"},
    "ai": {"ru": "Индиго", "en": "Indigo", "ja": "藍"},
    "matcha": {"ru": "Матча", "en": "Matcha", "ja": "抹茶"},
    "sakura": {"ru": "Сакура", "en": "Sakura", "ja": "桜"},
    "gold": {"ru": "Золото", "en": "Gold", "ja": "金"},
    "ocean": {"ru": "Океан", "en": "Ocean", "ja": "海"},
    "plum": {"ru": "Слива", "en": "Plum", "ja": "梅"},
    "forest": {"ru": "Лес", "en": "Forest", "ja": "森"},
    "slate": {"ru": "Графит", "en": "Slate", "ja": "石墨"},
    "amber": {"ru": "Янтарь", "en": "Amber", "ja": "琥珀"},
}

SEASON_NAMES = {
    "WINTER": {"ru": "Зима", "en": "Winter", "ja": "冬"},
    "SPRING": {"ru": "Весна", "en": "Spring", "ja": "春"},
    "SUMMER": {"ru": "Лето", "en": "Summer", "ja": "夏"},
    "FALL": {"ru": "Осень", "en": "Fall", "ja": "秋"},
}

RELATION_NAMES = {
    "SEQUEL": {"ru": "Продолжение", "en": "Sequel", "ja": "続編"},
    "PREQUEL": {"ru": "Предыстория", "en": "Prequel", "ja": "前日譚"},
    "SIDE_STORY": {"ru": "Спин-офф", "en": "Side story", "ja": "外伝"},
    "PARENT": {"ru": "Основная история", "en": "Parent story", "ja": "本編"},
    "ALTERNATIVE": {"ru": "Альтернатива", "en": "Alternative", "ja": "別展開"},
    "SPIN_OFF": {"ru": "Ответвление", "en": "Spin-off", "ja": "スピンオフ"},
    "ADAPTATION": {"ru": "Адаптация", "en": "Adaptation", "ja": "原作"},
    "CHARACTER": {"ru": "Общий герой", "en": "Shared character", "ja": "共通キャラ"},
    "SUMMARY": {"ru": "Краткое изложение", "en": "Summary", "ja": "総集編"},
    "SOURCE": {"ru": "Первоисточник", "en": "Source", "ja": "原作"},
    "OTHER": {"ru": "Связанное", "en": "Related", "ja": "関連"},
}

MONTHS = {
    "ru": [
        "янв.",
        "февр.",
        "мар.",
        "апр.",
        "мая",
        "июн.",
        "июл.",
        "авг.",
        "сент.",
        "окт.",
        "нояб.",
        "дек.",
    ],
    "en": [
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    ],
    "ja": [
        "1月",
        "2月",
        "3月",
        "4月",
        "5月",
        "6月",
        "7月",
        "8月",
        "9月",
        "10月",
        "11月",
        "12月",
    ],
}

SECTIONS = (
    "about",
    "characters",
    "staff",
    "gallery",
    "facts",
    "recommendations",
    "relations",
    "trailer",
    "links",
)

DEFAULT_OPTIONS = {
    "theme": "system",
    "accent": "shu",
    "density": "comfortable",
    "layout": "editorial",
    "sections": list(SECTIONS),
    "characters": 12,
    "audio": True,
    "motion": True,
}


def normalize_options(raw: dict | None) -> dict:
    """Validate generator and in-site settings; unknown values fall back."""
    raw = raw or {}
    options = dict(DEFAULT_OPTIONS)
    theme = str(raw.get("theme") or "system").lower()
    options["theme"] = (
        theme if theme in {"system", "light", "dark", "sepia", "contrast"} else "system"
    )
    accent = str(raw.get("accent") or "shu").lower()
    options["accent"] = accent if accent in dict(ACCENTS) else "shu"
    density = str(raw.get("density") or "comfortable").lower()
    options["density"] = (
        density if density in {"comfortable", "compact", "spacious"} else "comfortable"
    )
    layout = str(raw.get("layout") or "editorial").lower()
    options["layout"] = (
        layout
        if layout
        in {"editorial", "minimal", "cinematic", "magazine", "brutalist", "zen"}
        else "editorial"
    )
    options["motion"] = bool(raw.get("motion", True))
    sections = raw.get("sections")
    if isinstance(sections, str):
        sections = [part.strip() for part in sections.split(",") if part.strip()]
    if sections is None:
        sections = list(SECTIONS)
    chosen = {str(section) for section in sections}
    options["sections"] = [section for section in SECTIONS if section in chosen]
    if not options["sections"]:
        options["sections"] = list(SECTIONS)
    try:
        count = int(raw.get("characters") or 12)
    except (TypeError, ValueError):
        count = 12
    options["characters"] = min(max(count, 4), 18)
    options["audio"] = bool(raw.get("audio", True))
    return options


STRINGS: dict[str, dict[str, str]] = {
    "ru": {
        "nav_overview": "Обзор",
        "nav_characters": "Персонажи",
        "nav_staff": "Создатели",
        "nav_notes": "Контекст",
        "nav_links": "Ссылки",
        "kind_anime": "Аниме",
        "kind_manga": "Манга",
        "kind_fact": "Япония",
        "about_work": "О произведении",
        "about_fact": "О теме",
        "characters": "Персонажи",
        "characters_lead": "Герои и их японские голоса.",
        "staff": "Создатели",
        "staff_lead": "Люди, которые придумали этот мир.",
        "notes": "Контекст и факты",
        "notes_lead": "Статьи и темы по соседству.",
        "facts_lead": "Связанные статьи Wikipedia.",
        "links": "Где смотреть и читать",
        "links_lead": "Официальные и каталожные ссылки.",
        "related": "Связанные работы",
        "year": "Год",
        "format": "Формат",
        "status": "Статус",
        "score": "Оценка",
        "episodes": "Серии",
        "chapters": "Главы",
        "volumes": "Тома",
        "studios": "Студии",
        "genres": "Жанры",
        "source": "Первоисточник",
        "listen": "Слушать по-японски",
        "play_title": "Название",
        "play_intro": "Описание",
        "machine": "машинный перевод",
        "wiki_source": "Wikipedia",
        "anilist_source": "AniList",
        "sources": "Источники",
        "generated": "Собрано",
        "language": "Язык",
        "voice": "Голос",
        "footer_note": "Автоматически собранный фан-сайт: AniList и Wikipedia, "
        "японская озвучка — синтез речи.",
        "empty": "Материал недоступен.",
        "role_main": "главный",
        "role_supporting": "второстепенный",
        "role_background": "фоновый",
        "cv": "Сэйю",
        "see_wiki": "В Wikipedia",
        "visit": "Открыть",
        "made_with": "Собрано в jishocli",
        "cover_alt": "Обложка",
        "tags": "Теги",
        "alt_titles": "Другие названия",
        "recommendations": "Похожее",
        "recommendations_lead": "Работы, которые стоит попробовать дальше.",
        "trailer": "Трейлер",
        "trailer_lead": "Официальный ролик.",
        "popularity": "Популярность",
        "favourites": "В избранном",
        "duration": "Длительность",
        "season": "Сезон",
        "dates": "Даты",
        "mean": "средняя",
        "per_episode": "серия",
        "published": "публикация",
        "aired": "выход",
        "menu": "Меню",
        "theme": "Тема",
        "accent": "Акцент",
        "theme_light": "Светлая тема",
        "theme_dark": "Тёмная тема",
        "gallery": "Галерея",
        "gallery_lead": "Официальные арты, обложка и кадры.",
        "density": "Плотность",
        "close": "Закрыть",
        "more": "Подробнее",
        "age": "Возраст",
        "birthday": "День рождения",
        "gender": "Пол",
        "blood_type": "Группа крови",
        "rankings": "Рейтинги",
        "next_episode": "Следующая серия",
        "banner": "Баннер",
        "all_time": "за всё время",
        "cover_art": "Обложка",
        "character": "Персонаж",
        "no_spoilers": "Только основные данные — без спойлеров",
        "creator": "Создатель",
        "role": "Роль",
        "occupations": "Занятия",
        "home_town": "Родной город",
        "appearances": "Появления",
        "facts": "Факты",
        "staff_lead_manga": "Авторы, художники и другие создатели.",
        "country": "Страна",
    },
    "en": {
        "nav_overview": "Overview",
        "nav_characters": "Characters",
        "nav_staff": "Creators",
        "nav_notes": "Context",
        "nav_links": "Links",
        "kind_anime": "Anime",
        "kind_manga": "Manga",
        "kind_fact": "Japan",
        "about_work": "About the work",
        "about_fact": "About the topic",
        "characters": "Characters",
        "characters_lead": "The cast and their Japanese voices.",
        "staff": "Creators",
        "staff_lead": "The people who built this world.",
        "notes": "Context and facts",
        "notes_lead": "Nearby articles and themes.",
        "facts_lead": "Related Wikipedia articles.",
        "links": "Where to watch and read",
        "links_lead": "Official and catalogue links.",
        "related": "Related works",
        "year": "Year",
        "format": "Format",
        "status": "Status",
        "score": "Score",
        "episodes": "Episodes",
        "chapters": "Chapters",
        "volumes": "Volumes",
        "studios": "Studios",
        "genres": "Genres",
        "source": "Source",
        "listen": "Listen in Japanese",
        "play_title": "Title",
        "play_intro": "Synopsis",
        "machine": "machine translation",
        "wiki_source": "Wikipedia",
        "anilist_source": "AniList",
        "sources": "Sources",
        "generated": "Generated",
        "language": "Language",
        "voice": "Voice",
        "footer_note": "An automatically assembled fan site: AniList and Wikipedia data, "
        "Japanese voice-over by speech synthesis.",
        "empty": "No material available.",
        "role_main": "main",
        "role_supporting": "supporting",
        "role_background": "background",
        "cv": "Voice",
        "see_wiki": "Read on Wikipedia",
        "visit": "Open",
        "made_with": "Made with jishocli",
        "cover_alt": "Cover",
        "tags": "Tags",
        "alt_titles": "Alternative titles",
        "recommendations": "Recommendations",
        "recommendations_lead": "Works worth trying next.",
        "trailer": "Trailer",
        "trailer_lead": "Official trailer.",
        "popularity": "Popularity",
        "favourites": "Favourites",
        "duration": "Duration",
        "season": "Season",
        "dates": "Dates",
        "mean": "average",
        "per_episode": "per episode",
        "published": "published",
        "aired": "aired",
        "menu": "Menu",
        "theme": "Theme",
        "accent": "Accent",
        "theme_light": "Light theme",
        "theme_dark": "Dark theme",
        "gallery": "Gallery",
        "gallery_lead": "Official art, cover and stills.",
        "density": "Density",
        "close": "Close",
        "more": "More",
        "age": "Age",
        "birthday": "Birthday",
        "gender": "Gender",
        "blood_type": "Blood type",
        "rankings": "Rankings",
        "next_episode": "Next episode",
        "banner": "Banner",
        "all_time": "all time",
        "cover_art": "Cover",
        "character": "Character",
        "no_spoilers": "Key details only — no spoilers",
        "creator": "Creator",
        "role": "Role",
        "occupations": "Occupations",
        "home_town": "Hometown",
        "appearances": "Appearances",
        "facts": "Facts",
        "staff_lead_manga": "Authors, artists and other creators.",
        "country": "Country",
    },
    "ja": {
        "nav_overview": "概要",
        "nav_characters": "キャラクター",
        "nav_staff": "スタッフ",
        "nav_notes": "背景",
        "nav_links": "リンク",
        "kind_anime": "アニメ",
        "kind_manga": "マンガ",
        "kind_fact": "日本",
        "about_work": "作品について",
        "about_fact": "テーマについて",
        "characters": "キャラクター",
        "characters_lead": "登場人物と日本語の声。",
        "staff": "スタッフ",
        "staff_lead": "この世界をつくった人々。",
        "notes": "背景と豆知識",
        "notes_lead": "関連する記事とテーマ。",
        "facts_lead": "関連するWikipedia記事。",
        "links": "視聴・閲覧リンク",
        "links_lead": "公式・カタログへのリンク。",
        "related": "関連作品",
        "year": "年",
        "format": "形式",
        "status": "状態",
        "score": "評価",
        "episodes": "話数",
        "chapters": "話数",
        "volumes": "巻数",
        "studios": "スタジオ",
        "genres": "ジャンル",
        "source": "原作",
        "listen": "日本語で聴く",
        "play_title": "タイトル",
        "play_intro": "あらすじ",
        "machine": "機械翻訳",
        "wiki_source": "Wikipedia",
        "anilist_source": "AniList",
        "sources": "出典",
        "generated": "生成日時",
        "language": "言語",
        "voice": "音声",
        "footer_note": "AniListとWikipediaのデータから自動生成したファンサイトです。"
        "日本語の音声は音声合成によるものです。",
        "empty": "データがありません。",
        "role_main": "主人公",
        "role_supporting": "脇役",
        "role_background": "モブ",
        "cv": "声優",
        "see_wiki": "Wikipediaで読む",
        "visit": "開く",
        "made_with": "jishocli で生成",
        "cover_alt": "表紙",
        "tags": "タグ",
        "alt_titles": "別名",
        "recommendations": "おすすめ",
        "recommendations_lead": "次に観たい作品。",
        "trailer": "予告編",
        "trailer_lead": "公式映像。",
        "popularity": "人気",
        "favourites": "お気に入り",
        "duration": "再生時間",
        "season": "シーズン",
        "dates": "期間",
        "mean": "平均",
        "per_episode": "1話",
        "published": "出版",
        "aired": "放送",
        "menu": "メニュー",
        "theme": "テーマ",
        "accent": "アクセント",
        "theme_light": "ライトテーマ",
        "theme_dark": "ダークテーマ",
        "gallery": "ギャラリー",
        "gallery_lead": "公式アート、表紙、場面写真。",
        "density": "表示密度",
        "close": "閉じる",
        "more": "詳細",
        "age": "年齢",
        "birthday": "誕生日",
        "gender": "性別",
        "blood_type": "血液型",
        "rankings": "ランキング",
        "next_episode": "次回",
        "banner": "バナー",
        "all_time": "全期間",
        "cover_art": "表紙",
        "character": "キャラクター",
        "no_spoilers": "基本情報のみ（ネタバレなし）",
        "creator": "スタッフ",
        "role": "役割",
        "occupations": "職業",
        "home_town": "出身地",
        "appearances": "出演作品",
        "facts": "基本情報",
        "staff_lead_manga": "原作者・作画・その他の制作陣。",
        "country": "国",
    },
}

FORMAT_NAMES = {
    "ru": {
        "TV": "ТВ-сериал",
        "TV_SHORT": "Короткий ТВ",
        "MOVIE": "Фильм",
        "SPECIAL": "Спешл",
        "OVA": "OVA",
        "ONA": "ONA",
        "MUSIC": "Клип",
        "MANGA": "Манга",
        "NOVEL": "Ранобэ",
        "ONE_SHOT": "Ваншот",
    },
    "en": {
        "TV": "TV series",
        "TV_SHORT": "TV short",
        "MOVIE": "Film",
        "SPECIAL": "Special",
        "OVA": "OVA",
        "ONA": "ONA",
        "MUSIC": "Music video",
        "MANGA": "Manga",
        "NOVEL": "Light novel",
        "ONE_SHOT": "One-shot",
    },
    "ja": {
        "TV": "TVアニメ",
        "TV_SHORT": "ショートアニメ",
        "MOVIE": "劇場版",
        "SPECIAL": "スペシャル",
        "OVA": "OVA",
        "ONA": "ONA",
        "MUSIC": "ミュージックビデオ",
        "MANGA": "マンガ",
        "NOVEL": "ライトノベル",
        "ONE_SHOT": "読切",
    },
}

STATUS_NAMES = {
    "ru": {
        "FINISHED": "Завершено",
        "RELEASING": "Выходит",
        "NOT_YET_RELEASED": "Анонс",
        "CANCELLED": "Отменено",
        "HIATUS": "Пауза",
    },
    "en": {
        "FINISHED": "Finished",
        "RELEASING": "Airing",
        "NOT_YET_RELEASED": "Announced",
        "CANCELLED": "Cancelled",
        "HIATUS": "On hiatus",
    },
    "ja": {
        "FINISHED": "完結",
        "RELEASING": "放送中",
        "NOT_YET_RELEASED": "公開前",
        "CANCELLED": "中止",
        "HIATUS": "休止中",
    },
}

SOURCE_NAMES = {
    "ru": {
        "ORIGINAL": "Оригинал",
        "MANGA": "Манга",
        "LIGHT_NOVEL": "Ранобэ",
        "VISUAL_NOVEL": "Визуальная новелла",
        "VIDEO_GAME": "Игра",
        "NOVEL": "Роман",
        "ANIME": "Аниме",
        "WEB_MANGA": "Веб-манга",
        "OTHER": "Другое",
    },
    "en": {
        "ORIGINAL": "Original",
        "MANGA": "Manga",
        "LIGHT_NOVEL": "Light novel",
        "VISUAL_NOVEL": "Visual novel",
        "VIDEO_GAME": "Video game",
        "NOVEL": "Novel",
        "ANIME": "Anime",
        "WEB_MANGA": "Web manga",
        "OTHER": "Other",
    },
    "ja": {
        "ORIGINAL": "オリジナル",
        "MANGA": "マンガ",
        "LIGHT_NOVEL": "ライトノベル",
        "VISUAL_NOVEL": "ビジュアルノベル",
        "VIDEO_GAME": "ゲーム",
        "NOVEL": "小説",
        "ANIME": "アニメ",
        "WEB_MANGA": "ウェブマンガ",
        "OTHER": "その他",
    },
}

GENRE_NAMES = {
    "Action": {"ru": "Экшен", "en": "Action", "ja": "アクション"},
    "Adventure": {"ru": "Приключения", "en": "Adventure", "ja": "アドベンチャー"},
    "Comedy": {"ru": "Комедия", "en": "Comedy", "ja": "コメディ"},
    "Drama": {"ru": "Драма", "en": "Drama", "ja": "ドラマ"},
    "Ecchi": {"ru": "Этти", "en": "Ecchi", "ja": "エッチ"},
    "Fantasy": {"ru": "Фэнтези", "en": "Fantasy", "ja": "ファンタジー"},
    "Horror": {"ru": "Ужасы", "en": "Horror", "ja": "ホラー"},
    "Mahou Shoujo": {"ru": "Махо-сёдзё", "en": "Mahou Shoujo", "ja": "魔法少女"},
    "Mecha": {"ru": "Меха", "en": "Mecha", "ja": "メカ"},
    "Music": {"ru": "Музыка", "en": "Music", "ja": "音楽"},
    "Mystery": {"ru": "Детектив", "en": "Mystery", "ja": "ミステリー"},
    "Psychological": {"ru": "Психология", "en": "Psychological", "ja": "心理"},
    "Romance": {"ru": "Романтика", "en": "Romance", "ja": "恋愛"},
    "Sci-Fi": {"ru": "Фантастика", "en": "Sci-Fi", "ja": "SF"},
    "Slice of Life": {"ru": "Повседневность", "en": "Slice of Life", "ja": "日常"},
    "Sports": {"ru": "Спорт", "en": "Sports", "ja": "スポーツ"},
    "Supernatural": {"ru": "Мистика", "en": "Supernatural", "ja": "超自然"},
    "Thriller": {"ru": "Триллер", "en": "Thriller", "ja": "スリラー"},
}

ROLE_NAMES = {
    "ru": {"main": "главный", "supporting": "второстепенный", "background": "фоновый"},
    "en": {"main": "main", "supporting": "supporting", "background": "background"},
    "ja": {"main": "主人公", "supporting": "脇役", "background": "モブ"},
}

GENDER_NAMES = {
    "ru": {"male": "Мужской", "female": "Женский", "non-binary": "Небинарный"},
    "en": {"male": "Male", "female": "Female", "non-binary": "Non-binary"},
    "ja": {"male": "男性", "female": "女性", "non-binary": "ノンバイナリー"},
}

STAFF_ROLES = {
    "Director": {"ru": "Режиссёр", "ja": "監督"},
    "Original Creator": {"ru": "Автор", "ja": "原作"},
    "Original Story": {"ru": "Сценарий", "ja": "原作"},
    "Character Design": {"ru": "Дизайн персонажей", "ja": "キャラクターデザイン"},
    "Chief Animation Director": {"ru": "Главный режиссёр анимации", "ja": "総作画監督"},
    "Animation Director": {"ru": "Режиссёр анимации", "ja": "作画監督"},
    "Music": {"ru": "Музыка", "ja": "音楽"},
    "Art Director": {"ru": "Арт-директор", "ja": "美術監督"},
    "Sound Director": {"ru": "Звукорежиссёр", "ja": "音響監督"},
    "Director of Photography": {"ru": "Оператор", "ja": "撮影監督"},
    "Series Composition": {"ru": "Сценарий сериала", "ja": "シリーズ構成"},
    "Script": {"ru": "Сценарий", "ja": "脚本"},
    "Producer": {"ru": "Продюсер", "ja": "プロデューサー"},
    "Mechanical Design": {"ru": "Механический дизайн", "ja": "メカニックデザイン"},
    "Color Design": {"ru": "Цвет", "ja": "色彩設計"},
    "Editing": {"ru": "Монтаж", "ja": "編集"},
    "Story": {"ru": "Автор истории", "ja": "原作"},
    "Art": {"ru": "Художник", "ja": "作画"},
}

OCCUPATION_NAMES = {
    "Director": {"ru": "Режиссёр", "ja": "監督"},
    "Animation": {"ru": "Анимация", "ja": "アニメーション"},
    "Art": {"ru": "Художник", "ja": "美術"},
    "Writing": {"ru": "Сценарист", "ja": "脚本"},
    "Sound": {"ru": "Звук", "ja": "音響"},
    "Camera": {"ru": "Оператор", "ja": "撮影"},
    "Editing": {"ru": "Монтаж", "ja": "編集"},
    "Production": {"ru": "Производство", "ja": "制作"},
}


def _occupation_label(occupation: str, lang: str) -> str:
    row = OCCUPATION_NAMES.get(occupation or "")
    if not row:
        return occupation or ""
    return row.get(lang) or row.get("ru") or occupation or ""


def esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def t(lang: str, key: str) -> str:
    return STRINGS.get(lang, STRINGS["en"]).get(key) or STRINGS["en"].get(key, key)


def _localized(mapping: dict, key: str, lang: str, fallback: str = "") -> str:
    row = mapping.get(key or "")
    if not row:
        return fallback or key or ""
    return row.get(lang) or row.get("en") or fallback or key or ""


def _shorten(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rstrip()
    for mark in ("。", ". ", "! ", "? ", "；", ";"):
        at = cut.rfind(mark)
        if at > limit * 0.55:
            return cut[: at + 1].strip()
    return cut.rstrip(" ,.;:—-") + "…"


def _slugify(text: str, kind: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:36]
    if not base:
        base = "site"
    digest = hashlib.sha1(f"{kind}:{text}".encode()).hexdigest()[:6]
    return f"{base}-{digest}"


def _safe_url(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https", "mailto"}:
        return ""
    return raw


def _image_url_ok(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    return parsed.scheme in {"http", "https"} and is_allowed_image_url(url)


def _translate_soft(text: str, source: str, target: str) -> str:
    text = str(text or "").strip()
    if not text or source == target:
        return text
    try:
        return translate(text, source, target)
    except Exception:
        return ""


def _norm(text: str) -> str:
    return re.sub(
        r"[^\w\u3040-\u30ff\u4e00-\u9fff]+", " ", str(text or "").lower()
    ).strip()


def _title_score(query: str, row: dict) -> float:
    q = _norm(query)
    if not q:
        return 0.0
    best = 0.0
    for key in ("title", "title_english", "title_japanese", "title_romaji"):
        candidate = _norm(row.get(key))
        if not candidate:
            continue
        if q == candidate:
            return 1.0
        if len(q) >= 3 and (q in candidate or candidate in q):
            best = max(best, 0.82)
        q_words, c_words = set(q.split()), set(candidate.split())
        if q_words and c_words:
            overlap = len(q_words & c_words) / len(q_words | c_words)
            best = max(best, min(0.8, 0.25 + overlap * 0.75))
    return best


def _best_media(query: str, kind: str) -> tuple[dict | None, float, str]:
    queries = [query]
    if detect_language(query) == "ru":
        english = _translate_soft(query, "ru", "en")
        if english and _norm(english) != _norm(query):
            queries.append(english)
    best_row, best_score = None, 0.0
    for candidate in queries:
        try:
            rows = search_media(candidate, kind, 5)
        except ApiError:
            continue
        for row in rows:
            score = max(_title_score(candidate, row) for candidate in queries)
            if score > best_score:
                best_row, best_score = row, score
        if best_score >= 0.95:
            break
    return best_row, best_score, queries[-1]


def _wiki_candidates(titles: dict[str, str], query: str) -> dict[str, dict | None]:
    def lookup(lang: str) -> dict | None:
        candidates = [
            titles.get(lang),
            titles.get("romaji"),
            titles.get("native"),
            titles.get("english"),
            query,
        ]
        seen = set()
        for candidate in candidates:
            key = _norm(candidate)
            if not key or key in seen:
                continue
            seen.add(key)
            try:
                page = wiki_subject(candidate, lang)
            except ApiError:
                continue
            if len(page.get("extract") or "") >= 80:
                return page
        return None

    found = parallel_map(lookup, list(LANGS), workers=3)
    return dict(zip(LANGS, found))


def _related(title: str, lang: str, exclude: str, limit: int = 3) -> list[dict]:
    if not title:
        return []
    try:
        rows = search_topics(title, lang, limit + 2)
    except ApiError:
        return []
    wanted = _norm(exclude)
    out = []
    for row in rows:
        extract = " ".join((row.get("extract") or "").split())
        if len(extract) < 60 or _norm(row.get("title")) == wanted:
            continue
        out.append(
            {
                "title": row.get("title", ""),
                "extract": _shorten(extract, 420),
                "url": row.get("fullurl", ""),
            }
        )
        if len(out) >= limit:
            break
    return out


def collect_media(row: dict, kind: str, query: str, max_characters: int = 12) -> dict:
    media_id = row.get("anilist_id")
    detail = row
    if media_id:
        try:
            detail = anilist_detail(int(media_id), kind)
        except (ApiError, TypeError, ValueError):
            detail = row
    cast = {"characters": [], "staff": []}
    if media_id:
        try:
            cast = anilist_cast(int(media_id), kind, min(max(max_characters, 6), 25))
        except (ApiError, TypeError, ValueError):
            cast = {"characters": [], "staff": []}

    native = detail.get("title_japanese") or row.get("title_japanese") or ""
    romaji = detail.get("title_romaji") or detail.get("title") or row.get("title") or ""
    english = (
        detail.get("title_english") or detail.get("title") or row.get("title") or ""
    )

    pages = _wiki_candidates(
        {"native": native, "romaji": romaji, "english": english}, query
    )
    titles = {"native": native, "romaji": romaji, "english": english}
    titles["ru"] = (pages.get("ru") or {}).get("title") or english or romaji or native
    titles["en"] = (pages.get("en") or {}).get("title") or english or romaji or native
    titles["ja"] = (pages.get("ja") or {}).get("title") or native or english or romaji

    synopsis = detail.get("synopsis") or row.get("synopsis") or ""
    summary: dict[str, str] = {}
    summary_source: dict[str, str] = {}
    for lang in LANGS:
        page = pages.get(lang)
        if page and page.get("extract"):
            summary[lang] = _shorten(page["extract"], 2200)
            summary_source[lang] = "wikipedia"
        else:
            summary[lang] = ""
    if not summary.get("en"):
        summary["en"] = _shorten(synopsis, 1800)
        summary_source["en"] = "anilist" if summary["en"] else "none"
    for lang in ("ru", "ja"):
        if not summary.get(lang) and summary.get("en"):
            translated = _translate_soft(summary["en"], "en", lang)
            if translated:
                summary[lang] = translated
                summary_source[lang] = "machine"
            else:
                summary[lang] = summary["en"]
                summary_source[lang] = "original"

    notes = {}
    for lang in LANGS:
        title_for_search = titles.get(lang) or titles.get("english") or query
        notes[lang] = _related(title_for_search, lang, titles.get(lang) or "", 4)

    links = []
    for link in detail.get("links") or []:
        url = _safe_url(link.get("url"))
        if not url or any(item["url"] == url for item in links):
            continue
        links.append(
            {"site": link.get("site") or urlparse(url).hostname or "link", "url": url}
        )
    if detail.get("url") and not any(item["url"] == detail["url"] for item in links):
        links.append({"site": "AniList", "url": detail["url"]})

    data = {
        "kind": kind,
        "query": query,
        "slug": _slugify(english or romaji or query, kind),
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "title": titles,
        "summary": summary,
        "summary_source": summary_source,
        "meta": {
            "year": detail.get("year"),
            "format": detail.get("type"),
            "status": detail.get("status"),
            "score": detail.get("score"),
            "mean_score": detail.get("mean_score"),
            "episodes": detail.get("episodes"),
            "chapters": detail.get("chapters"),
            "volumes": detail.get("volumes"),
            "duration": detail.get("duration"),
            "studios": detail.get("studios") or [],
            "genres": [
                g.get("name") for g in (detail.get("genres") or []) if g.get("name")
            ],
            "tags": detail.get("tags") or [],
            "tag_details": detail.get("tag_details") or [],
            "rankings": detail.get("rankings") or [],
            "source": detail.get("source"),
            "country": detail.get("country") or "",
            "popularity": detail.get("popularity"),
            "favourites": detail.get("favourites"),
            "season": detail.get("season"),
            "season_year": detail.get("season_year"),
            "start_date": detail.get("start_date"),
            "end_date": detail.get("end_date"),
            "synonyms": detail.get("synonyms") or [],
            "trailer": detail.get("trailer"),
            "next_episode": detail.get("next_episode"),
        },
        "cover": detail.get("image") or row.get("image"),
        "banner": detail.get("banner") or "",
        "characters": [
            c
            for c in (cast.get("characters") or [])
            if c.get("name") or c.get("native")
        ][:max_characters],
        "staff": [s for s in (cast.get("staff") or []) if s.get("name")][:12],
        "notes": notes,
        "links": links[:10],
        "relations": (detail.get("relations") or [])[:6],
        "recommendations": (detail.get("recommendations") or [])[:6],
        "wiki": {
            lang: {"title": pages[lang].get("title"), "url": pages[lang].get("url")}
            for lang in LANGS
            if pages.get(lang)
        },
    }
    data["audio_title"] = titles.get("ja") or native or english
    data["audio_intro"] = _shorten(summary.get("ja") or "", 260)
    return data


def collect_fact(query: str) -> dict:
    def lookup(lang: str):
        for candidate in (query, _translate_soft(query, detect_language(query), "en")):
            try:
                page = wiki_subject(candidate, lang)
            except ApiError:
                continue
            if page.get("extract"):
                return page
        return None

    found = parallel_map(lookup, list(LANGS), workers=3)
    pages = dict(zip(LANGS, found))
    if not any(pages.values()):
        raise ApiError("Не удалось найти материал по этой теме. Уточните запрос.")

    base_lang = next((lang for lang in ("en", "ja", "ru") if pages.get(lang)), "ru")
    base = pages[base_lang] or {}

    titles = {}
    for lang in LANGS:
        page = pages.get(lang)
        titles[lang] = (page or {}).get("title") or base.get("title") or query
    titles["native"] = (
        (pages.get("ja") or {}).get("title") or base.get("title") or query
    )
    titles["romaji"] = ""
    titles["english"] = (
        (pages.get("en") or {}).get("title") or base.get("title") or query
    )

    summary: dict[str, str] = {}
    summary_source: dict[str, str] = {}
    for lang in LANGS:
        page = pages.get(lang)
        if page and page.get("extract"):
            summary[lang] = _shorten(page["extract"], 2200)
            summary_source[lang] = "wikipedia"
        else:
            summary[lang] = ""
    for lang in LANGS:
        if not summary.get(lang) and summary.get(base_lang):
            translated = _translate_soft(summary[base_lang], base_lang, lang)
            summary[lang] = translated or summary[base_lang]
            summary_source[lang] = "machine" if translated else "original"

    notes = {
        lang: _related(titles.get(lang) or query, lang, titles.get(lang) or "", 4)
        for lang in LANGS
    }

    cover = ""
    for lang in ("ja", "en", "ru"):
        page = pages.get(lang)
        if page and page.get("image"):
            cover = page["image"]
            break

    links = []
    for lang in LANGS:
        page = pages.get(lang)
        if page and page.get("url"):
            links.append(
                {"site": f"Wikipedia · {LANG_LABEL[lang]}", "url": page["url"]}
            )

    data = {
        "kind": "fact",
        "query": query,
        "slug": _slugify(query, "fact"),
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "title": titles,
        "summary": summary,
        "summary_source": summary_source,
        "meta": {},
        "cover": cover,
        "banner": "",
        "characters": [],
        "staff": [],
        "notes": notes,
        "links": links,
        "relations": [],
        "recommendations": [],
        "wiki": {
            lang: {"title": pages[lang].get("title"), "url": pages[lang].get("url")}
            for lang in LANGS
            if pages.get(lang)
        },
    }
    data["audio_title"] = titles.get("ja") or query
    data["audio_intro"] = _shorten(summary.get("ja") or summary.get("en") or "", 300)
    return data


def collect(query: str, kind: str = "auto", max_characters: int = 12) -> dict:
    """Gather everything the site needs; network is touched only here."""
    query = normalize_query(query)
    if not query:
        raise ApiError("Укажите тему: название аниме, манги или факт о Японии.")
    kind = (kind or "auto").lower()
    if kind in {"anime", "manga"}:
        row, score, _ = _best_media(query, kind)
        if not row or score < 0.2:
            raise ApiError(f"Не удалось найти {kind} по запросу «{query}».")
        return collect_media(row, kind, query, max_characters)
    if kind == "fact":
        return collect_fact(query)
    if kind != "auto":
        raise ApiError("Неизвестный тип темы.")

    matches = parallel_map(
        lambda item: _best_media(query, item), ["anime", "manga"], workers=2
    )
    best = None
    for item in matches:
        if not item:
            continue
        row, score, _ = item
        if row and score >= 0.45 and (best is None or score > best[1]):
            best = (row, score, item[2])
    if best:
        row, score, _translated = best
        media_kind = (
            "manga" if row.get("chapters") and not row.get("episodes") else "anime"
        )
        return collect_media(row, media_kind, query, max_characters)
    try:
        return collect_fact(query)
    except ApiError as exc:
        raise ApiError(
            f"Ни аниме, ни манга, ни статья не найдены по запросу «{query}». {exc}"
        ) from exc


CSS = """
:root{color-scheme:light;--paper:#f7f7f5;--paper-2:#eeeeeb;--white:#ffffff;--ink:#161616;
--muted:#686868;--line:rgba(0,0,0,.12);--accent:#b23a2e;--accent-soft:rgba(178,58,46,.10);
--shu:var(--accent);--shu-deep:color-mix(in srgb,var(--accent) 78%,#000);--gold:#9a7b33;
--shadow:0 24px 55px -34px rgba(0,0,0,.35);--max:1160px;
--serif:"Noto Serif JP","Yu Mincho","Hiragino Mincho ProN","Times New Roman",serif;
--sans:"Inter","Noto Sans JP",system-ui,-apple-system,"Segoe UI",sans-serif}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;
--paper:#121212;--paper-2:#181818;--white:#1e1e1e;--ink:#ececec;--muted:#a1a1a1;
--line:rgba(255,255,255,.14);--shadow:0 24px 55px -34px rgba(0,0,0,.9)}}
:root[data-theme="dark"]{color-scheme:dark;--paper:#121212;--paper-2:#181818;--white:#1e1e1e;
--ink:#ececec;--muted:#a1a1a1;--line:rgba(255,255,255,.14);
--shadow:0 24px 55px -34px rgba(0,0,0,.9)}
:root[data-accent="ai"]{--accent:#3b5bdb;--accent-soft:rgba(59,91,219,.11)}
:root[data-accent="matcha"]{--accent:#4f7a4a;--accent-soft:rgba(79,122,74,.12)}
:root[data-accent="sakura"]{--accent:#c2557a;--accent-soft:rgba(194,85,122,.11)}
:root[data-accent="gold"]{--accent:#9a7b33;--accent-soft:rgba(154,123,51,.12)}
:root[data-accent="ocean"]{--accent:#2b6cb0;--accent-soft:rgba(43,108,176,.11)}
*{box-sizing:border-box}
html{scroll-behavior:smooth;scroll-padding-top:92px}
body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--sans);font-size:17px;
line-height:1.75;-webkit-font-smoothing:antialiased;overflow-x:hidden}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;opacity:.55;
background-image:radial-gradient(rgba(28,25,21,.055) .7px,transparent .7px);background-size:5px 5px}
@media (prefers-color-scheme:dark){body::before{opacity:.22;
background-image:radial-gradient(rgba(240,233,221,.05) .7px,transparent .7px)}}
::selection{background:var(--shu);color:#fff}
a{color:inherit;text-decoration:none}
img{max-width:100%;display:block}
.wrap{width:min(var(--max),100% - 48px);margin-inline:auto;position:relative;z-index:1}
.top{position:sticky;top:0;z-index:20;backdrop-filter:blur(14px);
background:color-mix(in srgb,var(--paper) 82%,transparent);border-bottom:1px solid var(--line)}
.top-inner{display:flex;align-items:center;gap:26px;min-height:74px}
.brand{display:flex;align-items:center;gap:12px;font-weight:600;letter-spacing:.02em}
.brand .name{max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.seal{display:grid;place-items:center;width:34px;height:34px;background:var(--shu);color:#fff;
font:600 18px/1 var(--serif);border-radius:3px;box-shadow:inset 0 0 0 1px rgba(255,255,255,.28);
flex:none}
.nav{display:flex;gap:26px;margin-left:auto;font-size:14px;letter-spacing:.02em;color:var(--muted)}
.nav a{position:relative;padding:6px 0;transition:color .2s}
.nav a::after{content:"";position:absolute;left:0;right:100%;bottom:0;height:1px;
background:var(--shu);transition:right .25s ease}
.nav a:hover{color:var(--ink)}
.nav a:hover::after{right:0}
.langs{display:flex;align-items:center;border:1px solid var(--line);border-radius:999px;
padding:3px;background:var(--white)}
.langs a{padding:4px 10px;border-radius:999px;font-size:12px;letter-spacing:.08em;color:var(--muted);
transition:.2s}
.langs a:hover{color:var(--ink)}
.langs a[aria-current="true"]{background:var(--ink);color:var(--paper)}
.hero{padding:clamp(46px,7vw,92px) 0 clamp(36px,5vw,64px);display:grid;
grid-template-columns:1.08fr .92fr;gap:clamp(28px,5vw,72px);align-items:center}
.eyebrow{display:inline-flex;align-items:center;gap:10px;font-size:12px;letter-spacing:.24em;
text-transform:uppercase;color:var(--shu);font-weight:600}
.eyebrow::before{content:"";width:34px;height:1px;background:var(--shu)}
h1{font-family:var(--serif);font-weight:600;font-size:clamp(40px,5.6vw,74px);line-height:1.06;
letter-spacing:-.01em;margin:16px 0 0;text-wrap:balance}
html[lang="ja"] h1{line-height:1.2;font-size:clamp(36px,5vw,64px);letter-spacing:.02em}
.jp-line{margin:18px 0 0;font-family:var(--serif);font-size:clamp(17px,1.6vw,21px);
color:var(--muted)}
.jp-line .native{color:var(--ink)}
.romaji{font-style:italic;letter-spacing:.02em}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:26px 0 0}
.chips span{display:inline-flex;gap:6px;align-items:center;padding:6px 12px;border:1px solid var(--line);
border-radius:999px;font-size:13px;color:var(--muted);background:var(--white)}
.chips b{color:var(--ink);font-weight:600}
.genres{margin:14px 0 0;color:var(--muted);font-size:13px;letter-spacing:.02em}
.genres em{font-style:normal;color:var(--ink)}
.listen-row{display:flex;flex-wrap:wrap;gap:10px;margin:28px 0 0}
.play{display:inline-flex;align-items:center;gap:10px;padding:9px 18px 9px 10px;border-radius:999px;
border:1px solid var(--line);background:var(--white);color:var(--ink);font:500 14px/1 var(--sans);
cursor:pointer;transition:.2s}
.play:hover{border-color:var(--shu);color:var(--shu);transform:translateY(-1px)}
.play .ico{display:grid;place-items:center;width:28px;height:28px;border-radius:50%;
background:var(--shu);color:#fff;flex:none}
.play.ghost .ico{background:transparent;color:var(--shu);border:1px solid var(--line)}
.play .bars{display:none;gap:2px;align-items:flex-end;height:12px;width:28px;justify-content:center}
.play.is-playing .ico{display:none}
.play.is-playing .bars{display:inline-flex}
.bars i{width:3px;background:var(--shu);border-radius:1px;height:12px;transform-origin:bottom;
animation:eq .9s ease-in-out infinite}
.bars i:nth-child(2){animation-delay:.15s}
.bars i:nth-child(3){animation-delay:.3s}
@keyframes eq{0%,100%{transform:scaleY(.45)}50%{transform:scaleY(1)}}
.cover{position:relative;margin:0}
.cover-frame{position:relative;border-radius:4px;overflow:hidden;box-shadow:var(--shadow);
background:linear-gradient(150deg,var(--paper-2),var(--white));aspect-ratio:2/3}
.cover-frame img{width:100%;height:100%;object-fit:cover}
.cover-frame::after{content:"";position:absolute;inset:0;pointer-events:none;
background:linear-gradient(180deg,transparent 58%,rgba(20,14,8,.34))}
.cover-frame.no-img{display:grid;place-items:center;font:600 clamp(64px,9vw,120px)/1 var(--serif);
color:var(--shu);opacity:.85}
.cover::before{content:"";position:absolute;inset:-14px 14px 14px -14px;border:1px solid var(--line);
border-radius:4px;z-index:-1}
.seal-big{position:absolute;top:18px;right:-12px;width:64px;height:64px;display:grid;place-items:center;
background:var(--shu);color:#fff;font:600 28px/1 var(--serif);border-radius:4px;transform:rotate(-4deg);
box-shadow:0 12px 24px -10px rgba(120,30,20,.7);z-index:2}
.vertical{position:absolute;right:-16px;top:96px;writing-mode:vertical-rl;font-family:var(--serif);
font-size:13px;letter-spacing:.34em;color:var(--muted);opacity:.75;max-height:60%;overflow:hidden}
.cover figcaption{margin-top:14px;font-size:11px;letter-spacing:.16em;text-transform:uppercase;
color:var(--muted);text-align:right}
section.band{padding:clamp(38px,5vw,64px) 0;border-top:1px solid var(--line)}
.section-head{display:flex;align-items:baseline;gap:18px;margin-bottom:26px;flex-wrap:wrap}
.section-head .num{font-size:12px;letter-spacing:.24em;color:var(--shu);font-weight:600}
.section-head h2{margin:0;font-family:var(--serif);font-weight:600;
font-size:clamp(26px,3vw,38px);letter-spacing:-.01em}
.section-head p{margin:0;color:var(--muted);font-size:14px}
.prose{max-width:76ch;font-family:var(--serif);font-size:clamp(17px,1.5vw,20px);line-height:1.95}
.prose p{margin:0 0 1em}
.badge{display:inline-block;vertical-align:middle;margin-left:8px;padding:1px 8px;border-radius:999px;
border:1px solid var(--line);font:500 10px/1.7 var(--sans);letter-spacing:.09em;text-transform:uppercase;
color:var(--muted)}
.grid-chars{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:22px}
.chara{margin:0;opacity:0;transform:translateY(14px);transition:opacity .6s ease,transform .6s ease}
.chara.is-in{opacity:1;transform:none}
.chara figure{margin:0;position:relative;aspect-ratio:3/4;border-radius:4px;overflow:hidden;
background:linear-gradient(160deg,var(--paper-2),var(--white));border:1px solid var(--line)}
.chara img{width:100%;height:100%;object-fit:cover;transition:transform .7s cubic-bezier(.2,.7,.2,1)}
.chara:hover img{transform:scale(1.05)}
.chara figure .initial{position:absolute;inset:0;display:grid;place-items:center;
font:600 46px/1 var(--serif);color:var(--shu);opacity:.55}
.chara .role{position:absolute;left:8px;bottom:8px;padding:3px 9px;border-radius:999px;
background:rgba(20,14,8,.72);color:#fff;font-size:11px;letter-spacing:.08em}
.chara h3{margin:12px 0 0;font-family:var(--serif);font-weight:600;font-size:18px;line-height:1.35}
.chara .latin{margin:2px 0 0;font-size:13px;color:var(--muted)}
.chara .va{margin:6px 0 0;font-size:12px;color:var(--muted)}
.chara .va b{color:var(--shu);font-weight:600;letter-spacing:.06em}
.staff{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:1fr 1fr;gap:0 48px}
.staff li{display:flex;gap:18px;align-items:baseline;padding:16px 0;border-top:1px solid var(--line)}
.staff .num{font:500 12px/1 var(--sans);letter-spacing:.14em;color:var(--shu);min-width:28px}
.staff h3{margin:0;font-size:16px;font-weight:600}
.staff .native{display:block;font-family:var(--serif);font-size:13px;color:var(--muted);margin-top:2px}
.staff .role{margin-left:auto;text-align:right;font-size:12px;color:var(--muted);max-width:48%}
.notes{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:28px}
.note{border-left:2px solid var(--shu);padding:4px 0 4px 22px}
.note h3{margin:0 0 8px;font-family:var(--serif);font-size:19px;font-weight:600}
.note p{margin:0 0 10px;color:var(--muted);font-size:15px;line-height:1.75}
.note a{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--shu);
border-bottom:1px solid color-mix(in srgb,var(--shu) 40%,transparent);padding-bottom:1px}
.link-grid{display:flex;flex-wrap:wrap;gap:10px}
.link-grid a{display:inline-flex;align-items:center;gap:10px;padding:11px 18px;border:1px solid var(--line);
border-radius:999px;background:var(--white);font-size:14px;transition:.2s}
.link-grid a:hover{border-color:var(--shu);color:var(--shu);transform:translateY(-1px)}
.link-grid a::after{content:"↗";font-size:13px;color:var(--shu)}
.related{display:flex;flex-wrap:wrap;gap:10px;color:var(--muted);font-size:14px;margin-top:18px}
.related span{border:1px dashed var(--line);padding:5px 12px;border-radius:4px}
footer{margin-top:40px;border-top:1px solid var(--line);background:var(--paper-2);padding:48px 0 32px}
.foot-grid{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:32px}
.foot-brand{display:flex;gap:14px;align-items:flex-start}
.foot-brand h4{margin:0 0 6px;font-family:var(--serif);font-size:18px}
.foot-brand p,.foot-meta p{margin:0;color:var(--muted);font-size:13px;line-height:1.7}
footer h5{margin:0 0 10px;font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--shu)}
footer .src a{display:block;font-size:13px;color:var(--muted);padding:2px 0}
footer .src a:hover{color:var(--ink)}
.foot-bottom{margin-top:32px;padding-top:18px;border-top:1px solid var(--line);display:flex;
justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
[data-reveal]{opacity:0;transform:translateY(18px);transition:opacity .7s ease,transform .7s ease}
[data-reveal].is-in{opacity:1;transform:none}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}
[data-reveal]{opacity:1;transform:none}}
@media (max-width:960px){.hero{grid-template-columns:1fr}.cover{max-width:380px;margin-inline:auto}
.staff{grid-template-columns:1fr}.foot-grid{grid-template-columns:1fr 1fr}.nav{display:none}
.vertical{display:none}}
@media (max-width:620px){body{font-size:16px}.wrap{width:calc(100% - 32px)}
.grid-chars{grid-template-columns:repeat(2,1fr);gap:14px}.chara h3{font-size:16px}
.foot-grid{grid-template-columns:1fr}.top-inner{gap:12px;min-height:64px}
.brand .name{max-width:120px}.langs a{padding:4px 7px;font-size:11px}
.cover{max-width:320px}.seal-big{width:54px;height:54px;font-size:24px}}
@media print{.top,.listen-row,footer{display:none}body{background:#fff;color:#000}
section.band{break-inside:avoid}}

/* --- editorial layout, themes and controls --- */
body::before{background-image:radial-gradient(rgba(0,0,0,.045) .6px,transparent .6px)}
@media (prefers-color-scheme:dark){body::before{background-image:radial-gradient(rgba(255,255,255,.04) .6px,transparent .6px)}}
:root[data-theme="dark"] body::before{background-image:radial-gradient(rgba(255,255,255,.04) .6px,transparent .6px)}
.top-inner{position:relative;min-height:68px;gap:18px}
.brand .name{max-width:210px}
.nav{gap:22px;font-size:13px}
.controls{display:flex;align-items:center;gap:8px;margin-left:6px}
.icon-btn{width:36px;height:36px;display:grid;place-items:center;border:1px solid var(--line);
border-radius:50%;background:var(--white);color:var(--ink);cursor:pointer;transition:.2s;flex:none}
.icon-btn:hover{border-color:var(--accent);color:var(--accent)}
.accent-wrap{position:relative}
.swatches{position:absolute;right:0;top:calc(100% + 10px);display:flex;gap:8px;padding:10px;
border:1px solid var(--line);border-radius:999px;background:var(--white);box-shadow:var(--shadow);
opacity:0;visibility:hidden;transform:translateY(-4px);transition:.18s;z-index:40}
.swatches.open{opacity:1;visibility:visible;transform:none}
.swatch{width:20px;height:20px;border-radius:50%;border:2px solid transparent;background:var(--sw);
cursor:pointer;padding:0;transition:transform .15s}
.swatch:hover{transform:scale(1.12)}
.swatch[aria-pressed="true"]{border-color:var(--ink)}
.i-sun,.i-moon{display:none}
:root:not([data-theme="dark"]) .i-moon{display:block}
:root[data-theme="dark"] .i-sun{display:block}
.menu-btn{display:none}
.mobile-nav{display:none}
.hero{position:relative;grid-template-columns:minmax(0,1.05fr) minmax(0,.95fr);
gap:clamp(28px,5vw,68px);padding:clamp(40px,6vw,82px) 0 clamp(28px,4vw,50px);align-items:center}
.hero-wash{position:absolute;inset:-68px 0 0;background:var(--banner) center/cover no-repeat;
opacity:.14;pointer-events:none;z-index:-1;
-webkit-mask-image:linear-gradient(180deg,#000 0%,transparent 82%);
mask-image:linear-gradient(180deg,#000 0%,transparent 82%)}
:root[data-theme="dark"] .hero-wash{opacity:.10}
.hero-text{max-width:640px}
h1{font-size:clamp(38px,5.2vw,68px);line-height:1.05}
.hero .jp-line{margin-top:14px;font-size:clamp(16px,1.5vw,20px)}
.chips{margin-top:22px}
.listen-row{margin-top:24px;align-items:center;gap:8px}
.listen-row .eyebrow{width:100%;margin-bottom:2px}
.cover-frame{border-radius:6px}
.cover::before{inset:-12px 12px 12px -12px;border-radius:6px}
.cover figcaption{margin-top:12px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);border-top:1px solid var(--line);
border-bottom:1px solid var(--line);margin:0 0 clamp(34px,4vw,56px)}
.stat{padding:20px 14px;text-align:center;border-left:1px solid var(--line)}
.stat:first-child{border-left:0}
.stat .k{font-size:10px;letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}
.stat .v{font-family:var(--serif);font-size:clamp(21px,2.2vw,28px);font-weight:600;
margin-top:4px;line-height:1.25;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.stat .s{font-size:11px;color:var(--muted);margin-top:2px}
section.band{padding:clamp(44px,6vw,78px) 0}
.section-head{display:block;text-align:center;max-width:660px;margin:0 auto clamp(28px,4vw,44px)}
.section-head .num{display:block;font-size:10px;letter-spacing:.28em;color:var(--accent);
margin-bottom:8px;font-weight:600}
.section-head h2{font-size:clamp(26px,3vw,36px)}
.section-head p{margin:8px auto 0;max-width:54ch;font-size:14px;line-height:1.7}
.prose{max-width:72ch;margin:0 auto;font-size:clamp(17px,1.45vw,19px);line-height:1.95}
.prose p{margin:0 0 1.1em}
.prose p:last-child{margin-bottom:0}
.about-badge{text-align:center;margin-top:14px}
.tags{display:flex;flex-wrap:wrap;gap:7px;justify-content:center;margin:22px auto 0;max-width:760px}
.tags span{padding:5px 11px;border:1px solid var(--line);border-radius:999px;font-size:12px;
color:var(--muted);background:var(--white)}
.tags b{color:var(--accent);font-weight:600;letter-spacing:.08em;font-size:10px;
text-transform:uppercase;margin-right:6px}
.alt{margin:24px auto 0;max-width:760px;text-align:center}
.alt summary{cursor:pointer;list-style:none;font-size:10px;letter-spacing:.2em;
text-transform:uppercase;color:var(--accent);font-weight:600}
.alt summary::-webkit-details-marker{display:none}
.alt summary::after{content:" +";font-weight:400}
.alt[open] summary::after{content:" −"}
.alt ul{list-style:none;padding:14px 0 0;margin:0;display:flex;flex-wrap:wrap;gap:8px;
justify-content:center}
.alt li{font-family:var(--serif);font-size:14px;color:var(--muted);border:1px dashed var(--line);
padding:4px 10px;border-radius:4px}
.grid-chars{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:22px 16px}
.chara{text-align:center}
.chara figure{aspect-ratio:3/4;border-radius:6px}
.chara .role{border-radius:4px}
.chara h3{font-size:16px;margin-top:10px}
.chara .latin,.chara .va{font-size:12px}
.staff{grid-template-columns:1fr 1fr;gap:0 56px}
.staff li{padding:14px 0;gap:14px;align-items:center}
.staff .avatar{width:40px;height:40px;border-radius:50%;object-fit:cover;background:var(--paper-2);
border:1px solid var(--line);flex:none}
.staff .who{min-width:0}
.staff .role{max-width:44%}
.notes{grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:22px}
.note{border-left:2px solid var(--accent);padding:2px 0 2px 20px}
.recs{display:grid;grid-template-columns:repeat(6,1fr);gap:16px}
.rec{display:block;min-width:0}
.rec figure{margin:0;aspect-ratio:2/3;border-radius:6px;overflow:hidden;background:var(--paper-2);
border:1px solid var(--line);position:relative}
.rec img{width:100%;height:100%;object-fit:cover;transition:transform .5s ease}
.rec:hover img{transform:scale(1.04)}
.rec .initial{position:absolute;inset:0;display:grid;place-items:center;font:600 34px/1 var(--serif);
color:var(--accent);opacity:.5}
.rec h4{margin:8px 0 0;font-size:13px;line-height:1.35;font-weight:600}
.rec .meta{font-size:11px;color:var(--muted);margin-top:2px}
.related{justify-content:center;margin-top:22px}
.related span{background:var(--white);border-style:solid}
.trailer{position:relative;display:block;max-width:900px;margin:0 auto;aspect-ratio:16/9;
border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--paper-2)}
.trailer img{width:100%;height:100%;object-fit:cover;transition:transform .6s ease}
.trailer:hover img{transform:scale(1.03)}
.trailer-shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.1),rgba(0,0,0,.55))}
.trailer-play{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:64px;
height:64px;border-radius:50%;display:grid;place-items:center;background:var(--accent);color:#fff;
box-shadow:0 16px 40px rgba(0,0,0,.35);transition:transform .25s}
.trailer:hover .trailer-play{transform:translate(-50%,-50%) scale(1.06)}
.trailer-label{position:absolute;left:18px;bottom:16px;color:#fff;font-size:12px;
letter-spacing:.16em;text-transform:uppercase}
.link-grid{justify-content:center}
footer{padding:44px 0 28px}
.foot-grid{gap:40px}
.mobile-nav{position:absolute;left:0;right:0;top:calc(100% + 8px);background:var(--white);
border:1px solid var(--line);border-radius:10px;padding:8px;box-shadow:var(--shadow);z-index:50}
.mobile-nav.open{display:block}
.mobile-nav a{display:block;padding:9px 12px;border-radius:6px;font-size:14px;color:var(--muted)}
.mobile-nav a:hover{background:var(--paper-2);color:var(--ink)}
@media (max-width:1040px){.recs{grid-template-columns:repeat(3,1fr)}}
@media (max-width:900px){
.nav{display:none}
.menu-btn{display:grid}
.hero{grid-template-columns:1fr;text-align:center}
.hero-text{margin:0 auto}
.hero .chips,.hero .listen-row{justify-content:center}
.cover{max-width:320px;margin:8px auto 0;width:100%}
.stats{grid-template-columns:repeat(2,1fr)}
.stat:nth-child(odd){border-left:0}
.stat:nth-child(n+3){border-top:1px solid var(--line)}
.staff{grid-template-columns:1fr}
.foot-grid{grid-template-columns:1fr 1fr}
}
@media (max-width:640px){
body{font-size:16px}
.wrap{width:calc(100% - 32px)}
.top-inner{min-height:62px;gap:10px}
.brand .name{max-width:118px;font-size:14px}
.icon-btn{width:34px;height:34px}
.grid-chars{grid-template-columns:repeat(2,1fr);gap:16px 12px}
.recs{grid-template-columns:repeat(2,1fr);gap:12px}
.section-head{text-align:left;margin-left:0}
.section-head p{margin-left:0}
.prose{font-size:17px}
.notes{grid-template-columns:1fr}
.foot-grid{grid-template-columns:1fr;gap:24px}
.cover{max-width:300px}
.alt,.tags{justify-content:flex-start}
.alt{text-align:left}
}
:root[data-density="compact"] body{font-size:16px}
:root[data-density="compact"] .hero{padding:clamp(28px,4vw,56px) 0 clamp(20px,3vw,32px)}
:root[data-density="compact"] section.band{padding:clamp(30px,4vw,52px) 0}
:root[data-density="compact"] .prose{font-size:17px;line-height:1.8}
:root[data-density="compact"] .section-head{margin-bottom:24px}
:root[data-density="compact"] .grid-chars{gap:16px 12px}
:root[data-density="compact"] .notes{gap:16px}
.gallery{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.shot{display:block;position:relative;border:1px solid var(--line);border-radius:6px;overflow:hidden;
background:var(--paper-2);padding:0;cursor:zoom-in;aspect-ratio:3/4}
.shot img{width:100%;height:100%;object-fit:cover;transition:transform .5s ease}
.shot:hover img{transform:scale(1.04)}
.shot span{position:absolute;left:8px;right:8px;bottom:8px;padding:4px 8px;border-radius:3px;
background:rgba(0,0,0,.55);color:#fff;font-size:11px;text-align:left;white-space:nowrap;
overflow:hidden;text-overflow:ellipsis}
.shot:first-child{grid-column:span 2;grid-row:span 2;aspect-ratio:auto}
@media (max-width:900px){.gallery{grid-template-columns:repeat(3,1fr)}
.shot:first-child{grid-column:span 2;grid-row:span 1;aspect-ratio:3/2}}
@media (max-width:640px){.gallery{grid-template-columns:repeat(2,1fr)}
.shot:first-child{grid-column:span 2;grid-row:span 1;aspect-ratio:16/9}}
.lightbox{position:fixed;inset:0;margin:auto;max-width:min(94vw,1120px);max-height:92vh;
border:0;padding:0;background:transparent;overflow:visible}
.lightbox::backdrop{background:rgba(8,8,8,.86);backdrop-filter:blur(6px)}
.lightbox-box{position:relative;display:grid;grid-template-columns:minmax(0,1.35fr) minmax(250px,.65fr);
background:var(--white);border:1px solid var(--line);border-radius:8px;overflow:hidden;
box-shadow:0 40px 120px rgba(0,0,0,.45);max-height:92vh}
.lightbox-media{background:#0b0b0b;display:grid;place-items:center;min-height:280px}
.lightbox-media img{display:block;max-width:100%;max-height:88vh;width:auto;height:auto;
object-fit:contain}
.lightbox-info{padding:30px 28px;align-self:end;max-height:88vh;overflow:auto}
.lightbox-kind{font-size:10px;letter-spacing:.22em;text-transform:uppercase;color:var(--accent);
font-weight:600}
.lightbox-title{font-family:var(--serif);font-size:clamp(20px,2.4vw,28px);line-height:1.25;
margin:10px 0 12px}
.lightbox-meta{font-size:13px;color:var(--muted);line-height:1.75;margin:0}
.lightbox-note{font-size:11px;color:var(--muted);margin:16px 0 0;letter-spacing:.04em}
.lightbox-close{position:absolute;top:10px;right:10px;z-index:2;width:40px;height:40px;
border-radius:50%;border:1px solid rgba(255,255,255,.35);background:rgba(15,15,15,.6);
color:#fff;font-size:20px;line-height:1;cursor:pointer}
@media(max-width:760px){.lightbox-box{grid-template-columns:1fr;max-height:90vh;overflow:auto}
.lightbox-media img{max-height:54vh}.lightbox-info{padding:18px 20px 24px;max-height:none}}
.chara .bio{margin-top:8px;text-align:left}
.chara .bio summary{cursor:pointer;list-style:none;font-size:10px;letter-spacing:.14em;
text-transform:uppercase;color:var(--accent);font-weight:600}
.chara .bio summary::-webkit-details-marker{display:none}
.chara .bio summary::after{content:" +";font-weight:400}
.chara .bio[open] summary::after{content:" −"}
.chara .bio p{font-size:12px;color:var(--muted);line-height:1.65;margin:8px 0}
.chara .bio dl{display:grid;grid-template-columns:auto 1fr;gap:4px 10px;margin:0;font-size:11px}
.chara .bio dt{color:var(--muted)}
.chara .bio dd{margin:0;color:var(--ink)}
.rankings{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin-top:18px}
.rankings b:first-child{display:none}
.rankings>span{padding:5px 10px;border:1px solid var(--line);border-radius:4px;font-size:12px;
color:var(--muted);background:var(--white)}
.rankings span b{color:var(--accent)}
.rankings-label{display:block;text-align:center;font-size:10px;letter-spacing:.18em;
text-transform:uppercase;color:var(--muted);margin-bottom:8px}
:root[data-layout="minimal"] h1,
:root[data-layout="minimal"] .section-head h2,
:root[data-layout="minimal"] .stat .v,
:root[data-layout="minimal"] .chara h3,
:root[data-layout="minimal"] .staff h3,
:root[data-layout="minimal"] .note h3{font-family:var(--sans);letter-spacing:-.02em}
:root[data-layout="minimal"] .section-head{text-align:left;margin-left:0}
:root[data-layout="minimal"] .section-head p{margin-left:0}
:root[data-layout="minimal"] .cover::before,
:root[data-layout="minimal"] .seal-big{display:none}
:root[data-layout="minimal"] .stats{border:0;gap:1px;background:var(--line)}
:root[data-layout="minimal"] .stat{background:var(--paper);padding:16px 12px}
:root[data-layout="cinematic"] h1{font-family:var(--sans);font-weight:700;text-transform:uppercase;
letter-spacing:-.03em;font-size:clamp(34px,5vw,64px)}
:root[data-layout="cinematic"] .hero{padding-top:clamp(52px,7vw,100px)}
:root[data-layout="cinematic"] .hero-wash{opacity:.26}
:root[data-layout="cinematic"] .section-head{text-align:left;margin-left:0}
:root[data-layout="cinematic"] .section-head p{margin-left:0}
:root[data-layout="cinematic"] .seal-big{background:transparent;border:1px solid var(--accent);
color:var(--accent);box-shadow:none}
:root[data-layout="cinematic"] .cover-frame{aspect-ratio:4/5}
.person-open{display:inline-flex;align-items:center;margin-top:10px;padding:5px 11px;
border:1px solid var(--line);border-radius:999px;background:var(--white);color:var(--accent);
font-size:10px;letter-spacing:.1em;text-transform:uppercase;cursor:pointer}
.person-open:hover{border-color:var(--accent)}
.staff .person-open{margin-left:auto}
.person-dialog{position:fixed;inset:0;margin:auto;max-width:min(92vw,900px);max-height:90vh;
border:0;padding:0;background:transparent;overflow:visible}
.person-dialog::backdrop{background:rgba(8,8,8,.86);backdrop-filter:blur(6px)}
.person-box{position:relative;display:grid;grid-template-columns:minmax(220px,.8fr) minmax(260px,1.2fr);
background:var(--white);border:1px solid var(--line);border-radius:8px;overflow:hidden;
box-shadow:0 40px 120px rgba(0,0,0,.45);max-height:90vh}
.person-media{background:#0b0b0b;display:grid;place-items:center}
.person-media img{max-width:100%;max-height:88vh;object-fit:contain;display:block}
.person-info{padding:30px 28px;align-self:end;max-height:88vh;overflow:auto}
.person-kind{font-size:10px;letter-spacing:.22em;text-transform:uppercase;color:var(--accent);
font-weight:600}
.person-name{font-family:var(--serif);font-size:clamp(22px,2.6vw,30px);margin:8px 0 2px;
line-height:1.2}
.person-native{font-family:var(--serif);color:var(--muted);margin:0}
.person-role{font-size:11px;color:var(--accent);margin:10px 0 14px;text-transform:uppercase;
letter-spacing:.1em}
.person-facts{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:0;font-size:13px}
.person-facts dt{color:var(--muted)}
.person-facts dd{margin:0}
.person-appearances{font-size:12px;color:var(--muted);margin:14px 0 0}
.person-note{font-size:11px;color:var(--muted);margin:12px 0 0;letter-spacing:.04em}
.person-close{position:absolute;top:10px;right:10px;z-index:2;width:40px;height:40px;
border-radius:50%;border:1px solid rgba(255,255,255,.35);background:rgba(15,15,15,.6);
color:#fff;font-size:20px;line-height:1;cursor:pointer}
@media(max-width:720px){.person-box{grid-template-columns:1fr;max-height:90vh;overflow:auto}
.person-media img{max-height:48vh}.person-info{padding:18px 20px 24px;max-height:none}}
:root[data-theme="sepia"]{color-scheme:light;--paper:#f3ead8;--paper-2:#e9dcc3;
--white:#fbf5e8;--ink:#33291e;--muted:#7a6a54;--line:rgba(51,41,30,.14)}
:root[data-theme="contrast"]{color-scheme:dark;--paper:#000;--paper-2:#0b0b0b;--white:#111;
--ink:#fff;--muted:#d0d0d0;--line:rgba(255,255,255,.28);--shadow:0 24px 55px -34px #000}
:root[data-density="spacious"] body{font-size:18px}
:root[data-density="spacious"] .hero{padding:clamp(56px,8vw,110px) 0 clamp(40px,5vw,70px)}
:root[data-density="spacious"] section.band{padding:clamp(58px,7vw,100px) 0}
:root[data-density="spacious"] .prose{line-height:2.05}
:root[data-layout="magazine"] .hero{grid-template-columns:1.3fr .7fr}
:root[data-layout="magazine"] h1{font-size:clamp(46px,7vw,88px)}
:root[data-layout="magazine"] .section-head{text-align:left;margin-left:0;border-top:1px solid var(--line);padding-top:18px}
:root[data-layout="magazine"] .section-head p{margin-left:0}
:root[data-layout="magazine"] .stats{grid-template-columns:repeat(2,1fr)}
:root[data-layout="brutalist"] h1{font-family:var(--sans);font-weight:800;text-transform:uppercase;
letter-spacing:-.03em}
:root[data-layout="brutalist"] .section-head{text-align:left;margin-left:0}
:root[data-layout="brutalist"] .section-head p{margin-left:0}
:root[data-layout="brutalist"] .seal,:root[data-layout="brutalist"] .seal-big,
:root[data-layout="brutalist"] .cover-frame,:root[data-layout="brutalist"] .chips span,
:root[data-layout="brutalist"] .play,:root[data-layout="brutalist"] .link-grid a,
:root[data-layout="brutalist"] .tag,:root[data-layout="brutalist"] .tags span{border-radius:0}
:root[data-layout="brutalist"] .cover-frame{border:2px solid var(--ink);box-shadow:none}
:root[data-layout="brutalist"] .stat{border-left:2px solid var(--line)}
:root[data-layout="brutalist"] .chips span,:root[data-layout="brutalist"] .link-grid a,
:root[data-layout="brutalist"] .tags span{border-width:2px}
:root[data-layout="zen"] .hero{gap:clamp(40px,9vw,120px);padding-top:clamp(60px,9vw,120px)}
:root[data-layout="zen"] h1{font-weight:400;letter-spacing:.01em}
:root[data-layout="zen"] .cover-frame{box-shadow:none;border:1px solid var(--line)}
:root[data-layout="zen"] .seal-big{box-shadow:none}
:root[data-layout="zen"] .section-head{margin-bottom:clamp(36px,5vw,60px)}
:root[data-motion="off"] *,:root[data-motion="off"] *::before,:root[data-motion="off"] *::after{
animation:none!important;transition:none!important}
:root[data-motion="off"] [data-reveal]{opacity:1;transform:none}
"""

JS = """
(function(){
  var root=document.documentElement;
  function save(key,value){try{localStorage.setItem(key,value);}catch(e){}}
  var themeBtn=document.querySelector('[data-theme-toggle]');
  function setTheme(theme){
    root.setAttribute('data-theme',theme);
    if(themeBtn){themeBtn.setAttribute('aria-pressed',theme==='dark'?'true':'false');}
    save('jishocli:site-theme',theme);
  }
  if(themeBtn){themeBtn.addEventListener('click',function(){
    setTheme(root.getAttribute('data-theme')==='dark'?'light':'dark');
  });}
  if(themeBtn){themeBtn.setAttribute('aria-pressed',root.getAttribute('data-theme')==='dark'?'true':'false');}
  var densityBtn=document.querySelector('[data-density-toggle]');
  function setDensity(density){
    root.setAttribute('data-density',density);
    if(densityBtn){densityBtn.setAttribute('aria-pressed',density==='compact'?'true':'false');}
    save('jishocli:site-density',density);
  }
  if(densityBtn){
    densityBtn.setAttribute('aria-pressed',(root.getAttribute('data-density')||'comfortable')==='compact'?'true':'false');
    densityBtn.addEventListener('click',function(){
      var compact=(root.getAttribute('data-density')||'comfortable')==='compact';
      setDensity(compact?'comfortable':'compact');
    });
  }
  var accentBtn=document.querySelector('[data-accent-toggle]');
  var swatches=document.querySelector('.swatches');
  if(accentBtn&&swatches){
    accentBtn.addEventListener('click',function(event){
      event.stopPropagation();
      var open=swatches.classList.toggle('open');
      accentBtn.setAttribute('aria-expanded',open?'true':'false');
    });
    document.addEventListener('click',function(event){
      if(!swatches.contains(event.target)&&event.target!==accentBtn){
        swatches.classList.remove('open');accentBtn.setAttribute('aria-expanded','false');
      }
    });
    [].forEach.call(swatches.querySelectorAll('[data-set-accent]'),function(btn){
      btn.addEventListener('click',function(){
        var accent=btn.getAttribute('data-set-accent');
        root.setAttribute('data-accent',accent);
        [].forEach.call(swatches.querySelectorAll('[data-set-accent]'),function(other){
          other.setAttribute('aria-pressed',other===btn?'true':'false');
        });
        save('jishocli:site-accent',accent);
      });
    });
  }
  if(swatches){
    [].forEach.call(swatches.querySelectorAll('[data-set-accent]'),function(btn){
      var active=btn.getAttribute('data-set-accent')===(root.getAttribute('data-accent')||'shu');
      btn.setAttribute('aria-pressed',active?'true':'false');
    });
  }
  var menuBtn=document.querySelector('[data-menu-toggle]');
  var mobileNav=document.querySelector('[data-mobile-nav]');
  if(menuBtn&&mobileNav){
    menuBtn.addEventListener('click',function(){
      var open=mobileNav.classList.toggle('open');
      menuBtn.setAttribute('aria-expanded',open?'true':'false');
    });
    [].forEach.call(mobileNav.querySelectorAll('a'),function(link){
      link.addEventListener('click',function(){
        mobileNav.classList.remove('open');menuBtn.setAttribute('aria-expanded','false');
      });
    });
  }
  document.addEventListener('keydown',function(event){
    if(event.key!=='Escape')return;
    if(mobileNav){mobileNav.classList.remove('open');}
    if(menuBtn){menuBtn.setAttribute('aria-expanded','false');}
    if(swatches){swatches.classList.remove('open');}
    if(accentBtn){accentBtn.setAttribute('aria-expanded','false');}
  });
  var player=document.getElementById('player');
  if(player){
    var buttons=[].slice.call(document.querySelectorAll('[data-audio]'));
    var current=null;
    function clear(){buttons.forEach(function(b){b.classList.remove('is-playing')});}
    buttons.forEach(function(btn){
      btn.addEventListener('click',function(){
        var src=btn.getAttribute('data-audio');
        if(current===btn&&!player.paused){player.pause();return;}
        clear();btn.classList.add('is-playing');current=btn;
        if(player.getAttribute('src')!==src){player.setAttribute('src',src);}
        player.currentTime=0;
        var p=player.play();
        if(p&&p.catch){p.catch(function(){btn.classList.remove('is-playing');});}
      });
    });
    player.addEventListener('ended',function(){clear();current=null;});
    player.addEventListener('pause',function(){clear();});
  }
  var lightbox=document.getElementById('lightbox');
  if(lightbox){
    var lightboxImg=lightbox.querySelector('img');
    var lightboxClose=lightbox.querySelector('.lightbox-close');
    var lightboxTitle=lightbox.querySelector('.lightbox-title');
    var lightboxKind=lightbox.querySelector('.lightbox-kind');
    var lightboxMeta=lightbox.querySelector('.lightbox-meta');
    var lightboxNote=lightbox.querySelector('.lightbox-note');
    [].forEach.call(document.querySelectorAll('[data-shot]'),function(shot){
      shot.addEventListener('click',function(){
        var caption=shot.getAttribute('data-caption')||'';
        if(lightboxImg){
          lightboxImg.setAttribute('src',shot.getAttribute('data-shot'));
          lightboxImg.setAttribute('alt',caption);
        }
        if(lightboxTitle){lightboxTitle.textContent=caption;}
        if(lightboxKind){lightboxKind.textContent=shot.getAttribute('data-kind')||'';}
        if(lightboxMeta){lightboxMeta.textContent=shot.getAttribute('data-meta')||'';}
        if(lightboxNote){lightboxNote.textContent=shot.getAttribute('data-note')||'';}
        if(lightbox.showModal){lightbox.showModal();}
      });
    });
    if(lightboxClose){lightboxClose.addEventListener('click',function(){lightbox.close();});}
    lightbox.addEventListener('click',function(event){
      if(event.target===lightbox){lightbox.close();}
    });
  }
  var person=document.getElementById('person');
  if(person){
    var pImg=person.querySelector('img');
    var pName=person.querySelector('.person-name');
    var pNative=person.querySelector('.person-native');
    var pKind=person.querySelector('.person-kind');
    var pRole=person.querySelector('.person-role');
    var pFacts=person.querySelector('.person-facts');
    var pApp=person.querySelector('.person-appearances');
    var pNote=person.querySelector('.person-note');
    var pClose=person.querySelector('.person-close');
    [].forEach.call(document.querySelectorAll('.person-open'),function(btn){
      btn.addEventListener('click',function(){
        var d=btn.dataset;
        if(pImg){pImg.src=d.image||'';pImg.alt=d.name||'';}
        if(pName){pName.textContent=d.name||'';}
        if(pNative){pNative.textContent=d.native||'';}
        if(pKind){pKind.textContent=d.kind||'';}
        if(pRole){pRole.textContent=d.role||'';}
        if(pFacts){
          pFacts.innerHTML='';
          (d.facts||'').split('||').forEach(function(part){
            if(!part){return;}
            var bits=part.split('::');
            var dt=document.createElement('dt');
            var dd=document.createElement('dd');
            dt.textContent=bits[0]||'';
            dd.textContent=bits.slice(1).join('::')||'';
            pFacts.appendChild(dt);pFacts.appendChild(dd);
          });
        }
        if(pApp){pApp.textContent=d.appearances||'';}
        if(pNote){pNote.textContent=d.note||'';}
        if(person.showModal){person.showModal();}
      });
    });
    if(pClose){pClose.addEventListener('click',function(){person.close();});}
    person.addEventListener('click',function(event){
      if(event.target===person){person.close();}
    });
  }
  var nodes=[].slice.call(document.querySelectorAll('[data-reveal]'));
  if('IntersectionObserver' in window){
    var io=new IntersectionObserver(function(entries){
      entries.forEach(function(entry){
        if(entry.isIntersecting){entry.target.classList.add('is-in');io.unobserve(entry.target);}
      });
    },{threshold:.12});
    nodes.forEach(function(el,index){
      el.style.transitionDelay=Math.min(index*50,300)+'ms';
      io.observe(el);
    });
  }else{
    nodes.forEach(function(el){el.classList.add('is-in');});
  }
})();
"""

THEME_BOOT = """<script>(function(){try{
var r=document.documentElement;
var t=localStorage.getItem('jishocli:site-theme')||r.getAttribute('data-default-theme');
var a=localStorage.getItem('jishocli:site-accent')||r.getAttribute('data-default-accent');
var d=localStorage.getItem('jishocli:site-density')||r.getAttribute('data-default-density');
if(t!=='dark'&&t!=='light'){
  t=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches)?'dark':'light';
}
r.setAttribute('data-theme',t);
if(a){r.setAttribute('data-accent',a);}
if(d){r.setAttribute('data-density',d);}
}catch(e){document.documentElement.setAttribute('data-theme','light');}})();</script>"""


def _render_paragraphs(text: str) -> str:
    parts = [part.strip() for part in str(text or "").split("\n") if part.strip()]
    return "".join(f"<p>{esc(part)}</p>" for part in parts)


def _render_audio_buttons(data: dict, lang: str) -> str:
    buttons = []
    for key, label in (
        ("audio_title_file", t(lang, "play_title")),
        ("audio_intro_file", t(lang, "play_intro")),
    ):
        src = data.get(key)
        if not src:
            continue
        buttons.append(
            f'<button class="play" type="button" data-audio="{esc(src)}" '
            f'aria-label="{esc(t(lang, "listen") + " — " + label)}">'
            f'<span class="ico"><svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">'
            f'<path d="M2 1.4v9.2L10.6 6 2 1.4Z" fill="currentColor"/></svg></span>'
            f'<span class="bars" aria-hidden="true"><i></i><i></i><i></i></span>'
            f"<span>{esc(label)}</span></button>"
        )
    if not buttons:
        return ""
    return (
        f'<div class="listen-row"><span class="eyebrow">{esc(t(lang, "listen"))}</span>'
        + "".join(buttons)
        + "</div>"
    )


def _render_chips(data: dict, lang: str) -> str:
    meta = data.get("meta") or {}
    items = []
    if meta.get("year"):
        items.append((t(lang, "year"), str(meta["year"])))
    if meta.get("format"):
        items.append(
            (
                t(lang, "format"),
                _localized(FORMAT_NAMES, meta["format"], lang, meta["format"]),
            )
        )
    if meta.get("status"):
        items.append(
            (
                t(lang, "status"),
                _localized(STATUS_NAMES, meta["status"], lang, meta["status"]),
            )
        )
    next_episode = meta.get("next_episode") or {}
    if next_episode.get("episode"):
        when = _format_timestamp(next_episode.get("airingAt"), lang)
        value = str(next_episode["episode"]) + (f" · {when}" if when else "")
        items.append((t(lang, "next_episode"), value))
    if meta.get("country"):
        items.append((t(lang, "country"), meta["country"]))
    if meta.get("studios"):
        items.append((t(lang, "studios"), ", ".join(meta["studios"][:2])))
    if not items:
        return ""
    return (
        '<div class="chips">'
        + "".join(
            f"<span>{esc(label)} <b>{esc(value)}</b></span>" for label, value in items
        )
        + "</div>"
    )


def _render_genres(data: dict, lang: str) -> str:
    genres = (data.get("meta") or {}).get("genres") or []
    if not genres:
        return ""
    names = [_localized(GENRE_NAMES, genre, lang, genre) for genre in genres[:7]]
    return f'<p class="genres">{esc(t(lang, "genres"))}: <em>{esc(" · ".join(names))}</em></p>'


def _format_int(value, lang: str) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return ""
    if lang == "en":
        return f"{number:,}"
    return f"{number:,}".replace(",", " ")


def _format_date(date: dict | None, lang: str) -> str:
    if not date or not date.get("year"):
        return ""
    year = int(date["year"])
    month = date.get("month")
    day = date.get("day")
    if lang == "ja":
        if month and day:
            return f"{year}年{month}月{day}日"
        if month:
            return f"{year}年{month}月"
        return f"{year}年"
    if month and day:
        label = MONTHS[lang][int(month) - 1]
        return f"{day} {label} {year}" if lang == "ru" else f"{label} {day}, {year}"
    if month:
        return f"{MONTHS[lang][int(month) - 1]} {year}"
    return str(year)


def _date_range(start: dict | None, end: dict | None, lang: str) -> str:
    first, last = _format_date(start, lang), _format_date(end, lang)
    if first and last and first != last:
        return f"{first} — {last}"
    return first or last


def _format_birthday(date: dict | None, lang: str) -> str:
    if not date or not date.get("month"):
        return ""
    month = int(date["month"])
    day = date.get("day")
    if lang == "ja":
        return f"{month}月{day}日" if day else f"{month}月"
    label = MONTHS[lang][month - 1]
    if day:
        return f"{day} {label}" if lang == "ru" else f"{label} {day}"
    return label


def _format_timestamp(timestamp, lang: str) -> str:
    try:
        moment = datetime.fromtimestamp(int(timestamp), tz=UTC)
    except (TypeError, ValueError, OSError):
        return ""
    month, day = moment.month, moment.day
    if lang == "ja":
        return f"{month}月{day}日"
    label = MONTHS[lang][month - 1]
    return f"{day} {label}" if lang == "ru" else f"{label} {day}"


def _season_label(season: str | None, year, lang: str) -> str:
    if not season:
        return ""
    name = SEASON_NAMES.get(season, {}).get(lang, "")
    if not name:
        return ""
    if lang == "ja" and year:
        return f"{year}年 {name}"
    return f"{name} {year}" if year else name


def _duration_label(minutes, lang: str) -> str:
    try:
        value = int(minutes)
    except (TypeError, ValueError):
        return ""
    return (
        f"{value} мин"
        if lang == "ru"
        else (f"{value}分" if lang == "ja" else f"{value} min")
    )


def _section(number: int, title: str, lead: str, inner: str, anchor: str = "") -> str:
    if not inner:
        return ""
    anchor_attr = f' id="{anchor}"' if anchor else ""
    lead_html = f"<p>{esc(lead)}</p>" if lead else ""
    return (
        f'<section class="band"{anchor_attr}><div class="section-head">'
        f'<span class="num">{number:02d}</span><h2>{esc(title)}</h2>{lead_html}</div>'
        f"{inner}</section>"
    )


def _render_stats(data: dict, lang: str) -> str:
    meta = data.get("meta") or {}
    if not meta or data.get("kind") == "fact":
        return ""
    kind = data.get("kind")
    items: list[tuple[str, str, str]] = []
    if meta.get("score"):
        sub = (
            f"{t(lang, 'mean')} {meta['mean_score']}" if meta.get("mean_score") else ""
        )
        items.append((t(lang, "score"), f"{meta['score']} / 10", sub))
    if meta.get("popularity"):
        items.append((t(lang, "popularity"), _format_int(meta["popularity"], lang), ""))
    if meta.get("favourites"):
        items.append((t(lang, "favourites"), _format_int(meta["favourites"], lang), ""))
    if kind == "manga":
        if meta.get("chapters"):
            items.append((t(lang, "chapters"), _format_int(meta["chapters"], lang), ""))
        if meta.get("volumes"):
            items.append((t(lang, "volumes"), _format_int(meta["volumes"], lang), ""))
    else:
        if meta.get("episodes"):
            items.append((t(lang, "episodes"), _format_int(meta["episodes"], lang), ""))
        if meta.get("duration"):
            items.append(
                (
                    t(lang, "duration"),
                    _duration_label(meta["duration"], lang),
                    t(lang, "per_episode"),
                )
            )
        if meta.get("season"):
            items.append(
                (
                    t(lang, "season"),
                    _season_label(meta["season"], meta.get("season_year"), lang),
                    "",
                )
            )
    dates = _date_range(meta.get("start_date"), meta.get("end_date"), lang)
    if dates:
        items.append(
            (
                t(lang, "dates"),
                dates,
                t(lang, "published") if kind == "manga" else t(lang, "aired"),
            )
        )
    if meta.get("status"):
        items.append(
            (
                t(lang, "status"),
                _localized(STATUS_NAMES, meta["status"], lang, meta["status"]),
                "",
            )
        )
    if kind == "manga" and meta.get("source"):
        items.append(
            (
                t(lang, "source"),
                _localized(SOURCE_NAMES, meta["source"], lang, meta["source"]),
                "",
            )
        )
    if not items:
        return ""
    cells = "".join(
        f'<div class="stat"><div class="k">{esc(label)}</div><div class="v">{esc(value)}</div>'
        f'<div class="s">{esc(sub)}</div></div>'
        for label, value, sub in items
    )
    return f'<div class="stats">{cells}</div>'


def _render_tags(data: dict, lang: str) -> str:
    tags = (data.get("meta") or {}).get("tags") or []
    if not tags:
        return ""
    cells = "".join(f"<span>{esc(tag)}</span>" for tag in tags[:12])
    return f'<div class="tags"><span><b>{esc(t(lang, "tags"))}</b></span>{cells}</div>'


def _render_rankings_block(data: dict, lang: str) -> str:
    rankings = (data.get("meta") or {}).get("rankings") or []
    if not rankings:
        return ""
    cells = []
    for item in rankings[:4]:
        label = " · ".join(
            part
            for part in (
                str(item.get("type") or "").lower(),
                item.get("context") or "",
                _season_label(item.get("season"), item.get("year"), lang)
                if item.get("year")
                else "",
                t(lang, "all_time") if item.get("all_time") else "",
            )
            if part
        )
        cells.append(f"<span><b>#{esc(item.get('rank'))}</b> {esc(label)}</span>")
    return (
        f'<div class="rankings"><b>{esc(t(lang, "rankings"))}</b>{"".join(cells)}</div>'
    )


def _render_alt_titles(data: dict, lang: str) -> str:
    if data.get("kind") == "fact":
        return ""
    titles = data.get("title") or {}
    meta = data.get("meta") or {}
    names: list[str] = []
    for key in ("native", "romaji", "english"):
        value = titles.get(key)
        if value and value not in names:
            names.append(value)
    for synonym in meta.get("synonyms") or []:
        if synonym and synonym not in names:
            names.append(synonym)
    if len(names) < 2:
        return ""
    cells = "".join(f"<li>{esc(name)}</li>" for name in names[:10])
    return (
        f'<details class="alt"><summary>{esc(t(lang, "alt_titles"))}</summary>'
        f"<ul>{cells}</ul></details>"
    )


def _render_about(data: dict, lang: str, number: int) -> str:
    summary = (data.get("summary") or {}).get(lang) or ""
    source = (data.get("summary_source") or {}).get(lang) or ""
    tags = _render_tags(data, lang)
    alt = _render_alt_titles(data, lang)
    if not summary and not tags and not alt:
        return ""
    badge = ""
    if source == "machine":
        badge = f'<span class="badge">{esc(t(lang, "machine"))}</span>'
    elif source == "wikipedia":
        badge = f'<span class="badge">{esc(t(lang, "wiki_source"))}</span>'
    inner = (
        f'<div class="prose">{_render_paragraphs(summary)}</div>'
        + (f'<div class="about-badge">{badge}</div>' if badge else "")
        + tags
        + alt
        + _render_rankings_block(data, lang)
    )
    title = t(lang, "about_fact" if data.get("kind") == "fact" else "about_work")
    return _section(number, title, "", inner, "about")


def _person_button(
    lang: str,
    kind: str,
    name: str,
    native: str,
    image: str,
    role: str,
    facts: list[tuple[str, str]],
    appearances: str = "",
) -> str:
    pairs = "||".join(f"{label}::{value}" for label, value in facts if value)
    data = {
        "kind": kind,
        "name": name or "",
        "native": native or "",
        "image": image or "",
        "role": role or "",
        "facts": pairs,
        "appearances": appearances or "",
        "note": t(lang, "no_spoilers"),
    }
    attrs = " ".join(f'data-{key}="{esc(value)}"' for key, value in data.items())
    return f'<button type="button" class="person-open" {attrs}>{esc(t(lang, "more"))}</button>'


def _render_characters(data: dict, lang: str, number: int) -> str:
    chars = data.get("characters") or []
    if not chars:
        return ""
    cards = []
    for char in chars:
        asset = char.get("asset")
        image = (
            (
                f'<img src="{esc(asset)}" alt="{esc(char.get("name") or char.get("native") or "")}" '
                f'loading="lazy">'
            )
            if asset
            else (
                f'<span class="initial">{esc((char.get("native") or char.get("name") or "?")[:1])}</span>'
            )
        )
        role = ROLE_NAMES.get(lang, ROLE_NAMES["en"]).get(
            char.get("role") or "", char.get("role") or ""
        )
        role_html = f'<span class="role">{esc(role)}</span>' if role else ""
        native = char.get("native") or ""
        latin = char.get("name") or ""
        va = char.get("va") or ""
        va_html = (
            f'<p class="va"><b>{esc(t(lang, "cv"))}</b> {esc(va)}</p>' if va else ""
        )
        facts = []
        if role:
            facts.append((t(lang, "role"), role))
        if va:
            facts.append((t(lang, "cv"), va))
        if char.get("age"):
            facts.append((t(lang, "age"), str(char["age"])))
        birthday = _format_birthday(char.get("birthday"), lang)
        if birthday:
            facts.append((t(lang, "birthday"), birthday))
        gender = GENDER_NAMES.get(lang, GENDER_NAMES["en"]).get(
            str(char.get("gender") or "").lower()
        ) or char.get("gender")
        if gender:
            facts.append((t(lang, "gender"), str(gender)))
        if char.get("blood_type"):
            facts.append((t(lang, "blood_type"), str(char["blood_type"])))
        if char.get("favourites"):
            facts.append((t(lang, "favourites"), _format_int(char["favourites"], lang)))
        appearances = " · ".join(char.get("appearances") or [])
        button = _person_button(
            lang,
            t(lang, "character"),
            latin or native,
            native,
            asset or "",
            role,
            facts,
            appearances,
        )
        cards.append(
            f'<article class="chara" data-reveal><figure>{image}{role_html}</figure>'
            f"<h3>{esc(native or latin)}</h3>"
            + (f'<p class="latin">{esc(latin)}</p>' if native and latin else "")
            + va_html
            + button
            + "</article>"
        )
    inner = f'<div class="grid-chars">{"".join(cards)}</div>'
    return _section(
        number, t(lang, "characters"), t(lang, "characters_lead"), inner, "characters"
    )


def _render_staff(data: dict, lang: str, number: int) -> str:
    staff = data.get("staff") or []
    if not staff:
        return ""
    rows = []
    for index, person in enumerate(staff, 1):
        role = person.get("role") or ""
        role = (
            STAFF_ROLES.get(role, {}).get(lang)
            or STAFF_ROLES.get(role, {}).get("ru")
            or role
        )
        native = person.get("native") or ""
        avatar = (
            f'<img class="avatar" src="{esc(person["asset"])}" alt="" loading="lazy">'
            if person.get("asset")
            else '<span class="avatar" aria-hidden="true"></span>'
        )
        facts = []
        if role:
            facts.append((t(lang, "role"), role))
        occupations = " · ".join(
            _occupation_label(item, lang) for item in (person.get("occupations") or [])
        )
        if occupations:
            facts.append((t(lang, "occupations"), occupations))
        birthday = _format_birthday(person.get("birthday"), lang)
        if birthday:
            facts.append((t(lang, "birthday"), birthday))
        if person.get("age"):
            facts.append((t(lang, "age"), str(person["age"])))
        gender = GENDER_NAMES.get(lang, GENDER_NAMES["en"]).get(
            str(person.get("gender") or "").lower()
        ) or person.get("gender")
        if gender:
            facts.append((t(lang, "gender"), str(gender)))
        if person.get("home_town"):
            facts.append((t(lang, "home_town"), str(person["home_town"])))
        if person.get("favourites"):
            facts.append(
                (t(lang, "favourites"), _format_int(person["favourites"], lang))
            )
        button = _person_button(
            lang,
            t(lang, "creator"),
            person.get("name") or native,
            native,
            person.get("asset") or "",
            role,
            facts,
        )
        rows.append(
            f'<li><span class="num">{index:02d}</span>{avatar}'
            f'<div class="who"><h3>{esc(person.get("name") or native)}</h3>'
            + (f'<span class="native">{esc(native)}</span>' if native else "")
            + (f'</div><span class="role">{esc(role)}</span>' if role else "</div>")
            + button
            + "</li>"
        )
    inner = f'<ul class="staff">{"".join(rows)}</ul>'
    lead = (
        t(lang, "staff_lead_manga")
        if data.get("kind") == "manga"
        else t(lang, "staff_lead")
    )
    return _section(number, t(lang, "staff"), lead, inner, "staff")


def _render_notes(data: dict, lang: str, number: int) -> str:
    notes = (data.get("notes") or {}).get(lang) or []
    if not notes:
        return ""
    cards = []
    for note in notes:
        url = _safe_url(note.get("url"))
        link = (
            f'<a href="{esc(url)}" target="_blank" rel="noreferrer">{esc(t(lang, "see_wiki"))}</a>'
            if url
            else ""
        )
        cards.append(
            f'<article class="note"><h3>{esc(note.get("title"))}</h3>'
            f"<p>{esc(note.get('extract'))}</p>{link}</article>"
        )
    lead = (
        t(lang, "notes_lead") if data.get("kind") != "fact" else t(lang, "facts_lead")
    )
    return _section(
        number,
        t(lang, "notes"),
        lead,
        f'<div class="notes">{"".join(cards)}</div>',
        "notes",
    )


def _render_recommendations(data: dict, lang: str, number: int) -> str:
    recs = data.get("recommendations") or []
    if not recs:
        return ""
    cards = []
    for rec in recs:
        asset = rec.get("asset")
        image = (
            f'<img src="{esc(asset)}" alt="" loading="lazy">'
            if asset
            else f'<span class="initial">{esc((rec.get("native") or rec.get("title") or "?")[:1])}</span>'
        )
        fmt = _localized(FORMAT_NAMES, rec.get("format"), lang, rec.get("format") or "")
        score = f"{rec['score']} / 10" if rec.get("score") else ""
        meta_line = " · ".join(part for part in (fmt, score) if part)
        url = _safe_url(rec.get("url") or "")
        tag = "a" if url else "div"
        href = f' href="{esc(url)}" target="_blank" rel="noreferrer"' if url else ""
        cards.append(
            f'<{tag} class="rec"{href}><figure>{image}</figure>'
            f'<h4>{esc(rec.get("title"))}</h4><div class="meta">{esc(meta_line)}</div></{tag}>'
        )
    return _section(
        number,
        t(lang, "recommendations"),
        t(lang, "recommendations_lead"),
        f'<div class="recs">{"".join(cards)}</div>',
        "recommendations",
    )


def _render_relations(data: dict, lang: str, number: int) -> str:
    relations = data.get("relations") or []
    if not relations:
        return ""
    chips = []
    for rel in relations:
        label = _localized(
            RELATION_NAMES, rel.get("relation"), lang, rel.get("relation") or ""
        )
        fmt = _localized(FORMAT_NAMES, rel.get("format"), lang, rel.get("format") or "")
        parts = " · ".join(part for part in (rel.get("title"), fmt) if part)
        chips.append(f"<span><b>{esc(label)}</b> {esc(parts)}</span>")
    return _section(
        number,
        t(lang, "related"),
        "",
        f'<div class="related">{"".join(chips)}</div>',
        "related",
    )


def _render_trailer(data: dict, lang: str, number: int) -> str:
    trailer = _safe_url((data.get("meta") or {}).get("trailer") or "")
    if not trailer:
        return ""
    poster = data.get("banner_asset") or data.get("cover_asset")
    poster_html = (
        f'<img src="{esc(poster)}" alt="" loading="lazy" decoding="async">'
        if poster
        else ""
    )
    inner = (
        f'<a class="trailer" href="{esc(trailer)}" target="_blank" rel="noreferrer">'
        f'{poster_html}<span class="trailer-shade" aria-hidden="true"></span>'
        f'<span class="trailer-play" aria-hidden="true"><svg width="26" height="26" '
        f'viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7L8 5Z"/></svg></span>'
        f'<span class="trailer-label">{esc(t(lang, "trailer"))} · YouTube</span></a>'
    )
    return _section(
        number, t(lang, "trailer"), t(lang, "trailer_lead"), inner, "trailer"
    )


def _render_links(data: dict, lang: str, number: int) -> str:
    links = [link for link in (data.get("links") or []) if _safe_url(link.get("url"))]
    if not links:
        return ""
    items = "".join(
        f'<a href="{esc(_safe_url(link["url"]))}" target="_blank" rel="noreferrer">'
        f"{esc(link.get('site') or t(lang, 'visit'))}</a>"
        for link in links
    )
    return _section(
        number,
        t(lang, "links"),
        t(lang, "links_lead"),
        f'<div class="link-grid">{items}</div>',
        "links",
    )


def _render_gallery(data: dict, lang: str, number: int) -> str:
    gallery = data.get("gallery") or []
    titles = data.get("title") or {}
    work_title = titles.get(lang) or titles.get("native") or titles.get("english") or ""
    work_kind = {"anime": "kind_anime", "manga": "kind_manga"}.get(
        data.get("kind"), "kind_fact"
    )
    meta = data.get("meta") or {}
    cards = []
    for index, item in enumerate(gallery):
        asset = item.get("asset")
        if not asset:
            continue
        kind = item.get("kind") or "cover"
        if kind == "character":
            caption = (
                item.get("native")
                if lang == "ja"
                else (item.get("name") or item.get("native") or t(lang, "character"))
            )
            parts = []
            role = ROLE_NAMES.get(lang, ROLE_NAMES["en"]).get(
                item.get("role") or "", ""
            )
            if role:
                parts.append(role)
            if item.get("va"):
                parts.append(f"{t(lang, 'cv')}: {item['va']}")
            if item.get("age"):
                parts.append(f"{t(lang, 'age')}: {item['age']}")
            birthday = _format_birthday(item.get("birthday"), lang)
            if birthday:
                parts.append(f"{t(lang, 'birthday')}: {birthday}")
            gender = GENDER_NAMES.get(lang, GENDER_NAMES["en"]).get(
                str(item.get("gender") or "").lower()
            ) or item.get("gender")
            if gender:
                parts.append(f"{t(lang, 'gender')}: {gender}")
            if item.get("blood_type"):
                parts.append(f"{t(lang, 'blood_type')}: {item['blood_type']}")
            if item.get("favourites"):
                parts.append(
                    f"{t(lang, 'favourites')}: {_format_int(item['favourites'], lang)}"
                )
            info = " · ".join(parts)
            kind_label = t(lang, "character")
        elif kind == "banner":
            caption = f"{work_title} · {t(lang, 'banner')}"
            info = " · ".join(
                part
                for part in (t(lang, work_kind), str(meta.get("year") or ""))
                if part
            )
            kind_label = t(lang, "banner")
        else:
            caption = work_title or t(lang, "cover_art")
            info = " · ".join(
                part
                for part in (t(lang, work_kind), str(meta.get("year") or ""))
                if part
            )
            kind_label = t(lang, "cover_art")
        loading = "eager" if index == 0 else "lazy"
        priority = ' fetchpriority="high"' if index == 0 else ""
        cards.append(
            f'<button type="button" class="shot" data-shot="{esc(asset)}" '
            f'data-caption="{esc(caption)}" data-kind="{esc(kind_label)}" '
            f'data-meta="{esc(info)}" data-note="{esc(t(lang, "no_spoilers"))}" '
            f'aria-label="{esc(caption)}"><img src="{esc(asset)}" alt="{esc(caption)}" '
            f'loading="{loading}" decoding="async"{priority}><span>{esc(caption)}</span></button>'
        )
    if len(cards) < 2:
        return ""
    return _section(
        number,
        t(lang, "gallery"),
        t(lang, "gallery_lead"),
        f'<div class="gallery">{"".join(cards)}</div>',
        "gallery",
    )


def _render_swatches(lang: str) -> str:
    return "".join(
        f'<button class="swatch" type="button" style="--sw:{color}" data-set-accent="{key}" '
        f'aria-label="{esc(ACCENT_NAMES[key].get(lang, ""))}" '
        f'aria-pressed="{"true" if key == "shu" else "false"}"></button>'
        for key, color in ACCENTS
    )


def _render_controls(lang: str) -> str:
    return (
        f'<div class="controls">'
        f'<button class="icon-btn" type="button" data-density-toggle '
        f'aria-label="{esc(t(lang, "density"))}" aria-pressed="false">'
        f'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" aria-hidden="true">'
        f'<path d="M4 7h16M4 12h11M4 17h7"/></svg></button>'
        f'<div class="accent-wrap"><button class="icon-btn" type="button" data-accent-toggle '
        f'aria-label="{esc(t(lang, "accent"))}" aria-expanded="false">'
        f'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<circle cx="12" cy="12" r="9"/><circle cx="8" cy="10" r="1" fill="currentColor"/>'
        f'<circle cx="12" cy="8" r="1" fill="currentColor"/>'
        f'<circle cx="16" cy="10" r="1" fill="currentColor"/></svg></button>'
        f'<div class="swatches">{_render_swatches(lang)}</div></div>'
        f'<button class="icon-btn" type="button" data-theme-toggle '
        f'aria-label="{esc(t(lang, "theme"))}" aria-pressed="false">'
        f'<span class="i-sun"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">'
        f'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
        f'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg></span>'
        f'<span class="i-moon"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true"><path d="M21 12.8A8 8 0 1 1 11.2 3a6 6 0 0 0 9.8 9.8Z"/></svg></span>'
        f"</button></div>"
    )


def _render_mobile_nav(lang: str, links: list[tuple[str, str]]) -> str:
    items = "".join(f'<a href="#{anchor}">{esc(label)}</a>' for anchor, label in links)
    languages = "".join(
        f'<a href="{PAGE_FILE[code]}" hreflang="{code}" lang="{code}">{esc(LANG_TITLE[code])}</a>'
        for code in LANGS
        if code != lang
    )
    return (
        f'<nav class="mobile-nav" data-mobile-nav aria-label="{esc(t(lang, "menu"))}">'
        f"{items}{languages}</nav>"
    )


def render_page(data: dict, lang: str, options: dict | None = None) -> str:
    lang = lang if lang in LANGS else "ru"
    options = normalize_options(options or data.get("options"))
    enabled = set(options["sections"])
    titles = data.get("title") or {}
    title = (
        titles.get(lang)
        or titles.get("native")
        or titles.get("english")
        or data.get("query", "")
    )
    native = titles.get("native") or ""
    romaji = titles.get("romaji") or ""
    kind = data.get("kind") or "fact"
    seal = SEAL.get(kind, "和")
    meta = data.get("meta") or {}
    summary = (data.get("summary") or {}).get(lang) or ""
    cover = data.get("cover_asset")
    banner = data.get("banner_asset")
    description = _shorten(summary, 200) or title

    if lang == "ja" and native:
        heading = native
        sub = f'<span class="romaji">{esc(romaji)}</span>' if romaji else ""
    else:
        heading = title
        parts = []
        if native and native != title:
            parts.append(f'<span class="native">{esc(native)}</span>')
        if romaji and romaji != title:
            parts.append(f'<span class="romaji">{esc(romaji)}</span>')
        sub = " · ".join(parts)

    kind_key = {"anime": "kind_anime", "manga": "kind_manga"}.get(kind, "kind_fact")
    cover_html = (
        f'<img src="{esc(cover)}" alt="{esc(t(lang, "cover_alt"))}">' if cover else ""
    )
    cover_class = "cover-frame" if cover else "cover-frame no-img"
    placeholder = "" if cover else esc(seal)
    fig_meta = " · ".join(
        part for part in (t(lang, kind_key), str(meta.get("year") or "")) if part
    )
    hero_style = f" style=\"--banner:url('{esc(banner)}')\"" if banner else ""

    sections = []
    number = 1
    about = _render_about(data, lang, number) if "about" in enabled else ""
    if about:
        sections.append(about)
        number += 1
    for key, renderer in (
        ("characters", _render_characters),
        ("staff", _render_staff),
        ("gallery", _render_gallery),
        ("recommendations", _render_recommendations),
        ("relations", _render_relations),
        ("facts", _render_notes),
        ("trailer", _render_trailer),
        ("links", _render_links),
    ):
        if key not in enabled:
            continue
        block = renderer(data, lang, number)
        if block:
            sections.append(block)
            number += 1
    body_sections = "".join(sections)

    mobile_links = []
    if about:
        mobile_links.append(("about", t(lang, "nav_overview")))
    if "characters" in enabled and data.get("characters"):
        mobile_links.append(("characters", t(lang, "nav_characters")))
    if "staff" in enabled and data.get("staff"):
        mobile_links.append(("staff", t(lang, "nav_staff")))
    if "gallery" in enabled and len(data.get("gallery") or []) >= 2:
        mobile_links.append(("gallery", t(lang, "gallery")))
    if "recommendations" in enabled and data.get("recommendations"):
        mobile_links.append(("recommendations", t(lang, "recommendations")))
    if "relations" in enabled and data.get("relations"):
        mobile_links.append(("related", t(lang, "related")))
    if "facts" in enabled and (data.get("notes") or {}).get(lang):
        mobile_links.append(("notes", t(lang, "nav_notes")))
    if "trailer" in enabled and _safe_url(meta.get("trailer") or ""):
        mobile_links.append(("trailer", t(lang, "trailer")))
    if "links" in enabled and data.get("links"):
        mobile_links.append(("links", t(lang, "nav_links")))
    desktop_keys = {"about", "characters", "staff", "gallery", "notes", "links"}
    nav_links = [link for link in mobile_links if link[0] in desktop_keys]
    nav_html = "".join(
        f'<a href="#{anchor}">{esc(label)}</a>' for anchor, label in nav_links
    )
    lang_html = "".join(
        f'<a href="{PAGE_FILE[code]}" hreflang="{code}" lang="{code}" '
        f'title="{esc(LANG_TITLE[code])}"{' aria-current="true"' if code == lang else ""}>'
        f"{LANG_LABEL[code]}</a>"
        for code in LANGS
    )

    generated = str(data.get("generated") or "")[:10]
    sources = (
        ['<a href="https://anilist.co" target="_blank" rel="noreferrer">AniList</a>']
        if kind != "fact"
        else []
    )
    for code in LANGS:
        wiki = (data.get("wiki") or {}).get(code)
        if wiki and _safe_url(wiki.get("url")):
            sources.append(
                f'<a href="{esc(_safe_url(wiki["url"]))}" target="_blank" rel="noreferrer">'
                f"Wikipedia · {LANG_LABEL[code]}</a>"
            )
    sources_html = "".join(sources)
    machine_note = (
        f"<p>{esc(t(lang, 'machine'))}</p>"
        if "machine" in (data.get("summary_source") or {}).values()
        else ""
    )
    lightbox = ""
    person_dialog = ""
    if ("characters" in enabled and data.get("characters")) or (
        "staff" in enabled and data.get("staff")
    ):
        person_dialog = (
            f'<dialog id="person" class="person-dialog"><div class="person-box">'
            f'<button type="button" class="person-close" aria-label="{esc(t(lang, "close"))}">×</button>'
            f'<div class="person-media"><img alt=""></div>'
            f'<div class="person-info"><span class="person-kind"></span>'
            f'<h3 class="person-name"></h3><p class="person-native"></p>'
            f'<p class="person-role"></p><dl class="person-facts"></dl>'
            f'<p class="person-appearances"></p><p class="person-note"></p>'
            f"</div></div></dialog>"
        )
    if "gallery" in enabled and len(data.get("gallery") or []) >= 2:
        lightbox = (
            f'<dialog id="lightbox" class="lightbox"><div class="lightbox-box">'
            f'<button type="button" class="lightbox-close" '
            f'aria-label="{esc(t(lang, "close"))}">×</button>'
            f'<div class="lightbox-media"><img alt=""></div>'
            f'<div class="lightbox-info"><span class="lightbox-kind"></span>'
            f'<h3 class="lightbox-title"></h3><p class="lightbox-meta"></p>'
            f'<p class="lightbox-note"></p></div></div></dialog>'
        )

    return f"""<!doctype html>
<html lang="{lang}" data-layout="{options["layout"]}" data-motion="{"on" if options["motion"] else "off"}" data-default-theme="{options["theme"]}" data-default-accent="{options["accent"]}" data-default-density="{options["density"]}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · {esc(t(lang, kind_key))}</title>
<meta name="description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:locale" content="{lang}">
{f'<meta property="og:image" content="{esc(cover)}">' if cover else ""}
{THEME_BOOT}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600&family=Noto+Sans+JP:wght@300;400;500;700&family=Noto+Serif+JP:wght@400;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="style.css">
</head>
<body>
<header class="top"><div class="wrap top-inner">
<button class="icon-btn menu-btn" type="button" data-menu-toggle aria-label="{esc(t(lang, "menu"))}" aria-expanded="false">
<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button>
<a class="brand" href="{PAGE_FILE[lang]}"><span class="seal">{esc(seal)}</span>
<span class="name">{esc(title)}</span></a>
<nav class="nav">{nav_html}</nav>
<div class="langs">{lang_html}</div>
{_render_controls(lang)}
</div>{_render_mobile_nav(lang, nav_links)}</header>
<main class="wrap">
<section class="hero"{hero_style}>
<span class="hero-wash" aria-hidden="true"></span>
<div class="hero-text">
<span class="eyebrow">{esc(t(lang, kind_key))}</span>
<h1>{esc(heading)}</h1>
{f'<p class="jp-line">{sub}</p>' if sub else ""}
{_render_chips(data, lang)}
{_render_genres(data, lang)}
{_render_audio_buttons(data, lang)}
</div>
<figure class="cover"><div class="{cover_class}">{cover_html}{placeholder}</div>
<span class="seal-big" aria-hidden="true">{esc(seal)}</span>
{f'<span class="vertical" aria-hidden="true">{esc(native)}</span>' if native and lang != "ja" else ""}
<figcaption>{esc(fig_meta)}</figcaption>
</figure>
</section>
{_render_stats(data, lang)}
{body_sections}
</main>
<footer><div class="wrap">
<div class="foot-grid">
<div class="foot-brand"><span class="seal">{esc(seal)}</span><div>
<h4>{esc(title)}</h4><p>{esc(t(lang, "footer_note"))}</p></div></div>
<div class="src"><h5>{esc(t(lang, "sources"))}</h5>{sources_html}</div>
<div class="foot-meta"><h5>{esc(t(lang, "generated"))}</h5>
<p>{esc(generated)}</p>{machine_note}<p>{esc(t(lang, "made_with"))}</p></div>
</div>
<div class="foot-bottom"><span>{esc(t(lang, "language"))}: {esc(LANG_TITLE[lang])}</span>
<span>{esc(t(lang, "voice"))}: Japanese TTS</span></div>
</div></footer>
{person_dialog}
{lightbox}
<audio id="player" preload="none"></audio>
<script src="app.js"></script>
</body>
</html>
"""


def _image_ext(blob: bytes) -> str:
    if blob.startswith(b"\x89PNG"):
        return "png"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return "webp"
    if blob.startswith(b"GIF8"):
        return "gif"
    return "jpg"


def _fetch_image(url: str) -> bytes | None:
    if not _image_url_ok(url):
        return None
    try:
        return cached_image(url)
    except Exception:
        return None


def _write_audio(target: Path, name: str, text: str) -> str | None:
    text = _shorten(text, 260)
    if not text:
        return None
    try:
        blob = tts_audio(text, "ja")
    except Exception:
        return None
    if len(blob) < 500:
        return None
    path = target / "audio" / f"{name}.mp3"
    path.write_bytes(blob)
    return f"audio/{name}.mp3"


def build_site(
    data: dict, target: Path, audio: bool = True, options: dict | None = None
) -> dict:
    """Render the three pages, copy images and synthesize Japanese voice-over."""
    options = normalize_options(options or data.get("options"))
    data["options"] = options
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    (target / "assets").mkdir(exist_ok=True)
    (target / "audio").mkdir(exist_ok=True)

    cover_url = data.get("cover") or ""
    characters = (data.get("characters") or [])[: options["characters"]]
    data["characters"] = characters
    staff = data.setdefault("staff", [])
    recommendations = data.setdefault("recommendations", [])
    relations = data.setdefault("relations", [])
    jobs: list[tuple[str, int, str]] = []
    if _image_url_ok(cover_url):
        jobs.append(("cover", -1, cover_url))
    banner_url = data.get("banner") or ""
    if _image_url_ok(banner_url):
        jobs.append(("banner", -1, banner_url))
    for index, char in enumerate(characters):
        if _image_url_ok(char.get("image") or ""):
            jobs.append(("char", index, char["image"]))
    for index, person in enumerate(staff[:6]):
        if _image_url_ok(person.get("image") or ""):
            jobs.append(("staff", index, person["image"]))
    for index, rec in enumerate(recommendations[:6]):
        if _image_url_ok(rec.get("image") or ""):
            jobs.append(("rec", index, rec["image"]))
    for index, rel in enumerate(relations[:8]):
        if _image_url_ok(rel.get("image") or ""):
            jobs.append(("rel", index, rel["image"]))
    blobs = parallel_map(lambda job: _fetch_image(job[2]), jobs, workers=8)
    for (group, index, _url), blob in zip(jobs, blobs):
        if not blob:
            continue
        ext = _image_ext(blob)
        name = {
            "cover": "cover",
            "banner": "banner",
            "char": f"char-{index:02d}",
            "staff": f"staff-{index:02d}",
            "rec": f"rec-{index:02d}",
            "rel": f"rel-{index:02d}",
        }[group]
        rel_path = f"assets/{name}.{ext}"
        (target / rel_path).write_bytes(blob)
        if group == "cover":
            data["cover_asset"] = rel_path
        elif group == "banner":
            data["banner_asset"] = rel_path
        elif group == "char" and index < len(characters):
            characters[index]["asset"] = rel_path
        elif group == "staff" and index < len(staff):
            staff[index]["asset"] = rel_path
        elif group == "rec" and index < len(recommendations):
            recommendations[index]["asset"] = rel_path
        elif group == "rel" and index < len(relations):
            relations[index]["asset"] = rel_path

    gallery = []
    if data.get("cover_asset"):
        gallery.append({"kind": "cover", "asset": data["cover_asset"]})
    if data.get("banner_asset"):
        gallery.append({"kind": "banner", "asset": data["banner_asset"]})
    for char in characters:
        if not char.get("asset"):
            continue
        gallery.append(
            {
                "kind": "character",
                "asset": char["asset"],
                "name": char.get("name") or char.get("native") or "",
                "native": char.get("native") or "",
                "role": char.get("role") or "",
                "va": char.get("va") or "",
                "age": char.get("age") or "",
                "birthday": char.get("birthday"),
                "gender": char.get("gender") or "",
                "blood_type": char.get("blood_type") or "",
                "favourites": char.get("favourites") or 0,
            }
        )
    data["gallery"] = gallery

    if audio:
        if data.get("audio_title"):
            data["audio_title_file"] = _write_audio(
                target, "title", data["audio_title"]
            )
        if data.get("audio_intro"):
            data["audio_intro_file"] = _write_audio(
                target, "intro", data["audio_intro"]
            )

    for lang in LANGS:
        (target / PAGE_FILE[lang]).write_text(
            render_page(data, lang, options), encoding="utf-8"
        )
    (target / "style.css").write_text(CSS, encoding="utf-8")
    (target / "app.js").write_text(JS, encoding="utf-8")

    manifest = {
        "slug": data.get("slug"),
        "kind": data.get("kind"),
        "query": data.get("query"),
        "title": data.get("title"),
        "generated": data.get("generated"),
        "languages": list(LANGS),
        "pages": dict(PAGE_FILE),
        "sources": ["AniList"] if data.get("kind") != "fact" else [],
        "wiki": data.get("wiki") or {},
        "audio": bool(data.get("audio_title_file") or data.get("audio_intro_file")),
        "characters": len(characters),
        "staff": len(staff),
        "recommendations": len(recommendations),
        "gallery": len(gallery),
        "sections": options["sections"],
        "options": options,
    }
    (target / "site.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    files = sorted(path.name for path in target.rglob("*") if path.is_file())
    manifest["files"] = files
    return manifest


def site_root() -> Path:
    root = data_dir() / "sites"
    root.mkdir(parents=True, exist_ok=True)
    return root


def site_file(slug: str, relative: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{1,80}", slug or ""):
        raise ValueError("Некорректная тема сайта.")
    root = (site_root() / slug).resolve()
    candidate = relative.strip("/") or "index.html"
    target = (root / candidate).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Файл находится вне сайта.")
    if not target.is_file():
        raise FileNotFoundError("Файл не найден.")
    return target


def zip_folder(folder: Path, archive: Path) -> Path:
    folder = Path(folder)
    archive = Path(archive)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(folder).as_posix())
    return archive


def site_zip(slug: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{1,80}", slug or ""):
        raise ValueError("Некорректная тема сайта.")
    folder = site_root() / slug
    if not (folder / "index.html").is_file():
        raise FileNotFoundError("Сайт ещё не собран.")
    return zip_folder(folder, site_root() / f"{slug}.zip")


def read_manifest(slug: str) -> dict:
    try:
        path = site_file(slug, "site.json")
    except (ValueError, FileNotFoundError):
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def list_sites(limit: int = 6) -> list[dict]:
    """Recent generated sites, newest first, for the studio dashboard."""
    items = []
    try:
        candidates = list(site_root().iterdir())
    except OSError:
        return []
    for path in candidates:
        if not path.is_dir() or not (path / "site.json").is_file():
            continue
        manifest = read_manifest(path.name)
        if manifest:
            manifest["slug"] = path.name
            items.append(manifest)
    items.sort(key=lambda item: str(item.get("generated") or ""), reverse=True)
    return items[:limit]


def generate(
    query: str,
    kind: str = "auto",
    out_dir: str | Path | None = None,
    audio: bool = True,
    use_cache: bool = True,
    options: dict | None = None,
) -> dict:
    """Collect data, build the site and return a small manifest."""
    query = normalize_query(query)
    if not query:
        raise ApiError("Укажите тему: название аниме, манги или факт о Японии.")
    options = normalize_options(options)
    data = collect(query, kind, options["characters"])
    data["options"] = options
    if out_dir:
        target = Path(out_dir).expanduser()
        if target.exists() and any(target.iterdir()):
            raise ApiError(f"Папка {target} уже не пуста — выберите другую.")
    elif use_cache:
        target = site_root() / data["slug"]
        for name in ("assets", "audio"):
            shutil.rmtree(target / name, ignore_errors=True)
    else:
        target = Path.cwd() / data["slug"]
        if target.exists() and any(target.iterdir()):
            raise ApiError(
                f"Папка {target} уже не пуста — выберите другую через --out."
            )
    target.mkdir(parents=True, exist_ok=True)
    manifest = build_site(
        data, target, audio=audio and options["audio"], options=options
    )
    manifest["dir"] = str(target)
    return manifest
