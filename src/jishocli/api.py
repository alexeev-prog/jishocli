"""HTTP engine and API clients: Jisho, MyMemory, AniList/Tenrai/Jikan, Wikipedia, KanjiVG."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from functools import lru_cache
from hashlib import sha256
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import ProxyHandler, Request, build_opener, urlopen

from .util import DiskCache, TTLMemo, data_dir, parallel_map

LOGGER = logging.getLogger("jishocli.api")
UA = {"User-Agent": "jishocli/0.9", "Accept": "application/json"}

# Remote metadata caches: they cut repeated round-trips to Jisho, MangaDex,
# Wikipedia and the translation service to a single file read.
_DICT_CACHE = DiskCache("dictionary", ttl=30 * 86400)
_MANGA_CACHE = DiskCache("mangadex", ttl=6 * 3600)
_WIKI_CACHE = DiskCache("wikipedia", ttl=3 * 86400)
_TRANSLATE_CACHE = DiskCache("translate", ttl=30 * 86400)
_MEMO = TTLMemo(ttl=900, maxsize=1024)


class ApiError(RuntimeError):
    pass


_opener = None
_proxy_url: str | None = None


def configure_proxy(proxy: str | None = None) -> None:
    """Explicit proxy wins; otherwise HTTP(S)_PROXY env vars are respected."""
    global _opener, _proxy_url
    _proxy_url = (
        proxy
        or os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
    )
    if _proxy_url:
        _opener = build_opener(ProxyHandler({"http": _proxy_url, "https": _proxy_url}))
    else:
        _opener = None


def proxy_status() -> str:
    return (
        _proxy_url
        or os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or "не используется"
    )


def _open(request: Request, timeout: float):
    """Try the configured proxy first; on network failure fall back to direct.

    This fixes setups where a local proxy (e.g. privoxy on 8118) cannot
    reach a host but the direct connection works — and vice versa.
    """
    attempts = []
    if _opener is not None:
        attempts.append(("proxy", _opener.open))
    attempts.append(("direct", urlopen))
    last: Exception | None = None
    for label, open_ in attempts:
        try:
            return open_(request, timeout=timeout)
        except HTTPError:
            raise  # status errors are handled by the caller, not a network issue
        except Exception as exc:
            LOGGER.warning("%s connection failed: %s", label, exc)
            last = exc
    raise last if last else ApiError("нет доступного соединения")


def _friendly(exc: Exception | str) -> str:
    detail = str(exc)
    low = detail.lower()
    if "handshake" in low or "ssl" in low or "certificate" in low:
        return (
            "TLS/SSL-соединение не установлено; проверьте сеть, прокси или сертификаты"
        )
    if "timed out" in low or "timeout" in low:
        return "сервис не ответил вовремя"
    if "name or service not known" in low or "nodename" in low or "getaddrinfo" in low:
        return "DNS не разрешил имя сервиса; проверьте сеть"
    if "refused" in low:
        return "соединение отклонено (прокси или сервис не запущен)"
    return detail


def _request(
    url: str, payload: dict | None = None, timeout: float = 8, attempts: int = 2
) -> dict:
    data = None
    headers = dict(UA)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    last: Exception | None = None
    for attempt in range(attempts):
        request = Request(url, data=data, headers=headers)
        try:
            with _open(request, timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 429:
                last = ApiError(
                    "превышен лимит запросов сервиса (429); подождите минуту"
                )
            else:
                try:
                    payload = json.loads(exc.read().decode("utf-8", "replace"))
                    if isinstance(payload, dict) and "errors" in payload:
                        return payload  # GraphQL errors are useful to the caller
                except Exception:
                    pass
                last = ApiError(f"сервис вернул HTTP {exc.code}")
        except ApiError:
            raise
        except Exception as exc:
            last = exc
        if attempt + 1 < attempts:
            time.sleep(0.3 * (attempt + 1))
    hint = (
        f" Прокси: {proxy_status()}."
        if _proxy_url
        else " Можно задать --proxy URL или HTTPS_PROXY."
    )
    raise ApiError(
        f"Сервис временно недоступен: {_friendly(last or 'неизвестная ошибка')}.{hint} Попробуйте ещё раз позже."
    ) from last


def _get(url: str, timeout: float = 8) -> dict:
    return _request(url, timeout=timeout)


def _get_text(url: str, timeout: float = 10) -> str:
    request = Request(url, headers={"User-Agent": UA["User-Agent"]})
    try:
        with _open(request, timeout) as response:
            return response.read().decode("utf-8")
    except Exception as exc:
        raise ApiError(
            f"Не удалось загрузить {url.split('/')[2]}: {_friendly(exc)}"
        ) from exc


def cached_image(url: str, max_age_days: int = 30) -> bytes:
    """Disk cache for manga page images (proxy-friendly, offline re-read)."""
    cache = data_dir() / "cache" / "manga"
    path = cache / (sha256(url.encode("utf-8")).hexdigest() + ".jpg")
    if path.exists() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        return path.read_bytes()
    data = fetch_bytes(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return data


def cached_image_path(url: str, max_age_days: int = 30) -> Path | None:
    """Return the cached file for a page image without touching the network."""
    path = (
        data_dir()
        / "cache"
        / "manga"
        / (sha256(url.encode("utf-8")).hexdigest() + ".jpg")
    )
    if path.exists() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        return path
    return None


def prefetch_images(urls: list[str], workers: int = 4) -> int:
    """Warm the manga page cache in the background; returns the count fetched."""

    def grab(url: str) -> bool:
        try:
            cached_image(url)
            return True
        except ApiError:
            return False

    return sum(1 for ok in parallel_map(grab, urls, workers) if ok)


def _tts_split(text: str, limit: int = 170) -> list[str]:
    parts, current = [], ""
    for piece in text.replace("\n", " ").split(" "):
        candidate = f"{current} {piece}".strip()
        if len(candidate) > limit and current:
            parts.append(current)
            current = piece
        else:
            current = candidate
    if current:
        parts.append(current)
    result = []
    for part in parts:
        while len(part) > limit:  # CJK text has no spaces
            result.append(part[:limit])
            part = part[limit:]
        if part:
            result.append(part)
    return result or [text]


def _tts_chunk(text: str, lang: str, cache: Path, slow: bool = False) -> bytes:
    speed = "0.5" if slow else "1"
    key = sha256(f"v3:{lang}:{speed}:{text}".encode()).hexdigest()
    path = cache / f"{key}.mp3"
    if path.exists() and path.stat().st_size > 500:
        return path.read_bytes()
    variants = (
        {"ie": "UTF-8", "client": "tw-ob", "tl": lang, "q": text, "ttsspeed": speed},
        {
            "ie": "UTF-8",
            "client": "tw-ob",
            "tl": lang,
            "q": text,
            "ttsspeed": speed,
            "textlen": str(len(text)),
        },
        {
            "ie": "UTF-8",
            "client": "translate-web",
            "tl": lang,
            "q": text,
            "ttsspeed": speed,
        },
    )
    last: Exception | None = None
    for params in variants:
        url = "https://translate.google.com/translate_tts?" + urlencode(params)
        request = Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://translate.google.com/",
                "Accept-Language": "ja,en;q=0.8",
            },
        )
        try:
            with _open(request, 12) as response:
                data = response.read()
        except Exception as exc:
            last = exc
            continue
        if len(data) > 500 and (data.startswith((b"\xff", b"ID3"))):
            path.write_bytes(data)
            return data
    if last:
        raise ApiError(f"Озвучка недоступна: {_friendly(last)}") from last
    raise ApiError("Сервис озвучки вернул пустой или неверный ответ.")


def tts_audio(text: str, lang: str = "ja", slow: bool = False) -> bytes:
    """Consistent Japanese TTS with a disk cache, provider retries and chunking.

    ``slow`` asks the provider for a genuinely slower recording instead of
    stretching audio in the browser, which keeps the pitch natural.
    """
    text = " ".join(text.split())
    if not text:
        raise ApiError("Введите текст для озвучки.")
    cache = Path.home() / ".jishocli" / "tts"
    cache.mkdir(parents=True, exist_ok=True)
    return b"".join(_tts_chunk(chunk, lang, cache, slow) for chunk in _tts_split(text))


def is_allowed_image_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    allowed = (
        "anilist.co",
        "mangadex.network",
        "mangadex.org",
        "wikimedia.org",
        "jsdelivr.net",
        "githubusercontent.com",
    )
    return any(host == d or host.endswith("." + d) for d in allowed)


def ocr_local(image_path: str, languages: str = "jpn+eng") -> str:
    """Optional local OCR via the tesseract binary; the web UI uses Tesseract.js."""
    import shutil
    import subprocess
    from pathlib import Path

    binary = shutil.which("tesseract")
    if not binary:
        raise ApiError(
            "Локальный tesseract не установлен. Используйте веб-режим (jishocli web → /ocr) "
            "или установите tesseract-ocr с языками jpn и eng."
        )
    path = Path(image_path)
    if not path.is_file():
        raise ApiError(f"Файл не найден: {image_path}")
    try:
        result = subprocess.run(
            [
                binary,
                str(path),
                "stdout",
                "-l",
                languages,
                "--psm",
                "6",
                "--dpi",
                "300",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise ApiError(f"OCR не удался: {exc}") from exc
    return result.stdout.strip()


def fetch_bytes(url: str, timeout: float = 20) -> bytes:
    request = Request(url, headers={"User-Agent": UA["User-Agent"]})
    try:
        with _open(request, timeout) as response:
            return response.read()
    except Exception as exc:
        raise ApiError(
            f"Не удалось скачать {url.split('/')[2]}: {_friendly(exc)}"
        ) from exc


def download_file(url: str, path) -> int:
    """Download binary content (cover image, manga page) with proxy fallback."""
    from pathlib import Path

    data = fetch_bytes(url)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(data)


def search_jisho(query: str) -> list[dict]:
    key = f"jisho:{query.strip().lower()}"
    cached = _MEMO.get(key)
    if cached is not None:
        return cached
    data = _get(f"https://jisho.org/api/v1/search/words?keyword={quote(query)}")
    rows = data.get("data", [])
    _MEMO.put(key, rows)
    return rows


def jisho_many(queries: list[str], workers: int = 6) -> dict[str, list[dict]]:
    """Look several words up in parallel and keep the input order."""

    def lookup(query: str):
        try:
            return query, search_jisho(query)
        except ApiError:
            return query, []

    results = parallel_map(lookup, list(dict.fromkeys(queries)), workers)
    return {query: rows for query, rows in (item for item in results if item)}


@lru_cache(maxsize=512)
def kanji_info(character: str) -> dict:
    key = f"kanji-info:{character}"
    cached = _DICT_CACHE.get(key)
    if isinstance(cached, dict):
        return cached
    data = _get(f"https://kanjiapi.dev/v1/kanji/{quote(character)}")
    _DICT_CACHE.put(key, data)
    return data


@lru_cache(maxsize=512)
def kanji_strokes(character: str) -> str:
    """Stroke-order SVG from KanjiVG (CC BY-SA 3.0, Ulrich Apel)."""
    return _get_text(
        f"https://raw.githubusercontent.com/KanjiVG/kanjivg/master/kanji/{ord(character):05x}.svg"
    )


def kanji_batch(characters: list[str], workers: int = 6) -> list[dict]:
    """Fetch kanji metadata for several characters at once, skipping failures."""
    unique = [c for c in dict.fromkeys(characters) if c]
    rows = parallel_map(lambda c: (c, kanji_info(c)), unique, workers)
    out = []
    for item in rows:
        if not item:
            continue
        char, info = item
        if isinstance(info, dict) and info.get("kanji"):
            out.append(
                {
                    "character": char,
                    "meanings": info.get("meanings", []),
                    "on": info.get("on_readings", []),
                    "kun": info.get("kun_readings", []),
                    "jlpt": info.get("jlpt"),
                    "strokes": info.get("stroke_count"),
                    "grade": info.get("grade"),
                }
            )
    return out


def kanji_words(character: str, limit: int = 8) -> list[dict]:
    """Words containing a kanji, ordered by Jisho relevance."""
    rows = search_jisho(f"#{character}")
    out = []
    for row in rows[:limit]:
        jp = (row.get("japanese") or [{}])[0]
        senses = row.get("senses") or [{}]
        out.append(
            {
                "word": jp.get("word") or jp.get("reading", ""),
                "reading": jp.get("reading", ""),
                "meaning": "; ".join(senses[0].get("english_definitions", []))[:120],
                "common": bool(row.get("is_common")),
                "jlpt": next(iter(row.get("jlpt") or []), ""),
            }
        )
    return out


def detect_language(text: str) -> str:
    if any("\u3040" <= c <= "\u30ff" or "\u3400" <= c <= "\u9fff" for c in text):
        return "ja"
    if any("а" <= c.lower() <= "я" or c.lower() == "ё" for c in text):
        return "ru"
    return "en"


MAX_TRANSLATE_BYTES = 480
MAX_TRANSLATE_CHARS = 20000


def _translate_chunks(text: str, limit: int = MAX_TRANSLATE_BYTES) -> list[str]:
    """Split long text on sentence boundaries so each piece fits the provider.

    MyMemory accepts roughly 500 bytes per request. Sentences are packed
    greedily; a single oversized sentence is cut by characters without
    breaking UTF-8.
    """
    pieces = re.findall(r"[^。．.!?！？\n]+[。．.!?！？]?", text) or [text]
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        candidate = current + piece
        if len(candidate.encode("utf-8")) <= limit:
            current = candidate
            continue
        if current.strip():
            chunks.append(current)
        current = piece
        while len(current.encode("utf-8")) > limit:
            cut = len(current)
            while cut > 1 and len(current[:cut].encode("utf-8")) > limit:
                cut -= 1
            chunks.append(current[:cut])
            current = current[cut:]
    if current.strip():
        chunks.append(current)
    return [chunk for chunk in chunks if chunk.strip()] or [text]


@lru_cache(maxsize=256)
def translate(text: str, source: str, target: str) -> str:
    if source == "auto":
        source = detect_language(text)
    if source == target:
        return text
    if not text.strip():
        raise ApiError("Введите текст для перевода.")
    if len(text) > MAX_TRANSLATE_CHARS:
        raise ApiError(f"Слишком длинный текст: до {MAX_TRANSLATE_CHARS} символов.")
    if len(text.encode("utf-8")) > 500:
        parts = _translate_chunks(text)
        if len(parts) > 1:
            translated = [translate(part, source, target) for part in parts]
            return " ".join(part.strip() for part in translated if part.strip())
        text = parts[0]
    data = _get(
        "https://api.mymemory.translated.net/get?"
        + urlencode(
            {
                "q": text,
                "langpair": f"{source}|{target}",
            }
        )
    )
    if str(data.get("responseStatus")) != "200":
        raise ApiError(
            f"Перевод недоступен: {data.get('responseDetails') or 'ошибка сервиса'}"
        )
    result = data.get("responseData", {}).get("translatedText")
    if not isinstance(result, str) or not result.strip():
        raise ApiError("Сервис вернул пустой перевод.")
    return unescape(result)


# --- anime / manga: provider chain AniList -> Tenrai -> Jikan ---------------


def _media_anilist(
    query: str,
    kind: str,
    limit: int,
    genre: str | None = None,
    year: int | None = None,
    status: str | None = None,
    sort: str | None = None,
) -> list[dict]:
    args = ["search:$s", "type:$t", "isAdult:false"]
    variables: dict = {"s": query, "t": kind.upper(), "n": limit}
    decl = ["$s:String", "$t:MediaType", "$n:Int"]
    if genre:
        args.append("genre_in:$g")
        decl.append("$g:[String]")
        variables["g"] = [genre]
    if year:
        args.append("startDate_greater:$y")
        decl.append("$y:FuzzyDateInput")
        variables["y"] = {"year": int(year) - 1, "month": 12, "day": 31}
    if status and status.upper() in {
        "FINISHED",
        "RELEASING",
        "NOT_YET_RELEASED",
        "CANCELLED",
        "HIATUS",
    }:
        args.append("status:$st")
        decl.append("$st:MediaStatus")
        variables["st"] = status.upper()
    if sort and sort.upper() in {
        "SCORE_DESC",
        "POPULARITY_DESC",
        "START_DATE_DESC",
        "TITLE_ROMAJI",
    }:
        args.append("sort:$so")
        decl.append("$so:[MediaSort]")
        variables["so"] = [sort.upper()]
    gql = f"""
    query({",".join(decl)}) {{
      Page(perPage:$n) {{
        media({",".join(args)}) {{
          id
          title {{ romaji english native }}
          format status averageScore episodes chapters volumes
          genres description(asHtml:false) siteUrl
          coverImage {{ large }}
          startDate {{ year }}
          season seasonYear popularity favourites duration source
          studios(isMain:true) {{ nodes {{ name }} }}
          externalLinks {{ url site type language }}
          trailer {{ id site }}
        }}
      }}
    }}
    """
    data = _request(
        "https://graphql.anilist.co", payload={"query": gql, "variables": variables}
    )
    if data.get("errors"):
        raise ApiError("AniList: " + data["errors"][0].get("message", "ошибка запроса"))
    return [
        _anilist_row(m) for m in data.get("data", {}).get("Page", {}).get("media", [])
    ]


def _anilist_row(m: dict) -> dict:
    title = m.get("title", {})
    score = m.get("averageScore")
    return {
        "anilist_id": m.get("id"),
        "title": title.get("english") or title.get("romaji") or "—",
        "title_romaji": title.get("romaji") or "",
        "title_english": title.get("english") or "",
        "title_japanese": title.get("native") or "",
        "type": m.get("format"),
        "status": m.get("status"),
        "score": round(score / 10, 1) if score else None,
        "episodes": m.get("episodes"),
        "chapters": m.get("chapters"),
        "volumes": m.get("volumes"),
        "genres": [{"name": g} for g in m.get("genres", [])],
        "synopsis": re.sub(r"<[^>]+>", "", m.get("description") or ""),
        "url": m.get("siteUrl") or "",
        "image": (m.get("coverImage") or {}).get("extraLarge")
        or (m.get("coverImage") or {}).get("large"),
        "year": (m.get("startDate") or {}).get("year") or m.get("seasonYear"),
        "season": m.get("season"),
        "popularity": m.get("popularity"),
        "favourites": m.get("favourites"),
        "duration": m.get("duration"),
        "source": m.get("source"),
        "studios": [s["name"] for s in (m.get("studios") or {}).get("nodes", [])],
        "links": [
            {"site": l.get("site"), "url": l.get("url"), "type": l.get("type")}
            for l in m.get("externalLinks", [])
            if l.get("url")
        ],
        "trailer": (f"https://www.youtube.com/watch?v={m['trailer']['id']}")
        if (m.get("trailer") or {}).get("site") == "youtube"
        and (m.get("trailer") or {}).get("id")
        else None,
        "trailer_embed": (
            f"https://www.youtube-nocookie.com/embed/{m['trailer']['id']}?rel=0"
        )
        if (m.get("trailer") or {}).get("site") == "youtube"
        and (m.get("trailer") or {}).get("id")
        else None,
    }


def _anilist_url(node: dict) -> str:
    kind = "manga" if node.get("type") == "MANGA" else "anime"
    return f"https://anilist.co/{kind}/{node.get('id')}"


def _anilist_card(node: dict) -> dict:
    titles = node.get("title") or {}
    score = node.get("averageScore")
    return {
        "id": node.get("id"),
        "format": node.get("format"),
        "type": node.get("type"),
        "title": titles.get("english")
        or titles.get("romaji")
        or titles.get("native")
        or "",
        "native": titles.get("native") or "",
        "image": (node.get("coverImage") or {}).get("extraLarge")
        or (node.get("coverImage") or {}).get("large"),
        "score": round(score / 10, 1) if score else None,
        "url": _anilist_url(node),
    }


def anilist_detail(media_id: int, kind: str) -> dict:
    gql = """
    query($id:Int,$t:MediaType) {
      Media(id:$id, type:$t) {
        id
        title { romaji english native }
        synonyms
        format status averageScore meanScore episodes chapters volumes duration
        genres description(asHtml:false) siteUrl
        coverImage { extraLarge large }
        bannerImage
        startDate { year month day }
        endDate { year month day }
        season seasonYear popularity favourites source countryOfOrigin
        studios(isMain:true) { nodes { name } }
        tags { name rank description }
        rankings { rank type context year season allTime }
        nextAiringEpisode { episode airingAt timeUntilAiring }
        externalLinks { url site type language }
        trailer { id site }
        relations { edges { relationType node {
          id type format averageScore coverImage { extraLarge large }
          title { romaji english native }
        } } }
        recommendations(perPage:6, sort:[RATING_DESC]) { nodes {
          mediaRecommendation {
            id type format averageScore coverImage { extraLarge large }
            title { romaji english native }
          }
        } }
      }
    }
    """
    data = _request(
        "https://graphql.anilist.co",
        payload={"query": gql, "variables": {"id": media_id, "t": kind.upper()}},
    )
    if data.get("errors") or not data.get("data", {}).get("Media"):
        raise ApiError("AniList: произведение не найдено")
    m = data["data"]["Media"]
    row = _anilist_row(m)
    row["banner"] = m.get("bannerImage")
    row["synonyms"] = [s for s in (m.get("synonyms") or []) if s][:8]
    row["mean_score"] = round(m["meanScore"] / 10, 1) if m.get("meanScore") else None
    tag_rows = [t for t in m.get("tags", []) if t.get("rank", 0) >= 40][:12]
    row["tags"] = [t["name"] for t in tag_rows]
    row["tag_details"] = [
        {
            "name": t.get("name", ""),
            "rank": t.get("rank", 0),
            "description": re.sub(r"<[^>]+>", "", t.get("description") or ""),
        }
        for t in tag_rows
    ]
    row["rankings"] = [
        {
            "rank": r.get("rank"),
            "type": r.get("type"),
            "context": r.get("context"),
            "year": r.get("year"),
            "season": r.get("season"),
            "all_time": r.get("allTime"),
        }
        for r in (m.get("rankings") or [])[:6]
    ]
    row["start_date"] = m.get("startDate")
    row["end_date"] = m.get("endDate")
    row["season"] = m.get("season")
    row["season_year"] = m.get("seasonYear")
    row["duration"] = m.get("duration")
    row["popularity"] = m.get("popularity")
    row["favourites"] = m.get("favourites")
    row["source"] = m.get("source")
    row["country"] = m.get("countryOfOrigin") or ""
    row["next_episode"] = m.get("nextAiringEpisode")
    relations = []
    for edge in (m.get("relations") or {}).get("edges", []):
        node = edge.get("node") or {}
        card = _anilist_card(node)
        card["relation"] = edge.get("relationType")
        relations.append(card)
    row["relations"] = relations[:8]
    recommendations = []
    for node in (m.get("recommendations") or {}).get("nodes", []):
        media = (node or {}).get("mediaRecommendation")
        if media:
            recommendations.append(_anilist_card(media))
    row["recommendations"] = recommendations[:6]
    return row


def anilist_cast(media_id: int, kind: str, limit: int = 12) -> dict:
    """Characters with their Japanese voice actors plus the main staff.

    Used by the site generator: a fan page needs faces and credits, not only
    the synopsis that ``anilist_detail`` already returns.
    """
    gql = """
    query($id:Int,$t:MediaType,$n:Int) {
      Media(id:$id, type:$t) {
        characters(page:1, perPage:$n, sort:[ROLE,RELEVANCE]) {
          edges {
            role
            node {
              id name { full native } image { large }
              description(asHtml:false) gender age
              dateOfBirth { year month day } bloodType favourites
              media(perPage:4, sort:POPULARITY_DESC) {
                nodes { id type title { romaji english native } }
              }
            }
            voiceActors(language:JAPANESE) { name { full native } image { large } }
          }
        }
        staff(page:1, perPage:$n, sort:[RELEVANCE]) {
          edges { role node {
            id name { full native } image { large }
            primaryOccupations gender age dateOfBirth { year month day }
            homeTown favourites
          } }
        }
      }
    }
    """
    data = _request(
        "https://graphql.anilist.co",
        payload={
            "query": gql,
            "variables": {
                "id": int(media_id),
                "t": kind.upper(),
                "n": min(max(limit, 1), 25),
            },
        },
    )
    if data.get("errors"):
        raise ApiError(
            "AniList: " + (data["errors"][0].get("message") or "ошибка запроса")
        )
    media = (data.get("data") or {}).get("Media") or {}
    characters = []
    for edge in (media.get("characters") or {}).get("edges") or []:
        node = edge.get("node") or {}
        names = node.get("name") or {}
        actors = [a for a in (edge.get("voiceActors") or []) if a]
        actor = (actors[0].get("name") or {}) if actors else {}
        appearances = []
        for item in (node.get("media") or {}).get("nodes") or []:
            item_titles = item.get("title") or {}
            title = (
                item_titles.get("english")
                or item_titles.get("romaji")
                or item_titles.get("native")
                or ""
            )
            if title:
                appearances.append(title)
        characters.append(
            {
                "id": node.get("id"),
                "name": names.get("full") or "",
                "native": names.get("native") or "",
                "image": (node.get("image") or {}).get("large"),
                "role": (edge.get("role") or "").lower(),
                "description": re.sub(r"<[^>]+>", "", node.get("description") or ""),
                "gender": node.get("gender") or "",
                "age": node.get("age") or "",
                "birthday": node.get("dateOfBirth") or None,
                "blood_type": node.get("bloodType") or "",
                "favourites": node.get("favourites") or 0,
                "appearances": appearances[:4],
                "va": actor.get("full") or "",
                "va_native": actor.get("native") or "",
            }
        )
    staff = []
    for edge in (media.get("staff") or {}).get("edges") or []:
        node = edge.get("node") or {}
        names = node.get("name") or {}
        staff.append(
            {
                "id": node.get("id"),
                "name": names.get("full") or "",
                "native": names.get("native") or "",
                "role": edge.get("role") or "",
                "image": (node.get("image") or {}).get("large"),
                "occupations": node.get("primaryOccupations") or [],
                "gender": node.get("gender") or "",
                "age": node.get("age") or "",
                "birthday": node.get("dateOfBirth") or None,
                "home_town": node.get("homeTown") or "",
                "favourites": node.get("favourites") or 0,
            }
        )
    return {"characters": characters, "staff": staff}


def _media_tenrai(query: str, kind: str, limit: int) -> list[dict]:
    params = urlencode({"q": query, "limit": min(limit, 25), "sfw": "true"})
    return _get(f"https://api.tenrai.org/{kind}?{params}").get("data", [])


def _media_jikan(query: str, kind: str, limit: int) -> list[dict]:
    params = urlencode({"q": query, "limit": min(limit, 25), "sfw": "true"})
    return _get(f"https://api.jikan.moe/v4/{kind}?{params}").get("data", [])


def _filter_media(
    rows: list[dict], genre: str | None, year: int | None, status: str | None
) -> list[dict]:
    out = []
    for row in rows:
        if genre and not any(
            g.get("name", "").lower() == genre.lower() for g in row.get("genres", [])
        ):
            continue
        if year and row.get("year") and int(row["year"]) < int(year):
            continue
        if status and status.lower() not in str(row.get("status", "")).lower():
            continue
        out.append(row)
    return out


def search_media(
    query: str,
    kind: str,
    limit: int,
    genre: str | None = None,
    year: int | None = None,
    status: str | None = None,
    sort: str | None = None,
) -> list[dict]:
    if kind not in {"anime", "manga"}:
        raise ApiError("Неизвестный тип каталога.")
    query = query.strip()
    limit = min(max(limit, 1), 25)
    errors = []
    providers = (
        ("AniList", lambda q, k, n: _media_anilist(q, k, n, genre, year, status, sort)),
        ("Tenrai", _media_tenrai),
        ("Jikan", _media_jikan),
    )
    for name, provider in providers:
        try:
            rows = provider(query, kind, limit)
            if name != "AniList":
                rows = _filter_media(rows, genre, year, status)
            LOGGER.info("media provider %s returned %d rows", name, len(rows))
            return rows
        except ApiError as exc:
            LOGGER.warning("media provider %s failed: %s", name, exc)
            errors.append(f"{name}: {exc}")
    raise ApiError("Каталоги аниме/манги недоступны.\n" + "\n".join(errors))


def search_topics(query: str, language: str, limit: int) -> list[dict]:
    if language not in {"ru", "en", "ja"}:
        raise ApiError("Для Wikipedia доступны ru, en и ja.")
    key = f"topics:{language}:{limit}:{query.strip().lower()}"
    cached = _WIKI_CACHE.get(key)
    if isinstance(cached, list):
        return cached
    params = urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query,
            "gsrlimit": min(limit, 20),
            "prop": "extracts|info",
            "exintro": 1,
            "explaintext": 1,
            "inprop": "url",
            "exsentences": 3,
        }
    )
    data = _get(f"https://{language}.wikipedia.org/w/api.php?{params}")
    if "error" in data:
        raise ApiError("Wikipedia: " + data["error"].get("info", "ошибка запроса"))
    rows = sorted(
        data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0)
    )
    _WIKI_CACHE.put(key, rows)
    return rows


def random_wiki(language: str = "ru") -> dict:
    """Random Wikipedia article intro — a 'learn something new' helper."""
    params = urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "random",
            "grnnamespace": 0,
            "grnlimit": 1,
            "prop": "extracts|info",
            "exintro": 1,
            "explaintext": 1,
            "inprop": "url",
            "exsentences": 4,
        }
    )
    data = _get(f"https://{language}.wikipedia.org/w/api.php?{params}")
    pages = data.get("query", {}).get("pages", {})
    if not pages:
        raise ApiError("Wikipedia: не удалось получить статью")
    page = next(iter(pages.values()))
    return {
        "title": page.get("title", ""),
        "extract": page.get("extract", ""),
        "url": page.get("fullurl", ""),
    }


def wiki_subject(query: str, language: str = "ru") -> dict:
    """Best-matching Wikipedia article with intro text, link and lead image.

    Unlike ``search_topics`` this keeps a longer intro and the page thumbnail,
    which the site generator needs for its hero image.
    """
    if language not in {"ru", "en", "ja"}:
        raise ApiError("Для Wikipedia доступны ru, en и ja.")
    key = f"subject:{language}:{query.strip().lower()}"
    cached = _WIKI_CACHE.get(key)
    if isinstance(cached, dict):
        return cached
    params = urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query,
            "gsrlimit": 1,
            "prop": "extracts|info|pageimages",
            "exintro": 1,
            "explaintext": 1,
            "exsentences": 12,
            "inprop": "url",
            "piprop": "thumbnail",
            "pithumbsize": 1280,
        }
    )
    data = _get(f"https://{language}.wikipedia.org/w/api.php?{params}")
    if "error" in data:
        raise ApiError("Wikipedia: " + data["error"].get("info", "ошибка запроса"))
    pages = sorted(
        (data.get("query") or {}).get("pages", {}).values(),
        key=lambda p: p.get("index", 0),
    )
    if not pages:
        raise ApiError("Wikipedia: статья не найдена.")
    page = pages[0]
    extract = (page.get("extract") or "").strip()
    if not extract:
        raise ApiError("Wikipedia: пустая статья.")
    row = {
        "title": page.get("title", ""),
        "extract": extract,
        "url": page.get("fullurl", ""),
        "language": language,
        "image": (page.get("thumbnail") or {}).get("source") or "",
    }
    _WIKI_CACHE.put(key, row)
    return row


def search_kanji(character: str) -> dict:
    data = _get(f"https://jisho.org/api/v1/search/words?keyword={quote(character)}")
    return {"character": character, "words": data.get("data", [])}


# --- MangaDex: legal scanlation reader --------------------------------------

_MD_RATINGS = [("contentRating[]", "safe"), ("contentRating[]", "suggestive")]


def mangadex_search(
    title: str, limit: int = 5, year: int | None = None, status: str | None = None
) -> list[dict]:
    key = f"search:{title.strip().lower()}:{limit}:{year}:{status}"
    cached = _MANGA_CACHE.get(key)
    if isinstance(cached, list) and cached:
        return cached
    params = [("limit", min(limit, 20))] + _MD_RATINGS
    if title:
        params.insert(0, ("title", title))
    else:
        params.append(("order[popularity]", "asc"))
    if year:
        params.append(("year", int(year)))
    if status and status.upper() in {"ONGOING", "COMPLETED", "HIATUS", "CANCELLED"}:
        params.append(("status[]", status.upper()))
    data = _get("https://api.mangadex.org/manga?" + urlencode(params))
    rows = []
    for m in data.get("data", []):
        attrs = m.get("attributes", {})
        titles = attrs.get("title", {})
        description = attrs.get("description") or {}
        rows.append(
            {
                "id": m["id"],
                "title": titles.get("en")
                or titles.get("ja-ro")
                or next(iter(titles.values()), "—"),
                "title_japanese": titles.get("ja") or "",
                "status": attrs.get("status"),
                "year": attrs.get("year"),
                "genres": [
                    g["attributes"]["name"]
                    for g in attrs.get("tags", [])
                    if "manga" in (g.get("attributes", {}).get("group") or "genre")
                ][:4],
                "description": description.get("en")
                or description.get("ru")
                or next(iter(description.values()), ""),
            }
        )
    if rows:
        _MANGA_CACHE.put(key, rows)
    return rows


def mangadex_manga(manga_id: str) -> dict:
    """Manga metadata by id — used by the reader header and bookmarks."""
    key = f"manga:{manga_id}"
    cached = _MANGA_CACHE.get(key)
    if isinstance(cached, dict) and cached:
        return cached
    data = _get(f"https://api.mangadex.org/manga/{manga_id}")
    attrs = (data.get("data") or {}).get("attributes", {})
    titles = attrs.get("title", {})
    description = attrs.get("description") or {}
    row = {
        "id": manga_id,
        "title": titles.get("en")
        or titles.get("ja-ro")
        or next(iter(titles.values()), "Манга"),
        "title_japanese": titles.get("ja") or "",
        "status": attrs.get("status"),
        "year": attrs.get("year"),
        "genres": [
            g["attributes"]["name"]
            for g in attrs.get("tags", [])
            if "genre" in (g.get("attributes", {}).get("group") or "")
        ][:6],
        "description": description.get("en")
        or description.get("ru")
        or next(iter(description.values()), ""),
    }
    if row["title"] != "Манга":
        _MANGA_CACHE.put(key, row)
    return row


def mangadex_languages(manga_id: str) -> list[str]:
    """Available translated languages for a manga, most common first."""
    key = f"langs:{manga_id}"
    cached = _MANGA_CACHE.get(key)
    if isinstance(cached, list):
        return cached
    params = [("limit", 500), ("order[chapter]", "asc")] + _MD_RATINGS
    data = _get(f"https://api.mangadex.org/manga/{manga_id}/feed?" + urlencode(params))
    counts: dict[str, int] = {}
    for c in data.get("data", []):
        lang = (c.get("attributes") or {}).get("translatedLanguage")
        if lang:
            counts[lang] = counts.get(lang, 0) + 1
    langs = sorted(counts, key=lambda k: (-counts[k], k))
    _MANGA_CACHE.put(key, langs)
    return langs


def search_books(query: str, limit: int = 8) -> list[dict]:
    key = f"books:{limit}:{query.strip().lower()}"
    cached = _WIKI_CACHE.get(key)
    if isinstance(cached, list):
        return cached
    params = urlencode(
        {
            "q": query,
            "limit": min(limit, 20),
            "fields": "key,title,author_name,first_publish_year,cover_i,ia,ebook_access,language",
        }
    )
    data = _get("https://openlibrary.org/search.json?" + params)
    rows = []
    for doc in data.get("docs", []):
        title = doc.get("title", "—")
        ia = (doc.get("ia") or [None])[0]
        rows.append(
            {
                "key": doc.get("key", ""),
                "title": title,
                "author": ", ".join((doc.get("author_name") or [])[:2]) or "—",
                "year": doc.get("first_publish_year"),
                "cover": doc.get("cover_i"),
                "ia": ia,
                "access": doc.get("ebook_access", ""),
                "language": (doc.get("language") or [])[:3],
            }
        )
    _WIKI_CACHE.put(key, rows)
    return rows


def mangadex_popular(limit: int = 8) -> list[dict]:
    return mangadex_search("", limit)


def mangadex_chapters(
    manga_id: str, language: str = "en", limit: int = 100
) -> list[dict]:
    key = f"chapters:{manga_id}:{language}:{limit}"
    cached = _MANGA_CACHE.get(key)
    if isinstance(cached, list) and cached:
        return cached
    params = [
        ("limit", min(limit, 500)),
        ("translatedLanguage[]", language),
        ("order[chapter]", "asc"),
    ] + _MD_RATINGS
    data = _get(f"https://api.mangadex.org/manga/{manga_id}/feed?" + urlencode(params))
    rows = []
    for c in data.get("data", []):
        a = c.get("attributes", {})
        if a.get("externalUrl") or a.get("isUnavailable"):
            continue  # official external chapters have no pages here
        rows.append(
            {
                "id": c["id"],
                "chapter": a.get("chapter") or "—",
                "volume": a.get("volume"),
                "title": a.get("title") or "",
                "pages": a.get("pages"),
                "language": a.get("translatedLanguage"),
                "published": (a.get("publishAt") or "")[:10],
            }
        )
    if rows:
        _MANGA_CACHE.put(key, rows)
    return rows


def mangadex_pages(chapter_id: str) -> dict:
    key = f"pages:{chapter_id}"
    cached = _MANGA_CACHE.get(key)
    if isinstance(cached, dict) and cached.get("urls"):
        return cached
    data = _get(f"https://api.mangadex.org/at-home/server/{chapter_id}")
    if data.get("result") != "ok":
        raise ApiError("MangaDex: страницы главы недоступны")
    chapter = data["chapter"]
    base = data["baseUrl"]
    result = {
        "urls": [f"{base}/data/{chapter['hash']}/{name}" for name in chapter["data"]],
        "count": len(chapter["data"]),
    }
    _MANGA_CACHE.put(key, result)
    return result


# --- learning from anime/manga or any Japanese text --------------------------


def learn_vocab(text: str, limit: int = 8) -> list[dict]:
    """Extract content words via Janome and look them up in Jisho."""
    from .language import analyze

    seen: set[str] = set()
    rows: list[dict] = []
    for token in analyze(text):
        base = token["base"]
        if token["pos"] not in {
            "существительное",
            "глагол",
            "прилагательное",
            "наречие",
        }:
            continue
        if (
            base in seen
            or len(base) < 2
            and not any("\u4e00" <= c <= "\u9fff" for c in base)
        ):
            continue
        seen.add(base)
        rows.append(
            {
                "word": token["word"],
                "base": base,
                "reading": token["reading"],
                "romaji": token["romaji"],
                "pos": token["pos"],
                "meaning": "",
            }
        )
        if len(rows) >= limit:
            break
    if not rows:
        return []
    found = jisho_many([entry["base"] for entry in rows])
    for entry in rows:
        matches = found.get(entry["base"]) or []
        if matches:
            senses = matches[0].get("senses") or []
            entry["meaning"] = (
                "; ".join(senses[0].get("english_definitions", [])) if senses else ""
            )
    return rows


def translate_to_english(text: str, source: str) -> str | None:
    if source.lower() in {"en", "eng", "english", "ja", "jpn", "japanese"}:
        return text
    try:
        return translate(text, source, "en")
    except ApiError:
        return None


def translate_to_russian(text: str, source: str = "en") -> str | None:
    if not text:
        return None
    if source.lower() in {"ru", "rus", "russian"}:
        return text
    try:
        return translate(text, source, "ru")
    except ApiError:
        return None
