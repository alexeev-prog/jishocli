"""Shared helpers: disk cache, TTL memo, cached romaji, parallel mapping, text utils."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path


def data_dir() -> Path:
    """Respect ``JISHOCLI_HOME`` so tests and portable installs stay isolated."""
    override = os.environ.get("JISHOCLI_HOME")
    return Path(override) if override else Path.home() / ".jishocli"


def cache_dir(name: str) -> Path:
    path = data_dir() / "cache" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


class TTLMemo:
    """Small thread-safe in-memory memo with a time-to-live.

    Unlike ``functools.lru_cache`` it expires values, so a flaky service that
    returned an empty list once does not poison the process for hours.
    """

    def __init__(self, ttl: float = 600.0, maxsize: int = 512):
        self.ttl = ttl
        self.maxsize = maxsize
        self._items: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            hit = self._items.get(key)
        if not hit:
            return None
        stamp, value = hit
        if time.time() - stamp > self.ttl:
            with self._lock:
                self._items.pop(key, None)
            return None
        return value

    def put(self, key: str, value) -> None:
        with self._lock:
            if len(self._items) >= self.maxsize:
                oldest = min(self._items, key=lambda k: self._items[k][0])
                self._items.pop(oldest, None)
            self._items[key] = (time.time(), value)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


class DiskCache:
    """JSON cache on disk with per-entry TTL and atomic writes.

    Keeps remote metadata (dictionary entries, chapter lists, search results)
    available offline and removes repeated up-to-10-second API round-trips.
    """

    def __init__(self, name: str, ttl: float = 86400.0):
        self.dir = cache_dir(name)
        self.ttl = ttl

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.dir / f"{digest}.json"

    def get(self, key: str):
        path = self._path(key)
        try:
            if time.time() - path.stat().st_mtime > self.ttl:
                return None
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return payload.get("value")

    def put(self, key: str, value) -> None:
        path = self._path(key)
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(
                json.dumps({"key": key, "value": value}, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(path)
        except OSError:
            pass

    def purge(self) -> int:
        removed = 0
        for item in self.dir.glob("*.json"):
            try:
                item.unlink()
                removed += 1
            except OSError:
                pass
        return removed


@lru_cache(maxsize=8192)
def _romaji_cached(text: str) -> str:
    from .romaji import reading_romaji

    return reading_romaji(text)


def cached_romaji(text: str) -> str:
    """Romanize readings without repeating the table walk on every render."""
    return _romaji_cached(text or "")


def parallel_map(func, items, workers: int = 6) -> list:
    """Map with a bounded pool preserving order; failures are returned as None."""
    items = list(items)
    if not items:
        return []
    if len(items) == 1:
        try:
            return [func(items[0])]
        except Exception:
            return [None]
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        futures = [pool.submit(func, item) for item in items]
        out = []
        for future in futures:
            try:
                out.append(future.result())
            except Exception:
                out.append(None)
        return out


def is_kanji(char: str) -> bool:
    return len(char) == 1 and (
        "\u4e00" <= char <= "\u9fff" or "\u3400" <= char <= "\u4dbf"
    )


def kanji_in(text: str) -> list[str]:
    seen: list[str] = []
    for char in text or "":
        if is_kanji(char) and char not in seen:
            seen.append(char)
    return seen


def is_kana(char: str) -> bool:
    return len(char) == 1 and (
        "\u3041" <= char <= "\u3096" or "\u30a1" <= char <= "\u30fa"
    )


def shorten(text: str, width: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


def normalize_query(text: str) -> str:
    """Trim, collapse spaces and drop stray zero-width characters."""
    return " ".join(str(text or "").replace("\u200b", "").split())


def human_bytes(size: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size} Б"


def dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total
