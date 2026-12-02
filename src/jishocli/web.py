"""Modern standard-library web UI: dictionary, courses, OCR, reader and study."""

from __future__ import annotations

import base64
import gzip
import html
import json
import logging
import mimetypes
import random
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import conversation as convo_engine
from . import exam as exam_engine
from . import kana, pronunciation, sitegen
from . import quiz as quiz_engine
from .api import (
    ApiError,
    anilist_detail,
    cached_image,
    detect_language,
    fetch_bytes,
    is_allowed_image_url,
    kanji_info,
    kanji_strokes,
    learn_vocab,
    mangadex_chapters,
    mangadex_languages,
    mangadex_manga,
    mangadex_pages,
    mangadex_search,
    search_books,
    search_jisho,
    search_media,
    search_topics,
    translate,
    tts_audio,
)
from .course import (
    COURSES,
    complete,
    course_by_id,
    course_progress,
    get_lesson,
    lesson_neighbors,
)
from .quiz import daily_word
from .renderer import save_svg
from .romaji import phrase_romaji, reading_romaji
from .storage import Store
from .tips import TIPS

LOGGER = logging.getLogger("jishocli.web")

ICONS = {
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "close": '<path d="M18 6 6 18M6 6l12 12"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "volume": '<path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/>',
    "moon": '<path d="M21 12.8A8 8 0 1 1 11.2 3a6 6 0 0 0 9.8 9.8Z"/>',
    "palette": '<circle cx="12" cy="12" r="9"/><circle cx="8" cy="10" r="1"/><circle cx="12" cy="8" r="1"/><circle cx="16" cy="10" r="1"/>',
    "book": '<path d="M4 5a2 2 0 0 1 2-2h13v18H6a2 2 0 0 1-2-2V5Z"/><path d="M8 3v18"/>',
    "cards": '<rect x="3" y="6" width="14" height="14" rx="2"/><path d="M7 6V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2"/>',
    "quiz": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.8 2.1c-.8.5-1.3 1-1.3 1.9"/><path d="M12 17h.01"/>',
    "pen": '<path d="m4 20 4.5-1 10-10a2 2 0 0 0-3-3l-10 10L4 20Z"/><path d="m14 6 3 3"/>',
    "ocr": '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 12h10M9 9v6M15 9v6"/>',
    "tv": '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="m8 3 4 3 4-3"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/>',
    "reader": '<path d="M12 6c-3-2-6-2-9-1v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1Z"/><path d="M12 6v14"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "star": '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1L3.2 9.5l6.1-.9L12 3Z"/>',
    "download": '<path d="M12 3v12m0 0 4-4m-4 4-4-4M4 19h16"/>',
    "bookmark": '<path d="M6 3h12v18l-6-4-6 4V3Z"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h5"/>',
    "check": '<path d="m5 12 4 4L19 6"/>',
    "left": '<path d="m15 18-6-6 6-6"/>',
    "right": '<path d="m9 18 6-6-6-6"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
    "language": '<path d="M3 5h11M8 3v2c0 5-2 8-5 10M6 9c2 4 5 6 9 7M13 20l4-10 4 10M15 16h4"/>',
    "sparkle": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l3 3M15 15l3 3M18 6l-3 3M9 15l-3 3"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "shuffle": '<path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>',
    "chat": '<path d="M21 12a8 8 0 0 1-8 8H7l-4 3V12a8 8 0 0 1 8-8h2a8 8 0 0 1 8 8Z"/>',
    "headphones": '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="2" y="14" width="4" height="6" rx="2"/><rect x="18" y="14" width="4" height="6" rx="2"/>',
    "heart": '<path d="M20.8 8.6c0 4.2-8.8 9.6-8.8 9.6S3.2 12.8 3.2 8.6a4.6 4.6 0 0 1 8.8-1.8 4.6 4.6 0 0 1 8.8 1.8Z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1A1.7 1.7 0 0 0 9 19.4a1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
}


def icon(name: str, size: int = 16) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true">{ICONS.get(name, ICONS["info"])}</svg>'
    )


CSS = """
:root{color-scheme:light;--accent:#c0392b;--accent-2:#b98a2f;
--accent-soft:color-mix(in srgb,var(--accent) 12%,transparent);
--ink:#22201d;--muted:#7a7165;--line:#e8e2d7;--paper:#f6f3ec;--panel:#fffdf8;
--field:#fffdf8;--soft:#efe9de;--shadow:0 8px 30px rgba(60,45,25,.07);--radius:16px;
--font-ui:system-ui,-apple-system,"Segoe UI",sans-serif;
--font-jp:Georgia,"Noto Serif JP",serif;--font-size:15px;--field-scale:1;
--maxw:1160px;--density:1}
:root.dark{color-scheme:dark;--ink:#e8e8e8;--muted:#9d9d9d;--line:#333;
--paper:#141414;--panel:#1d1d1d;--field:#242424;--soft:#2a2a2a;--shadow:0 8px 30px rgba(0,0,0,.35)}
:root[data-theme="sepia"]{color-scheme:light;--paper:#f2e7cf;--panel:#fbf4e3;--field:#fffaf0;
--soft:#e6d8b8;--line:#d6c39a;--ink:#3b3123;--muted:#7d6b4f;--accent:#9c3b22;--accent-2:#7d6517;
--shadow:0 8px 30px rgba(90,70,30,.12)}
:root[data-theme="ocean"]{color-scheme:light;--paper:#eaf1f7;--panel:#f8fbfe;--field:#fff;
--soft:#dbe7f1;--line:#c6d6e4;--ink:#182430;--muted:#5d7285;--accent:#2b6cb0;--accent-2:#0f8b8d;
--shadow:0 8px 30px rgba(20,50,80,.1)}
:root[data-theme="sakura"]{color-scheme:light;--paper:#fdf1f3;--panel:#fff9fa;--field:#fff;
--soft:#f7e3e8;--line:#eed2d9;--ink:#3a2228;--muted:#8a6970;--accent:#c2557a;--accent-2:#8a5a9b;
--shadow:0 8px 30px rgba(120,50,70,.1)}
:root[data-theme="night"]{color-scheme:dark;--paper:#141414;--panel:#1d1d1d;--field:#242424;
--soft:#2a2a2a;--line:#333;--ink:#e8e8e8;--muted:#9d9d9d;--accent:#e05a4f;--accent-2:#d6a84a;
--shadow:0 8px 30px rgba(0,0,0,.35)}
:root[data-theme="contrast"]{color-scheme:dark;--paper:#0b0b0b;--panel:#121212;--field:#000;
--soft:#1b1b1b;--line:#6b6b6b;--ink:#fff;--muted:#cccccc;--accent:#ffcc00;--accent-2:#00e5ff;
--shadow:0 8px 30px rgba(0,0,0,.6)}
:root[data-theme="forest"]{color-scheme:light;--paper:#eef4e8;--panel:#f8fbf4;--field:#fff;
--soft:#dfe9d5;--line:#c9d8bd;--ink:#1f2a1d;--muted:#5f7157;--accent:#3f6b3a;--accent-2:#8a6d2f;
--shadow:0 8px 30px rgba(30,60,25,.1)}
:root[data-theme="lavender"]{color-scheme:light;--paper:#f2eefc;--panel:#faf7ff;--field:#fff;
--soft:#e6ddf7;--line:#d5c8ee;--ink:#241d33;--muted:#6c5f86;--accent:#6b4bb0;--accent-2:#b05a8a;
--shadow:0 8px 30px rgba(70,40,120,.12)}
:root[data-theme="midnight"]{color-scheme:dark;--paper:#0f172a;--panel:#16203a;--field:#1d2942;
--soft:#22304d;--line:#2f3f60;--ink:#e6edf7;--muted:#9fb0c9;--accent:#60a5fa;--accent-2:#f0b45a;
--shadow:0 8px 30px rgba(0,10,30,.5)}
:root[data-theme="coffee"]{color-scheme:dark;--paper:#1b1410;--panel:#241a14;--field:#2c211a;
--soft:#33261d;--line:#43342a;--ink:#f1e5d8;--muted:#bda78f;--accent:#c98a4b;--accent-2:#8fae7a;
--shadow:0 8px 30px rgba(0,0,0,.45)}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:84px}
body{margin:0;min-height:100vh;display:flex;flex-direction:column;background:var(--paper);color:var(--ink);
font-family:var(--font-ui);font-size:var(--font-size);line-height:1.7;-webkit-font-smoothing:antialiased}
main{flex:1}a{color:var(--accent);text-decoration:none;transition:color .15s}a:hover{color:var(--accent);text-decoration:underline}
.wrap{width:min(var(--maxw),100% - 48px);margin-inline:auto}
.site-header{position:sticky;top:0;z-index:40;background:color-mix(in srgb,var(--panel) 88%,transparent);
backdrop-filter:blur(14px);border-bottom:1px solid var(--line)}
.header-inner{display:flex;align-items:center;gap:14px;padding:12px 0;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:9px;color:var(--ink);flex:0 0 auto}
.hanko{width:34px;height:34px;display:grid;place-items:center;border-radius:11px;background:var(--accent);
color:#fff;font:19px/1 Georgia,"Noto Serif JP",serif;box-shadow:0 4px 12px var(--accent-soft)}
.brand h1{margin:0;font:600 19px/1.1 Georgia,serif}.brand small{display:block;font:9px/1.5 system-ui;letter-spacing:.28em;color:var(--muted)}
.head-search{display:flex;gap:6px;flex:1 1 220px;max-width:330px}
.head-search input{width:100%;padding:8px 12px;border-radius:10px;font-size:13px}
.controls{display:flex;align-items:center;gap:7px;margin-left:auto}
.btn-icon,.burger{width:34px;height:34px;display:grid;place-items:center;border:1px solid var(--line);
border-radius:10px;background:var(--field);color:var(--ink);cursor:pointer;padding:0;transition:.15s}
.btn-icon:hover,.burger:hover{border-color:var(--accent);color:var(--accent);transform:translateY(-1px)}
.theme-toggle{display:flex;align-items:center;gap:6px;border:1px solid var(--line);background:var(--field);
color:var(--ink);padding:6px 9px;border-radius:10px;cursor:pointer;font-size:11px}
.theme-toggle input{position:absolute;opacity:0;width:1px;height:1px}
.switch{width:24px;height:14px;border-radius:99px;background:var(--muted);position:relative;transition:.2s}
.switch:after{content:"";position:absolute;top:2px;left:2px;width:10px;height:10px;border-radius:50%;background:var(--panel);transition:.2s}
.theme-toggle input:checked+.switch{background:var(--accent)}
.theme-toggle input:checked+.switch:after{left:12px}
.palette-wrap{position:relative}
.palette{display:none;position:absolute;right:0;top:40px;gap:7px;padding:9px;background:var(--panel);
border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);z-index:60}
.palette.open{display:flex;animation:fadeUp .18s ease both}
.palette button{width:22px;height:22px;border-radius:50%;border:2px solid var(--line);padding:0;cursor:pointer;transition:transform .15s}
.palette button:hover{transform:scale(1.2);color:#fff;font-weight:bold}
.btn:active{transform:translateY(0) scale(.98)}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,
summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.nav{display:flex;gap:2px;flex-wrap:wrap}
.navgroup{position:relative}.navgroup>summary{list-style:none;cursor:pointer;padding:6px 10px;color:var(--muted);
font-size:13px;border-radius:9px;white-space:nowrap}.navgroup>summary::-webkit-details-marker{display:none}
.navgroup>summary:hover,.navgroup.here>summary{color:var(--accent);background:var(--accent-soft)}
.navgroup .dropdown{display:none;position:absolute;top:34px;left:0;min-width:180px;flex-direction:column;
background:var(--panel);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);padding:6px;z-index:60}
.navgroup:hover .dropdown,.navgroup[open] .dropdown{display:flex;animation:fadeUp .16s ease both}
.navgroup .dropdown a{display:flex;gap:8px;align-items:center;padding:7px 9px;border-radius:8px;color:var(--muted);font-size:13px}
.navgroup .dropdown a:hover,.navgroup .dropdown a.active{background:var(--soft);color:var(--accent);text-decoration:none}
.overlay{position:fixed;inset:0;background:rgba(0,0,0,.45);opacity:0;visibility:hidden;
transition:opacity .22s,visibility .22s;z-index:90}
.overlay.open{opacity:1;visibility:visible}
.drawer{position:fixed;top:0;right:0;bottom:0;width:min(400px,92vw);background:var(--panel);
border-left:1px solid var(--line);transform:translateX(102%);visibility:hidden;
transition:transform .24s cubic-bezier(.4,0,.2,1),visibility .24s;z-index:100;
overflow-y:auto;overscroll-behavior:contain;box-shadow:-12px 0 40px rgba(0,0,0,.15)}
.drawer.open{transform:translateX(0);visibility:visible}
body.drawer-lock{overflow:hidden}
.drawer-head{position:sticky;top:0;background:var(--panel);display:flex;align-items:center;
justify-content:space-between;padding:16px 18px;border-bottom:1px solid var(--line);z-index:2}
.drawer-section{border-bottom:1px solid var(--line)}
.drawer-group{display:flex;align-items:center;justify-content:space-between;width:100%;padding:14px 18px;
border:0;background:transparent;color:var(--ink);font:16px Georgia,serif;cursor:pointer;text-align:left}
.drawer-group:hover{color:var(--accent)}
.drawer-group .chev{transition:transform .2s;color:var(--muted)}
.drawer-group[aria-expanded="true"] .chev{transform:rotate(90deg)}
.drawer-items{display:none;padding:2px 10px 12px}
.drawer-items.open{display:block;animation:fadeUp .18s ease both}
.drawer-items a{display:flex;align-items:center;gap:11px;padding:9px 12px;border-radius:9px;
color:var(--muted);font-size:14px}
.drawer-items a:hover,.drawer-items a.active{background:var(--soft);color:var(--accent);text-decoration:none}
.drawer-foot{padding:16px 18px;color:var(--muted);font-size:12px}
main{padding:0 0 80px}
.hero{position:relative;overflow:hidden;padding:66px 0 42px;text-align:center}
.hero:before{content:"";position:absolute;width:420px;height:420px;border-radius:50%;
background:radial-gradient(circle,var(--accent-soft),transparent 68%);top:-180px;left:50%;transform:translateX(-50%)}
.hero .kanji-bg{position:absolute;font:220px/1 Georgia,serif;color:var(--accent);opacity:.05;top:-40px;right:6%;
will-change:transform}
.hero-glow{position:absolute;width:min(560px,92vw);height:min(560px,92vw);border-radius:50%;top:-220px;left:50%;
background:radial-gradient(circle,var(--accent-soft),transparent 66%);transform:translate(-50%,0);
pointer-events:none;will-change:transform}
.hero h1{position:relative;font:400 clamp(40px,7vw,70px)/1.08 Georgia,serif;margin:0 0 14px;letter-spacing:-.03em}
.hero p{position:relative;color:var(--muted);max-width:60ch;margin:0 auto 24px}
.lead{max-width:780px;margin:0 auto 34px;text-align:center}
.lead h2{font:400 clamp(30px,5vw,50px)/1.12 Georgia,serif;margin:0 0 10px}
.lead p{color:var(--muted);max-width:64ch;margin:0 auto 18px}
.actions{display:flex;gap:9px;justify-content:center;flex-wrap:wrap}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:7px;border:1px solid var(--ink);
background:var(--ink);color:var(--paper);padding:10px 17px;border-radius:11px;font:inherit;cursor:pointer;
transition:transform .16s,background .16s,border-color .16s}
.btn:hover{background:linear-gradient(135deg,var(--accent),var(--accent-2));border-color:var(--accent);
color:#fff;text-decoration:none;transform:translateY(-2px)}
.btn.ghost{background:transparent;color:var(--ink);border-color:var(--line)}
.btn.ghost:hover{border-color:var(--accent);color:var(--accent);background:transparent}
.btn.sm{padding:7px 12px;font-size:13px;border-radius:9px}
h2.section{font:400 26px/1.2 Georgia,serif;margin:44px 0 18px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));
gap:calc(16px * var(--density))}
.card{display:block;background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);
padding:calc(20px * var(--density));
color:var(--ink);box-shadow:var(--shadow);transition:transform .18s,border-color .18s,box-shadow .18s;
animation:fadeUp .35s ease both}
.card:hover{transform:translateY(-4px);border-color:var(--accent);box-shadow:0 14px 34px var(--accent-soft);text-decoration:none}
.card .ico{color:var(--accent);margin-bottom:10px}
.card h3{margin:0 0 5px;font:20px/1.3 Georgia,serif}.card p{margin:0;color:var(--muted);font-size:14px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);
padding:calc(22px * var(--density));box-shadow:var(--shadow)}
.daily{max-width:720px;margin:0 auto 40px;text-align:center;border-left:4px solid var(--accent)}
.daily .jp{font-size:34px}
.result{max-width:860px;margin:0 auto;padding:calc(20px * var(--density)) 0;border-bottom:1px solid var(--line);animation:fadeUp .25s ease both}
.result h3{margin:0 0 4px;font-size:22px}
.jp{font-family:var(--font-jp)}.roma{color:var(--accent);font-style:italic}.muted{color:var(--muted)}
.tag{font-size:11px;color:var(--muted);letter-spacing:.08em;text-transform:uppercase}
form.search{display:flex;gap:8px;max-width:680px;margin:0 auto;flex-wrap:wrap}
input,select,textarea{font:inherit;border:1px solid var(--line);background:var(--field);color:var(--ink);
padding:calc(10px * var(--field-scale)) calc(13px * var(--field-scale));border-radius:11px;outline:none;
transition:border-color .15s,box-shadow .15s}
input:focus,select:focus,textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
form.search input{flex:1;min-width:140px}
.tabs{display:flex;gap:6px;justify-content:center;flex-wrap:wrap;margin:0 auto 22px}
.tabs a,.tabs button{padding:7px 13px;border-radius:99px;border:1px solid var(--line);color:var(--muted);font-size:13px;background:var(--panel)}
.tabs a.active,.tabs button.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.chips{display:flex;flex-wrap:wrap;gap:6px;justify-content:center;max-width:720px;margin:0 auto 14px}
.chips a,.chips button{display:inline-flex;align-items:center;gap:5px;padding:6px 10px;border:1px solid var(--line);
border-radius:9px;background:var(--panel);color:var(--ink);font-size:13px;cursor:pointer}
.chips a:hover,.chips a.active,.chips button:hover{border-color:var(--accent);color:var(--accent)}
.lesson{max-width:820px;margin:0 auto}
.lesson h2{font:400 clamp(30px,4.5vw,44px)/1.15 Georgia,serif;margin:8px 0 16px}
.lesson h3{font:19px Georgia,serif;margin:30px 0 8px;padding-bottom:7px;border-bottom:1px solid var(--line)}
.lesson p{max-width:76ch;white-space:pre-line}
.voice-line{display:inline}.speak{display:inline-grid;place-items:center;width:24px;height:24px;vertical-align:middle;
background:transparent;border:1px solid var(--line);color:var(--muted);border-radius:50%;cursor:pointer;margin-left:5px;transition:.15s}
.speak:hover{color:var(--accent);border-color:var(--accent);transform:scale(1.08)}
.speak.big{width:40px;height:40px;color:var(--accent);border-color:var(--accent)}
.trans-btn{display:inline-grid;place-items:center;padding:2px 7px;margin-left:4px;border:1px solid var(--line);
border-radius:7px;background:transparent;color:var(--muted);font-size:11px;cursor:pointer;transition:.15s}
.trans-btn:hover{border-color:var(--accent);color:var(--accent)}
practice{white-space:pre-line}
.practice{white-space:pre-line;background:var(--panel);border:1px solid var(--line);
border-left:4px solid var(--accent);border-radius:12px;padding:18px;margin:16px 0;box-shadow:var(--shadow)}
.progress{height:7px;background:var(--soft);border-radius:10px;overflow:hidden;margin:14px auto;max-width:460px}
.progress i{display:block;height:100%;background:var(--accent);border-radius:10px;transition:width .4s ease}
.kana-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px;margin:14px 0 28px}
.kana-cell{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:12px;text-align:center;
cursor:pointer;box-shadow:var(--shadow);transition:.16s;animation:fadeUp .3s ease both}
.kana-cell:hover{border-color:var(--accent);transform:translateY(-3px)}
.kana-cell .big{font-size:30px;font-family:Georgia,"Noto Serif JP",serif}
.kana-cell .sub{color:var(--muted);font-size:13px}.kana-cell .r{color:var(--accent);font-style:italic}
.quiz-q{max-width:780px;margin:0 auto 16px;background:var(--panel);border:1px solid var(--line);
border-radius:var(--radius);padding:18px;box-shadow:var(--shadow);animation:fadeUp .3s ease both}
.quiz-q .opts{display:grid;gap:8px;margin-top:11px}
.quiz-q label{display:flex;gap:10px;align-items:center;border:1px solid var(--line);border-radius:9px;
padding:8px 11px;cursor:pointer;background:var(--field);transition:.15s}
.quiz-q label:hover{border-color:var(--accent)}
.quiz-q label.ok{border-color:#3d8b57;background:rgba(61,139,87,.13)}
.quiz-q label.bad{border-color:var(--accent);background:var(--accent-soft)}
.quiz-q .explain{display:none;margin-top:10px;color:var(--muted)}
.quiz-q.done .explain{display:block}
.recall-row{display:flex;gap:8px;margin-top:10px}.recall-row input{flex:1}
.score{position:sticky;top:66px;z-index:20;max-width:780px;margin:0 auto 16px;text-align:center;
background:var(--panel);border:1px solid var(--line);border-radius:99px;padding:8px;box-shadow:var(--shadow)}
.draw-wrap{position:relative;width:min(420px,100%);aspect-ratio:1;margin:18px auto;background:var(--panel);
border:1px solid var(--line);border-radius:16px;overflow:hidden;box-shadow:var(--shadow)}
.draw-guide{position:absolute;inset:0;display:grid;place-items:center}
.draw-guide svg{width:88%;height:88%}.draw-guide svg path{stroke:var(--muted);fill:none}
.draw-guide svg text{fill:var(--muted)}
.draw-wrap canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:crosshair}
.draw-wrap.compare .draw-guide svg path{stroke:var(--accent);opacity:.85}
.draw-wrap.compare #user-canvas{opacity:.65}
.write-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;
max-width:1000px;margin:0 auto}
.draw-block{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px;
box-shadow:var(--shadow)}
.draw-block .draw-wrap{width:100%;margin:0;aspect-ratio:1;border-radius:10px}
.write-char-label{text-align:center;font:22px/1.2 var(--font-jp);margin-top:6px}
.write-char-result{text-align:center;font-size:12px;margin:2px 0 0}
.write-total{max-width:620px;margin:18px auto;text-align:center;background:var(--panel);
border:1px solid var(--line);border-radius:var(--radius);padding:16px;box-shadow:var(--shadow)}
.write-total .num{font:38px/1.2 Georgia,serif;color:var(--accent)}
@media(max-width:560px){.write-grid{grid-template-columns:repeat(auto-fit,minmax(118px,1fr))}}
.draw-score{max-width:430px;margin:14px auto;text-align:center;background:var(--panel);border:1px solid var(--line);
border-radius:var(--radius);padding:16px;box-shadow:var(--shadow)}
.draw-score .num{font:36px/1.2 Georgia,serif;color:var(--accent)}
.media-img{float:right;width:100px;border-radius:10px;margin:0 0 10px 16px;border:1px solid var(--line)}
.detail-cover{width:190px;border-radius:14px;border:1px solid var(--line);float:left;margin:0 22px 14px 0}
.meta{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:16px 0}
.meta div{background:var(--panel);border:1px solid var(--line);border-radius:11px;padding:10px 12px}
.meta b{display:block;font-size:11px;color:var(--muted);font-weight:500;text-transform:uppercase}
.trailer{width:100%;max-width:620px;aspect-ratio:16/9;border:0;border-radius:14px;margin:16px 0}
.reader-shell{max-width:1080px;margin:0 auto}.reader-top{display:flex;gap:8px;justify-content:center;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.reader-stage{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:16px;text-align:center}
.reader-stage img{max-width:100%;height:auto;border-radius:6px;background:#fff;transition:transform .2s;transform-origin:top center}
.reader-stage img.wide{max-width:none;width:100%}
.reader-stage img.invert{filter:invert(1) hue-rotate(180deg)}
.reader-bar{height:5px;background:var(--soft);border-radius:9px;overflow:hidden;margin:12px 0}
.reader-bar i{display:block;height:100%;background:var(--accent);transition:width .3s}
.reader-tools{margin:16px auto 0;max-width:860px}
.reader-head{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap;
margin:0 auto 14px;padding-bottom:10px;border-bottom:1px solid var(--line)}
.reader-title{font:20px/1.3 Georgia,serif;min-width:0;overflow-wrap:anywhere}
.chapter-nav{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.chapter-nav select,.reader-top select{max-width:170px;padding:7px 10px;font-size:13px;border-radius:9px}
.mode-row{display:flex;gap:4px;justify-content:center;margin:0 0 12px}
.mode-row a{padding:5px 12px;border:1px solid var(--line);border-radius:99px;font-size:12px;color:var(--muted);background:var(--panel)}
.mode-row a.active{background:var(--accent);border-color:var(--accent);color:#fff}
.reader-pair{display:flex;gap:10px;justify-content:center;align-items:flex-start;flex-wrap:nowrap}
.reader-pair figure{margin:0;flex:1 1 0;min-width:0}
.reader-pair img{max-width:100%;height:auto;border-radius:6px;background:#fff}
.reader-pair figcaption{margin-top:4px;font-size:12px}
@media(max-width:700px){.reader-pair{flex-wrap:wrap}.reader-pair figure{flex:1 1 100%}}
.chapter-list{max-width:820px;margin:0 auto;border:1px solid var(--line);border-radius:var(--radius);
background:var(--panel);overflow:hidden;box-shadow:var(--shadow)}
.chapter-row{display:flex;gap:12px;align-items:baseline;padding:10px 16px;border-bottom:1px solid var(--line);
color:var(--ink);font-size:14px}
.chapter-row:last-child{border-bottom:0}
.chapter-row:hover{background:var(--soft);text-decoration:none;color:var(--accent)}
.chapter-num{min-width:44px;color:var(--accent);font-weight:600}
.chapter-title{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.progress-card{display:flex;justify-content:space-between;gap:10px;align-items:center;padding:10px 14px;
border-bottom:1px solid var(--line);font-size:14px}
.progress-card:last-child{border-bottom:0}
.progress-card .bar{height:5px;background:var(--soft);border-radius:6px;overflow:hidden;margin-top:5px}
.progress-card .bar i{display:block;height:100%;background:var(--accent)}
.trans-form{flex-direction:column;align-items:stretch;max-width:760px}
.trans-form textarea{width:100%;min-height:86px;resize:vertical}
.trans-row{display:flex;gap:8px;justify-content:center;flex-wrap:wrap}
.trans-result{font:400 clamp(22px,3.4vw,34px)/1.35 Georgia,"Noto Serif JP",serif;margin:10px 0}
.word-grid{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.word-chip{display:flex;flex-direction:column;min-width:92px;padding:8px 11px;border:1px solid var(--line);
border-radius:10px;background:var(--field)}
.word-chip b{font:17px Georgia,"Noto Serif JP",serif}
.word-chip .roma{font-size:12px}.word-chip .muted{font-size:11px}
.history-list{max-width:820px;margin:0 auto}
.mora-row{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin:16px 0}
.mora{display:flex;flex-direction:column;align-items:center;min-width:54px;padding:8px 10px;border:1px solid var(--line);
border-radius:12px;background:var(--field);color:var(--ink);cursor:pointer;transition:.16s}
.mora:hover{border-color:var(--accent);transform:translateY(-2px)}
.mora b{font:24px/1.2 Georgia,"Noto Serif JP",serif}
.mora span{font-size:11px;color:var(--accent)}
.mora.pause{background:var(--accent-soft);border-style:dashed}
.mora.n{background:var(--soft)}
.mora.long{background:var(--soft);border-color:var(--accent)}
.mora-hints{max-width:60ch;margin:12px auto 0;color:var(--muted);font-size:14px;text-align:left}
.pair-row{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.pair-word{font-size:24px}
.pitch-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;max-width:900px;margin:0 auto}
.pitch-card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px;box-shadow:var(--shadow)}
.pitch-row{display:flex;align-items:flex-end;gap:6px;height:64px;margin:10px 0 4px}
.pitch-bar{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;height:100%}
.pitch-bar i{display:block;width:100%;border-radius:4px 4px 0 0;background:var(--accent)}
.pitch-bar.high i{height:100%;opacity:.95}.pitch-bar.low i{height:38%;opacity:.4}
.pitch-bar b{font-weight:400;font-size:12px;color:var(--muted);margin-top:4px}
@media(max-width:560px){.pair-row{grid-template-columns:1fr}}
.bars{display:flex;align-items:flex-end;gap:5px;height:110px;margin:12px 0 8px}
.bar-day{flex:1;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;height:100%;gap:4px}
.bar-day i{display:block;width:100%;min-height:4px;background:var(--accent);border-radius:5px 5px 0 0;opacity:.85}
.bar-day span{font-size:10px;color:var(--muted)}
.flash-card .menu-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:6px 0}
.flash-answer{margin:10px 0}
.flash-answer[open] summary{display:none}
.ocr-drop{border:2px dashed var(--line);border-radius:var(--radius);padding:36px 18px;text-align:center;
background:var(--panel);cursor:pointer;transition:.18s}
.ocr-drop:hover,.ocr-drop.drag{border-color:var(--accent);background:var(--accent-soft)}
.ocr-preview{max-width:100%;max-height:360px;border-radius:12px;border:1px solid var(--line);display:block;margin:14px auto}
.ocr-text{white-space:pre-wrap;background:var(--field);border:1px solid var(--line);border-radius:12px;
padding:14px;max-height:280px;overflow:auto;font:15px/1.8 Georgia,"Noto Serif JP",serif}
.bookmarks{margin:0 auto 28px;max-width:860px}
.bookmark{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid var(--line);font-size:14px}
#trans-panel{position:fixed;right:22px;bottom:22px;width:min(420px,calc(100vw - 44px));max-width:420px;
max-height:min(72vh,560px);overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;
background:var(--panel);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);
padding:14px 16px;z-index:90;transform:translateY(140%);opacity:0;transition:transform .25s,opacity .25s;
pointer-events:none;overflow-wrap:anywhere;word-break:break-word}
#trans-panel.open{transform:translateY(0);opacity:1;pointer-events:auto}
#trans-panel .jp{font-size:20px;line-height:1.5}
#trans-panel pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}
::selection{background:var(--accent);color:#fff}
.settings-grid{display:grid;grid-template-columns:1.25fr .75fr;gap:18px;max-width:1040px;margin:0 auto}
@media(max-width:880px){.settings-grid{grid-template-columns:1fr}}
.settings-preview{position:sticky;top:78px;align-self:start}
.theme-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(128px,1fr));gap:10px}
.theme-card{display:flex;flex-direction:column;gap:8px;align-items:stretch;padding:9px;border:1px solid var(--line);
border-radius:12px;background:var(--field);color:var(--ink);cursor:pointer;text-align:left;font:inherit}
.theme-card:hover{border-color:var(--accent)}
.theme-card.active{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.theme-swatch{display:block;height:42px;border-radius:8px;border:1px solid var(--line);position:relative;overflow:hidden}
.theme-swatch i{position:absolute;left:8px;bottom:8px;width:18px;height:18px;border-radius:50%}
.theme-card b{font-size:13px;font-weight:500}
.setting-row{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:9px 0;
border-bottom:1px solid var(--line);font-size:14px}
.setting-row:last-child{border-bottom:0}
.setting-row input[type=color]{width:46px;height:32px;padding:2px;border-radius:8px;cursor:pointer}
.setting-row input[type=range]{width:150px;accent-color:var(--accent)}
.setting-row select{max-width:220px}
.setting-row output{min-width:34px;text-align:right;color:var(--muted);font-size:13px}
.accent-row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px 0}
.swatches{display:flex;flex-wrap:wrap;gap:6px;flex:1}
.swatch{width:24px;height:24px;border-radius:50%;border:2px solid var(--line);padding:0;cursor:pointer;
transition:transform .15s,outline-color .15s}
.swatch:hover{transform:scale(1.15)}
.swatch.active{outline:2px solid var(--ink);outline-offset:2px}
.font-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:10px 0}
.font-card{display:flex;flex-direction:column;gap:8px;padding:10px;border:1px solid var(--line);
border-radius:12px;background:var(--field);color:var(--ink);cursor:pointer;text-align:left;font:inherit}
.font-card:hover{border-color:var(--accent)}
.font-card.active{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.font-sample{font-size:20px;line-height:1.3}
.font-card b{font-size:12px;font-weight:500;color:var(--muted)}
.notice{max-width:760px;margin:14px auto 0;padding:10px 14px;border-radius:12px;font-size:14px;
border:1px solid var(--line);background:var(--panel)}
.notice.ok{border-left:4px solid #3d8b57}
.notice.warn{border-left:4px solid var(--accent-2,var(--accent))}
.small{font-size:12px}
#loadbar{position:fixed;top:0;left:0;height:2px;width:0;background:var(--accent);z-index:200;
opacity:0;transition:width .3s ease,opacity .25s}
#loadbar.show{opacity:1}
.crumbs{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:12px;color:var(--muted);margin:16px 0 0}
.crumbs a{color:var(--muted)}.crumbs a:hover{color:var(--accent)}
.crumbs span:before,.crumbs b:before{content:"/ ";color:var(--line);font-weight:400}
.cmd{position:fixed;inset:0;display:flex;align-items:flex-start;justify-content:center;
padding:12vh 16px;background:rgba(0,0,0,.45);backdrop-filter:blur(3px);z-index:150;
opacity:0;visibility:hidden;transition:opacity .18s,visibility .18s}
.cmd.open{opacity:1;visibility:visible}
.cmd-box{width:min(560px,100%);background:var(--panel);border:1px solid var(--line);border-radius:16px;
box-shadow:var(--shadow);overflow:hidden;transform:translateY(-6px);transition:transform .18s}
.cmd.open .cmd-box{transform:none}
.cmd-box input{width:100%;border:0;border-bottom:1px solid var(--line);border-radius:0;
padding:14px 16px;font-size:16px;background:var(--field)}
.cmd-list{max-height:52vh;overflow-y:auto;padding:6px}
.cmd-item{display:flex;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:9px;
color:var(--ink);font-size:14px}
.cmd-item small{color:var(--muted)}
.cmd-item.active,.cmd-item:hover{background:var(--soft);color:var(--accent);text-decoration:none}
.cmd-foot{display:flex;gap:14px;justify-content:center;padding:8px;border-top:1px solid var(--line);
color:var(--muted);font-size:11px}
#toast{position:fixed;left:50%;bottom:24px;transform:translate(-50%,20px);opacity:0;visibility:hidden;
background:var(--ink);color:var(--paper);padding:9px 16px;border-radius:99px;font-size:13px;z-index:120;
transition:opacity .2s,transform .2s,visibility .2s;pointer-events:none;max-width:calc(100vw - 32px);text-align:center}
#toast.show{opacity:1;visibility:visible;transform:translate(-50%,0)}
footer{border-top:1px solid var(--line);background:var(--panel);padding:38px 0 24px;margin-top:auto}
.footer-grid{display:grid;grid-template-columns:1.6fr repeat(3,1fr);gap:26px}
.footer-grid h4{margin:0 0 9px;font:15px Georgia,serif}.footer-grid a,.footer-grid p{display:block;color:var(--muted);font-size:13px;margin:5px 0}
.footer-bottom{border-top:1px solid var(--line);margin-top:22px;padding-top:16px;text-align:center;color:var(--muted);font-size:12px}
.view{display:none}.view.active{display:block;animation:fadeUp .22s ease both}
.word-menu{margin:8px 0}.word-menu summary{cursor:pointer;color:var(--accent);font-size:13px;list-style:none}
.word-menu summary::-webkit-details-marker{display:none}
.word-menu[open]{background:var(--soft);border-radius:10px;padding:8px 12px}
.word-menu .menu-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px}
.word-menu form{margin:6px 0 0}
.builder{margin:16px 0;padding:16px;border:1px solid var(--line);border-radius:12px;background:var(--panel)}
.builder-tiles{display:flex;flex-wrap:wrap;gap:8px}.builder-tiles button{padding:8px 13px;border:1px solid var(--line);
border-radius:9px;background:var(--field);color:var(--ink);cursor:pointer}
.builder-tiles button:hover{border-color:var(--accent)}.builder-tiles button:disabled{opacity:.35;cursor:default}
.builder-target{min-height:34px;margin:12px 0;padding:7px 10px;border-bottom:2px dashed var(--accent);font:18px Georgia,serif}
.builder-result{color:var(--muted)}
.exam-timer{position:sticky;top:66px;z-index:25;display:flex;justify-content:center;gap:14px;align-items:center;
background:var(--panel);border:1px solid var(--line);border-radius:99px;padding:8px 16px;max-width:760px;
margin:0 auto 16px;box-shadow:var(--shadow);font:20px Georgia,serif}
.exam-head{display:flex;gap:10px;flex-wrap:wrap;justify-content:center;margin-bottom:14px}
body.focus-mode .site-header,body.focus-mode footer,body.focus-mode .reader-tools{display:none}
body.focus-mode main.wrap{width:100%;max-width:none;padding:0}
body.focus-mode .reader-stage{border:0;border-radius:0;background:var(--paper);padding:0;box-shadow:none}
body.focus-mode .reader-stage img{max-width:none;max-height:100vh;width:auto;display:block;margin:auto}
.reader-shell.theater{position:fixed;inset:0;z-index:80;background:var(--paper);padding:52px 16px 20px;overflow:auto}
.reader-shell.theater .reader-stage{max-width:none;border:0;border-radius:0;background:transparent;box-shadow:none;padding:0}
.reader-shell.theater .reader-stage img{max-height:calc(100vh - 96px);max-width:100%;width:auto}
.reader-shell.theater .reader-top{position:sticky;top:0;background:var(--paper);z-index:2;padding:8px 0}
#shortcuts{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%) scale(.96);opacity:0;visibility:hidden;
transition:.2s;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px 22px;
box-shadow:var(--shadow);z-index:110;max-width:min(420px,90vw)}
#shortcuts.open{opacity:1;visibility:visible;transform:translate(-50%,-50%) scale(1)}
.book-frame-wrap{position:relative;max-width:1000px;margin:16px auto}
.book-frame{width:100%;height:76vh;border:1px solid var(--line);border-radius:12px;background:#fff}
.book-frame-wrap:fullscreen .book-frame{height:100vh;border:0;border-radius:0}
h1,h2,h3{scroll-margin-top:86px}
.btn{box-shadow:0 1px 0 var(--line)}
.reader-top{position:sticky;top:64px;z-index:22;background:color-mix(in srgb,var(--paper) 92%,transparent);
backdrop-filter:blur(10px);padding:8px 0;border-radius:12px}
@media print{.site-header,footer,.actions,#loadbar,.crumbs,#toast,#palette-dialog,.reader-top{display:none!important}
body{background:#fff;color:#000}.panel,.result,.card{box-shadow:none;border-color:#ccc}}
.site-header.scrolled{box-shadow:0 10px 30px rgba(0,0,0,.10)}
:root.dark .site-header.scrolled{box-shadow:0 10px 32px rgba(0,0,0,.55)}
.reveal{opacity:0;transform:translateY(16px)}
.reveal.in{opacity:1;transform:none;transition:opacity .6s ease,transform .6s cubic-bezier(.2,.7,.3,1)}
@keyframes fadeUp{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
html.smooth-off{scroll-behavior:auto}
html.no-motion *,html.no-motion *::before,html.no-motion *::after{
animation:none!important;transition:none!important;scroll-behavior:auto!important}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
@media(max-width:1180px){.nav{display:none}.header-inner{gap:10px}}
@media(max-width:820px){.head-search{display:none}.header-inner{padding:10px 0}}
@media(max-width:700px){.wrap{width:min(100% - 28px,var(--maxw))}.hero{padding:40px 0 28px}
#trans-panel{left:12px;right:12px;bottom:12px;width:auto;max-width:none;max-height:62vh}
.header-inner{padding:9px 0}.controls{gap:5px}.theme-toggle{padding:6px}.theme-toggle span{display:none}
.grid{grid-template-columns:1fr 1fr;gap:12px}.footer-grid{grid-template-columns:1fr 1fr;gap:18px}
.detail-cover{float:none;margin:0 auto 12px;display:block}.reader-stage{padding:8px}
.card{padding:16px}.lead h2{font-size:clamp(26px,8vw,38px)}}
@media(max-width:460px){.grid{grid-template-columns:1fr}.kana-grid{grid-template-columns:repeat(auto-fill,minmax(104px,1fr))}
.footer-grid{grid-template-columns:1fr}.brand h1{font-size:16px}.hanko{width:30px;height:30px;font-size:17px}
.drawer-head{padding:12px 14px}.drawer-group{padding:12px 14px}.actions .btn{width:100%}}
@media(max-width:340px){.controls .theme-toggle{display:none}}
/* modern design layer */
body{background-color:var(--paper);background-image:
radial-gradient(900px 600px at 12% -10%,color-mix(in srgb,var(--accent) 9%,transparent),transparent 60%),
radial-gradient(780px 520px at 92% 0%,color-mix(in srgb,var(--accent-2) 9%,transparent),transparent 55%);
background-repeat:no-repeat;background-attachment:fixed;animation:pageIn .42s ease both}
@keyframes pageIn{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
.site-header{backdrop-filter:blur(20px) saturate(150%);
background:color-mix(in srgb,var(--panel) 74%,transparent)}
.site-header.scrolled{box-shadow:0 18px 44px rgba(0,0,0,.10)}
:root.dark .site-header.scrolled{box-shadow:0 18px 46px rgba(0,0,0,.6)}
.brand .hanko{transition:transform .45s cubic-bezier(.2,.9,.2,1),box-shadow .3s}
.brand:hover .hanko{transform:rotate(-8deg) scale(1.07);box-shadow:0 10px 26px var(--accent-soft)}
.btn{position:relative;overflow:hidden;isolation:isolate;
transition:transform .2s cubic-bezier(.2,.8,.2,1),background .2s,border-color .2s,box-shadow .25s,color .2s}
.btn:hover{box-shadow:0 14px 30px color-mix(in srgb,var(--accent) 22%,transparent)}
.btn:active{transform:translateY(0) scale(.985)}
.btn:after{content:"";position:absolute;inset:-40% -70%;z-index:0;pointer-events:none;opacity:0;
background:linear-gradient(115deg,transparent 35%,rgba(255,255,255,.38) 50%,transparent 65%);
transform:translateX(-55%) rotate(8deg);transition:transform .65s ease,opacity .3s ease}
.btn:hover:after{opacity:1;transform:translateX(55%) rotate(8deg)}
.card{position:relative;overflow:hidden;isolation:isolate}
.card:after{content:"";position:absolute;inset:0;z-index:0;pointer-events:none;opacity:0;
transition:opacity .4s ease;
background:linear-gradient(130deg,transparent 30%,var(--accent-soft),transparent 75%)}
.card:hover:after{opacity:.85}
.card .ico{transition:transform .32s cubic-bezier(.2,.8,.2,1)}
.card:hover .ico{transform:translateY(-2px) scale(1.08)}
.navgroup .dropdown{display:flex;opacity:0;visibility:hidden;pointer-events:none;
transform:translateY(-6px) scale(.98);animation:none;
transition:opacity .18s ease,transform .18s ease,visibility .18s;
background:color-mix(in srgb,var(--panel) 90%,transparent);
backdrop-filter:blur(16px) saturate(140%);box-shadow:0 18px 44px rgba(0,0,0,.14)}
.navgroup:hover .dropdown,.navgroup[open] .dropdown{opacity:1;visibility:visible;pointer-events:auto;
transform:none;animation:none}
.kana-cell,.result,.panel{transition:box-shadow .25s ease,border-color .2s ease,transform .25s ease}
@media(hover:hover){
.result:hover{box-shadow:0 12px 28px color-mix(in srgb,var(--accent) 8%,transparent)}
.kana-cell:hover{box-shadow:0 16px 32px var(--accent-soft)}}
.drawer,.cmd-box,#trans-panel,#shortcuts{background:color-mix(in srgb,var(--panel) 86%,transparent);
backdrop-filter:blur(18px) saturate(150%)}
.cmd{backdrop-filter:blur(6px)}
*{scrollbar-width:thin;scrollbar-color:color-mix(in srgb,var(--muted) 60%,transparent) transparent}
::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-thumb{background:color-mix(in srgb,var(--muted) 55%,transparent);border-radius:99px}
::-webkit-scrollbar-track{background:transparent}
.score-ring{--pct:0;width:132px;height:132px;border-radius:50%;margin:0 auto 10px;
display:grid;place-items:center;background:conic-gradient(var(--accent) calc(var(--pct)*1%),var(--soft) 0)}
.score-ring>div{width:108px;height:108px;border-radius:50%;background:var(--panel);
display:grid;place-items:center;text-align:center;box-shadow:inset 0 0 0 1px var(--line)}
.draw-score .score-ring .num,.write-total .score-ring .num{font:32px/1.1 Georgia,serif;color:var(--accent)}
.write-total .score-ring{width:152px;height:152px}
.write-total .score-ring>div{width:124px;height:124px}
@media(max-width:700px){
.site-header{backdrop-filter:blur(12px) saturate(130%)}
.drawer,.cmd-box,#trans-panel,#shortcuts,.navgroup .dropdown{backdrop-filter:blur(12px) saturate(125%)}
body{background-attachment:scroll}
.btn:after{display:none}}
/* motion polish */
.tabs a,.tabs button,.chips a,.chips button{transition:transform .18s ease,background .18s ease,
color .18s ease,border-color .18s ease,box-shadow .18s ease}
.tabs a:hover,.tabs button:hover,.chips a:hover,.chips button:hover{transform:translateY(-1px)}
.word-menu[open],.flash-answer[open],.drawer-items.open{animation:softIn .24s ease both}
@keyframes softIn{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}
#toast{transition:opacity .25s ease,transform .38s cubic-bezier(.2,.9,.2,1),visibility .25s}
.progress i,.reader-bar i{background:linear-gradient(90deg,var(--accent),var(--accent-2))}
.word-chip{transition:transform .2s ease,box-shadow .25s ease,border-color .2s ease}
@media(hover:hover){.word-chip:hover{transform:translateY(-2px)}}
.score-ring{animation:ringIn .45s cubic-bezier(.2,.9,.2,1) both}
@keyframes ringIn{from{transform:scale(.94);opacity:.35}to{transform:none;opacity:1}}
@media(max-width:460px){
.drawer,.cmd-box,#trans-panel,#shortcuts,.navgroup .dropdown{backdrop-filter:none;background:var(--panel)}
.site-header{backdrop-filter:blur(8px) saturate(120%)}}
@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))){
.site-header,.drawer,.cmd-box,#trans-panel,#shortcuts,.navgroup .dropdown{background:var(--panel)}}
"""

JS = """
const SETTINGS_KEY='jishocli:settings';
const CSS_KEYS={accent:'--accent',accent2:'--accent-2',ink:'--ink',paper:'--paper'};
const FONTS_UI={system:'system-ui,-apple-system,"Segoe UI",sans-serif',
serif:'Georgia,"Times New Roman",serif',
mono:'ui-monospace,SFMono-Regular,Menlo,monospace',
humanist:'"Trebuchet MS","Segoe UI",Verdana,sans-serif',
classic:'Verdana,Geneva,sans-serif'};
const FONTS_JP={serif:'Georgia,"Noto Serif JP","Yu Mincho",serif',
sans:'"Noto Sans JP","Hiragino Sans","Yu Gothic",sans-serif',
rounded:'"Hiragino Maru Gothic ProN","Yu Gothic UI","Noto Sans JP",sans-serif'};
function defaultTheme(){return (window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches)?'night':'paper';}
function loadSettings(){let s={};try{s=JSON.parse(localStorage.getItem(SETTINGS_KEY)||'{}')||{};}catch(e){}
const legacy=localStorage.getItem('jishocli-theme');
if(!s.theme)s.theme=legacy==='dark'?'night':(legacy==='light'?'paper':defaultTheme());
if(!s.accent){const a=localStorage.getItem('jishocli-accent');if(a)s.accent=a;}
return s;}
function persistSettings(s){try{localStorage.setItem(SETTINGS_KEY,JSON.stringify(s));}catch(e){}}
function applySettings(s){const r=document.documentElement,theme=s.theme||'paper';
r.setAttribute('data-theme',theme);r.classList.toggle('dark',theme==='night'||theme==='contrast');
const set=(k,v)=>{if(v)r.style.setProperty(k,v);else r.style.removeProperty(k);};
set('--accent',s.accent);set('--accent-2',s.accent2);set('--ink',s.ink);set('--paper',s.paper);
set('--font-ui',FONTS_UI[s.fontUI]);set('--font-jp',FONTS_JP[s.fontJP]);
set('--font-size',s.fontSize?s.fontSize+'px':'');set('--field-scale',s.fieldScale||'');
set('--radius',s.radius?s.radius+'px':'');
set('--maxw',s.maxw?s.maxw+'px':'');set('--density',s.density||'');
r.classList.toggle('no-motion',s.motion===false);r.classList.toggle('smooth-off',s.smooth===false);
const x=document.getElementById('theme-dark');if(x)x.checked=theme==='night'||theme==='contrast';}
function updateSettings(patch){const s={...loadSettings(),...patch};persistSettings(s);applySettings(s);return s;}
function pickTheme(name){updateSettings({theme:name,accent:'',accent2:'',ink:'',paper:''});
document.querySelectorAll('.theme-card').forEach(el=>el.classList.toggle('active',el.dataset.themeChoice===name));
toast('Тема применена');}
function resetSettings(){try{localStorage.removeItem(SETTINGS_KEY);localStorage.removeItem('jishocli-theme');
localStorage.removeItem('jishocli-accent');}catch(e){}location.reload();}
function hexColor(value){if(!value)return '';value=String(value).trim();
if(value.startsWith('#')){if(value.length===4)return '#'+value[1]+value[1]+value[2]+value[2]+value[3]+value[3];return value;}
const m=value.match(/rgba?\\((\\d+)[,\\s]+(\\d+)[,\\s]+(\\d+)/);if(!m)return '';
const h=n=>Number(n).toString(16).padStart(2,'0');return '#'+h(m[1])+h(m[2])+h(m[3]);}
function cssVar(name){return hexColor(getComputedStyle(document.documentElement).getPropertyValue(name));}
function bindSettings(){const page=document.getElementById('settings-page');if(!page)return;
const s=loadSettings();
page.querySelectorAll('[data-setting]').forEach(el=>{const key=el.dataset.setting;
if(el.type==='checkbox'){el.checked=s[key]!==false;}
else if(el.type==='color'){el.value=s[key]||cssVar(CSS_KEYS[key])||el.value;}
else if(s[key]!==undefined&&s[key]!==''){el.value=s[key];}
if(el.type==='range'){const out=document.getElementById('out-'+key);if(out)out.textContent=el.value;}
const handler=()=>{let v=el.type==='checkbox'?el.checked:el.value;
if(el.type==='range'){v=Number(v);const out=document.getElementById('out-'+key);if(out)out.textContent=v;}
updateSettings({[key]:v});};
el.addEventListener('input',handler);el.addEventListener('change',handler);});
page.querySelectorAll('.theme-card').forEach(el=>el.classList.toggle('active',el.dataset.themeChoice===(s.theme||'paper')));
const accent=s.accent||cssVar('--accent'),accent2=s.accent2||cssVar('--accent-2');
page.querySelectorAll('.swatch').forEach(el=>{const kind=el.dataset.color===accent2?'accent2':'accent';
el.classList.toggle('active',String(el.dataset.color).toLowerCase()===(kind==='accent2'?accent2:accent).toLowerCase());});
page.querySelectorAll('.font-card').forEach(el=>{const kind=el.dataset.fontKind;
const current=kind==='fontUI'?(s.fontUI||'system'):(s.fontJP||'serif');
el.classList.toggle('active',el.dataset.fontValue===current);});}
function theme(dark){try{localStorage.setItem('jishocli-theme',dark?'dark':'light');}catch(e){}
updateSettings({theme:dark?'night':'paper',accent:'',accent2:'',ink:'',paper:''});}
function setAccent(c){try{localStorage.setItem('jishocli-accent',c);}catch(e){}
updateSettings({accent:c});document.getElementById('palette')?.classList.remove('open');}
function pickAccent(kind,color,btn){updateSettings({[kind]:color});
const row=btn.closest('.swatches');if(row)row.querySelectorAll('.swatch').forEach(el=>el.classList.toggle('active',el.dataset.color===color));
const input=document.querySelector('[data-setting="'+kind+'"]');if(input)input.value=color;}
function pickFont(kind,value,btn){updateSettings({[kind]:value});
document.querySelectorAll('.font-card[data-font-kind="'+kind+'"]').forEach(el=>el.classList.toggle('active',el.dataset.fontValue===value));}
function togglePalette(){document.getElementById('palette')?.classList.toggle('open');}
function setDrawer(open){const d=document.getElementById('drawer'),o=document.getElementById('drawer-overlay');
if(!d||!o)return;d.classList.toggle('open',open);o.classList.toggle('open',open);
document.body.classList.toggle('drawer-lock',open);
document.querySelector('.burger')?.setAttribute('aria-expanded',String(open));
if(open){const first=d.querySelector('.drawer-group[data-active="true"]')||d.querySelector('.drawer-group');
if(first)toggleDrawerGroup(first,true);}}
function toggleDrawer(){const d=document.getElementById('drawer');setDrawer(!d?.classList.contains('open'));}
function closeDrawer(){setDrawer(false);}
function toggleDrawerGroup(btn,forceOpen){const box=btn.nextElementSibling,open=forceOpen===true||btn.getAttribute('aria-expanded')!=='true';
document.querySelectorAll('.drawer-group').forEach(b=>{b.setAttribute('aria-expanded','false');
if(b.nextElementSibling)b.nextElementSibling.classList.remove('open');});
btn.setAttribute('aria-expanded',String(open));if(open&&box)box.classList.add('open');}
document.addEventListener('click',e=>{if(e.target.closest('.drawer a'))closeDrawer();else if(e.target.closest('#drawer-overlay'))closeDrawer();
const panel=document.getElementById('trans-panel');if(panel?.classList.contains('open')&&
!e.target.closest('#trans-panel')&&!e.target.closest('.trans-btn'))closeTrans();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){closeDrawer();closeTrans();}});
window.addEventListener('resize',()=>{if(window.innerWidth>1180)closeDrawer();});
let ttsToken=0;
function speak(text,rate,slow){const a=document.getElementById('tts-audio');if(!a||!text)return;
const token=++ttsToken;a.pause();a.src='/api/tts?q='+encodeURIComponent(text)+(slow?'&slow=1':'');a.load();
a.oncanplay=()=>{if(token!==ttsToken)return;a.playbackRate=rate||1;
a.play().catch(()=>toast('Не удалось воспроизвести озвучку'));};
a.onerror=()=>{if(token===ttsToken)toast('Озвучка временно недоступна');};}
function speakSlow(text){speak(text,1,true);}
function toast(message){const el=document.getElementById('toast');if(!el)return;
el.textContent=message;el.classList.add('show');clearTimeout(window.toastTimer);
window.toastTimer=setTimeout(()=>el.classList.remove('show'),2600);}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
async function quickTranslate(btn){const text=btn.dataset.text,to=btn.dataset.to;
const p=document.getElementById('trans-panel'),b=document.getElementById('trans-body');if(!p||!b)return;
p.classList.add('open');b.innerHTML='Перевожу…';
try{const r=await fetch('/api/translate?q='+encodeURIComponent(text)+'&to='+to);const d=await r.json();
if(!d.error){pushTranslation({text,result:d.result,source:d.source,target:d.target});renderTranslations();}
b.innerHTML=d.error?esc(d.error):'<span class="tag">'+esc(d.source)+' → '+esc(d.target)+'</span>'+
'<div class="jp">'+esc(d.result)+'</div>'+(d.romaji?'<div class="roma">'+esc(d.romaji)+'</div>':'')+
'<div class="actions" style="justify-content:flex-start;margin-top:8px;flex-wrap:wrap">'+
'<button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="'+esc(d.result)+'">Перевод</button>'+
'<button class="btn ghost sm" onclick="speakSlow(this.dataset.t)" data-t="'+esc(d.result)+'">Медленно</button>'+
'<button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="'+esc(text)+'">Оригинал</button>'+
'<button class="btn ghost sm" onclick="copyText(this.dataset.t)" data-t="'+esc(d.result)+'">Копировать</button></div>';}
catch(e){b.textContent='Перевод недоступен.';}}
function copyText(text){if(navigator.clipboard)navigator.clipboard.writeText(text).then(()=>toast('Скопировано')).catch(()=>toast('Не удалось скопировать'));
else toast('Копирование недоступно');}
function closeTrans(){document.getElementById('trans-panel')?.classList.remove('open');}
function switchView(name,btn){document.querySelectorAll('.view').forEach(v=>v.classList.remove('active'));
document.querySelectorAll('.tab-view').forEach(b=>b.classList.remove('active'));
document.getElementById('view-'+name)?.classList.add('active');btn?.classList.add('active');}
function fillExample(word,reading,meaning){const f=document.getElementById('manual-word');if(!f)return;
f.value=word;document.getElementById('manual-reading').value=reading;document.getElementById('manual-meaning').value=meaning;
switchView('manual');f.scrollIntoView({behavior:'smooth',block:'center'});}
function buildWord(btn){const box=btn.closest('.builder'),target=box.querySelector('.builder-target');
target.textContent=(target.textContent?target.textContent+' ':'')+btn.dataset.word;btn.disabled=true;}
function resetBuilder(btn){const box=btn.closest('.builder');
box.querySelectorAll('button[data-word]').forEach(b=>b.disabled=false);
box.querySelector('.builder-target').textContent='';box.querySelector('.builder-result').textContent='';}
function checkBuilder(btn){const box=btn.closest('.builder'),got=box.querySelector('.builder-target').textContent.trim(),
ok=got===box.dataset.answer;const res=box.querySelector('.builder-result');
res.textContent=ok?'Верно.':'Правильно: '+box.dataset.answer;res.style.color=ok?'#3d8b57':'var(--accent)';}
function startExamTimer(seconds){const el=document.getElementById('exam-timer');if(!el)return;let left=seconds;
const tick=()=>{const m=String(Math.floor(left/60)).padStart(2,'0'),s=String(left%60).padStart(2,'0');
el.textContent=m+':'+s;if(left<=0){document.getElementById('exam-form')?.submit();return;}left--;};tick();setInterval(tick,1000);}
function toggleTheater(){document.querySelector('.reader-shell')?.classList.toggle('theater');}
function toggleFocus(){toggleTheater();}
function initMotion(){const doc=document.documentElement;
const reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
if(reduce||doc.classList.contains('no-motion'))return;
const nodes=[...document.querySelectorAll('.result,.panel,.lesson,.quiz-q,.daily')]
.filter(el=>!el.classList.contains('settings-preview'));
if('IntersectionObserver' in window&&nodes.length){
const io=new IntersectionObserver(entries=>{entries.forEach(en=>{
if(en.isIntersecting){en.target.classList.add('in');io.unobserve(en.target);}});},
{rootMargin:'0px 0px -6% 0px',threshold:0.06});
nodes.forEach((el,i)=>{el.classList.add('reveal');el.style.transitionDelay=Math.min((i%5)*45,180)+'ms';io.observe(el);});}
else nodes.forEach(el=>el.classList.add('in'));
document.querySelectorAll('.grid').forEach(grid=>{[...grid.children].forEach((el,i)=>{
if(!el.style.animationDelay)el.style.animationDelay=Math.min(i*45,270)+'ms';});});
document.querySelectorAll('.kana-grid').forEach(grid=>{[...grid.children].forEach((el,i)=>{
if(!el.style.animationDelay)el.style.animationDelay=Math.min(i*18,220)+'ms';});});
const header=document.querySelector('.site-header'),kanji=document.querySelector('.hero .kanji-bg'),
glow=document.querySelector('.hero-glow');let ticking=false;
function paint(){const y=window.scrollY||0;
if(header)header.classList.toggle('scrolled',y>8);
if(!doc.classList.contains('no-motion')){if(kanji)kanji.style.transform='translate3d(0,'+(y*0.10)+'px,0)';
if(glow)glow.style.transform='translate(-50%,'+(y*0.16)+'px)';}
ticking=false;}
function onScroll(){if(ticking)return;ticking=true;requestAnimationFrame(paint);}
window.addEventListener('scroll',onScroll,{passive:true});paint();}
function toggleShortcuts(){document.getElementById('shortcuts')?.classList.toggle('open');}
let cmdChoices=[],cmdIndex=0;
function openPalette(){const d=document.getElementById('palette-dialog');if(!d)return;
d.classList.add('open');const i=document.getElementById('cmd-input');if(i){i.value='';}
renderPalette('');setTimeout(()=>i&&i.focus(),20);}
function closePalette(){document.getElementById('palette-dialog')?.classList.remove('open');}
function renderPalette(query){const box=document.getElementById('cmd-list');if(!box)return;
const q=(query||'').trim().toLowerCase();
cmdChoices=(window.PALETTE_ITEMS||[]).filter(x=>!q||(x.label+' '+x.group+' '+x.href).toLowerCase().includes(q));
cmdIndex=0;
box.innerHTML=cmdChoices.length?cmdChoices.map((x,i)=>'<a class="cmd-item'+(i===0?' active':'')+
'" href="'+esc(x.href)+'"><span>'+esc(x.label)+'</span><small>'+esc(x.group)+'</small></a>').join('')
:'<p class="muted" style="padding:12px">Ничего не найдено. Попробуйте другое слово.</p>';}
function movePalette(step){if(!cmdChoices.length)return;
cmdIndex=(cmdIndex+step+cmdChoices.length)%cmdChoices.length;
document.querySelectorAll('.cmd-item').forEach((el,i)=>el.classList.toggle('active',i===cmdIndex));
document.querySelector('.cmd-item.active')?.scrollIntoView({block:'nearest'});}
function loadStart(){const b=document.getElementById('loadbar');if(!b)return;
b.classList.add('show');b.style.width='16%';setTimeout(()=>{if(b.classList.contains('show'))b.style.width='72%';},240);}
function loadEnd(){const b=document.getElementById('loadbar');if(!b)return;
b.style.width='100%';setTimeout(()=>{b.classList.remove('show');b.style.width='0';},240);}
document.addEventListener('keydown',e=>{
if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();openPalette();return;}
const dlg=document.getElementById('palette-dialog');if(!dlg||!dlg.classList.contains('open'))return;
if(e.key==='Escape'){e.preventDefault();closePalette();}
else if(e.key==='ArrowDown'){e.preventDefault();movePalette(1);}
else if(e.key==='ArrowUp'){e.preventDefault();movePalette(-1);}
else if(e.key==='Enter'){const a=document.querySelector('.cmd-item.active');
if(a){e.preventDefault();location.href=a.getAttribute('href');}}});
document.addEventListener('click',e=>{const a=e.target.closest('a');if(!a)return;
const href=a.getAttribute('href')||'';
if(!href||href.startsWith('#')||href.startsWith('javascript')||a.target==='_blank'||a.hasAttribute('download'))return;
if(href.startsWith('/download')||href.startsWith('/export'))return;
if(href.startsWith('/')||a.origin===location.origin)loadStart();});
document.addEventListener('submit',e=>{if(e.target.matches('form'))loadStart();});
window.addEventListener('pageshow',loadEnd);
function toggleBookFullscreen(){const w=document.querySelector('.book-frame-wrap');
if(!document.fullscreenElement)w?.requestFullscreen?.();else document.exitFullscreen?.();}
const EKEY='jishocli:exam-history';
function saveExamResult(pct,grade,estimate){try{const list=JSON.parse(localStorage.getItem(EKEY)||'[]');
list.unshift({pct,grade,estimate,date:new Date().toLocaleDateString()});localStorage.setItem(EKEY,JSON.stringify(list.slice(0,10)));}catch(e){}}
function renderExamHistory(){const box=document.getElementById('exam-history');if(!box)return;
let list=[];try{list=JSON.parse(localStorage.getItem(EKEY)||'[]');}catch(e){}
if(!list.length){box.innerHTML='<p class="muted">Экзаменов пока не было.</p>';return;}
box.innerHTML=list.map(x=>'<div class="bookmark"><span>'+esc(x.date)+' · '+esc(x.grade)+' · '+esc(x.estimate)+'</span><b>'+esc(x.pct)+'%</b></div>').join('');}
function toggleFullscreen(){if(!document.fullscreenElement)document.documentElement.requestFullscreen?.();
else document.exitFullscreen?.();}
document.addEventListener('keydown',e=>{if(e.key.toLowerCase()==='f'&&!e.target.matches('input,textarea'))toggleFocus();});
function recordAnswer(q,chosen,ok){window.quizAnswers=(window.quizAnswers||[]).concat({prompt:q.dataset.prompt,
answer:q.dataset.answer,speak:q.dataset.speak||'',explain:q.dataset.explain||'',chosen:chosen,ok:ok});}
function recordAnswerUI(q,chosen,ok){recordAnswer(q,chosen,ok);updateQuizScore();}
document.addEventListener('change',e=>{const i=e.target;if(!i.matches('.quiz-q input[type=radio]'))return;
const q=i.closest('.quiz-q');if(q.classList.contains('done'))return;q.classList.add('done');
const answer=q.dataset.answer;q.querySelectorAll('label').forEach(l=>{if(l.querySelector('input').value===answer)l.classList.add('ok');});
if(i.value!==answer)i.closest('label').classList.add('bad');
recordAnswerUI(q,i.value,i.value===answer);q.querySelectorAll('input').forEach(x=>x.disabled=true);});
function checkRecall(btn){const q=btn.closest('.quiz-q');if(q.classList.contains('done'))return;
const val=(q.querySelector('.recall-input')?.value||'').trim();
const ok=val.toLowerCase()===q.dataset.answer.toLowerCase();q.classList.add('done');
q.querySelector('.explain').innerHTML=(ok?'Верно. ':'Неверно. ')+'Правильно: <b>'+esc(q.dataset.answer)+'</b>. '+esc(q.dataset.explain||'');
recordAnswerUI(q,val||'(пусто)',ok);}
function updateQuizScore(){const s=document.getElementById('quiz-score');if(!s)return;
const done=document.querySelectorAll('.quiz-q.done').length,answers=window.quizAnswers||[],
ok=answers.filter(a=>a.ok).length;
s.textContent='Отвечено: '+done+' / '+document.querySelectorAll('.quiz-q').length+' · верно: '+ok+' · ошибок: '+(answers.length-ok);}
function showQuizResult(){const box=document.getElementById('quiz-summary');if(!box)return;
const list=window.quizAnswers||[];if(!list.length){box.innerHTML='<p class="muted">Ответьте хотя бы на один вопрос.</p>';
box.scrollIntoView({behavior:'smooth'});return;}
const ok=list.filter(a=>a.ok).length,pct=Math.round(100*ok/list.length);
box.innerHTML='<h2 class="section">Результат: '+ok+' / '+list.length+' ('+pct+'%)</h2>'+
'<div class="progress"><i style="width:'+pct+'%"></i></div>'+
list.map((a,i)=>'<div class="result"><span class="tag">'+(i+1)+' · '+(a.ok?'верно':'ошибка')+'</span>'+
'<p>'+esc(a.prompt)+'</p>'+(a.speak?'<p>Аудио: '+esc(a.speak)+
' <button class="speak" onclick="speak(this.dataset.t)" data-t="'+esc(a.speak)+'">воспроизвести</button></p>':'')+
'<p>Ваш ответ: <b>'+esc(a.chosen)+'</b> · Верно: <b>'+esc(a.answer)+'</b>'+
' <button class="speak" onclick="speak(this.dataset.t)" data-t="'+esc(a.answer)+'">озвучить</button></p>'+
'<p class="muted">'+esc(a.explain)+'</p></div>').join('');
box.scrollIntoView({behavior:'smooth'});}
function animateScore(ring,num,target){const doc=document.documentElement;
const reduce=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
if(doc.classList.contains('no-motion')||reduce){if(ring)ring.style.setProperty('--pct',target);
if(num)num.textContent=target+'%';return;}
const start=performance.now(),dur=680;
function step(t){const k=Math.min(1,(t-start)/dur),e=1-Math.pow(1-k,3),v=target*e;
if(ring)ring.style.setProperty('--pct',v);if(num)num.textContent=Math.round(v)+'%';
if(k<1)requestAnimationFrame(step);}
requestAnimationFrame(step);}
function initDraw(){const wrap=document.querySelector('.draw-wrap');if(!wrap)return;
const c=document.getElementById('user-canvas'),ctx=c.getContext('2d'),diff=document.getElementById('diff-canvas');
function ink(){ctx.strokeStyle=getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()||'#c0392b';}
function resize(){c.width=wrap.clientWidth;c.height=wrap.clientHeight;if(diff){diff.width=c.width;diff.height=c.height;}
ctx.lineWidth=Math.max(4,c.width/62);ctx.lineCap='round';ctx.lineJoin='round';ink();}
resize();window.addEventListener('resize',resize);let drawing=false;
const pos=e=>{const r=c.getBoundingClientRect();return[e.clientX-r.left,e.clientY-r.top];};
c.addEventListener('pointerdown',e=>{drawing=true;c.setPointerCapture(e.pointerId);ink();const[x,y]=pos(e);ctx.beginPath();ctx.moveTo(x,y);});
c.addEventListener('pointermove',e=>{if(!drawing)return;const[x,y]=pos(e);ctx.lineTo(x,y);ctx.stroke();});
c.addEventListener('pointerup',()=>drawing=false);
document.getElementById('draw-clear').onclick=()=>{ctx.clearRect(0,0,c.width,c.height);if(diff)diff.getContext('2d').clearRect(0,0,diff.width,diff.height);
document.getElementById('draw-result').innerHTML='';};
document.getElementById('draw-toggle').onclick=()=>{const g=wrap.querySelector('.draw-guide');g.style.display=g.style.display==='none'?'':'none';};
document.getElementById('draw-check').onclick=()=>{const guide=wrap.querySelector('.draw-guide svg'),out=document.getElementById('draw-result');
if(!guide){out.textContent='Образец недоступен';return;}
const res=scoreDrawing(guide,ctx,c.width,c.height);
if(res.empty){out.innerHTML='Нарисуйте знак и нажмите «Проверить».';return;}
if(diff){const dctx=diff.getContext('2d');dctx.clearRect(0,0,c.width,c.height);const img=dctx.createImageData(c.width,c.height);
const data=img.data;
for(let p=0;p<c.width*c.height;p++){const gp=res.guideMask[p],up=res.userMask[p],nearG=res.nearGuide[p],nearU=res.nearUser[p];
if(!gp&&!up)continue;
let r=61,g=139,b=87,a=110;
if(gp&&!nearU){r=192;g=57;b=43;}
else if(up&&!nearG){r=59;g=91;b=219;}
const i=p*4;data[i]=r;data[i+1]=g;data[i+2]=b;data[i+3]=a;}
dctx.putImageData(img,0,0);}
const msg=res.pct>=85?'Отлично, знак уверенно узнаваем.':res.pct>=65?'Хорошо: уточните пропорции и порядок черт.':res.pct>=45?'Похоже: проверьте наклон и длину штрихов.':'Попробуйте ещё раз, ведя линию по образцу.';
out.innerHTML='<div class="score-ring" id="draw-ring"><div><div class="num" id="draw-num">0%</div>'+
'<div class="muted small">совпадение</div></div></div>'+
'<div class="muted">покрытие '+Math.round(res.cov*100)+'% · точность '+Math.round(res.pre*100)+
'% · допуск '+res.tolerance+' px</div><p>'+msg+'</p>';
animateScore(document.getElementById('draw-ring'),document.getElementById('draw-num'),res.pct);};}
function nearMask(mask,w,h,r){const integral=new Uint32Array((w+1)*(h+1));
for(let y=0;y<h;y++){let row=0;for(let x=0;x<w;x++){row+=mask[y*w+x];integral[(y+1)*(w+1)+x+1]=integral[y*(w+1)+x+1]+row;}}
const out=new Uint8Array(w*h);
for(let y=0;y<h;y++){const y0=Math.max(0,y-r),y1=Math.min(h-1,y+r);
for(let x=0;x<w;x++){const x0=Math.max(0,x-r),x1=Math.min(w-1,x+r);
const sum=integral[(y1+1)*(w+1)+x1+1]-integral[y0*(w+1)+x1+1]-integral[(y1+1)*(w+1)+x0]+integral[y0*(w+1)+x0];
if(sum>0)out[y*w+x]=1;}}
return out;}
function scoreDrawing(guideSvg,userCtx,w,h){const vb=guideSvg.viewBox.baseVal||{width:109,height:109};
const off=document.createElement('canvas');off.width=w;off.height=h;
const o=off.getContext('2d'),s=Math.min(w/vb.width,h/vb.height)*.88;
o.translate((w-vb.width*s)/2,(h-vb.height*s)/2);o.scale(s,s);
o.lineWidth=10;o.lineCap='round';o.lineJoin='round';o.strokeStyle='#000';
guideSvg.querySelectorAll('path').forEach(p=>{try{o.stroke(new Path2D(p.getAttribute('d')));}catch(e){}});
const g=o.getImageData(0,0,w,h).data,u=userCtx.getImageData(0,0,w,h).data;
const gm=new Uint8Array(w*h),um=new Uint8Array(w*h);let gt=0,ut=0;
for(let i=0,p=0;i<g.length;i+=4,p++){if(g[i+3]>35){gm[p]=1;gt++;}if(u[i+3]>35){um[p]=1;ut++;}}
if(ut<12)return {empty:true,pct:0,cov:0,pre:0,guideMask:gm,userMask:um,nearGuide:um,nearUser:um,tolerance:0};
const r=Math.max(5,Math.round(Math.min(w,h)*0.055));
const nearG=nearMask(gm,w,h,r),nearU=nearMask(um,w,h,r);let gh=0,uh=0;
for(let p=0;p<w*h;p++){if(gm[p]&&nearU[p])gh++;if(um[p]&&nearG[p])uh++;}
const cov=gt?gh/gt:0,pre=ut?uh/ut:0;
const blend=Math.max(0,Math.min(1,0.65*cov+0.35*pre));
const pct=Math.round(100*Math.pow(blend,0.85));
return {pct,cov,pre,tolerance:r,guideMask:gm,userMask:um,nearGuide:nearG,nearUser:nearU};}
function setupWriteBlock(block){const wrap=block.querySelector('.draw-wrap'),c=block.querySelector('.user-canvas');
if(!wrap||!c)return null;const ctx=c.getContext('2d');
function resize(){c.width=wrap.clientWidth;c.height=wrap.clientHeight;
ctx.lineWidth=Math.max(4,c.width/60);ctx.lineCap='round';ctx.lineJoin='round';
ctx.strokeStyle=getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()||'#c0392b';}
resize();let drawing=false;
const pos=e=>{const r=c.getBoundingClientRect();return[e.clientX-r.left,e.clientY-r.top];};
c.addEventListener('pointerdown',e=>{drawing=true;c.setPointerCapture(e.pointerId);ctx.beginPath();
const[x,y]=pos(e);ctx.moveTo(x,y);});
c.addEventListener('pointermove',e=>{if(!drawing)return;const[x,y]=pos(e);ctx.lineTo(x,y);ctx.stroke();});
c.addEventListener('pointerup',()=>drawing=false);
c.addEventListener('pointercancel',()=>drawing=false);
return {ctx,c,wrap,guide:wrap.querySelector('.draw-guide svg'),resize};}
function initWrite(){const grid=document.getElementById('write-grid');if(!grid)return;
const blocks=[...grid.querySelectorAll('.draw-block')].map(block=>({block,draw:setupWriteBlock(block)}))
.filter(item=>item.draw);grid._blocks=blocks;
const best=localStorage.getItem('jishocli:writing:'+(grid.dataset.text||''));
const out=document.getElementById('write-total');
if(best&&out)out.innerHTML='<p class="muted">Лучший результат для этой фразы: <b>'+best+'%</b></p>';
let lastW=grid.clientWidth;
window.addEventListener('resize',()=>{const w=grid.clientWidth;if(Math.abs(w-lastW)<30)return;lastW=w;
blocks.forEach(({draw})=>{draw.resize();draw.ctx.clearRect(0,0,draw.c.width,draw.c.height);});});}
function checkWriting(){const grid=document.getElementById('write-grid');if(!grid||!grid._blocks)return;
let total=0,count=0;
grid._blocks.forEach(({block,draw})=>{const res=draw.guide?scoreDrawing(draw.guide,draw.ctx,draw.c.width,draw.c.height):null;
const cell=block.querySelector('.write-char-result');
if(!res||res.empty){if(cell)cell.textContent='—';return;}
total+=res.pct;count++;if(cell)cell.textContent=res.pct+'%';});
const out=document.getElementById('write-total');
if(!count){out.innerHTML='<p class="muted">Нарисуйте хотя бы один знак.</p>';return;}
const avg=Math.round(total/count);
const msg=avg>=85?'Отличная работа — слово читается уверенно.':avg>=65?'Хорошо: проверьте пропорции отдельных знаков.':avg>=45?'Неплохо: повторите знаки с низкой оценкой.':'Попробуйте ещё раз по порядку черт.';
out.innerHTML='<div class="score-ring" id="write-ring"><div><div class="num" id="write-num">0%</div>'+
'<div class="muted small">среднее</div></div></div>'+
'<div class="muted">средняя оценка по '+count+' знакам</div><p>'+msg+'</p>';
animateScore(document.getElementById('write-ring'),document.getElementById('write-num'),avg);
const key='jishocli:writing:'+(grid.dataset.text||'');const prev=Number(localStorage.getItem(key)||0);
if(avg>prev){try{localStorage.setItem(key,String(avg));}catch(e){}}}
function clearWriting(){const grid=document.getElementById('write-grid');if(!grid||!grid._blocks)return;
grid._blocks.forEach(({block,draw})=>{draw.ctx.clearRect(0,0,draw.c.width,draw.c.height);
const cell=block.querySelector('.write-char-result');if(cell)cell.textContent='—';});
const out=document.getElementById('write-total');
if(out)out.innerHTML='<p class="muted">Нарисуйте знаки и нажмите «Проверить всё».</p>';}
function animateStrokes(){const svg=document.querySelector('.draw-guide svg');if(!svg)return;
const paths=[...svg.querySelectorAll('path')],guide=document.querySelector('.draw-guide');guide.style.display='';
paths.forEach(p=>{const len=p.getTotalLength();p.style.strokeDasharray=len;p.style.strokeDashoffset=len;p.style.transition='none';});
let i=0;const status=document.getElementById('stroke-status');
const step=()=>{if(i>=paths.length){if(status)status.textContent='Готово';return;}
const p=paths[i++];if(status)status.textContent='Черта '+i+' / '+paths.length;
p.style.transition='stroke-dashoffset .45s ease';requestAnimationFrame(()=>{p.style.strokeDashoffset='0';});setTimeout(step,620);};step();}
function toggleCompare(){document.querySelector('.draw-wrap')?.classList.toggle('compare');}
function toggleDiff(){const d=document.getElementById('diff-canvas');if(d)d.style.display=d.style.display==='none'?'':'block';}
function cleanOCR(t){return String(t||'').replace(/[ \\t]+/g,' ').replace(/\\n{3,}/g,'\\n\\n')
.replace(/(?<=[\\u3040-\\u30ff\\u4e00-\\u9fff]) (?=[\\u3040-\\u30ff\\u4e00-\\u9fff])/g,'').trim();}
async function runOCR(lang,idx){const img=document.getElementById(idx?'ocr-image-'+idx:'ocr-image'),
out=document.getElementById(idx?'ocr-result-'+idx:'ocr-result');if(!img||!out)return;
if(typeof Tesseract==='undefined'){out.textContent='OCR-библиотека не загружена.';return;}
out.innerHTML='<div class="progress"><i style="width:10%"></i></div><p>Загружаю модель…</p>';
try{const r=await Tesseract.recognize(img,lang,{langPath:'https://cdn.jsdelivr.net/npm/@tesseract.js-data/'+lang.split('+')[0]+'/4.0.0_best_int',
logger:m=>{if(m.status==='recognizing text'){const bar=out.querySelector('.progress i');if(bar)bar.style.width=Math.round(m.progress*100)+'%';}}});
const text=cleanOCR(r.data.text),conf=Math.round(r.data.confidence||0);const hidden=document.getElementById(idx?'ocr-vocab-'+idx:'ocr-vocab');if(hidden)hidden.value=text;
out.innerHTML='<span class="tag">уверенность '+conf+'%</span><pre class="ocr-text">'+esc(text||'(пусто)')+'</pre>'+
'<div class="actions" style="justify-content:flex-start"><button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="'+esc(text)+'">Озвучить</button>'+
'<button class="btn ghost sm" onclick="ocrDownload(this)" data-t="'+esc(text)+'">Скачать TXT</button>'+
transButtons(text)+'</div>';}
catch(e){out.textContent='OCR ошибка: '+e.message;}}
function ocrDownload(btn){const blob=new Blob([btn.dataset.t],{type:'text/plain;charset=utf-8'});
const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='ocr-text.txt';a.click();}
function transButtons(text){const t=esc(JSON.stringify(text));return ['ru','en','ja'].map(x=>
'<button class="trans-btn" data-text="'+t+'" data-to="'+x+'" onclick="quickTranslate(this)">'+x.toUpperCase()+'</button>').join('');}
function dropFiles(e){e.preventDefault();const zone=e.currentTarget;zone.classList.remove('drag');
const files=[...e.dataTransfer.files].filter(f=>f.type.startsWith('image/'));if(!files.length)return;
const box=document.getElementById('ocr-gallery');if(!box)return;
files.forEach((f,i)=>{const r=new FileReader();r.onload=()=>{const n=Date.now()+'-'+i;
const card=document.createElement('div');card.className='panel';card.style.margin='14px 0';
card.innerHTML='<img id="ocr-image-'+n+'" class="ocr-preview" src="'+r.result+'" alt=""><div class="actions" style="justify-content:flex-start">'+
'<button class="btn sm" onclick="runOCR(\\'jpn\\',\\''+n+'\\')">Распознать</button></div><div id="ocr-result-'+n+'"></div>'+
'<form method="post" action="/learn-text"><input type="hidden" name="text" id="ocr-vocab-'+n+'"><button class="btn ghost sm">Разобрать слова</button></form>';
box.appendChild(card);};r.readAsDataURL(f);});}
const BKEY='jishocli:bookmarks';
function getBookmarks(){try{return JSON.parse(localStorage.getItem(BKEY)||'[]');}catch(e){return[];}}
function saveBookmark(){const el=document.querySelector('[data-bookmark]');if(!el)return;
const d=JSON.parse(el.dataset.bookmark),list=getBookmarks().filter(x=>!(x.chapter===d.chapter&&x.page===d.page));
list.unshift({...d,ts:Date.now()});localStorage.setItem(BKEY,JSON.stringify(list.slice(0,30)));
const b=document.getElementById('bm-status');if(b)b.textContent='Сохранено';}
function renderBookmarks(){const box=document.getElementById('bookmarks-list');if(!box)return;
const list=getBookmarks();if(!list.length){box.innerHTML='<p class="muted">Закладок пока нет.</p>';return;}
box.innerHTML=list.map((b,i)=>'<div class="bookmark"><a href="/read?id='+encodeURIComponent(b.manga)+'&chapter='+encodeURIComponent(b.chapter)+'&page='+b.page+'">'+
esc(b.title||'Манга')+' · гл. '+esc(b.chapter)+' · стр. '+b.page+'</a><button class="btn-icon" onclick="removeBookmark('+i+')"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>').join('');}
function removeBookmark(i){const l=getBookmarks();l.splice(i,1);localStorage.setItem(BKEY,JSON.stringify(l));renderBookmarks();}
const TKEY='jishocli:translations';
function getTranslations(){try{return JSON.parse(localStorage.getItem(TKEY)||'[]');}catch(e){return[];}}
function pushTranslation(item){if(!item||!item.text||!item.result)return;
const list=getTranslations().filter(x=>!(x.text===item.text&&x.target===item.target));
list.unshift({...item,ts:Date.now()});try{localStorage.setItem(TKEY,JSON.stringify(list.slice(0,12)));}catch(e){}}
function saveTranslation(){const el=document.querySelector('[data-translation]');if(el)pushTranslation(JSON.parse(el.dataset.translation));}
function renderTranslations(){const box=document.getElementById('trans-history');if(!box)return;
const list=getTranslations();if(!list.length){box.innerHTML='<p class="muted">Здесь появятся последние переводы.</p>';return;}
box.innerHTML=list.map((t,i)=>'<div class="bookmark"><a href="/translate?q='+encodeURIComponent(t.text)+
'&to='+encodeURIComponent(t.target||'')+'">'+esc((t.text||'').slice(0,60))+'</a><span class="muted">'+
esc((t.result||'').slice(0,60))+'</span><button class="btn-icon" onclick="removeTranslation('+i+')">×</button></div>').join('');}
function removeTranslation(i){const l=getTranslations();l.splice(i,1);localStorage.setItem(TKEY,JSON.stringify(l));renderTranslations();}
function clearTranslate(){const f=document.querySelector('.trans-form textarea');if(f){f.value='';f.focus();}}
const PKEY='jishocli:progress';
function getProgress(){try{return JSON.parse(localStorage.getItem(PKEY)||'[]');}catch(e){return[];}}
function saveProgress(){const el=document.querySelector('[data-progress]');if(!el)return;
const d=JSON.parse(el.dataset.progress),list=getProgress().filter(x=>x.manga!==d.manga);
list.unshift({...d,ts:Date.now()});try{localStorage.setItem(PKEY,JSON.stringify(list.slice(0,24)));}catch(e){}}
function renderProgress(){const box=document.getElementById('reading-progress');if(!box)return;
const list=getProgress();if(!list.length){box.innerHTML='<p class="muted">Здесь появятся открытые главы — начните читать.</p>';return;}
box.innerHTML=list.map((p,i)=>{const pct=Math.min(100,Math.round(100*(p.page||1)/Math.max(p.total||1,1)));
return '<div class="progress-card"><div style="min-width:0;flex:1"><a href="/read?id='+encodeURIComponent(p.manga)+
'&chapter='+encodeURIComponent(p.chapter)+'&lang='+encodeURIComponent(p.lang||'en')+'&page='+(p.page||1)+'">'+
esc(p.title||'Манга')+'</a><div class="muted">гл. '+esc(p.chapterLabel||'—')+' · стр. '+(p.page||1)+' из '+(p.total||'?')+
'</div><div class="bar"><i style="width:'+pct+'%"></i></div></div>'+
'<button class="btn ghost sm" onclick="forgetProgress('+i+')">Убрать</button></div>';}).join('');}
function forgetProgress(i){const l=getProgress();l.splice(i,1);localStorage.setItem(PKEY,JSON.stringify(l));renderProgress();renderHomeProgress();}
function renderHomeProgress(){const box=document.getElementById('home-progress');if(!box)return;
const list=getProgress(),wrap=document.getElementById('home-progress-wrap');
if(!list.length){if(wrap)wrap.style.display='none';return;}
if(wrap)wrap.style.display='';
const p=list[0],pct=Math.min(100,Math.round(100*(p.page||1)/Math.max(p.total||1,1)));
box.innerHTML='<a class="card" href="/read?id='+encodeURIComponent(p.manga)+'&chapter='+encodeURIComponent(p.chapter)+
'&lang='+encodeURIComponent(p.lang||'en')+'&page='+(p.page||1)+'"><h3>'+esc(p.title||'Манга')+'</h3>'+
'<p class="muted">гл. '+esc(p.chapterLabel||'—')+' · стр. '+(p.page||1)+' из '+(p.total||'?')+'</p>'+
'<div class="progress" style="margin:10px 0 0"><i style="width:'+pct+'%"></i></div></a>'+
(list.length>1?'<p class="muted" style="margin-top:8px">Ещё в истории: '+(list.length-1)+
' — <a href="/reader">вся читалка</a></p>':'');}
const FKEY='jishocli:favs';
function getFavs(){try{return JSON.parse(localStorage.getItem(FKEY)||'[]');}catch(e){return[];}}
function toggleFav(href,title){const list=getFavs(),exists=list.some(f=>f.href===href);
const next=exists?list.filter(f=>f.href!==href):[{href,title},...list];localStorage.setItem(FKEY,JSON.stringify(next));
const b=document.getElementById('fav-status');if(b)b.textContent=exists?'Удалено из избранного':'Добавлено в избранное';}
function renderFavs(id){const box=document.getElementById(id||'favs-list');if(!box)return;
const list=getFavs();if(!list.length){box.innerHTML='<p class="muted">Пока пусто.</p>';return;}
box.innerHTML=list.map(f=>'<div class="bookmark"><a href="'+esc(f.href)+'">'+esc(f.title)+'</a></div>').join('');}
function readerKeys(){const p=document.getElementById('page-prev'),n=document.getElementById('page-next');
if(!p&&!n)return;document.addEventListener('keydown',e=>{if(e.target.matches('input,textarea'))return;
if(e.key==='ArrowLeft'&&p)location.href=p.href;
if(e.key==='ArrowRight'&&n)location.href=n.href;
if(e.key==='f'||e.key==='F')toggleTheater();
if(e.key==='b'||e.key==='B')saveBookmark();
if(e.key==='o'||e.key==='O')ocrPage();
if(e.key==='t'||e.key==='T')document.getElementById('panel-text')?.focus();
if(e.key==='?')toggleShortcuts();});}
document.addEventListener('keydown',e=>{if(e.key==='?'&&!document.querySelector('.reader-shell'))toggleShortcuts();});
function readerToggle(cls){document.getElementById('reader-image')?.classList.toggle(cls);}
function readerZoom(delta){const img=document.getElementById('reader-image');if(!img)return;
const w=parseInt(img.style.width||img.clientWidth)+delta;img.style.width=Math.max(240,Math.min(2400,w))+'px';img.classList.remove('wide');}
async function translatePanel(){const i=document.getElementById('panel-text'),o=document.getElementById('panel-result');
if(!i||!o||!i.value.trim())return;o.textContent='Перевожу…';
try{const r=await fetch('/api/translate?q='+encodeURIComponent(i.value.trim()));const d=await r.json();
o.innerHTML=d.error?esc(d.error):'<div class="jp" style="overflow-wrap:anywhere">'+esc(d.result)+'</div>'+(d.romaji?'<div class="roma">'+esc(d.romaji)+'</div>':'')+
'<div class="actions" style="justify-content:flex-start;flex-wrap:wrap">'+transButtons(d.result)+
'<button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="'+esc(d.result)+'">Перевод</button>'+
'<button class="btn ghost sm" onclick="speakSlow(this.dataset.t)" data-t="'+esc(d.result)+'">Медленно</button>'+
'<button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="'+esc(i.value)+'">Оригинал</button>'+
'<button class="btn ghost sm" onclick="copyText(this.dataset.t)" data-t="'+esc(d.result)+'">Копировать</button></div>';}
catch(e){o.textContent='Ошибка перевода.';}}
async function ocrPage(){const url=document.getElementById('reader-image')?.dataset.ocr;if(!url)return;
const out=document.getElementById('panel-result');out.textContent='Загружаю страницу…';
const img=new Image();img.crossOrigin='anonymous';img.src=url;await img.decode().catch(()=>{});
if(typeof Tesseract==='undefined'){out.textContent='OCR-библиотека не загружена.';return;}
try{const r=await Tesseract.recognize(img,'jpn',{langPath:'https://cdn.jsdelivr.net/npm/@tesseract.js-data/jpn/4.0.0_best_int',
logger:m=>{if(m.status==='recognizing text')out.textContent='OCR: '+Math.round(m.progress*100)+'%';}});
const text=cleanOCR(r.data.text);document.getElementById('panel-text').value=text;
const v=document.getElementById('ocr-vocab-text');if(v)v.value=text;
out.innerHTML='<span class="tag">уверенность '+Math.round(r.data.confidence||0)+'%</span><pre class="ocr-text">'+esc(text||'(пусто)')+'</pre>';
translatePanel();}catch(e){out.textContent='OCR ошибка: '+e.message;}}
document.addEventListener('DOMContentLoaded',()=>{bindSettings();applySettings(loadSettings());
initDraw();initWrite();initMotion();renderBookmarks();renderFavs();renderExamHistory();readerKeys();
renderProgress();saveProgress();renderHomeProgress();renderTranslations();saveTranslation();
const cmdInput=document.getElementById('cmd-input');
if(cmdInput)cmdInput.addEventListener('input',e=>renderPalette(e.target.value));
const paletteDialog=document.getElementById('palette-dialog');
if(paletteDialog)paletteDialog.addEventListener('click',e=>{if(e.target===paletteDialog)closePalette();});
const transSel=document.getElementById('trans-to');
if(transSel){const saved=localStorage.getItem('jishocli:trans-target');
if(saved!==null&&transSel.value===''&&!new URLSearchParams(location.search).get('to'))transSel.value=saved;
transSel.addEventListener('change',()=>localStorage.setItem('jishocli:trans-target',transSel.value));}
if(document.body.classList.contains('reader-init-theater'))toggleTheater();
const bm=document.querySelector('[data-bookmark]');if(bm){const d=JSON.parse(bm.dataset.bookmark);
if(!getBookmarks().some(x=>x.chapter===d.chapter))saveBookmark();}
const zone=document.getElementById('ocr-drop');if(zone){zone.addEventListener('dragover',e=>{e.preventDefault();zone.classList.add('drag');});
zone.addEventListener('dragleave',()=>zone.classList.remove('drag'));zone.addEventListener('drop',dropFiles);}});
"""

NAV_GROUPS = [
    (
        "Обучение",
        [
            ("/learn", "Курсы", "book"),
            ("/exam", "Экзамен", "quiz"),
            ("/quiz", "Тесты", "quiz"),
            ("/cards", "Карточки", "cards"),
            ("/study", "Повторение", "refresh"),
            ("/stats", "Статистика", "chart"),
            ("/history", "Активность", "clock"),
            ("/tips", "Советы", "sparkle"),
        ],
    ),
    (
        "Практика",
        [
            ("/conversation", "Общение", "chat"),
            ("/shadowing", "Аудирование", "headphones"),
            ("/builder", "Конструктор", "sparkle"),
            ("/random", "Случайное слово", "shuffle"),
            ("/flashcards", "Карточки+", "cards"),
            ("/mistakes", "Ошибки", "info"),
            ("/favorites", "Избранное", "heart"),
        ],
    ),
    (
        "Язык",
        [
            ("/search", "Словарь", "search"),
            ("/words", "Слова N5", "book"),
            ("/translate", "Перевод", "language"),
            ("/pronunciation", "Произношение", "volume"),
            ("/hiragana", "Хирагана", "book"),
            ("/katakana", "Катакана", "book"),
            ("/kanji", "Кандзи", "pen"),
            ("/draw", "Письмо", "pen"),
            ("/write", "Слова и фразы", "layers"),
            ("/ocr", "OCR", "ocr"),
        ],
    ),
    (
        "Культура",
        [
            ("/anime", "Аниме", "tv"),
            ("/manga", "Манга", "layers"),
            ("/books", "Книги", "book"),
            ("/reader", "Читалка", "reader"),
            ("/facts", "Факты", "globe"),
            ("/studio", "Студия сайтов", "sparkle"),
        ],
    ),
]

ACCENTS = [
    ("#c0392b", "красный"),
    ("#3b5bdb", "индиго"),
    ("#5a7d4f", "матча"),
    ("#c76b8f", "сакура"),
    ("#b98a2f", "золото"),
    ("#7d4fc9", "фиолет"),
]
DRAW_SAMPLES = list("あいうえおかきくけこアイウエオカキクケコ") + list(
    "日月火水木金土山川人大小中上学"
)
TESSERACT_SCRIPT = '<script src="https://cdn.jsdelivr.net/npm/tesseract.js@7.0.0/dist/tesseract.min.js"></script>'
SETTINGS_BOOT = """<script>(function(){try{
var s={};try{s=JSON.parse(localStorage.getItem('jishocli:settings')||'{}')||{};}catch(e){}
var r=document.documentElement;
var legacy=localStorage.getItem('jishocli-theme');
var legacyAccent=localStorage.getItem('jishocli-accent');
var sysDark=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches;
var theme=s.theme||(legacy==='dark'?'night':(legacy==='light'?'paper':(sysDark?'night':'paper')));
r.setAttribute('data-theme',theme);
if(theme==='night'||theme==='contrast')r.classList.add('dark');else r.classList.remove('dark');
var ui={system:'system-ui,-apple-system,"Segoe UI",sans-serif',serif:'Georgia,"Times New Roman",serif',
mono:'ui-monospace,SFMono-Regular,Menlo,monospace',humanist:'"Trebuchet MS","Segoe UI",Verdana,sans-serif'};
var jp={serif:'Georgia,"Noto Serif JP","Yu Mincho",serif',sans:'"Noto Sans JP","Hiragino Sans","Yu Gothic",sans-serif'};
var acc=s.accent||legacyAccent;if(acc)r.style.setProperty('--accent',acc);
if(s.accent2)r.style.setProperty('--accent-2',s.accent2);
if(s.ink)r.style.setProperty('--ink',s.ink);
if(s.paper)r.style.setProperty('--paper',s.paper);
if(s.fontUI&&ui[s.fontUI])r.style.setProperty('--font-ui',ui[s.fontUI]);
if(s.fontJP&&jp[s.fontJP])r.style.setProperty('--font-jp',jp[s.fontJP]);
if(s.fontSize)r.style.setProperty('--font-size',s.fontSize+'px');
if(s.fieldScale)r.style.setProperty('--field-scale',s.fieldScale);
if(s.radius)r.style.setProperty('--radius',s.radius+'px');
}catch(e){}})();</script>"""

GENRES = [
    "Action",
    "Adventure",
    "Fantasy",
    "Drama",
    "Romance",
    "Comedy",
    "Sci-Fi",
    "Slice of Life",
    "Mystery",
    "Historical",
    "Supernatural",
]


def esc(text) -> str:
    return html.escape(str(text), quote=True)


def speak_btn(text: str, big: bool = False) -> str:
    arg = html.escape(json.dumps(str(text), ensure_ascii=False), quote=True)
    return (
        f' <button type="button" class="speak{" big" if big else ""}" '
        f'onclick="speak({arg})" title="Озвучить">{icon("volume", 18 if big else 14)}</button>'
    )


def trans_buttons(text: str) -> str:
    arg = html.escape(json.dumps(str(text), ensure_ascii=False), quote=True)
    return "".join(
        f'<button class="trans-btn" data-text="{arg}" data-to="{code}" '
        f'onclick="quickTranslate(this)">{label}</button>'
        for code, label in (("en", "EN"), ("ru", "RU"), ("ja", "JA"))
    )


def voice_text(text: str) -> str:
    """Wrap every line in a speakable span with translation controls."""
    chunks = [c.strip() for c in str(text).split("\n") if c.strip()]
    if not chunks:
        return ""
    return "".join(
        f'<span class="voice-line">{esc(c)}{speak_btn(c)}{trans_buttons(c)}</span><br>'
        for c in chunks
    )


def link(url: str, label: str) -> str:
    return f'<a href="{esc(url)}" target="_blank" rel="noreferrer">{esc(label)} {icon("external", 13)}</a>'


def page(
    title: str, body: str, path: str = "", ocr: bool = False, focus: bool = False
) -> bytes:
    def active(href: str) -> bool:
        if path.startswith("/lesson/") and href == "/learn":
            return True
        if path.startswith("/read") and href == "/reader":
            return True
        if path == "/vocab" and href == "/learn":
            return True
        return href == path

    groups = ""
    drawer = ""
    for label, items in NAV_GROUPS:
        links = "".join(
            f'<a href="{href}"{" class=active" if active(href) else ""}>'
            f"{icon(ico, 15)}{text}</a>"
            for href, text, ico in items
        )
        here = " here" if any(active(h) for h, _, _ in items) else ""
        groups += (
            f'<details class="navgroup{here}"><summary>{label}</summary>'
            f'<div class="dropdown">{links}</div></details>'
        )
        is_here = any(active(h) for h, _, _ in items)
        drawer += (
            f'<div class="drawer-section">'
            f'<button class="drawer-group" data-active="{str(is_here).lower()}" '
            f'aria-expanded="false" onclick="toggleDrawerGroup(this)">{label}'
            f'<span class="chev">{icon("right", 16)}</span></button>'
            f'<div class="drawer-items">{links}</div></div>'
        )
    trail = ""
    if path and path != "/":
        section, label = "", ""
        for group_name, items in NAV_GROUPS:
            for href, text, _ico in items:
                if href == path:
                    section, label = group_name, text
                    break
            if label:
                break
        if not label:
            for prefix, (sec, lab) in (
                ("/lesson", ("Обучение", "Урок")),
                ("/read", ("Культура", "Читалка")),
                ("/reader", ("Культура", "Читалка")),
                ("/title", ("Культура", "Произведение")),
                ("/book", ("Культура", "Книга")),
                ("/settings", ("Система", "Настройки")),
            ):
                if path.startswith(prefix):
                    section, label = sec, lab
                    break
        label = label or title
        trail = (
            '<nav class="crumbs" aria-label="Хлебные крошки"><a href="/">Главная</a>'
            + (f"<span>{esc(section)}</span>" if section else "")
            + f"<b>{esc(label)}</b></nav>"
        )
    palette_items = [
        {"label": text, "group": group_name, "href": href}
        for group_name, items in NAV_GROUPS
        for href, text, _ico in items
    ]
    palette_items += [
        {"label": "Случайное слово", "group": "Действие", "href": "/random"},
        {"label": "Студия сайтов", "group": "Действие", "href": "/studio"},
        {"label": "Совет дня", "group": "Действие", "href": "/tips"},
        {
            "label": "Новый смешанный тест",
            "group": "Действие",
            "href": "/quiz?type=mixed&count=10",
        },
        {"label": "Экзамен JLPT", "group": "Действие", "href": "/exam"},
        {"label": "Произношение и моры", "group": "Действие", "href": "/pronunciation"},
        {"label": "Дневник ошибок", "group": "Действие", "href": "/mistakes"},
        {"label": "Настройки", "group": "Система", "href": "/settings"},
    ]
    palette_json = json.dumps(palette_items, ensure_ascii=False)
    swatches = (
        '<button style="background:#c0392b" title="По умолчанию" onclick="setAccent(\'#c0392b\')">·</button>'
        + "".join(
            f'<button style="background:{c}" title="{n}" aria-label="{n}" onclick="setAccent(\'{c}\')"></button>'
            for c, n in ACCENTS
        )
    )
    footer = f"""<footer><div class="wrap"><div class="footer-grid">
<div><h4>jishocli</h4><p>Японский словарь и учебник в терминале и браузере.</p>
<p>Словарь Jisho · Janome · AniList · MangaDex · KanjiVG.</p></div>
<div><h4>Обучение</h4><a href="/learn">Курсы с нуля</a><a href="/quiz">Тесты</a><a href="/draw">Письмо</a><a href="/cards?tab=generator">Генератор карточек</a><a href="/cards">Карточки</a></div>
<div><h4>Инструменты</h4><a href="/ocr">OCR текста</a><a href="/translate">Перевод</a><a href="/reader">Читалка</a><a href="/stats">Статистика</a><a href="/history">Активность</a><a href="/tips">Советы</a><a href="/settings">Настройки</a></div>
<div><h4>Данные</h4><a href="/export.csv">Экспорт CSV</a><a href="/export.anki">Экспорт Anki</a>{link("https://www.jlpt.jp/e/", "JLPT")}</div>
</div><div class="footer-bottom">Карточки и прогресс хранятся локально · KanjiVG: CC BY-SA 3.0</div></div></footer>"""
    return (
        f'<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)} · jishocli</title><style>{CSS}</style>{SETTINGS_BOOT}</head>"
        f"<body{' class=reader-init-theater' if focus else ''}>"
        f'<header class="site-header"><div class="wrap header-inner">'
        f'<button class="burger" onclick="toggleDrawer()" aria-label="Меню" aria-expanded="false">{icon("menu", 18)}</button>'
        f'<a class="brand" href="/"><span class="hanko">辞</span><h1>jishocli<small>日本語</small></h1></a>'
        f'<form class="head-search" action="/search"><input name="q" placeholder="Найти слово…"></form>'
        f'<nav class="nav">{groups}</nav><div class="controls">'
        f'<a class="btn-icon" href="/settings" title="Настройки" aria-label="Настройки">{icon("gear", 15)}</a>'
        f'<button class="btn-icon" onclick="openPalette()" title="Быстрый переход (Ctrl+K)" aria-label="Быстрый переход">{icon("search", 15)}</button>'
        f'<div class="palette-wrap"><button class="btn-icon" onclick="togglePalette()" title="Акцент">{icon("palette")}</button>'
        f'<div class="palette" id="palette">{swatches}</div></div>'
        f'<label class="theme-toggle"><input id="theme-dark" type="checkbox" onchange="theme(this.checked)">'
        f'<i class="switch"></i>тема</label></div></div></header>'
        f'<div class="overlay" id="drawer-overlay" onclick="toggleDrawer()"></div>'
        f'<aside class="drawer" id="drawer"><div class="drawer-head"><b>Навигация</b>'
        f'<button class="btn-icon" onclick="toggleDrawer()">{icon("close")}</button></div>{drawer}</aside>'
        f'<div id="loadbar"></div>'
        f'<main class="wrap"><audio id="tts-audio" preload="none"></audio>{trail}{body}</main>{footer}'
        f'<div id="toast"></div>'
        f'<div id="palette-dialog" class="cmd"><div class="cmd-box">'
        f'<input id="cmd-input" placeholder="Раздел, страница или действие…" autocomplete="off" '
        f'aria-label="Быстрый переход"><div id="cmd-list" class="cmd-list"></div>'
        f'<div class="cmd-foot"><span>↑↓ — выбор</span><span>Enter — открыть</span>'
        f"<span>Esc — закрыть</span></div></div></div>"
        f'<div id="shortcuts"><h3>Горячие клавиши</h3>'
        f'<p class="muted">Ctrl/⌘ + K — быстрый переход<br>← / → — страницы манги<br>F — театральный режим<br>B — закладка<br>'
        f"O — OCR страницы<br>T — перевод<br>? — эта справка<br>Esc — закрыть</p>"
        f'<p style="text-align:center"><button class="btn ghost sm" onclick="toggleShortcuts()">Закрыть</button></p></div>'
        f'<div id="trans-panel"><div style="display:flex;justify-content:space-between">'
        f'<b>Перевод</b><button class="btn-icon" onclick="closeTrans()">{icon("close", 14)}</button></div>'
        f'<div id="trans-body"></div></div>'
        f"{TESSERACT_SCRIPT if ocr else ''}"
        f"<script>window.PALETTE_ITEMS={palette_json};</script><script>{JS}</script></body></html>"
    ).encode()


def lead(title: str, subtitle: str = "", form: str = "") -> str:
    return (
        f'<div class="lead"><h2>{title}</h2>'
        + (f"<p>{subtitle}</p>" if subtitle else "")
        + form
        + "</div>"
    )


def search_form(
    action: str, value: str = "", placeholder: str = "слово или фраза", extra: str = ""
) -> str:
    return (
        f'<form class="search" action="{action}"><input name="q" value="{esc(value)}" '
        f'placeholder="{esc(placeholder)}">{extra}<button class="btn sm">{icon("search")} Найти</button></form>'
    )


def vocab_html(rows: list[dict]) -> str:
    if not rows:
        return '<p class="muted">Не удалось выделить слова.</p>'
    out = ""
    for v in rows:
        out += f"""<div class="result"><h3>{esc(v["word"])} <span class="muted">{esc(v["reading"])}</span>{speak_btn(v["word"])}</h3>
<div class="roma">{esc(v["romaji"])} {trans_buttons(v["word"])}</div><p>{esc(v["pos"])} · {esc(v["meaning"] or "—")}</p>
<form method="post" action="/card"><input type="hidden" name="word" value="{esc(v["base"])}">
<input type="hidden" name="reading" value="{esc(v["reading"])}"><input type="hidden" name="meaning" value="{esc(v["meaning"])}">
<button class="btn ghost sm">{icon("plus")} В карточки</button></form></div>"""
    return out


def quiz_html(questions: list[dict]) -> str:
    out = f'<div class="score" id="quiz-score">Отвечено: 0 / {len(questions)} · ошибок: 0</div>'
    for i, q in enumerate(questions):
        speak = speak_btn(q["speak"], big=q["kind"] == "audio") if q["speak"] else ""
        if q.get("mode") == "recall":
            controls = (
                '<div class="recall-row"><input class="recall-input" placeholder="Введите ответ">'
                '<button class="btn sm" onclick="checkRecall(this)">Проверить</button></div>'
            )
        else:
            controls = (
                '<div class="opts">'
                + "".join(
                    f'<label><input type="radio" name="q{i}" value="{esc(o)}"><span>{esc(o)}</span></label>'
                    for o in q["options"]
                )
                + "</div>"
            )
        out += (
            f'<div class="quiz-q" data-answer="{esc(q["answer"])}" data-prompt="{esc(q["prompt"])}" '
            f'data-explain="{esc(q["explain"])}" data-speak="{esc(q.get("speak") or "")}">'
            f'<span class="tag">{i + 1} · {q["kind"]}</span>{speak}'
            f'<p style="font-size:17px;margin:6px 0 0">{esc(q["prompt"])}</p>{controls}'
            f'<div class="explain"></div></div>'
        )
    return out


def word_menu(word: str, reading: str = "", meaning: str = "") -> str:
    first_kanji = next((c for c in word if "\u4e00" <= c <= "\u9fff"), "")
    first_char = word[:1]
    actions = (
        f'<div class="menu-row">{speak_btn(word)}{trans_buttons(word)}'
        f'<a class="trans-btn" href="/quiz?type=vocab">тест</a>'
        + (
            f'<a class="trans-btn" href="/kanji?q={esc(first_kanji)}">кандзи</a>'
            if first_kanji
            else ""
        )
        + f'<a class="trans-btn" href="/draw?q={esc(first_char)}">писать</a></div>'
        f'<form method="post" action="/card"><input type="hidden" name="word" value="{esc(word)}">'
        f'<input type="hidden" name="reading" value="{esc(reading)}">'
        f'<input type="hidden" name="meaning" value="{esc(meaning)}">'
        f'<button class="btn ghost sm">{icon("plus")} в карточки</button></form>'
    )
    return f'<details class="word-menu"><summary>Действия со словом</summary>{actions}</details>'


class Handler(BaseHTTPRequestHandler):
    store = Store()

    def log_message(self, *_):
        return

    def send(
        self,
        content: bytes,
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
        extra: dict | None = None,
    ):
        headers = dict(extra or {})
        if (
            len(content) > 1024
            and "gzip" in self.headers.get("Accept-Encoding", "")
            and content_type.startswith(("text/", "application/json"))
        ):
            content = gzip.compress(content)
            headers["Content-Encoding"] = "gzip"
            headers["Vary"] = "Accept-Encoding"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(content)

    def redirect(self, location: str):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path = urlparse(self.path).path
        LOGGER.info("POST %s", path)
        if path == "/ocr":
            return self.ocr_post(body)
        data = parse_qs(body.decode("utf-8", "replace"))
        if path == "/studio":
            return self.studio_build(data)
        if path == "/complete":
            complete(self.store, data.get("id", ["01"])[0])
            return self.redirect(f"/lesson/{data.get('id', ['01'])[0]}")
        if path == "/card":
            Handler.store.reload()
            added = Handler.store.add(
                {
                    "word": data.get("word", [""])[0],
                    "reading": data.get("reading", [""])[0],
                    "meaning": data.get("meaning", [""])[0],
                    "source": "web",
                }
            )
            flag = "saved=1" if added else "exists=1"
            tab = data.get("tab", [""])[0]
            if tab and tab in {"manual", "generator", "check", "data"}:
                return self.redirect(f"/cards?tab={tab}&{flag}")
            target = (
                data.get("next", [""])[0].strip()
                or urlparse(self.headers.get("Referer", "")).path
            )
            if not target.startswith("/"):
                target = "/cards"
            anchor = "#daily" if data.get("source", [""])[0] == "daily" else ""
            sep = "&" if "?" in target else "?"
            return self.redirect(f"{target}{sep}{flag}{anchor}")
        if path == "/review":
            word = data.get("word", [""])[0]
            card = next((c for c in self.store.cards if c.get("word") == word), None)
            if card:
                self.store.review(card, int(data.get("quality", ["3"])[0]))
            return self.redirect("/study")
        if path == "/learn-text":
            return self.learn_page(text=data.get("text", [""])[0])
        if path == "/generate-cards":
            return self.generate_cards(data.get("text", [""])[0])
        if path == "/exam/start":
            level = data.get("level", ["MIXED"])[0]
            try:
                count = min(max(int(data.get("count", ["20"])[0]), 5), 40)
            except ValueError:
                count = 20
            return self.exam_page(questions=exam_engine.generate_exam(level, count))
        if path == "/conversation/check":
            scenario = convo_engine.get_scenario(data.get("scenario", [""])[0])
            if not scenario:
                return self.send(
                    page("Ошибка", lead("Общение", "Сценарий не найден.")), 400
                )
            chosen = [data.get(f"a{i}", [""])[0] for i in range(len(scenario["turns"]))]
            return self.conversation_result(
                scenario, convo_engine.evaluate(scenario, chosen)
            )
        if path == "/exam/submit":
            try:
                questions = json.loads(data.get("questions", ["[]"])[0])
                answers = {
                    k[2:]: v[0]
                    for k, v in data.items()
                    if k.startswith("q") and k[2:].isdigit()
                }
                return self.exam_result(exam_engine.evaluate(questions, answers))
            except (ValueError, TypeError):
                return self.send(
                    page("Ошибка", lead("Экзамен", "Не удалось проверить ответы.")), 400
                )
        if path == "/cards/bulk":
            saved = 0
            for raw in data.get("cards", []):
                try:
                    card = json.loads(raw)
                except ValueError:
                    continue
                if self.store.add(
                    {
                        "word": card.get("word", ""),
                        "reading": card.get("reading", ""),
                        "meaning": card.get("meaning", ""),
                        "romaji": card.get("romaji", ""),
                        "source": "generator",
                    }
                ):
                    saved += 1
            return self.redirect(f"/cards?saved={saved}")
        if path == "/cards/import":
            try:
                added = self.store.import_json(data.get("data", [""])[0])
                return self.redirect(f"/cards?saved={added}")
            except (ValueError, TypeError) as exc:
                return self.send(page("Импорт", lead("Импорт", esc(exc))), 400)
        if path == "/goal":
            self.store.set_goal(int(data.get("goal", ["10"])[0] or 10))
            return self.redirect("/stats")
        if path == "/mistakes/clear":
            self.store.clear_mistakes()
            return self.redirect("/mistakes")
        if path == "/lesson-note":
            lesson_id = data.get("id", [""])[0]
            if lesson_id:
                self.store.set_lesson_note(lesson_id, data.get("note", [""])[0])
            return self.redirect(f"/lesson/{lesson_id}" if lesson_id else "/learn")
        return self.send(page("404", lead("Не найдено")), 404)

    def do_GET(self):
        parsed = urlparse(self.path)
        path, q = parsed.path, parse_qs(parsed.query)
        LOGGER.info("GET %s", self.path)
        routes = {
            "/": lambda: self.home(q),
            "/learn": lambda: self.courses(q),
            "/search": lambda: self.search(q),
            "/translate": lambda: self.translate_page(
                q.get("q", [""])[0], q.get("to", [""])[0]
            ),
            "/kana": lambda: self.kana_index(),
            "/hiragana": lambda: self.kana_page("hira"),
            "/katakana": lambda: self.kana_page("kata"),
            "/kanji": lambda: self.kanji(q.get("q", [""])[0]),
            "/draw": lambda: self.draw(q.get("q", [""])[0]),
            "/write": lambda: self.write_page(q),
            "/exam": lambda: self.exam_page(),
            "/quiz": lambda: self.quiz_page(q),
            "/ocr": lambda: self.ocr_page(),
            "/anime": lambda: self.media("anime", q),
            "/manga": lambda: self.media("manga", q),
            "/title": lambda: self.title_detail(
                q.get("kind", ["anime"])[0], q.get("id", [""])[0]
            ),
            "/books": lambda: self.books(q),
            "/book/read": lambda: self.book_read(q),
            "/reader": lambda: self.reader_search(q),
            "/read": lambda: self.read(q),
            "/vocab": lambda: self.learn_page(
                kind=q.get("kind", [""])[0],
                media_id=q.get("id", [""])[0],
                text=q.get("text", [""])[0],
            ),
            "/words": lambda: self.words(q),
            "/cards": lambda: self.cards(q),
            "/study": lambda: self.study(q.get("tag", [""])[0]),
            "/random": lambda: self.random_word_page(q),
            "/builder": lambda: self.builder_page(q),
            "/shadowing": lambda: self.shadowing_page(),
            "/conversation": lambda: self.conversation_page(q),
            "/flashcards": lambda: self.flashcards_page(q.get("tag", [""])[0]),
            "/mistakes": lambda: self.mistakes_page(),
            "/pronunciation": lambda: self.pronunciation_page(q),
            "/tips": lambda: self.tips_page(),
            "/settings": lambda: self.settings_page(),
            "/history": lambda: self.history_page(),
            "/favorites": lambda: self.favorites_page(),
            "/stats": lambda: self.stats(),
            "/facts": lambda: self.facts(q.get("q", [""])[0]),
            "/studio": lambda: self.studio(q),
            "/api/translate": lambda: self.api_translate(q),
            "/api/tts": lambda: self.tts(q),
            "/image": lambda: self.image(q.get("url", [""])[0]),
            "/download": lambda: self.download(q),
        }
        try:
            if path.startswith("/lesson/"):
                return self.lesson_page(path.rsplit("/", 1)[1])
            if path.startswith("/studio/files/"):
                return self.studio_file(path)
            if path.startswith("/studio/download/"):
                return self.studio_download(path.rsplit("/", 1)[1])
            if path == "/export.csv":
                return self.send(
                    self.store.export_csv().encode(),
                    content_type="text/csv; charset=utf-8",
                    extra={
                        "Content-Disposition": 'attachment; filename="jishocli-cards.csv"'
                    },
                )
            if path == "/export.anki":
                return self.send(
                    self.store.export_anki().encode(),
                    content_type="text/plain; charset=utf-8",
                    extra={
                        "Content-Disposition": 'attachment; filename="jishocli-cards.txt"'
                    },
                )
            if path == "/export.md":
                return self.send(
                    self.store.export_markdown().encode(),
                    content_type="text/markdown; charset=utf-8",
                    extra={
                        "Content-Disposition": 'attachment; filename="jishocli-cards.md"'
                    },
                )
            if path == "/export.json":
                return self.send(
                    self.store.export_json().encode(),
                    content_type="application/json; charset=utf-8",
                    extra={
                        "Content-Disposition": 'attachment; filename="jishocli-cards.json"'
                    },
                )
            if path in routes:
                return routes[path]()
            self.send(
                page("404", lead("Страница не найдена", '<a href="/">На главную</a>')),
                404,
            )
        except Exception as exc:
            LOGGER.exception("Request failed: %s", self.path)
            self.send(page("Ошибка", lead("Не удалось загрузить", esc(exc))), 502)

    # --- main pages -----------------------------------------------------------

    def home(self, q=None):
        q = q or {}
        p = course_progress(self.store, "START")
        jp, reading, ru = daily_word()
        notice = ""
        if q.get("saved", [""])[0]:
            notice = (
                '<p class="notice ok">Слово дня добавлено в карточки. '
                '<a href="/cards">Открыть карточки</a></p>'
            )
        elif q.get("exists", [""])[0]:
            notice = (
                '<p class="notice warn">Это слово уже есть в карточках — повторять его '
                "можно на странице повторения.</p>"
            )
        body = (
            notice
            + f"""<section class="hero"><span class="hero-glow"></span><span class="kanji-bg">学</span>
<h1>Японский,<br>понятно.</h1><p>Словарь, курсы с нуля, OCR, читалка манги и карточки в одном месте.</p>
<div class="actions"><a class="btn" href="/learn">{icon("book")} Начать обучение</a>
<a class="btn ghost" href="/ocr">{icon("ocr")} Распознать текст</a>
<a class="btn ghost" href="/quiz">{icon("quiz")} Проверить себя</a></div></section>"""
        )
        body += f"""<div class="panel daily"><span class="tag">слово дня</span><div class="jp">{jp}{speak_btn(jp)}</div>
<div class="roma">{esc(reading_romaji(reading))} {trans_buttons(jp)}</div>
<p class="muted">{esc(reading)} · {esc(ru)}</p>
<form method="post" action="/card"><input type="hidden" name="source" value="daily">
<input type="hidden" name="next" value="/"><input type="hidden" name="word" value="{esc(jp)}">
<input type="hidden" name="reading" value="{esc(reading)}"><input type="hidden" name="meaning" value="{esc(ru)}">
<button class="btn sm">{icon("plus")} В карточки</button></form>
<p class="muted small">Карточка появится в разделе «Карточки» и попадёт в сегодняшнее повторение.</p></div>"""
        body += '<div class="bookmarks"><h2 class="section">Избранное</h2><div id="favs-list"></div></div>'
        body += (
            '<div class="bookmarks" id="home-progress-wrap" style="display:none">'
            '<h2 class="section">Продолжить чтение</h2><div id="home-progress"></div></div>'
        )
        body += '<h2 class="section">Что хотите сделать?</h2><div class="grid">'
        tiles = [
            (
                "/learn",
                "book",
                "Курсы с нуля",
                f"{p['done']}/{p['total']} уроков START пройдено",
            ),
            ("/hiragana", "language", "Хирагана", "Все знаки с озвучкой"),
            ("/katakana", "language", "Катакана", "Азбука заимствований"),
            ("/ocr", "ocr", "OCR текста", "Распознать фото или страницу"),
            ("/draw", "pen", "Письмо", "Кандзи и азбуки, оценка схожести"),
            (
                "/write",
                "layers",
                "Слова и фразы",
                "Пишите слова по знакам с общей оценкой",
            ),
            ("/reader", "reader", "Читалка манги", "Закладки, оригинал и переводы"),
            ("/quiz?type=audio", "volume", "Аудио-тесты", "Слушайте и выбирайте"),
            (
                "/mistakes",
                "info",
                "Дневник ошибок",
                f"{len(self.store.data.get('mistakes', []))} записей — разберите слабые места",
            ),
            (
                "/lesson/LISTEN-01",
                "headphones",
                "Аудирование",
                "Курс на слух: мора, っ, ん, сокращения",
            ),
            (
                "/study",
                "cards",
                "Повторение",
                f"{len(self.store.cards)} карточек, серия {self.store.streak()} дн.",
            ),
            (
                "/studio",
                "sparkle",
                "Студия сайтов",
                "Фан-сайт на трёх языках с галереей и озвучкой",
            ),
        ]
        for href, ico, title, sub in tiles:
            body += (
                f'<a class="card" href="{href}"><div class="ico">{icon(ico, 24)}</div>'
                f"<h3>{title}</h3><p>{sub}</p></a>"
            )
        self.send(page("Главная", body + "</div>", "/"))

    def courses(self, q):
        course_id = q.get("course", ["START"])[0]
        course = course_by_id(course_id) or COURSES[0]
        tabs = "".join(
            f'<a class="{"active" if c["id"] == course["id"] else ""}" '
            f'href="/learn?course={c["id"]}">{c["title"]}</a>'
            for c in COURSES
        )
        p = course_progress(self.store, course["id"])
        cards = ""
        for i, item in enumerate(course["lessons"], 1):
            done = (
                item["id"] if "-" in item["id"] else f"N5-{str(item['id']).zfill(2)}"
            ) in p["ids"]
            cards += (
                f'<a class="card" href="/lesson/{item["id"]}" style="animation-delay:{min(i * 20, 300)}ms">'
                f'<span class="tag">{item["id"]} · {item["kind"]}</span><h3>{esc(item["title"])}</h3>'
                f"<p>{'Пройдено' if done else 'Открыть урок'}</p></a>"
            )
        done_count, total_count = p["done"], p["total"]
        subtitle = f"{done_count} из {total_count} уроков курса {esc(course['title'])}"
        body = (
            lead("Курсы японского", subtitle)
            + f'<div class="progress"><i style="width:{100 * done_count // max(total_count, 1)}%"></i></div>'
            f'<div class="tabs">{tabs}</div><div class="grid">{cards}</div>'
        )
        self.send(page("Курсы", body, "/learn"))

    def lesson_page(self, lesson_id):
        item = get_lesson(lesson_id)
        if not item:
            return self.send(page("404", lead("Урок не найден")), 404)
        nav = lesson_neighbors(lesson_id)
        course = nav["course"] if nav else COURSES[0]
        selector = "".join(
            f'<option value="{l["id"]}"{" selected" if l["id"] == item["id"] else ""}>'
            f"{l['id']} · {l['title']}</option>"
            for l in course["lessons"]
        )
        prev = (
            f'<a class="btn ghost sm" href="/lesson/{nav["prev"]}">{icon("left")} Назад</a>'
            if nav and nav["prev"]
            else '<span class="muted">Начало курса</span>'
        )
        nxt = (
            f'<a class="btn sm" href="/lesson/{nav["next"]}">Далее {icon("right")}</a>'
            if nav and nav["next"]
            else '<span class="muted">Курс завершён</span>'
        )
        course_tabs = "".join(
            f'<a class="{"active" if c["id"] == course["id"] else ""}" '
            f'href="/learn?course={c["id"]}">{c["title"]}</a>'
            for c in COURSES
        )
        quiz_items = quiz_engine.from_lesson_quiz(item["quiz"], seed=7)
        links = "".join(link(url, name) for name, url in item["links"])
        order = item.get("word_order")
        if order:
            tiles = list(order["tokens"])
            random.Random(sum(ord(c) for c in item["id"])).shuffle(tiles)
            builder = (
                f'<div class="builder" data-answer="{esc(order["answer"])}"><h3>Соберите предложение</h3>'
                f'<div class="builder-tiles">'
                + "".join(
                    f'<button type="button" data-word="{esc(t)}" onclick="buildWord(this)">{esc(t)}</button>'
                    for t in tiles
                )
                + '</div><div class="builder-target"></div>'
                '<div class="actions" style="justify-content:flex-start">'
                '<button class="btn sm" onclick="checkBuilder(this)">Проверить</button>'
                '<button class="btn ghost sm" onclick="resetBuilder(this)">Сбросить</button></div>'
                '<p class="builder-result"></p></div>'
            )
        else:
            builder = ""
        from .language import analyze

        seen, word_rows = set(), ""
        dialogue_lines = ""
        for line in item["practice"].split("\n"):
            if not line.strip():
                continue
            dialogue_lines += (
                f'<div class="panel" style="margin:0 0 10px">{esc(line)}'
                f'{speak_btn(line)}<button class="trans-btn" onclick="speakSlow(this.dataset.t)" '
                f'data-t="{esc(line)}">медленно</button>{trans_buttons(line)}</div>'
            )
        for token in analyze(item["practice"]):
            base = token["base"]
            if base in seen or len(base) < 2:
                continue
            seen.add(base)
            word_rows += (
                f'<div class="result"><h3>{esc(token["word"])} {speak_btn(token["word"])}</h3>'
                f'<div class="roma">{esc(token["reading"])} · {esc(token["romaji"])}</div>'
                f'<p class="muted">{esc(token["pos"])}</p>{word_menu(token["word"], token["reading"], "")}</div>'
            )
            if len(seen) >= 10:
                break
        body = f"""<div class="tabs">{course_tabs}</div>
<div class="panel" style="max-width:820px;margin:0 auto 20px"><span class="tag">{course["title"]}</span>
<h3 style="margin:4px 0 8px;font:22px Georgia,serif">Урок {nav["index"] + 1 if nav else 1} из {nav["total"] if nav else 1}</h3>
<div class="actions" style="justify-content:space-between">{prev}
<select onchange="if(this.value)location.href='/lesson/'+this.value" style="max-width:340px">{selector}</select>{nxt}</div></div>
<article class="lesson"><span class="tag">{item["id"]} · {item["kind"]}</span><h2>{esc(item["title"])}</h2>
<div class="tabs"><button class="tab-view active" onclick="switchView('lesson',this)">Урок</button>
<button class="tab-view" onclick="switchView('practice',this)">Практика</button>
<button class="tab-view" onclick="switchView('dialogue',this)">Диалог</button>
<button class="tab-view" onclick="switchView('audio',this)">Аудио</button>
<button class="tab-view" onclick="switchView('test',this)">Тест</button>
<button class="tab-view" onclick="switchView('words',this)">Слова</button></div>
<div class="view active" id="view-lesson">
<h3>Цель</h3><p>{voice_text(item["goal"])}</p>
<h3>Объяснение</h3><p>{voice_text(item["text"])}</p>
<h3>Грамматика</h3><p>{voice_text(item["grammar"])}</p>
<h3>Синтаксис</h3><p>{voice_text(item["syntax"])}</p>
<h3>Произношение</h3><p class="roma">{esc(item["pronunciation"])}{speak_btn(item["pronunciation"], big=True)}</p></div>
<div class="view" id="view-practice"><h3>Примеры</h3><div class="practice">{voice_text(item["practice"])}</div>{builder}</div>
<div class="view" id="view-dialogue"><h3>Диалог и реплики</h3>{dialogue_lines}</div>
<div class="view" id="view-audio"><h3>Аудиотренировка</h3>
<p class="muted">Слушайте в обычном и замедленном темпе, повторяйте вслух. Кнопки перевода помогут проверить смысл.</p>
<p class="roma">{esc(item["pronunciation"])}{speak_btn(item["pronunciation"], big=True)}</p>
{dialogue_lines}</div>
<div class="view" id="view-test"><h3>Тест урока</h3>{quiz_html(quiz_items)}
<div id="quiz-summary"></div>
<p><button class="btn ghost sm" onclick="showQuizResult()">{icon("check")} Показать результат</button>
<a href="/quiz?type=grammar" class="btn ghost sm">{icon("quiz")} Случайный тест</a></p></div>
<div class="view" id="view-words"><h3>Слова урока</h3>{word_rows or '<p class="muted">Слов не найдено.</p>'}</div>
<h3>Источники</h3><div>{links}</div>
<h3>Мои заметки</h3>
<form method="post" action="/lesson-note"><input type="hidden" name="id" value="{item["id"]}">
<textarea name="note" rows="3" style="width:100%" placeholder="Что запомнить из этого урока">{esc(self.store.lesson_note(item["id"]))}</textarea>
<p><button class="btn ghost sm">{icon("pen")} Сохранить заметку</button></p></form>
<form method="post" action="/complete"><input type="hidden" name="id" value="{item["id"]}">
<p><button class="btn sm">{icon("check")} Отметить пройденным</button></p></form></article>"""
        self.send(page(item["title"], body, "/learn"))

    def search(self, q):
        tab = q.get("tab", ["words"])[0]
        text = q.get("q", [""])[0]
        tabs = "".join(
            f'<a class="{"active" if t == tab else ""}" href="/search?tab={t}&q={esc(text)}">{label}</a>'
            for t, label in (
                ("words", "Слова"),
                ("anime", "Аниме"),
                ("manga", "Манга"),
                ("facts", "Факты"),
            )
        )
        actions = {
            "words": "/search",
            "anime": "/anime",
            "manga": "/manga",
            "facts": "/facts",
        }
        extra = (
            f'<input type="hidden" name="tab" value="{tab}">'
            if tab in {"anime", "manga", "facts"}
            else ""
        )
        body = lead(
            "Поиск",
            "Слова, произведения и статьи о Японии.",
            f'<form class="search" action="{actions.get(tab, "/search")}"><input name="q" '
            f'value="{esc(text)}" placeholder="Что ищем?">{extra}'
            f'<button class="btn sm">{icon("search")} Найти</button></form>',
        )
        body += f'<div class="tabs">{tabs}</div>'
        if text:
            if tab == "words":
                for row in search_jisho(text)[:8]:
                    jp = row.get("japanese", [{}])[0]
                    word = jp.get("word") or jp.get("reading", "?")
                    reading = jp.get("reading", "")
                    gloss = "; ".join(
                        m
                        for s in row.get("senses", [])
                        for m in s.get("english_definitions", [])
                    )
                    body += f"""<div class="result"><h3>{esc(word)} <span class="muted">{esc(reading)}</span>{speak_btn(word)}</h3>
<div class="roma">{esc(reading_romaji(reading or word))} {trans_buttons(word)}</div><p>{esc(gloss)}</p>
{word_menu(word, reading, gloss)}</div>"""
            elif tab == "facts":
                for row in search_topics(text, "ru", 5):
                    body += f'<div class="result"><h3>{esc(row.get("title", ""))}</h3><p>{esc(row.get("extract", ""))}</p>{link(row.get("fullurl", "#"), "Wikipedia")}</div>'
            else:
                for row in search_media(text, tab, 6):
                    body += f'<div class="result"><h3>{esc(row.get("title", "—"))}</h3><p>{esc((row.get("synopsis") or "")[:250])}</p></div>'
        self.send(page("Поиск", body, "/search"))

    def translate_page(self, text, target):
        options = "".join(
            f'<option value="{value}"{" selected" if value == target else ""}>{label}</option>'
            for value, label in (
                ("", "авто"),
                ("ru", "русский"),
                ("ja", "японский"),
                ("en", "английский"),
            )
        )
        form = (
            f'<form class="search trans-form" action="/translate">'
            f'<textarea name="q" rows="3" placeholder="ありがとう / Спасибо / Thank you">{esc(text)}</textarea>'
            f'<div class="trans-row"><select name="to" id="trans-to">{options}</select>'
            f'<button class="btn sm">{icon("language")} Перевести</button>'
            f'<button type="button" class="btn ghost sm" onclick="clearTranslate()">Очистить</button></div></form>'
        )
        body = lead(
            "Перевод",
            "Длинный текст делится на предложения и переводится по частям. "
            "Разбор Janome показывает слова, чтения и ромадзи.",
            form,
        )
        if text:
            source = detect_language(text)
            dest = target or ("ru" if source == "ja" else "ja")
            result = translate(text, source, dest)
            dest_label = {"ru": "русский", "ja": "японский", "en": "английский"}.get(
                dest, dest
            )
            payload = html.escape(
                json.dumps(
                    {"text": text, "result": result, "source": source, "target": dest},
                    ensure_ascii=False,
                ),
                quote=True,
            )
            body += (
                f'<span data-translation="{payload}"></span>'
                f'<div class="result trans-card"><span class="tag">{source} → {esc(dest_label)}'
                f"{' · по частям' if len(text.encode('utf-8')) > 500 else ''}</span>"
                f'<div class="jp" style="font-size:20px;color:var(--muted)">{esc(text)}</div>'
                f'<h2 class="trans-result">{esc(result)}{speak_btn(result, big=True)}'
                f'<button class="trans-btn" onclick="speakSlow(this.dataset.t)" '
                f'data-t="{esc(result)}">медленно</button></h2>'
            )
            if dest == "ja":
                body += f'<div class="roma">{esc(phrase_romaji(result))}</div>'
            body += (
                f'<div class="actions" style="justify-content:flex-start">'
                f'<button class="btn ghost sm" onclick="copyText(this.dataset.t)" '
                f'data-t="{esc(result)}">{icon("copy")} Копировать</button>'
                f'<button class="btn ghost sm" onclick="copyText(this.dataset.t)" '
                f'data-t="{esc(text)}">Копировать оригинал</button>'
                f"{trans_buttons(result)}</div>"
            )
            card_word = text if source == "ja" else result
            card_meaning = result if source == "ja" else text
            body += (
                f'<form method="post" action="/card" class="actions" style="justify-content:flex-start">'
                f'<input type="hidden" name="word" value="{esc(card_word)}">'
                f'<input type="hidden" name="meaning" value="{esc(card_meaning)}">'
                f'<button class="btn ghost sm">{icon("plus")} Фразу в карточки</button></form>'
            )
            if source == "ja":
                from .language import analyze

                rows = analyze(text)
                body += (
                    '<h3>Разбор</h3><div class="word-grid">'
                    + "".join(
                        f'<div class="word-chip"><b>{esc(r["word"])}</b>'
                        f'<span class="roma">{esc(r["romaji"])}</span>'
                        f'<span class="muted">{esc(r["reading"])} · {esc(r["pos"])}</span>'
                        f"{speak_btn(r['word'])}</div>"
                        for r in rows[:24]
                    )
                    + "</div>"
                )
            body += "</div>"
        body += '<h2 class="section">История</h2><div id="trans-history" class="history-list"></div>'
        self.send(page("Перевод", body, "/translate"))

    def kana_index(self):
        body = lead(
            "Азбуки", "Хирагана и катакана — отдельно, с произношением и рисованием."
        )
        body += f"""<div class="grid"><a class="card" href="/hiragana"><div class="ico">{icon("language", 24)}</div><h3>Хирагана</h3><p>Основная азбука.</p></a>
<a class="card" href="/katakana"><div class="ico">{icon("language", 24)}</div><h3>Катакана</h3><p>Заимствования и имена.</p></a>
<a class="card" href="/draw?q=%E3%81%82"><div class="ico">{icon("pen", 24)}</div><h3>Рисование азбуки</h3><p>Порядок черт и оценка.</p></a></div>"""
        self.send(page("Азбуки", body, "/kana"))

    def kana_page(self, script):
        title = "Хирагана" if script == "hira" else "Катакана"
        body = lead(title, "Нажмите на знак, чтобы услышать произношение.")
        for name, table in (
            ("Базовые знаки", kana.BASIC),
            ("Дакутэн и хандакутэн", kana.DAKUTEN),
            ("Ёон", kana.YOON),
        ):
            cells = ""
            for h, k, r, hint in table:
                char = h if script == "hira" else k
                other = k if script == "hira" else h
                cells += (
                    f'<div class="kana-cell" onclick="speak(\'{char}\')" title="{esc(hint)}">'
                    f'<div class="big">{char}</div><div class="sub">{other}</div><div class="r">{r}</div></div>'
                )
            body += (
                f'<h2 class="section">{name}</h2><div class="kana-grid">{cells}</div>'
            )
        other = "/katakana" if script == "hira" else "/hiragana"
        body += (
            f'<div class="actions"><a class="btn ghost" href="{other}">Другая азбука</a>'
            f'<a class="btn ghost" href="/draw?q={"あ" if script == "hira" else "ア"}">Рисовать</a>'
            f'<a class="btn" href="/quiz?type=audio">Аудио-тест</a></div>'
        )
        self.send(
            page(title, body, f"/{('hiragana' if script == 'hira' else 'katakana')}")
        )

    def kanji(self, character):
        body = lead(
            "Кандзи",
            "Значения, чтения и порядок черт.",
            search_form("/kanji", character, "学"),
        )
        if character:
            if len(character) != 1 or not ("一" <= character <= "龯"):
                raise ValueError("Введите один иероглиф")
            info = kanji_info(character)
            on = ", ".join(info.get("on_readings", []))
            kun = ", ".join(info.get("kun_readings", []))
            path = save_svg(character, self.store.path.parent / f"{character}.svg")
            try:
                strokes = kanji_strokes(character)
                guide = f'<div class="draw-wrap"><div class="draw-guide">{strokes}</div></div>'
                count = strokes.count("<path")
            except ApiError:
                guide, count = "", "—"
            body += f"""<div class="result" style="text-align:center"><div class="jp" style="font-size:56px">{character}{speak_btn(character)}</div>
<div class="roma">{esc(reading_romaji(on + " " + kun))} {trans_buttons(character)}</div>
<p>{esc(", ".join(info.get("meanings", [])))}</p>
<p class="muted">Он: {esc(on)} · Кун: {esc(kun)} · JLPT: {esc(info.get("jlpt", "—"))} · черт: {count}</p>
{guide}<p><a class="btn ghost sm" href="/draw?q={esc(character)}">Потренироваться в письме</a></p>
<p class="muted">SVG сохранён: {esc(path)}</p></div>"""
        self.send(page("Кандзи", body, "/kanji"))

    def write_page(self, q):
        samples = [
            "日本",
            "学校",
            "学生",
            "日本語",
            "こんにちは",
            "ありがとう",
            "東京",
            "私は学生です",
        ]
        text = " ".join((q.get("q", [""])[0] or "日本語").split())[:24]
        chars = [c for c in text if not c.isspace()]
        limited = len(chars) > 10
        chars = chars[:10]
        blocks = ""
        for char in chars:
            try:
                svg = kanji_strokes(char)
            except (ApiError, OSError):
                svg = ""
            guide = (
                f'<div class="draw-guide">{svg}</div>'
                if svg
                else '<div class="draw-guide"><p class="muted small">нет образца</p></div>'
            )
            blocks += (
                f'<div class="draw-block" data-char="{esc(char)}">'
                f'<div class="draw-wrap">{guide}<canvas class="user-canvas"></canvas></div>'
                f'<div class="write-char-label">{esc(char)}</div>'
                f'<p class="write-char-result muted">—</p></div>'
            )
        chips = "".join(
            f'<a class="{"active" if sample == text else ""}" href="/write?q={quote(sample)}">'
            f"{esc(sample)}</a>"
            for sample in samples
        )
        body = lead(
            "Слова и фразы",
            "Пишите слово по знакам: у каждого свой образец и оценка, в конце — общий результат.",
            search_form("/write", text, "日本 / こんにちは"),
        )
        body += f'<div class="chips">{chips}</div>'
        if limited:
            body += '<p class="muted small" style="text-align:center">Показаны первые 10 знаков.</p>'
        body += (
            f'<div class="write-grid" id="write-grid" data-text="{esc(text)}">{blocks}</div>'
            '<div class="actions" style="margin-top:16px">'
            '<button class="btn sm" onclick="checkWriting()">Проверить всё</button>'
            '<button class="btn ghost sm" onclick="clearWriting()">Очистить</button>'
            f'<a class="btn ghost sm" href="/draw?q={quote(chars[0] if chars else "学")}">Один знак</a></div>'
            '<div class="write-total" id="write-total">'
            '<p class="muted">Нарисуйте знаки и нажмите «Проверить всё».</p></div>'
        )
        self.send(page("Слова и фразы", body, "/write"))

    def draw(self, character):
        chips = ""
        for group, chars in (
            ("хирагана", DRAW_SAMPLES[:10]),
            ("катакана", DRAW_SAMPLES[10:20]),
            ("кандзи", DRAW_SAMPLES[20:]),
        ):
            items = "".join(
                f'<a href="/draw?q={c}"{" class=active" if c == character else ""}>{c}</a>'
                for c in chars
            )
            chips += f'<div class="chips"><span class="tag">{group}</span>{items}</div>'
        body = lead(
            "Письмо",
            "Обведите знак, сравните с образцом и получите процент схожести.",
            search_form("/draw", character, "学 / あ / ア"),
        )
        body += chips
        if character:
            if len(character) != 1 or not (
                "一" <= character <= "龯"
                or "\u3041" <= character <= "\u3096"
                or "\u30a1" <= character <= "\u30fa"
            ):
                raise ValueError("Введите один кандзи, кану или катакану")
            strokes = kanji_strokes(character)
            link_info = (
                f'<a href="/kanji?q={esc(character)}"><button class="btn ghost sm">О знаке</button></a>'
                if "一" <= character <= "龯"
                else ""
            )
            body += f"""<div class="draw-wrap"><div class="draw-guide">{strokes}</div>
<canvas id="user-canvas"></canvas><canvas id="diff-canvas" style="display:none"></canvas></div>
<div class="actions"><button class="btn sm" id="draw-check">{icon("check")} Проверить</button>
<button class="btn ghost sm" onclick="animateStrokes()">Порядок черт</button>
<button class="btn ghost sm" onclick="toggleCompare()">Сравнить</button>
<button class="btn ghost sm" onclick="toggleDiff()">Разница</button>
<button class="btn ghost sm" id="draw-clear">Очистить</button>
<button class="btn ghost sm" id="draw-toggle">Образец</button>{link_info}<a class="btn ghost sm" href="/write?q={quote(character)}">Слово или фраза</a></div>
<p class="muted" id="stroke-status" style="text-align:center"></p>
<div class="draw-score" id="draw-result"></div>
<p class="muted" style="text-align:center">Черт: {strokes.count("<path")} · было нарисовано: {len([c for c in character if c])} символ · KanjiVG</p>"""
        self.send(page("Письмо", body, "/draw"))

    def exam_page(self, questions: list[dict] | None = None):
        if not questions:
            levels = "".join(
                f'<option value="{lv}">{lv}</option>'
                for lv in ["MIXED", *exam_engine.LEVELS]
            )
            body = lead(
                "Экзамен JLPT",
                "Демо-тест N5–N1: 20 вопросов, таймер, оценка и разбор слабых мест.",
            )
            body += (
                f'<div class="panel" style="max-width:520px;margin:auto"><form method="post" action="/exam/start">'
                f'<p><select name="level">{levels}</select></p>'
                f'<p><input name="count" type="number" min="5" max="40" value="20"></p>'
                f'<p class="muted">Вопросы перемешаны по уровням и навыкам. Время: 1 минута на 2 вопроса.</p>'
                f'<p><button class="btn">{icon("quiz")} Начать экзамен</button></p></form></div>'
            )
            return self.send(page("Экзамен", body, "/exam"))
        seconds = max(len(questions) * 30, 60)
        embedded = html.escape(json.dumps(questions, ensure_ascii=False), quote=True)
        body = lead(
            "Экзамен JLPT", f"{len(questions)} вопросов · {seconds // 60} минут"
        )
        body += f'<div class="exam-timer" id="exam-timer">{seconds // 60}:00</div>'
        body += (
            f'<form id="exam-form" method="post" action="/exam/submit" style="max-width:780px;margin:auto">'
            f'<input type="hidden" name="questions" value="{embedded}">'
        )
        for item in questions:
            opts = "".join(
                f'<label><input type="radio" name="q{item["number"]}" value="{esc(o)}"><span>{esc(o)}</span></label>'
                for o in item["options"]
            )
            speak = speak_btn(item["speak"]) if item["speak"] else ""
            body += (
                f'<div class="quiz-q"><span class="tag">{item["number"]} · {item["level"]} · '
                f"{exam_engine.SKILLS[item['skill']]}</span>{speak}"
                f'<p style="font-size:17px;margin:6px 0 0">{esc(item["prompt"])}</p>'
                f'<div class="opts">{opts}</div></div>'
            )
        body += '<p style="text-align:center"><button class="btn">Завершить и увидеть результат</button></p></form>'
        body += f"<script>startExamTimer({seconds})</script>"
        self.send(page("Экзамен", body, "/exam"))

    def exam_result(self, result: dict):
        body = lead(
            "Результат экзамена",
            f"Оценка {result['grade']} · ориентировочный уровень {result['estimate']}",
        )
        body += (
            f'<div class="panel" style="max-width:780px;margin:0 auto"><div style="text-align:center">'
            f'<div style="font:52px Georgia,serif;color:var(--accent)">{result["percent"]}%</div>'
            f'<p class="muted">{result["correct"]} из {result["total"]}</p></div>'
            f'<div class="progress"><i style="width:{result["percent"]}%"></i></div>'
        )
        body += '<h3>По навыкам</h3><div class="meta">'
        for skill, pct in result["accuracy"].items():
            body += f"<div><b>{exam_engine.SKILLS[skill]}</b>{pct}%</div>"
        body += '</div><h3>По уровням</h3><div class="meta">'
        for level, pct in result["levels"].items():
            body += (
                f"<div><b>{level}</b>{str(pct) + '%' if pct is not None else '—'}</div>"
            )
        body += "</div>"
        body += (
            "<h3>Сильные стороны</h3><p>"
            + ", ".join(exam_engine.SKILLS[s] for s, _ in result["strongest"])
            + "</p>"
        )
        body += (
            "<h3>Слабые стороны</h3><p>"
            + ", ".join(exam_engine.SKILLS[s] for s, _ in result["weakest"])
            + "</p>"
        )
        body += (
            "<h3>Что подучить</h3><ul>"
            + "".join(f"<li>{esc(t)}</li>" for t in result["recommendations"])
            + "</ul>"
        )
        body += '<p><a class="btn ghost" href="/learn">Перейти к урокам</a> <a class="btn ghost" href="/cards">Карточки</a></p></div>'
        body += '<h2 class="section">Разбор ответов</h2>'
        for item in result["details"]:
            if not item["ok"]:
                self.store.add_mistake(
                    item["prompt"], item["answer"], item["chosen"], "exam"
                )
            speak = speak_btn(item["speak"]) if item["speak"] else ""
            body += (
                f'<div class="result"><span class="tag">{item["number"]} · {item["level"]} · '
                f"{'верно' if item['ok'] else 'ошибка'}</span><p>{esc(item['prompt'])} {speak}</p>"
                f"<p>Ваш ответ: <b>{esc(item['chosen'] or '—')}</b> · Верно: <b>{esc(item['answer'])}</b>"
                f'{speak_btn(item["answer"])}</p><p class="muted">{esc(item["explain"])}</p></div>'
            )
        self.send(
            page(
                "Результат экзамена",
                body
                + f"<script>saveExamResult({result['percent']},'{result['grade']}','{result['estimate']}')</script>",
                "/exam",
            )
        )

    def quiz_page(self, q):
        kind = q.get("type", ["mixed"])[0]
        if kind not in quiz_engine.TYPES:
            kind = "mixed"
        mode = q.get("mode", ["choice"])[0]
        if mode not in {"choice", "recall"}:
            mode = "choice"
        try:
            count = min(max(int(q.get("count", ["10"])[0]), 1), 30)
        except ValueError:
            count = 10
        seed_raw = q.get("seed", [""])[0]
        seed = int(seed_raw) if seed_raw.isdigit() else random.randrange(10**9)
        types = "".join(
            f'<option value="{t}"{" selected" if t == kind else ""}>{t}</option>'
            for t in quiz_engine.TYPES
        )
        modes = "".join(
            f'<option value="{m}"{" selected" if m == mode else ""}>{label}</option>'
            for m, label in (("choice", "выбор ответа"), ("recall", "ввод ответа"))
        )
        form = (
            f'<form class="search" action="/quiz"><select name="type">{types}</select>'
            f'<select name="mode">{modes}</select><input name="count" type="number" min="1" max="30" '
            f'value="{count}" style="max-width:80px"><button class="btn sm">Новый тест</button></form>'
        )
        body = lead(
            "Тесты",
            "Кана, слова, частицы, грамматика, кандзи, фонетика, предложения и аудио.",
            form,
        )
        questions = quiz_engine.generate(kind, count, seed, mode=mode)
        body += quiz_html(questions)
        body += (
            f'<div class="actions"><button class="btn ghost" onclick="showQuizResult()">'
            f'{icon("chart")} Результат</button><a class="btn ghost" href="/quiz?type={kind}&mode={mode}&count={count}&seed={seed}">'
            f'{icon("refresh")} Повторить</a></div><div style="max-width:780px;margin:20px auto" id="quiz-summary"></div>'
        )
        self.send(page("Тесты", body, "/quiz"))

    # --- OCR ------------------------------------------------------------------

    def ocr_page(self, error=""):
        body = lead(
            "Распознавание текста",
            "Загрузите изображения — OCR найдёт японский текст, переведёт и разберёт слова.",
        )
        body += (
            f'<form class="search" action="/ocr" method="post" enctype="multipart/form-data">'
            f'<input type="file" name="image" accept="image/*" multiple required>'
            f'<select name="lang"><option value="jpn">японский</option>'
            f'<option value="jpn+eng">японский + английский</option><option value="eng">английский</option></select>'
            f'<button class="btn sm">{icon("ocr")} Распознать</button></form>'
        )
        body += (
            '<div class="ocr-drop" id="ocr-drop" onclick="document.querySelector(\'input[type=file]\').click()" '
            'style="margin-top:18px">Перетащите сюда изображения или нажмите для выбора</div>'
        )
        body += (
            '<p class="muted" style="text-align:center">Или укажите URL изображения: '
            '<form class="search" action="/ocr" method="post"><input name="url" placeholder="https://…">'
            '<button class="btn ghost sm">Загрузить</button></form></p>'
        )
        if error:
            body += f'<p style="text-align:center;color:var(--accent)">{esc(error)}</p>'
        self.send(page("OCR", body, "/ocr", ocr=True))

    def ocr_post(self, body: bytes):
        content_type = self.headers.get("Content-Type", "")
        images: list[str] = []
        lang = "jpn"
        if "multipart/form-data" in content_type:
            boundary = (
                content_type.split("boundary=", 1)[-1].strip().strip('"').encode()
            )
            for part in body.split(b"--" + boundary):
                if b"\r\n\r\n" not in part:
                    continue
                head, content = part.split(b"\r\n\r\n", 1)
                content = content.rstrip(b"\r\n")
                if b'name="lang"' in head:
                    lang = content.decode("utf-8", "replace").strip() or "jpn"
                if b'name="image"' not in head or not content:
                    continue
                mime = (
                    "image/png" if content[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
                )
                images.append(
                    "data:" + mime + ";base64," + base64.b64encode(content).decode()
                )
        else:
            data = parse_qs(body.decode("utf-8", "replace"))
            url = data.get("url", [""])[0]
            if url and not is_allowed_image_url(url):
                return self.ocr_page("Разрешены AniList, MangaDex и публичные CDN.")
            if url:
                images.append(url)
        if not images:
            return self.ocr_page("Выберите изображение или укажите URL.")
        cards = ""
        for i, src in enumerate(images, 1):
            cards += f"""<div class="panel" style="margin:16px 0"><img id="ocr-image-{i}" class="ocr-preview" src="{esc(src)}" alt="">
<div class="actions" style="justify-content:flex-start"><button class="btn sm" onclick="runOCR('{esc(lang)}',{i})">{icon("ocr")} Распознать</button></div>
<div id="ocr-result-{i}"></div><form method="post" action="/learn-text" style="margin-top:10px">
<input type="hidden" name="text" id="ocr-vocab-{i}"><button class="btn ghost sm">{icon("plus")} Разобрать слова</button></form></div>"""
        body = (
            lead(
                "Распознавание текста", "Текст → перевод, ромадзи и слова для карточек."
            )
            + f'<div id="ocr-gallery">{cards}</div><p class="muted" style="text-align:center">Модель загружается с CDN при первом запуске.</p>'
        )
        self.send(page("OCR", body, "/ocr", ocr=True))

    def image(self, url):
        if not is_allowed_image_url(url):
            raise ValueError("URL изображения не разрешён")
        self.send(
            cached_image(url),
            200,
            "image/jpeg",
            {"Cache-Control": "public, max-age=604800"},
        )

    # --- media ----------------------------------------------------------------

    def media(self, kind, q):
        query = q.get("q", [""])[0]
        genre = q.get("genre", [""])[0] or None
        year = q.get("year", [""])[0] or None
        status = q.get("status", [""])[0] or None
        sort = q.get("sort", [""])[0] or None
        title = "Аниме" if kind == "anime" else "Манга"
        genre_opts = '<option value="">любой жанр</option>' + "".join(
            f'<option value="{g}"{" selected" if g == genre else ""}>{g}</option>'
            for g in GENRES
        )
        status_opts = '<option value="">любой статус</option>' + "".join(
            f'<option value="{s}"{" selected" if s == status else ""}>{s}</option>'
            for s in ("FINISHED", "RELEASING", "NOT_YET_RELEASED")
        )
        sort_opts = '<option value="">по релевантности</option>' + "".join(
            f'<option value="{s}"{" selected" if s == sort else ""}>{label}</option>'
            for s, label in (
                ("SCORE_DESC", "по оценке"),
                ("POPULARITY_DESC", "по популярности"),
                ("START_DATE_DESC", "по дате"),
            )
        )
        form = (
            f'<form class="search" action="/{kind}"><input name="q" value="{esc(query)}" placeholder="название">'
            f'<select name="genre">{genre_opts}</select><select name="year">'
            f'<option value="">любой год</option>'
            + "".join(
                f'<option value="{y}"{" selected" if str(y) == year else ""}>{y}</option>'
                for y in range(2026, 1989, -1)
            )
            + f'</select><select name="status">{status_opts}</select>'
            f'<select name="sort">{sort_opts}</select><button class="btn sm">{icon("search")} Найти</button></form>'
        )
        body = lead(
            title, "AniList → Tenrai → Jikan с фильтрами и автопереключением.", form
        )
        if any((query, genre, year, status)):
            body += (
                '<div class="chips">'
                + "".join(
                    f'<span class="tag">фильтр: {esc(v)}</span>'
                    for v in (query, genre, year, status)
                    if v
                )
                + "</div>"
            )
        if query or genre or year or status:
            rows = search_media(
                query or " ", kind, 9, genre, int(year) if year else None, status, sort
            )
            for row in rows:
                img = (
                    f'<img class="media-img" src="{esc(row["image"])}" alt="" loading="lazy">'
                    if row.get("image")
                    else ""
                )
                detail = (
                    f'<a class="btn ghost sm" href="/title?kind={kind}&id={row["anilist_id"]}">'
                    f"{icon('info')} Подробнее</a>"
                    if row.get("anilist_id")
                    else ""
                )
                body += f"""<div class="result">{img}<h3>{esc(row.get("title", "—"))} {trans_buttons(row.get("title_japanese") or row.get("title", ""))}</h3>
<p class="muted">{esc(row.get("title_japanese") or "")}{speak_btn(row.get("title_japanese")) if row.get("title_japanese") else ""}</p>
<p>{esc(row.get("type") or "—")} · {esc(row.get("status") or "—")} · {icon("star", 13)} {row.get("score") or "—"} · {row.get("year") or "—"}</p>
<p class="muted">{esc(", ".join(g["name"] for g in row.get("genres", [])))}</p>
<p>{esc((row.get("synopsis") or "")[:320])}</p><div class="actions" style="justify-content:flex-start">{detail}{link(row.get("url", "#"), "Каталог")}</div></div>"""
            if not rows:
                body += (
                    '<p class="muted" style="text-align:center">Ничего не найдено.</p>'
                )
        self.send(page(title, body, f"/{kind}"))

    def title_detail(self, kind, media_id):
        if kind not in {"anime", "manga"} or not media_id.isdigit():
            raise ValueError("Некорректное произведение")
        row = anilist_detail(int(media_id), kind)
        img = (
            f'<img class="detail-cover" src="{esc(row["image"])}" alt="">'
            if row.get("image")
            else ""
        )
        count = row.get("episodes") if kind == "anime" else row.get("chapters")
        unit = "серий" if kind == "anime" else "глав"
        meta = f"""<div class="meta"><div><b>Оценка</b>{row.get("score") or "—"}</div>
<div><b>Средняя</b>{row.get("mean_score") or "—"}</div><div><b>Формат</b>{esc(row.get("type") or "—")}</div>
<div><b>Статус</b>{esc(row.get("status") or "—")}</div><div><b>{unit}</b>{count or "—"}</div>
<div><b>Год</b>{row.get("year") or "—"}</div><div><b>Популярность</b>{row.get("popularity") or "—"}</div>
<div><b>Студии</b>{esc(", ".join(row.get("studios", [])) or "—")}</div></div>"""
        official = "".join(
            f'<a class="btn ghost sm" href="{esc(l["url"])}" target="_blank" rel="noreferrer">'
            f"{esc(l['site'])} {icon('external', 12)}</a>"
            for l in row.get("links", [])
            if l.get("url")
        )
        trailer = (
            f'<a class="btn ghost sm" href="{esc(row["trailer"])}" target="_blank" '
            f'rel="noreferrer">{icon("external")} Трейлер на YouTube</a>'
            if row.get("trailer")
            else ""
        )
        relations = (
            "".join(
                f'<a href="/title?kind={kind}&id={r["id"]}">{esc(r["title"])}</a> · '
                for r in row.get("relations", [])
                if r.get("id")
            )
            or "—"
        )
        actions = (
            f'<a class="btn sm" href="/vocab?kind={kind}&id={media_id}">{icon("book")} Учить слова</a> '
            + f'<a class="btn ghost sm" href="/studio?q={quote(row["title"])}">{icon("sparkle")} Собрать сайт</a> '
            + (
                f'<a class="btn ghost sm" href="/reader?q={esc(row["title"])}">{icon("reader")} Читать</a> '
                if kind == "manga"
                else ""
            )
            + (
                f'<a class="btn ghost sm" href="/download?url={esc(row["image"])}&name=cover.jpg">'
                f"{icon('download')} Обложку</a>"
                if row.get("image")
                else ""
            )
            + link(row.get("url", "#"), "AniList")
            + f"<button class=\"btn ghost sm\" onclick=\"toggleFav('/title?kind={kind}&id={media_id}','{esc(row['title'])}')\">"
            f'{icon("star")} В избранное</button><span id="fav-status" class="muted"></span>'
        )
        body = f"""<div class="result" style="border:0">{img}<span class="tag">{kind}</span>
<h2 style="font:34px Georgia,serif;margin:4px 0">{esc(row["title"])}</h2>
<p class="muted">{esc(row["title_japanese"])}{speak_btn(row["title_japanese"]) if row["title_japanese"] else ""}
{trans_buttons(row.get("title_japanese") or row["title"])}</p>
<p class="muted">{esc(", ".join(g["name"] for g in row.get("genres", [])))}</p>{meta}
<div class="actions" style="justify-content:flex-start">{actions}</div>{trailer}
<h3>Описание</h3><p>{esc(row.get("synopsis") or "—")}</p>
<h3>Где смотреть</h3><div class="actions" style="justify-content:flex-start">{official or "Ссылки отсутствуют"}</div>
<h3>Связанные</h3><p>{relations}</p></div>"""
        self.send(page(row["title"], body, f"/{kind}"))

    def random_word_page(self, q):
        seed = q.get("seed", [""])[0]
        rng = random.Random(int(seed)) if seed.isdigit() else random.Random()
        jp, reading, ru = rng.choice(quiz_engine.VOCAB)
        body = lead(
            "Случайное слово",
            "Новое слово каждый раз — с произношением, переводом и карточкой.",
        )
        body += (
            f'<div class="panel" style="max-width:640px;margin:auto;text-align:center">'
            f'<div class="jp" style="font-size:52px">{jp}{speak_btn(jp, big=True)}</div>'
            f'<div class="roma">{esc(reading_romaji(reading))}</div>'
            f'<p class="muted">{esc(reading)}</p><h3>{esc(ru)}</h3>'
            f'<div class="actions"><button class="btn ghost" onclick="speakSlow(this.dataset.t)" data-t="{esc(jp)}">медленно</button>'
            f"{trans_buttons(jp)}</div>"
            f'<form method="post" action="/card" style="margin-top:16px">'
            f'<input type="hidden" name="word" value="{esc(jp)}"><input type="hidden" name="reading" value="{esc(reading)}">'
            f'<input type="hidden" name="meaning" value="{esc(ru)}">'
            f'<button class="btn">{icon("plus")} В карточки</button></form>'
            f'<p style="margin-top:16px"><a class="btn ghost" href="/random">Ещё слово</a></p></div>'
        )
        self.send(page("Случайное слово", body, "/random"))

    def builder_page(self, q):
        from .course import all_lessons

        items = [l for l in all_lessons() if l.get("word_order")]
        try:
            index = int(q.get("n", ["0"])[0]) % len(items)
        except ValueError:
            index = 0
        item = items[index]
        order = item["word_order"]
        tiles = list(order["tokens"])
        random.Random(index).shuffle(tiles)
        body = lead(
            "Конструктор предложений", f"Соберите фразу из слов урока {item['id']}."
        )
        body += (
            f'<div class="builder" data-answer="{esc(order["answer"])}" style="max-width:760px;margin:auto">'
            f'<div class="builder-tiles">'
            + "".join(
                f'<button type="button" data-word="{esc(t)}" onclick="buildWord(this)">{esc(t)}</button>'
                for t in tiles
            )
            + '</div><div class="builder-target"></div>'
            f'<div class="actions"><button class="btn sm" onclick="checkBuilder(this)">Проверить</button>'
            f'<button class="btn ghost sm" onclick="resetBuilder(this)">Сбросить</button>'
            f'<button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="{esc(order["answer"])}">Озвучить</button></div>'
            f'<p class="builder-result"></p></div>'
            f'<p style="text-align:center"><a class="btn ghost" href="/builder?n={index + 1}">Следующее предложение</a></p>'
        )
        self.send(page("Конструктор", body, "/builder"))

    def shadowing_page(self):
        body = lead(
            "Аудирование и шадоуинг",
            "Слушайте фразы в обычном и медленном темпе, повторяйте вслух.",
        )
        for jp, reading, ru, _wrong in quiz_engine.SENTENCES:
            body += (
                f'<div class="panel" style="max-width:760px;margin:0 auto 12px">'
                f'<div class="jp" style="font-size:20px">{esc(jp)}</div>'
                f'<div class="roma">{esc(reading)}</div><p>{esc(ru)} {trans_buttons(jp)}</p>'
                f'<div class="actions" style="justify-content:flex-start">'
                f'<button class="btn ghost sm" onclick="speak(this.dataset.t)" data-t="{esc(jp)}">обычно</button>'
                f'<button class="btn ghost sm" onclick="speakSlow(this.dataset.t)" data-t="{esc(jp)}">медленно</button>'
                f"{speak_btn(jp)}</div></div>"
            )
        self.send(page("Аудирование", body, "/shadowing"))

    def conversation_page(self, q):
        sid = q.get("scenario", [""])[0]
        scenario = convo_engine.get_scenario(sid) or convo_engine.SCENARIOS[0]
        cards = "".join(
            f'<a class="card" href="/conversation?scenario={s["id"]}">'
            f'<span class="tag">{len(s["turns"])} реплики</span><h3>{s["title"]}</h3>'
            f"<p>{esc(s['situation'])}</p></a>"
            for s in convo_engine.SCENARIOS
        )
        body = lead("Практика общения", scenario["situation"])
        body += (
            '<div class="chips">'
            + "".join(
                f'<a class="{"active" if s["id"] == scenario["id"] else ""}" '
                f'href="/conversation?scenario={s["id"]}">{s["title"]}</a>'
                for s in convo_engine.SCENARIOS
            )
            + "</div>"
        )
        body += '<form method="post" action="/conversation/check" style="max-width:760px;margin:auto">'
        body += f'<input type="hidden" name="scenario" value="{scenario["id"]}">'
        for i, turn in enumerate(scenario["turns"]):
            body += (
                f'<div class="quiz-q"><span class="tag">реплика {i + 1}</span>'
                f'<p style="font-size:18px">{esc(turn["jp"])} {speak_btn(turn["jp"])}</p>'
                f'<p class="muted">{esc(turn["ru"])} · подсказка: {esc(turn["hint"])}</p>'
                + "".join(
                    f'<label><input type="radio" name="a{i}" value="{esc(o)}"><span>{esc(o)}</span></label>'
                    for o in turn["options"]
                )
                + "</div>"
            )
        body += '<p style="text-align:center"><button class="btn">Проверить диалог</button></p></form>'
        body += f'<h2 class="section">Все сценарии</h2><div class="grid">{cards}</div>'
        self.send(page("Общение", body, "/conversation"))

    def conversation_result(self, scenario, result):
        body = lead(
            "Результат диалога",
            f"{scenario['title']} · {result['correct']}/{result['total']} ({result['percent']}%)",
        )
        body += (
            '<div class="progress" style="width:400px"><i style="width:'
            + str(result["percent"])
            + '%"></i></div>'
        )
        for d in result["details"]:
            body += (
                f'<div class="result"><span class="tag">{"верно" if d["ok"] else "ошибка"}</span>'
                f'<p style="font-size:18px">{esc(d["jp"])} {speak_btn(d["jp"])}</p>'
                f"<p>Ваш ответ: <b>{esc(d['chosen'] or '—')}</b> · Верно: <b>{esc(d['answer'])}</b> "
                f'{speak_btn(d["answer"])}</p><p class="muted">{esc(d["hint"])}</p></div>'
            )
        body += f'<p style="text-align:center"><a class="btn" href="/conversation?scenario={scenario["id"]}">Ещё раз</a></p>'
        self.send(page("Результат диалога", body, "/conversation"))

    def flashcards_page(self, tag=""):
        due = self.store.due()
        if tag:
            due = [c for c in due if tag in c.get("tags", [])]
        summary = self.store.stats()
        pct = min(100, 100 * summary["today"] // max(summary["goal"], 1))
        head = (
            f'<div class="panel" style="max-width:760px;margin:0 auto 16px">'
            f'<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px">'
            f"<b>Сегодня: {summary['today']} из {summary['goal']}</b>"
            f'<span class="muted">к повторению: {len(due)} · серия: {summary["streak"]} дн.</span></div>'
            f'<div class="progress" style="margin:10px 0 0"><i style="width:{pct}%"></i></div></div>'
        )
        rows = ""
        for i, c in enumerate(due, 1):
            romaji = c.get("romaji") or reading_romaji(c.get("reading", ""))
            extra = (
                f'<a class="trans-btn" href="/kanji?q={esc(c["word"][:1])}">кандзи</a>'
                f'<a class="trans-btn" href="/draw?q={esc(c["word"][:1])}">писать</a>'
            )
            rows += (
                f'<div class="result flash-card"><span class="tag">карточка {i} из {len(due)}</span>'
                f'<div class="jp" style="font-size:28px">{esc(c["word"])}{speak_btn(c["word"])}</div>'
                f'<div class="menu-row">{trans_buttons(c["word"])}{extra}</div>'
                f'<details class="flash-answer"><summary class="btn ghost sm" style="display:inline-flex">'
                f"Показать ответ</summary>"
                f'<div class="roma">{esc(romaji)}</div>'
                f"<p>{esc(c.get('reading', ''))} · {esc(c.get('meaning', ''))}</p></details>"
                f'<form method="post" action="/review" class="actions" style="justify-content:flex-start">'
                f'<input type="hidden" name="word" value="{esc(c["word"])}">'
                f'<button class="btn sm" name="quality" value="5">Легко</button>'
                f'<button class="btn ghost sm" name="quality" value="4">Помню</button>'
                f'<button class="btn ghost sm" name="quality" value="2">Ещё раз</button></form></div>'
            )
        if not due:
            rows = (
                '<p class="muted" style="text-align:center">На сегодня всё. '
                '<a href="/cards?tab=generator">Добавьте слова</a> или '
                '<a href="/mistakes">разберите ошибки</a>.</p>'
            )
        tags = self.store.tags()
        chips = (
            "".join(
                f'<a class="{"active" if name == tag else ""}" '
                f'href="/flashcards{("?tag=" + quote(name)) if name else ""}">{esc(name)} ×{count}</a>'
                for name, count in tags.items()
            )
            if tags
            else ""
        )
        body = lead(
            "Карточки+", "Быстрый тренажёр: показывайте ответ и оценивайте себя честно."
        )
        if chips:
            body += f'<div class="chips"><a class="{"active" if not tag else ""}" href="/flashcards">все</a>{chips}</div>'
        self.send(page("Карточки+", body + head + rows, "/flashcards"))

    def mistakes_page(self):
        items = self.store.mistakes(60)
        stats = self.store.mistake_stats()
        body = lead(
            "Дневник ошибок",
            "Всё, что не получилось в тестах и на повторении — в одном месте.",
        )
        if not items:
            body += (
                '<p class="muted" style="text-align:center">Ошибок пока нет. '
                'Пройдите <a href="/quiz">тест</a> или сессию повторения.</p>'
            )
            return self.send(page("Ошибки", body, "/mistakes"))
        body += (
            '<div class="actions" style="margin-bottom:16px">'
            f'<span class="tag">записей: {len(self.store.data.get("mistakes", []))}</span>'
            f'<span class="tag">'
            + ", ".join(f"{k}: {v}" for k, v in stats.items())
            + "</span>"
            '<form method="post" action="/mistakes/clear" style="display:inline">'
            f'<button class="btn ghost sm">{icon("trash")} Очистить</button></form></div>'
        )
        for item in items:
            body += (
                f'<div class="result"><span class="tag">{esc(item.get("source", "quiz"))} · '
                f'{esc(item.get("date", ""))}</span><p style="font-size:17px">{esc(item.get("prompt", ""))}</p>'
                f"<p>Верно: <b>{esc(item.get('answer', ''))}</b>{speak_btn(item.get('answer', ''))} · "
                f"ваш ответ: {esc(item.get('chosen') or '—')}</p>"
                f'<form method="post" action="/card"><input type="hidden" name="word" '
                f'value="{esc(item.get("answer", ""))}"><input type="hidden" name="meaning" '
                f'value="{esc(item.get("prompt", ""))}"><button class="btn ghost sm">'
                f"{icon('plus')} В карточки</button></form></div>"
            )
        self.send(page("Ошибки", body, "/mistakes"))

    def pronunciation_page(self, q):
        text = q.get("q", [""])[0]
        form = search_form("/pronunciation", text, "がっこう / おばあさん")
        body = lead(
            "Произношение",
            "Мора, долгота, っ, ん и тон — с примерами и озвучкой.",
            form,
        )
        if text:
            info = pronunciation.analyze(text)
            chips = "".join(
                f'<button class="mora {item["kind"]}" onclick="speak(this.dataset.t)" '
                f'data-t="{esc(item["mora"])}" title="{item["kind"]}">'
                f"<b>{esc(item['mora'])}</b><span>{esc(item['romaji'])}</span></button>"
                for item in info["items"]
                if item["mora"].strip()
            )
            warnings = "".join(f"<li>{esc(w)}</li>" for w in info["warnings"])
            body += (
                f'<div class="panel" style="max-width:760px;margin:0 auto 24px;text-align:center">'
                f'<span class="tag">мор: {info["count"]}</span>'
                f'<div class="mora-row">{chips}</div>'
                f'<div class="actions" style="justify-content:center">'
                f'<button class="btn sm" onclick="speak(this.dataset.t)" data-t="{esc(text)}">'
                f"{icon('volume')} Обычно</button>"
                f'<button class="btn ghost sm" onclick="speakSlow(this.dataset.t)" data-t="{esc(text)}">'
                f"Медленно</button></div>"
                + (f'<ul class="mora-hints">{warnings}</ul>' if warnings else "")
                + "</div>"
            )
        pairs = "".join(
            f'<div class="result pair"><div class="pair-row">'
            f'<div><div class="jp pair-word">{esc(p["a"])}{speak_btn(p["a"])}'
            f'<button class="trans-btn" onclick="speakSlow(this.dataset.t)" data-t="{esc(p["a"])}">медленно</button></div>'
            f'<div class="roma">{esc(p["ra"])}</div><p>{esc(p["ma"])}</p></div>'
            f'<div><div class="jp pair-word">{esc(p["b"])}{speak_btn(p["b"])}'
            f'<button class="trans-btn" onclick="speakSlow(this.dataset.t)" data-t="{esc(p["b"])}">медленно</button></div>'
            f'<div class="roma">{esc(p["rb"])}</div><p>{esc(p["mb"])}</p></div>'
            f'</div><p class="muted">{esc(p["why"])}</p></div>'
            for p in pronunciation.MINIMAL_PAIRS
        )
        body += (
            '<h2 class="section">Минимальные пары</h2>'
            '<p class="muted" style="text-align:center;max-width:70ch;margin:0 auto 10px">'
            "Слушайте обычный и медленный вариант: разница в одной море меняет слово.</p>"
            + pairs
        )
        pitch = ""
        for word in pronunciation.PITCH_WORDS:
            bars = "".join(
                f'<span class="pitch-bar {("high" if level == "H" else "low")}">'
                f"<i></i><b>{esc(mora)}</b></span>"
                for mora, level in zip(
                    pronunciation.morae(word["reading"]), word["pattern"]
                )
            )
            pitch += (
                f'<div class="pitch-card"><div class="jp">{esc(word["word"])} '
                f'<span class="muted">{esc(word["reading"])}</span>{speak_btn(word["reading"])}</div>'
                f'<div class="pitch-row">{bars}</div>'
                f'<p class="muted">{esc(word["meaning"])} · {word["pattern"]}</p></div>'
            )
        body += (
            '<h2 class="section">Высота тона</h2>'
            '<p class="muted" style="text-align:center;max-width:70ch;margin:0 auto 10px">'
            "H — высокий тон, L — низкий. «Ударение» в японском — это мелодия слова, а не сила.</p>"
            f'<div class="pitch-grid">{pitch}</div>'
        )
        body += (
            '<h2 class="section">Коротко</h2><div class="grid">'
            + "".join(
                f'<div class="card"><div class="ico">{icon("volume", 22)}</div>'
                f"<p>{esc(tip)}</p></div>"
                for tip in pronunciation.TIPS
            )
            + "</div>"
        )
        body += (
            '<div class="actions" style="margin-top:22px">'
            '<a class="btn" href="/quiz?type=audio">Аудио-тест</a>'
            '<a class="btn ghost" href="/shadowing">Шадоуинг</a>'
            '<a class="btn ghost" href="/kana">Таблицы кан</a></div>'
        )
        self.send(page("Произношение", body, "/pronunciation"))

    def settings_page(self):
        themes = (
            ("paper", "Бумага", "#f6f3ec", "#c0392b"),
            ("sepia", "Сепия", "#f2e7cf", "#9c3b22"),
            ("forest", "Лес", "#eef4e8", "#3f6b3a"),
            ("ocean", "Океан", "#eaf1f7", "#2b6cb0"),
            ("lavender", "Лаванда", "#f2eefc", "#6b4bb0"),
            ("sakura", "Сакура", "#fdf1f3", "#c2557a"),
            ("night", "Ночь", "#141414", "#e05a4f"),
            ("midnight", "Полночь", "#0f172a", "#60a5fa"),
            ("coffee", "Кофе", "#1b1410", "#c98a4b"),
            ("contrast", "Контраст", "#0b0b0b", "#ffcc00"),
        )
        theme_cards = "".join(
            f'<button type="button" class="theme-card" data-theme-choice="{key}" '
            f'onclick="pickTheme(\'{key}\')"><span class="theme-swatch" style="background:{bg}">'
            f'<i style="background:{acc}"></i></span><b>{label}</b></button>'
            for key, label, bg, acc in themes
        )
        main_colors = (
            ("#c0392b", "красный"),
            ("#e05a4f", "коралл"),
            ("#d97706", "янтарь"),
            ("#b98a2f", "золото"),
            ("#5a7d4f", "матча"),
            ("#0f8b8d", "бирюза"),
            ("#2b6cb0", "синий"),
            ("#3b5bdb", "индиго"),
            ("#7d4fc9", "фиолет"),
            ("#c2557a", "сакура"),
            ("#d94f8a", "фуксия"),
            ("#475569", "графит"),
        )
        second_colors = (
            ("#b98a2f", "золото"),
            ("#0f8b8d", "бирюза"),
            ("#c2557a", "сакура"),
            ("#7d4fc9", "фиолет"),
            ("#e05a4f", "коралл"),
            ("#2b6cb0", "синий"),
            ("#5a7d4f", "матча"),
            ("#d97706", "янтарь"),
            ("#475569", "графит"),
            ("#a855f7", "аметист"),
            ("#0891b2", "океан"),
            ("#be123c", "вино"),
        )

        def swatches(kind, colors):
            return "".join(
                f'<button type="button" class="swatch" data-color="{color}" '
                f'style="background:{color}" title="{name}" aria-label="{name}" '
                f"onclick=\"pickAccent('{kind}','{color}',this)\"></button>"
                for color, name in colors
            )

        ui_fonts = (
            ("system", "Системный", 'system-ui,-apple-system,"Segoe UI",sans-serif'),
            ("serif", "С засечками", 'Georgia,"Times New Roman",serif'),
            ("mono", "Моноширинный", "ui-monospace,SFMono-Regular,Menlo,monospace"),
            (
                "humanist",
                "Гуманистический",
                '"Trebuchet MS","Segoe UI",Verdana,sans-serif',
            ),
            ("classic", "Классический", "Verdana,Geneva,sans-serif"),
        )
        jp_fonts = (
            ("serif", "Минчо", 'Georgia,"Noto Serif JP","Yu Mincho",serif'),
            ("sans", "Готика", '"Noto Sans JP","Hiragino Sans","Yu Gothic",sans-serif'),
            (
                "rounded",
                "Мару",
                '"Hiragino Maru Gothic ProN","Yu Gothic UI","Noto Sans JP",sans-serif',
            ),
        )
        ui_cards = "".join(
            f'<button type="button" class="font-card" data-font-kind="fontUI" data-font-value="{value}" '
            f"onclick=\"pickFont('fontUI','{value}',this)\">"
            f"<span class=\"font-sample\" style='font-family:{stack}'>日本語 Aa 123</span>"
            f"<b>{label}</b></button>"
            for value, label, stack in ui_fonts
        )
        jp_cards = "".join(
            f'<button type="button" class="font-card" data-font-kind="fontJP" data-font-value="{value}" '
            f"onclick=\"pickFont('fontJP','{value}',this)\">"
            f"<span class=\"font-sample\" style='font-family:{stack}'>日本語 あア漢</span>"
            f"<b>{label}</b></button>"
            for value, label, stack in jp_fonts
        )
        color_rows = "".join(
            f'<div class="setting-row"><label for="set-{key}">{label}</label>'
            f'<input type="color" id="set-{key}" data-setting="{key}" value="{default}"></div>'
            for key, label, default in (
                ("ink", "Цвет текста", "#22201d"),
                ("paper", "Цвет фона", "#f6f3ec"),
            )
        )
        body = lead(
            "Настройки",
            "Тема, акценты, шрифты и размеры применяются сразу и сохраняются в браузере.",
            '<a class="btn ghost sm" href="/">На главную</a>',
        )
        body += f"""<div class="settings-grid" id="settings-page">
<div class="panel">
<h3 style="margin-top:0">Тема</h3>
<div class="theme-cards">{theme_cards}</div>
<h3>Главный акцент</h3>
<div class="accent-row"><div class="swatches">{swatches("accent", main_colors)}</div>
<input type="color" id="set-accent" data-setting="accent" value="#c0392b"></div>
<h3>Второй акцент</h3>
<div class="accent-row"><div class="swatches">{swatches("accent2", second_colors)}</div>
<input type="color" id="set-accent2" data-setting="accent2" value="#b98a2f"></div>
<h3>Текст и фон</h3>
{color_rows}
<p class="muted small">Выбор темы сбрасывает ручные цвета.</p>
<h3>Шрифт интерфейса</h3>
<div class="font-cards">{ui_cards}</div>
<h3>Шрифт японского текста</h3>
<div class="font-cards">{jp_cards}</div>
<h3>Размеры</h3>
<div class="setting-row"><label for="set-fontSize">Размер шрифта</label>
<input type="range" id="set-fontSize" data-setting="fontSize" min="13" max="20" step="1" value="15">
<output id="out-fontSize">15</output></div>
<div class="setting-row"><label for="set-fieldScale">Размер полей</label>
<input type="range" id="set-fieldScale" data-setting="fieldScale" min="0.8" max="1.5" step="0.05" value="1">
<output id="out-fieldScale">1</output></div>
<div class="setting-row"><label for="set-radius">Скругление</label>
<input type="range" id="set-radius" data-setting="radius" min="6" max="24" step="1" value="16">
<output id="out-radius">16</output></div>
<div class="setting-row"><label for="set-maxw">Ширина сайта</label>
<input type="range" id="set-maxw" data-setting="maxw" min="960" max="1440" step="20" value="1160">
<output id="out-maxw">1160</output></div>
<div class="setting-row"><label for="set-density">Плотность</label>
<select id="set-density" data-setting="density">
<option value="0.85">Компактно</option>
<option value="1" selected>Обычно</option>
<option value="1.15">Просторно</option></select></div>
<div class="setting-row"><label for="set-motion">Анимации и параллакс</label>
<input type="checkbox" id="set-motion" data-setting="motion" checked></div>
<div class="setting-row"><label for="set-smooth">Плавный скролл</label>
<input type="checkbox" id="set-smooth" data-setting="smooth" checked></div>
<div class="actions" style="justify-content:flex-start;margin-top:16px">
<button class="btn ghost sm" onclick="resetSettings()">Сбросить всё</button>
<a class="btn ghost sm" href="/cards">К карточкам</a>
</div>
</div>
<div>
<div class="panel settings-preview"><span class="tag">предпросмотр</span>
<div class="jp" style="font-size:30px;margin-top:6px">日本語 <span class="muted">にほんご</span></div>
<div class="roma">nihongo · японский язык</div>
<p>Так выглядит основной текст: <a href="#">ссылка</a>, <b>выделение</b> и
<span class="muted">приглушённый текст</span>.</p>
<p><input placeholder="Поле ввода" style="width:100%"><button class="btn sm" type="button"
style="margin-top:8px">Кнопка</button></p>
<div class="chips" style="justify-content:flex-start"><a class="active" href="#">чип</a><a href="#">чип</a></div>
<p class="muted small">Настройки хранятся только в этом браузере.</p>
</div>
</div>
</div>"""
        self.send(page("Настройки", body, "/settings"))

    def tips_page(self):
        from datetime import date

        tip_of_day = TIPS[date.today().toordinal() % len(TIPS)]
        body = lead("Советы", "Короткие правила, которые экономят месяцы.")
        body += (
            f'<div class="panel" style="max-width:720px;margin:0 auto 24px;border-left:4px solid var(--accent)">'
            f'<span class="tag">совет дня</span><p style="font-size:18px;margin:8px 0 0">{esc(tip_of_day)}</p></div>'
        )
        body += (
            '<div class="grid">'
            + "".join(
                f'<div class="card"><div class="ico">{icon("sparkle", 22)}</div><p>{esc(tip)}</p></div>'
                for tip in TIPS
            )
            + "</div>"
        )
        body += (
            '<div class="actions" style="margin-top:22px"><a class="btn" href="/learn">К урокам</a>'
            '<a class="btn ghost" href="/mistakes">Разобрать ошибки</a></div>'
        )
        self.send(page("Советы", body, "/tips"))

    def history_page(self):
        activity = self.store.daily_counts(30)
        summary = self.store.stats()
        peak = max((value for _, value in activity), default=0) or 1
        study_days = sum(1 for _, value in activity if value)
        bars = "".join(
            f'<div class="bar-day" title="{iso}: {value}"><i style="height:{max(3, round(90 * value / peak))}%"></i>'
            f"<span>{iso[8:]}</span></div>"
            for iso, value in activity
        )
        body = lead(
            "Активность",
            f"30 дней · дней с занятиями: {study_days} · "
            f"серия {summary['streak']} (рекорд {summary['best_streak']})",
        )
        body += (
            f'<div class="panel" style="max-width:820px;margin:0 auto 20px"><h3>Повторения по дням</h3>'
            f'<div class="bars">{bars}</div>'
            f'<p class="muted">Всего повторений: {summary["reviews"]} · сегодня: '
            f"{summary['today']} из {summary['goal']}</p></div>"
        )
        upcoming = self.store.upcoming(7)
        rows = "".join(
            f'<div class="bookmark"><span>{day}</span><b>{count} карточек</b></div>'
            for day, count in upcoming.items()
        )
        body += (
            f'<div class="panel" style="max-width:640px;margin:0 auto 20px">'
            f"<h3>Ближайшая неделя</h3>{rows}</div>"
        )
        body += (
            '<div class="actions"><a class="btn" href="/study">Повторить сейчас</a>'
            '<a class="btn ghost" href="/stats">Статистика</a></div>'
        )
        self.send(page("Активность", body, "/history"))

    def favorites_page(self):
        body = lead(
            "Избранное", "Сохранённые произведения, закладки манги и история экзаменов."
        )
        body += (
            '<div class="bookmarks"><h2 class="section">Произведения</h2><div id="favs-list"></div></div>'
            '<div class="bookmarks"><h2 class="section">Закладки манги</h2><div id="bookmarks-list"></div></div>'
            '<div class="bookmarks"><h2 class="section">Экзамены</h2><div id="exam-history"></div></div>'
        )
        self.send(page("Избранное", body, "/favorites"))

    def books(self, q):
        query = q.get("q", [""])[0] or "日本語"
        rows = search_books(query, 9)
        body = lead(
            "Японские книги",
            "Поиск Open Library и чтение доступных сканов через Internet Archive.",
            search_form("/books", query, "название · こころ / 日本"),
        )
        if not rows:
            body += '<p class="muted" style="text-align:center">Ничего не найдено.</p>'
        for row in rows:
            cover = (
                f'<img class="media-img" src="https://covers.openlibrary.org/b/id/{row["cover"]}-M.jpg" alt="">'
                if row.get("cover")
                else ""
            )
            read = (
                f'<a class="btn sm" href="/book/read?ia={esc(row["ia"])}&title={esc(row["title"])}">'
                f"{icon('reader')} Читать</a>"
                if row.get("ia")
                else ""
            )
            body += (
                f'<div class="result">{cover}<h3>{esc(row["title"])}</h3>'
                f'<p class="muted">{esc(row["author"])} · {row.get("year") or "—"}</p>'
                f'<p class="muted">{esc(", ".join(row.get("language", [])))} · {esc(row.get("access", ""))}</p>'
                f'<div class="actions" style="justify-content:flex-start">{read}'
                f"{link('https://openlibrary.org' + row['key'], 'Open Library') if row.get('key') else ''}</div></div>"
            )
        self.send(page("Книги", body, "/books"))

    def book_read(self, q):
        ia = q.get("ia", [""])[0]
        title = q.get("title", ["Книга"])[0]
        if not ia or not re.fullmatch(r"[A-Za-z0-9_\-]+", ia):
            raise ValueError("Некорректный идентификатор книги")
        body = lead(
            title,
            "Онлайн-читалка Internet Archive. Управление страницами — внутри просмотрщика.",
        )
        body += (
            f'<div class="actions"><button class="btn sm" onclick="toggleBookFullscreen()">{icon("external")} На весь экран</button>'
            f'<a href="/books?q={esc(title)}" class="btn ghost sm">{icon("left")} К поиску</a></div>'
            f'<div class="book-frame-wrap"><iframe class="book-frame" src="https://archive.org/embed/{esc(ia)}?ui=full" '
            f'allowfullscreen loading="lazy"></iframe></div>'
            f'<p class="muted" style="text-align:center">{link("https://archive.org/details/" + ia, "Открыть на archive.org")}</p>'
        )
        self.send(page(title, body, "/books"))

    def reader_search(self, q):
        query = q.get("q", [""])[0]
        year = q.get("year", [""])[0] or None
        status = q.get("status", [""])[0] or None
        form = (
            f'<form class="search" action="/reader"><input name="q" value="{esc(query)}" placeholder="название">'
            f'<select name="year"><option value="">любой год</option>'
            + "".join(
                f'<option value="{y}"{" selected" if str(y) == year else ""}>{y}</option>'
                for y in range(2026, 1999, -1)
            )
            + '</select><select name="status">'
            '<option value="">любой статус</option>'
            + "".join(
                f'<option value="{s}"{" selected" if s == status else ""}>{s}</option>'
                for s in ("ONGOING", "COMPLETED", "HIATUS")
            )
            + "</select>"
            f'<button class="btn sm">{icon("search")} Найти</button></form>'
        )
        body = lead(
            "Читалка манги",
            "MangaDex: оригинал и переводы, продолжение с места, закладки, OCR страниц.",
            form,
        )
        body += (
            '<div class="bookmarks" id="read-progress"><h2 class="section">Продолжить чтение</h2>'
            '<div id="reading-progress"></div></div>'
            '<div class="bookmarks"><h2 class="section">Мои закладки</h2><div id="bookmarks-list"></div></div>'
        )
        rows = mangadex_search(query, 8, int(year) if year else None, status)
        if not query:
            body += '<h2 class="section">Популярное</h2>'
        for row in rows:
            body += f"""<div class="result"><h3>{esc(row["title"])} {trans_buttons(row["title_japanese"] or row["title"])}</h3>
<p class="muted">{esc(row["title_japanese"])} · {esc(row["status"] or "—")} · {row["year"] or "—"}</p>
<p class="muted">{esc(", ".join(row.get("genres", [])))}</p><p>{esc((row["description"] or "")[:220])}</p>
<p><a class="btn ghost sm" href="/read?id={row["id"]}&title={quote(row["title"])}">{icon("reader")} Главы</a></p></div>"""
        self.send(page("Читалка", body, "/reader"))

    def read(self, q):
        manga_id = q.get("id", [""])[0]
        chapter_id = q.get("chapter", [""])[0]
        if not manga_id or not re.fullmatch(r"[A-Za-z0-9\-]+", manga_id):
            return self.redirect("/reader")
        if chapter_id and not re.fullmatch(r"[A-Za-z0-9\-]+", chapter_id):
            return self.redirect(f"/read?id={esc(manga_id)}")
        lang = q.get("lang", ["en"])[0]
        if lang not in {"ja", "en", "ru", "es", "fr", "de", "pt", "it", "zh", "ko"}:
            lang = "en"
        query_title = q.get("title", [""])[0]
        try:
            manga = mangadex_manga(manga_id)
        except ApiError:
            manga = {
                "title": query_title or f"Манга {manga_id[:8]}",
                "title_japanese": "",
                "status": None,
                "year": None,
                "genres": [],
                "description": "",
            }
        title = manga.get("title") or query_title or "Манга"
        jp_title = manga.get("title_japanese") or ""

        if not chapter_id:
            chapters = mangadex_chapters(manga_id, lang)
            try:
                langs = mangadex_languages(manga_id)
            except ApiError:
                langs = []
            if lang not in langs:
                langs = [lang, *langs]
            labels = {
                "ja": "оригинал",
                "en": "EN",
                "ru": "RU",
                "es": "ES",
                "fr": "FR",
                "de": "DE",
                "pt": "PT",
                "it": "IT",
                "zh": "ZH",
                "ko": "KO",
            }
            tabs = "".join(
                f'<a class="{"active" if l == lang else ""}" '
                f'href="/read?id={esc(manga_id)}&lang={l}&title={quote(title)}">{labels.get(l, l.upper())}</a>'
                for l in langs[:10]
            )
            body = lead(
                title,
                (jp_title + " · " if jp_title else "")
                + f"{esc(manga.get('status') or '—')} · {manga.get('year') or '—'} · глав: {len(chapters)}",
                search_form("/reader", "", "Найти другую мангу"),
            )
            if manga.get("description"):
                body += f'<p class="muted" style="max-width:760px;margin:0 auto 14px">{esc(manga["description"][:400])}</p>'
            body += f'<div class="tabs">{tabs}</div>'
            if not chapters:
                body += (
                    '<p class="muted" style="text-align:center">Нет глав на этом языке. '
                    "Попробуйте оригинал или другой перевод.</p>"
                )
            first = chapters[0] if chapters else None
            if first:
                body += (
                    f'<div class="actions" style="margin-bottom:14px"><a class="btn" '
                    f'href="/read?id={esc(manga_id)}&chapter={esc(first["id"])}&lang={lang}">'
                    f"{icon('reader')} Начать с главы {esc(first['chapter'])}</a></div>"
                )
            rows = ""
            for c in chapters[:250]:
                rows += (
                    f'<a class="chapter-row" href="/read?id={esc(manga_id)}&chapter={esc(c["id"])}&lang={lang}">'
                    f'<span class="chapter-num">{esc(c["chapter"])}</span>'
                    f'<span class="chapter-title">{esc(c["title"] or "без названия")}</span>'
                    f'<span class="muted">{c["pages"] or "?"} стр. · том {esc(c["volume"] or "—")}</span></a>'
                )
            body += f'<div class="chapter-list">{rows}</div>'
            return self.send(page(title, body, "/reader"))

        pages = mangadex_pages(chapter_id)
        try:
            num = min(max(int(q.get("page", ["1"])[0]), 1), pages["count"])
        except ValueError:
            num = 1
        mode = q.get("mode", [""])[0]
        if mode not in {"strip", "double", "single"}:
            mode = "single"
        try:
            chapters = mangadex_chapters(manga_id, lang)
        except ApiError:
            chapters = []
        ids = [c["id"] for c in chapters]
        index = ids.index(chapter_id) if chapter_id in ids else -1
        label = chapters[index]["chapter"] if index >= 0 else "—"
        prev_chapter = chapters[index - 1] if index > 0 else None
        next_chapter = chapters[index + 1] if 0 <= index < len(chapters) - 1 else None
        base = f"/read?id={esc(manga_id)}&chapter={esc(chapter_id)}&lang={lang}"
        step = 2 if mode == "double" else 1
        prev_page = max(num - step, 1)
        next_page = min(num + step, pages["count"])
        current = pages["urls"][num - 1]
        pair = pages["urls"][num : num + 1] if mode == "double" else []
        bookmark = {
            "manga": manga_id,
            "title": title,
            "chapter": chapter_id,
            "chapter_label": label,
            "page": num,
        }
        progress = {
            "manga": manga_id,
            "title": title,
            "chapter": chapter_id,
            "chapterLabel": label,
            "page": num,
            "total": pages["count"],
            "lang": lang,
        }
        page_options = "".join(
            f'<option value="{i}"{" selected" if i == num else ""}>{i}</option>'
            for i in range(1, pages["count"] + 1)
        )
        chapter_options = "".join(
            f'<option value="/read?id={esc(manga_id)}&chapter={esc(c["id"])}&lang={lang}"'
            f"{' selected' if c['id'] == chapter_id else ''}>гл. {esc(c['chapter'])}</option>"
            for c in chapters[:250]
        )
        chapter_nav = (
            (
                f'<a class="btn ghost sm" href="/read?id={esc(manga_id)}&chapter={esc(prev_chapter["id"])}&lang={lang}" '
                f'title="Предыдущая глава">{icon("left")} гл. {esc(prev_chapter["chapter"])}</a>'
                if prev_chapter
                else '<span class="muted">начало</span>'
            )
            + (
                f'<select onchange="if(this.value)location.href=this.value" aria-label="Глава">{chapter_options}</select>'
                if chapters
                else ""
            )
            + (
                f'<a class="btn ghost sm" href="/read?id={esc(manga_id)}&chapter={esc(next_chapter["id"])}&lang={lang}" '
                f'title="Следующая глава">гл. {esc(next_chapter["chapter"])} {icon("right")}</a>'
                if next_chapter
                else '<span class="muted">конец</span>'
            )
        )
        jump = f'<select onchange="if(this.value)location.href=this.value" aria-label="Страница">{page_options}</select>'
        top = (
            f'<div class="reader-top">'
            f'<a id="page-prev" href="{base}&page={prev_page}&mode={mode}">'
            f'<button class="btn ghost sm">{icon("left")} Назад</button></a>'
            f'<span class="muted">{num}{("–" + str(num + 1)) if pair else ""} / {pages["count"]}</span>'
            f'<a id="page-next" href="{base}&page={next_page}&mode={mode}">'
            f'<button class="btn ghost sm">Вперёд {icon("right")}</button></a>'
            f'{jump}<button class="btn ghost sm" onclick="readerZoom(-120)" aria-label="Мельче">−</button>'
            f'<button class="btn ghost sm" onclick="readerZoom(120)" aria-label="Крупнее">+</button>'
            f'<button class="btn ghost sm" onclick="readerToggle(\'invert\')">Ночь</button>'
            f'<button class="btn sm" onclick="saveBookmark()">{icon("bookmark")} Закладка</button>'
            f'<button class="btn ghost sm" onclick="toggleTheater()">{icon("reader")} Театр (F)</button>'
            f'<button class="btn ghost sm" onclick="toggleShortcuts()">Клавиши (?)</button>'
            f'<button class="btn ghost sm" onclick="toggleFullscreen()">{icon("external")} Полный экран</button>'
            f'<span id="bm-status" class="muted"></span></div>'
            f'<div class="reader-bar"><i style="width:{100 * num // max(pages["count"], 1)}%"></i></div>'
        )
        head = (
            f'<div class="reader-head"><div class="reader-title"><a href="/read?id={esc(manga_id)}&lang={lang}">'
            f'{esc(title)}</a> <span class="muted">· гл. {esc(label)}</span>'
            f"{speak_btn(jp_title or title)}</div>"
            f'<div class="chapter-nav">{chapter_nav}</div></div>'
        )
        modes = (
            f'<div class="mode-row"><a class="{"active" if mode == "single" else ""}" href="{base}&mode=single">'
            f'страница</a><a class="{"active" if mode == "double" else ""}" href="{base}&mode=double">разворот</a>'
            f'<a class="{"active" if mode == "strip" else ""}" href="{base}&mode=strip">лента</a></div>'
        )
        if mode == "strip":
            imgs = "".join(
                f'<img src="/image?url={esc(u)}" loading="lazy" alt="страница {i}">'
                for i, u in enumerate(pages["urls"], 1)
            )
            stage = f'<div class="reader-stage">{imgs}</div>'
        elif mode == "double":
            second = (
                f'<img src="/image?url={esc(pair[0])}" alt="страница {num + 1}">'
                if pair
                else ""
            )
            stage = (
                f'<div class="reader-stage reader-pair"><figure><img id="reader-image" '
                f'src="/image?url={esc(current)}" data-ocr="/image?url={esc(current)}" alt="страница {num}">'
                f'<figcaption class="muted">{num}</figcaption></figure>'
                + (
                    f'<figure>{second}<figcaption class="muted">{num + 1}</figcaption></figure>'
                    if pair
                    else ""
                )
                + "</div>"
            )
        else:
            stage = (
                f'<div class="reader-stage"><img id="reader-image" src="/image?url={esc(current)}" '
                f'data-ocr="/image?url={esc(current)}" alt="страница {num}"></div>'
            )
        tools = (
            f'<div class="actions reader-actions">'
            f'<a href="/download?url={esc(current)}&name=page-{num}.jpg" class="btn ghost sm">'
            f"{icon('download')} Скачать</a>"
            f'<button class="btn sm" onclick="ocrPage()">{icon("ocr")} OCR страницы</button>'
            f'<a class="btn ghost sm" href="{base}&mode=strip">Вся глава лентой</a></div>'
        )
        panel = f"""<div class="panel reader-tools"><span class="tag">OCR и перевод</span>
<p class="muted">Распознайте страницу или введите фразу — получите перевод, ромадзи и разбор слов.</p>
<div class="search"><input id="panel-text" placeholder="Фраза со страницы"><button class="btn sm" onclick="translatePanel()">Перевести</button></div>
<div id="panel-result" style="margin-top:10px"></div>
<form method="post" action="/learn-text" style="margin-top:10px"><input type="hidden" name="text" id="ocr-vocab-text">
<button class="btn ghost sm">{icon("plus")} Разобрать слова</button></form></div>"""
        preload = []
        for offset in range(1, 4):
            ahead = num + step * offset
            if ahead <= pages["count"]:
                preload.append(f"/image?url={quote(pages['urls'][ahead - 1], safe='')}")
        if num > step:
            preload.append(
                f"/image?url={quote(pages['urls'][num - step - 1], safe='')}"
            )
        preload_js = (
            (
                "<script>["
                + ",".join(f"'{esc(u)}'" for u in preload)
                + "].forEach(u=>{const i=new Image();i.src=u;});</script>"
            )
            if preload
            else ""
        )
        body = (
            f"<span data-bookmark='{html.escape(json.dumps(bookmark), quote=True)}'></span>"
            f"<span data-progress='{html.escape(json.dumps(progress), quote=True)}'></span>"
            f'<div class="reader-shell">{head}{top}{modes}{stage}{tools}{top}{panel}{preload_js}</div>'
        )
        self.send(
            page(title, body, "/reader", ocr=True, focus=q.get("focus", [""])[0] == "1")
        )

    def learn_page(self, kind="", media_id="", text=""):
        source = ""
        if kind and media_id and media_id.isdigit():
            row = anilist_detail(int(media_id), kind)
            text = row["title_japanese"] or row["title"]
            source = f"{row['title']} ({text})"
        body = lead(
            "Обучение по тексту", "Морфологический разбор Janome и значения из Jisho."
        )
        if source:
            body += f'<p style="text-align:center" class="muted">Источник: {esc(source)}</p>'
        if text:
            body += vocab_html(learn_vocab(text, 10))
        body += """<div class="panel" style="max-width:760px;margin:24px auto"><h3>Свой текст</h3>
<p class="muted">Вставьте японский текст: диалог, субтитры, описание манги.</p>
<form method="post" action="/learn-text"><textarea name="text" rows="4" style="width:100%" placeholder="日本語のテキスト"></textarea>
<p><button class="btn sm">Разобрать</button></p></form></div>"""
        self.send(page("Обучение", body, "/vocab"))

    def cards(self, q=None):
        q = q or {}
        rows = "".join(
            f'<div class="result"><span class="jp">{esc(c["word"])}</span>{speak_btn(c["word"])}'
            f'<span class="roma"> {esc(c.get("romaji") or reading_romaji(c.get("reading", "")))}</span>'
            f'{trans_buttons(c["word"])}<br><span class="muted">{esc(c.get("reading", ""))} · {esc(c.get("meaning", ""))}</span>'
            f'<div class="menu-row">{speak_btn(c.get("meaning") or c["word"])}{trans_buttons(c.get("meaning") or c["word"])}</div>'
            f"{word_menu(c['word'], c.get('reading', ''), c.get('meaning', ''))}</div>"
            for c in self.store.cards
        )
        saved = q.get("saved", [""])[0]
        exists = q.get("exists", [""])[0]
        tab = q.get("tab", ["manual"])[0]
        if tab not in {"manual", "generator", "check", "data"}:
            tab = "manual"
        if saved:
            notice = '<p class="notice ok">Карточка сохранена. Она уже в сегодняшней очереди повторения.</p>'
        elif exists:
            notice = '<p class="notice warn">Такая карточка уже есть в коллекции.</p>'
        else:
            notice = ""
        due = self.store.due()
        check = (
            "".join(
                f'<div class="result"><div class="jp" style="font-size:26px">{esc(c["word"])}{speak_btn(c["word"])}</div>'
                f'<details><summary class="muted" style="cursor:pointer">Показать ответ</summary>'
                f'<div class="roma">{esc(c.get("romaji") or reading_romaji(c.get("reading", "")))}</div>'
                f"<p>{esc(c.get('reading', ''))} · {esc(c.get('meaning', ''))}</p></details>"
                f'<form method="post" action="/review"><input type="hidden" name="word" value="{esc(c["word"])}">'
                f'<button class="btn sm" name="quality" value="5">Знаю</button> '
                f'<button class="btn ghost sm" name="quality" value="2">Повторить</button></form></div>'
                for c in due
            )
            or '<p class="muted">На сегодня всё.</p>'
        )
        body = lead("Карточки", "Создавайте, сохраняйте и проверяйте слова.")
        body += (
            '<div class="tabs">'
            + "".join(
                f'<button class="tab-view{" active" if t == tab else ""}" '
                f"onclick=\"switchView('{t}',this)\">{label}</button>"
                for t, label in (
                    ("manual", "Мои карточки"),
                    ("generator", "Генератор"),
                    ("check", "Проверка"),
                    ("data", "Данные"),
                )
            )
            + "</div>"
        )
        body += (
            f'<div class="view{" active" if tab == "manual" else ""}" id="view-manual">{notice}'
            + (rows or '<p class="muted">Пока пусто.</p>')
            + "</div>"
        )
        body += f"""<div class="view{" active" if tab == "generator" else ""}" id="view-generator"><div class="panel" style="max-width:760px;margin:auto">
<h3>Новая карточка</h3><form method="post" action="/card">
<input type="hidden" name="tab" value="generator">
<input id="manual-word" name="word" placeholder="слово · 日本語" required>
<input id="manual-reading" name="reading" placeholder="чтение · にほんご">
<input id="manual-meaning" name="meaning" placeholder="перевод · language">
<p><button class="btn sm">{icon("plus")} Сохранить</button></p></form>
<h3>Сгенерировать из текста</h3>
<p class="muted">Вставьте японский текст — система выделит слова, чтения и значения. Отметьте нужные и сохраните.</p>
<form method="post" action="/generate-cards"><textarea name="text" rows="4" style="width:100%" placeholder="私は日本語を勉強しています。"></textarea>
<p><button class="btn sm">{icon("sparkle")} Сгенерировать</button></p></form></div></div>"""
        body += f'<div class="view{" active" if tab == "check" else ""}" id="view-check"><h2 class="section">К повторению: {len(due)}</h2>{check}</div>'
        body += (
            f'<div class="view{" active" if tab == "data" else ""}" id="view-data"><div class="panel" style="max-width:640px;margin:auto">'
            f'<h3>Экспорт и восстановление</h3><p><a href="/export.csv">CSV</a> · '
            f'<a href="/export.anki">Anki</a> · <a href="/export.json">JSON</a></p>'
            f'<p class="muted">Всего карточек: {len(self.store.cards)} · серия: {self.store.streak()} дн.</p>'
            f'<form method="post" action="/cards/import"><textarea name="data" rows="5" style="width:100%" '
            f'placeholder="Вставьте JSON, экспортированный ранее"></textarea>'
            f'<p><button class="btn sm">{icon("plus")} Импортировать</button></p></form></div></div>'
        )
        self.send(page("Карточки", body, "/cards"))

    def generate_cards(self, text: str):
        rows = learn_vocab(text, 10)
        if not rows:
            return self.send(
                page(
                    "Генератор карточек",
                    lead("Генератор карточек", "Слова не найдены.")
                    + '<p style="text-align:center"><a href="/cards?tab=generator">Назад в генератор</a></p>',
                    "/cards",
                )
            )
        fields = ""
        for row in rows:
            payload = html.escape(json.dumps(row, ensure_ascii=False), quote=True)
            fields += (
                f'<div class="result"><label style="display:flex;gap:10px;align-items:flex-start">'
                f'<input type="checkbox" name="cards" value="{payload}" checked>'
                f"<span><b>{esc(row['word'])}</b> {speak_btn(row['word'])} "
                f'<span class="roma">{esc(row["romaji"])}</span><br>'
                f'<span class="muted">{esc(row["reading"])} · {esc(row["pos"])} · {esc(row["meaning"] or "—")}</span></span></label></div>'
            )
        body = lead("Генератор карточек", "Отметьте слова и сохраните их в коллекцию.")
        body += (
            f'<form method="post" action="/cards/bulk" style="max-width:780px;margin:auto">{fields}'
            f'<p style="text-align:center"><button class="btn">{icon("check")} Сохранить выбранные</button> '
            f'<a class="btn ghost" href="/cards">Отмена</a></p></form>'
        )
        self.send(page("Генератор", body, "/cards"))

    def words(self, q):
        query = q.get("q", [""])[0]
        rows = [
            (jp, reading, ru)
            for jp, reading, ru in quiz_engine.VOCAB
            if not query or query.lower() in jp.lower() or query.lower() in ru.lower()
        ]
        body = lead(
            "Слова N5",
            "Базовый словарь с меню действий для каждого слова.",
            search_form("/words", query, "найти слово"),
        )
        body += "".join(
            f'<div class="result"><h3>{esc(jp)} <span class="muted">{esc(reading)}</span>{speak_btn(jp)}</h3>'
            f'<div class="roma">{esc(reading_romaji(reading))} {trans_buttons(jp)}</div>'
            f"<p>{esc(ru)}</p>{word_menu(jp, reading, ru)}</div>"
            for jp, reading, ru in rows
        )
        self.send(page("Слова", body, "/words"))

    def study(self, tag=""):
        due = self.store.due()
        if tag:
            due = [c for c in due if tag in c.get("tags", [])]
        tags = self.store.tags()
        chips = (
            "".join(
                f'<a class="{"active" if name == tag else ""}" '
                f'href="/study{("?tag=" + quote(name)) if name else ""}">{esc(name)} ×{count}</a>'
                for name, count in tags.items()
            )
            if tags
            else ""
        )
        body = lead(
            "Повторение",
            f"{len(due)} карточек на сегодня"
            + (f" · тег «{esc(tag)}»" if tag else "")
            + ".",
        )
        if chips:
            body += f'<div class="chips"><a class="{"active" if not tag else ""}" href="/study">все</a>{chips}</div>'
        if not due:
            body += '<p class="muted" style="text-align:center">На сегодня всё.</p>'
        for c in due:
            body += f"""<div class="result"><div class="jp" style="font-size:28px">{esc(c["word"])}{speak_btn(c["word"])}</div>
<details><summary class="muted" style="cursor:pointer">Показать ответ</summary>
<div class="roma">{esc(c.get("romaji") or reading_romaji(c.get("reading", "")))}</div>
<p>{esc(c.get("reading", ""))} · {esc(c.get("meaning", ""))} {trans_buttons(c["word"])}</p></details>
<form method="post" action="/review"><input type="hidden" name="word" value="{esc(c["word"])}">
<button class="btn sm" name="quality" value="5">Знаю</button>
<button class="btn ghost sm" name="quality" value="2">Повторить</button></form></div>"""
        self.send(page("Повторение", body, "/study"))

    def stats(self):
        cards = self.store.cards
        body = lead("Статистика", "Ваш прогресс.")
        body += f"""<div class="grid"><div class="card"><div class="ico">{icon("cards", 24)}</div><h3>{len(cards)}</h3><p>карточек всего</p></div>
<div class="card"><div class="ico">{icon("refresh", 24)}</div><h3>{len(self.store.due())}</h3><p>на сегодня</p></div>
<div class="card"><div class="ico">{icon("check", 24)}</div><h3>{sum(c.get("box", 0) >= 3 for c in cards)}</h3><p>выучено</p></div>
<div class="card"><div class="ico">{icon("star", 24)}</div><h3>{self.store.streak()}</h3><p>дней подряд</p></div></div>
<div class="panel" style="max-width:640px;margin:24px auto"><h3>Цель на день</h3>
<p class="muted">Сегодня повторено: {self.store.today_count()} из {self.store.goal}</p>
<div class="progress"><i style="width:{min(100, 100 * self.store.today_count() // self.store.goal)}%"></i></div>
<form method="post" action="/goal" class="search"><input name="goal" type="number" min="1" max="100" value="{self.store.goal}">
<button class="btn sm">Изменить цель</button></form></div>
<div class="panel" style="max-width:640px;margin:20px auto"><h3>История экзаменов</h3><div id="exam-history"></div></div>"""
        activity = self.store.daily_counts(14)
        peak = max((value for _, value in activity), default=0) or 1
        bars = "".join(
            f'<div class="bar-day" title="{iso}: {value}"><i style="height:{max(4, round(80 * value / peak))}%"></i>'
            f"<span>{iso[8:]}</span></div>"
            for iso, value in activity
        )
        body += (
            f'<div class="panel" style="max-width:640px;margin:20px auto"><h3>Активность за 14 дней</h3>'
            f'<div class="bars">{bars}</div>'
            f'<p class="muted">Всего на этой неделе: {sum(v for _, v in activity[-7:])} · '
            f"рекорд серии: {self.store.best_streak()} дн.</p></div>"
        )
        upcoming = self.store.upcoming(7)
        if any(upcoming.values()):
            rows = "".join(
                f'<div class="bookmark"><span>{day}</span><b>{count}</b></div>'
                for day, count in upcoming.items()
            )
            body += (
                f'<div class="panel" style="max-width:640px;margin:20px auto"><h3>Расписание повторений</h3>'
                f"{rows}</div>"
            )
        tags = self.store.tags()
        if tags:
            body += (
                '<div class="panel" style="max-width:640px;margin:20px auto"><h3>Теги</h3>'
                '<div class="chips">'
                + "".join(
                    f'<span class="tag">{esc(tag)} ×{count}</span>'
                    for tag, count in tags.items()
                )
                + "</div></div>"
            )
        body += (
            '<p style="text-align:center"><a class="btn ghost" href="/mistakes">Дневник ошибок '
            f"({len(self.store.data.get('mistakes', []))})</a></p>"
        )
        self.send(page("Статистика", body, "/stats"))

    def facts(self, query=""):
        categories = [
            ("Культура Японии", "культура"),
            ("Японская кухня", "еда"),
            ("История Японии", "история"),
            ("География Японии", "география"),
            ("Японский язык", "язык"),
        ]
        chips = "".join(
            f'<a class="{"active" if query == q else ""}" href="/facts?q={q}">{label}</a>'
            for q, label in categories
        )
        body = lead(
            "Япония",
            "Факты и статьи из Wikipedia.",
            search_form("/facts", query, "чайная церемония"),
        )
        body += f'<div class="chips">{chips}</div>'
        if query:
            for row in search_topics(query, "ru", 6):
                body += (
                    f'<div class="result"><h3>{esc(row.get("title", ""))}</h3>'
                    f"<p>{esc(row.get('extract', ''))}</p>{link(row.get('fullurl', '#'), 'Wikipedia')}</div>"
                )
        self.send(page("Япония", body, "/facts"))

    # --- site studio ----------------------------------------------------------

    def studio(self, q):
        slug = q.get("slug", [""])[0]
        error = q.get("error", [""])[0]
        query = q.get("q", [""])[0]
        subtype = q.get("kind", ["auto"])[0]
        theme = q.get("theme", ["system"])[0]
        accent = q.get("accent", ["shu"])[0]
        density = q.get("density", ["comfortable"])[0]
        layout = q.get("layout", ["editorial"])[0]
        characters = q.get("characters", ["12"])[0]
        raw_sections = q.get("sections", [""])[0]
        chosen_sections = {part for part in raw_sections.split(",") if part} or set(
            sitegen.SECTIONS
        )

        kind_options = "".join(
            f'<option value="{value}"{" selected" if value == subtype else ""}>{label}</option>'
            for value, label in (
                ("auto", "Авто: аниме, манга или факт"),
                ("anime", "Аниме"),
                ("manga", "Манга"),
                ("fact", "Факт о Японии"),
            )
        )
        theme_options = "".join(
            f'<option value="{value}"{" selected" if value == theme else ""}>{label}</option>'
            for value, label in (
                ("system", "Как в системе"),
                ("light", "Светлая"),
                ("dark", "Тёмная"),
                ("sepia", "Сепия"),
                ("contrast", "Контраст"),
            )
        )
        density_options = "".join(
            f'<option value="{value}"{" selected" if value == density else ""}>{label}</option>'
            for value, label in (
                ("comfortable", "Комфортная"),
                ("compact", "Компактная"),
                ("spacious", "Просторная"),
            )
        )
        layout_options = "".join(
            f'<option value="{value}"{" selected" if value == layout else ""}>{label}</option>'
            for value, label in (
                ("editorial", "Редакционный"),
                ("minimal", "Минимальный"),
                ("cinematic", "Кинематографичный"),
                ("magazine", "Журнальный"),
                ("brutalist", "Брутальный"),
                ("zen", "Дзен"),
            )
        )
        character_options = "".join(
            f'<option value="{value}"{" selected" if str(value) == characters else ""}>{value}</option>'
            for value in (8, 12, 18)
        )
        accent_inputs = "".join(
            f'<label class="studio-accent"><input type="radio" name="accent" value="{key}"'
            f'{" checked" if key == accent else ""}><i style="background:{color}"></i>'
            f"{esc(sitegen.ACCENT_NAMES[key]['ru'])}</label>"
            for key, color in sitegen.ACCENTS
        )
        section_labels = (
            ("about", "О произведении"),
            ("characters", "Персонажи"),
            ("staff", "Создатели"),
            ("gallery", "Галерея"),
            ("facts", "Факты и контекст"),
            ("recommendations", "Похожее"),
            ("relations", "Связи"),
            ("trailer", "Трейлер"),
            ("links", "Ссылки"),
        )
        section_inputs = "".join(
            f'<label><input type="checkbox" name="sections" value="{key}"'
            f"{' checked' if key in chosen_sections else ''}> {label}</label>"
            for key, label in section_labels
        )

        style = """<style>
.studio-row{display:flex;gap:10px;flex-wrap:wrap}
.studio-row .studio-input{flex:1;min-width:220px}
.studio-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:14px 0}
.studio-field{display:flex;flex-direction:column;gap:6px;font-size:12px;color:var(--muted)}
.studio-field select{width:100%}
.studio-accents{display:flex;gap:10px;flex-wrap:wrap;min-height:34px;align-items:center}
.studio-accent{display:inline-flex;align-items:center;gap:5px;font-size:12px;cursor:pointer}
.studio-accent input{position:absolute;opacity:0;pointer-events:none}
.studio-accent i{width:14px;height:14px;border-radius:50%;display:block;border:2px solid transparent}
.studio-accent input:checked+i{box-shadow:0 0 0 2px var(--panel),0 0 0 4px var(--ink)}
.studio-sections{border:1px solid var(--line);border-radius:10px;padding:10px 12px;
display:flex;flex-wrap:wrap;gap:8px 16px;margin:0}
.studio-sections legend{font-size:11px;letter-spacing:.12em;text-transform:uppercase;
color:var(--muted);padding:0 6px}
.studio-sections label{font-size:13px;display:inline-flex;gap:6px;align-items:center}
.studio-actions{display:flex;justify-content:space-between;align-items:center;gap:12px;
flex-wrap:wrap;margin-top:12px}
.studio-actions .chips{margin:0}
@media(max-width:760px){.studio-grid{grid-template-columns:1fr 1fr}}
</style>"""
        form = f"""{style}<form method="post" action="/studio" id="studio-form">
<div class="panel" style="text-align:left;margin-bottom:16px">
<div class="studio-row">
<input class="studio-input" name="q" value="{esc(query)}" required
 placeholder="Frieren, One Piece, чайная церемония">
<select name="kind" aria-label="Тип темы">{kind_options}</select>
<button class="btn" type="submit">{icon("sparkle")} Собрать сайт</button>
</div>
<div class="studio-grid">
<label class="studio-field">Тема<select name="theme">{theme_options}</select></label>
<label class="studio-field">Стиль<select name="layout">{layout_options}</select></label>
<label class="studio-field">Плотность<select name="density">{density_options}</select></label>
<label class="studio-field">Персонажей<select name="characters">{character_options}</select></label>
<label class="studio-field">Акцент<div class="studio-accents">{accent_inputs}</div></label>
</div>
<fieldset class="studio-sections"><legend>Разделы</legend>{section_inputs}</fieldset>
<div class="studio-actions"><label><input type="checkbox" name="audio" value="1" checked>
 японская озвучка</label>
<label><input type="checkbox" name="motion" value="1" checked> анимации</label>
<div class="chips">
<button type="button" class="btn ghost sm" data-preset="mini">Мини</button>
<button type="button" class="btn ghost sm" data-preset="standard">Стандарт</button>
<button type="button" class="btn ghost sm" data-preset="full">Полный</button>
</div></div>
</div></form>"""
        script = """<script>(function(){
var form=document.getElementById('studio-form');
var presets={mini:['about','characters','gallery','links'],
standard:['about','characters','staff','gallery','facts','recommendations','links'],
full:['about','characters','staff','gallery','facts','recommendations','relations','trailer','links']};
document.querySelectorAll('[data-preset]').forEach(function(btn){btn.addEventListener('click',function(){
var list=presets[btn.getAttribute('data-preset')]||[];
form.querySelectorAll('input[name="sections"]').forEach(function(input){
input.checked=list.indexOf(input.value)>=0;});
});});
if(form){form.addEventListener('submit',function(){
var btn=form.querySelector('button[type="submit"]');
if(btn){btn.disabled=true;btn.innerHTML='Собираю сайт…';}});}
})();</script>"""

        body = lead(
            "Студия сайтов",
            "Аниме, манга или факт о Японии — готовый фан-сайт на русском, английском "
            "и японском, с фото, персонажами, создателями и японской озвучкой.",
            form,
        )
        if error:
            body += f'<p class="notice warn">{esc(error)}</p>'
        body += (
            '<p class="muted small" style="margin:0 0 20px">Данные собираются из AniList и '
            "Wikipedia. Настройте тему, акцент, плотность и разделы — всё попадёт в готовый сайт. "
            "Сбор занимает до минуты.</p>"
        )

        manifest = sitegen.read_manifest(slug) if slug else {}
        if manifest:
            pages = manifest.get("pages") or {}
            lang_links = "".join(
                f'<a class="btn ghost sm" href="/studio/files/{slug}/{pages.get(code, "index.html")}" '
                f'target="_blank" rel="noreferrer">{sitegen.LANG_LABEL[code]} · '
                f"{sitegen.LANG_TITLE[code]}</a>"
                for code in sitegen.LANGS
                if pages.get(code)
            )
            preview_tabs = "".join(
                f'<button type="button" class="btn ghost sm{" active" if code == "ru" else ""}" '
                f'data-preview="{pages.get(code)}">{sitegen.LANG_LABEL[code]}</button>'
                for code in sitegen.LANGS
                if pages.get(code)
            )
            titles = manifest.get("title") or {}
            name = (
                titles.get("ru")
                or titles.get("english")
                or titles.get("native")
                or manifest.get("query")
                or "Сайт"
            )
            kind_label = {
                "anime": "аниме",
                "manga": "манга",
                "fact": "факт о Японии",
            }.get(manifest.get("kind"), "сайт")
            settings = manifest.get("options") or {}
            sections_count = len(settings.get("sections") or [])
            meta = (
                f"{kind_label} · {manifest.get('characters', 0)} персонажей · "
                f"{manifest.get('staff', 0)} создателей · {sections_count} разделов · "
                f"{manifest.get('generated', '')[:10]}"
            )
            body += (
                f'<div class="panel" style="margin-bottom:20px">'
                f'<div style="display:flex;justify-content:space-between;align-items:flex-start;'
                f'gap:16px;flex-wrap:wrap"><div><span class="tag">готовый сайт</span>'
                f'<h3 style="margin:6px 0 0">{esc(name)}</h3>'
                f'<p class="muted small">{esc(meta)}</p></div>'
                f'<div class="actions" style="justify-content:flex-start">'
                f'<a class="btn sm" href="/studio/files/{slug}/index.html" target="_blank" '
                f'rel="noreferrer">{icon("external")} Открыть</a>'
                f'<a class="btn ghost sm" href="/studio/download/{slug}">'
                f"{icon('download')} Скачать ZIP</a></div></div>"
                f'<div class="chips" style="margin:16px 0 8px">{preview_tabs}{lang_links}</div>'
                f'<iframe id="studio-preview" src="/studio/files/{slug}/index.html" '
                f'title="Предпросмотр сайта" loading="lazy" style="width:100%;height:72vh;'
                f"min-height:420px;border:1px solid var(--line);border-radius:var(--radius);"
                f'background:#fff"></iframe></div>'
            )
            body += (
                f'<script>(function(){{document.querySelectorAll("[data-preview]").forEach('
                f'function(btn){{btn.addEventListener("click",function(){{'
                f'document.querySelectorAll("[data-preview]").forEach(function(other){{'
                f'other.classList.remove("active");}});btn.classList.add("active");'
                f'var frame=document.getElementById("studio-preview");'
                f'if(frame){{frame.src="/studio/files/{slug}/"+btn.getAttribute("data-preview");}}'
                f"}});}});}})();</script>"
            )
            body += (
                '<div class="grid">'
                f'<div class="card"><div class="ico">{icon("globe", 24)}</div>'
                "<h3>Три локали</h3><p>Русская, английская и японская страницы с общим оформлением.</p></div>"
                f'<div class="card"><div class="ico">{icon("headphones", 24)}</div>'
                "<h3>Японская озвучка</h3><p>Название и описание читает синтез речи — прямо в браузере.</p></div>"
                f'<div class="card"><div class="ico">{icon("download", 24)}</div>'
                "<h3>Портативная папка</h3><p>ZIP открывается локально: ни сервера, ни сборки.</p></div></div>"
            )
        else:
            if slug:
                body += (
                    '<p class="notice warn">Сайт не найден — возможно, кэш очищен. '
                    "Соберите его заново.</p>"
                )
            body += (
                '<div class="grid">'
                f'<div class="card"><div class="ico">{icon("sparkle", 24)}</div>'
                "<h3>Что собирается</h3><p>Обложка, синопсис, персонажи с биографиями и сэйю, создатели, рейтинги, галерея и ссылки.</p></div>"
                f'<div class="card"><div class="ico">{icon("globe", 24)}</div>'
                "<h3>Локализация</h3><p>Wikipedia даёт тексты на трёх языках; недостающее переводится с пометкой.</p></div>"
                f'<div class="card"><div class="ico">{icon("volume", 24)}</div>'
                "<h3>Озвучка</h3><p>Японские название и описание сохраняются в MP3 рядом с сайтом.</p></div></div>"
            )

        recent = sitegen.list_sites(6)
        if recent:
            body += '<h2 class="section">Недавние сайты</h2><div class="grid">'
            for item in recent:
                item_titles = item.get("title") or {}
                item_name = (
                    item_titles.get("ru")
                    or item_titles.get("english")
                    or item_titles.get("native")
                    or item.get("query")
                    or "Сайт"
                )
                item_slug = item.get("slug") or ""
                body += (
                    f'<div class="card"><span class="tag">{esc(item.get("kind") or "сайт")}</span>'
                    f"<h3>{esc(item_name)}</h3>"
                    f'<p class="muted small">{esc(str(item.get("generated") or "")[:10])}</p>'
                    f'<div class="actions" style="justify-content:flex-start">'
                    f'<a class="btn ghost sm" href="/studio?slug={quote(item_slug)}">Открыть</a>'
                    f'<a class="btn ghost sm" href="/studio/download/{quote(item_slug)}">ZIP</a></div></div>'
                )
            body += "</div>"
        self.send(page("Студия сайтов", body + script, "/studio"))

    def studio_build(self, data):
        query = data.get("q", [""])[0].strip()
        kind = data.get("kind", ["auto"])[0]
        audio = data.get("audio", [""])[0] in {"1", "on", "true", "yes"}
        options = {
            "theme": data.get("theme", ["system"])[0],
            "accent": data.get("accent", ["shu"])[0],
            "density": data.get("density", ["comfortable"])[0],
            "layout": data.get("layout", ["editorial"])[0],
            "characters": data.get("characters", ["12"])[0],
            "sections": data.get("sections", []),
            "audio": audio,
            "motion": data.get("motion", [""])[0] in {"1", "on", "true"},
        }
        if not query:
            return self.redirect("/studio?error=" + quote("Укажите тему сайта."))
        if kind not in {"auto", "anime", "manga", "fact"}:
            kind = "auto"
        try:
            result = sitegen.generate(query, kind, audio=audio, options=options)
        except ApiError as exc:
            return self.redirect("/studio?error=" + quote(str(exc), safe=""))
        except Exception as exc:
            LOGGER.exception("Site generation failed")
            return self.redirect(
                "/studio?error="
                + quote("Не удалось собрать сайт: " + str(exc), safe="")
            )
        self.redirect("/studio?slug=" + quote(result["slug"]))

    def studio_file(self, path):
        rest = unquote(path[len("/studio/files/") :])
        slug, _, relative = rest.partition("/")
        try:
            target = sitegen.site_file(slug, relative or "index.html")
        except FileNotFoundError:
            return self.send(
                page("404", lead("Файл не найден", "Соберите сайт заново из студии.")),
                404,
            )
        except ValueError:
            return self.send(page("Ошибка", lead("Недопустимый путь")), 400)
        mime, _encoding = mimetypes.guess_type(target.name)
        mime = mime or "application/octet-stream"
        if mime.startswith("text/") or mime in {
            "application/javascript",
            "application/json",
            "image/svg+xml",
        }:
            mime += "; charset=utf-8"
        self.send(
            target.read_bytes(),
            200,
            mime,
            {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    def studio_download(self, slug):
        try:
            archive = sitegen.site_zip(slug)
        except (FileNotFoundError, ValueError):
            return self.send(
                page("404", lead("Сайт не найден", "Соберите его заново из студии.")),
                404,
            )
        self.send(
            archive.read_bytes(),
            200,
            "application/zip",
            {"Content-Disposition": f'attachment; filename="{slug}.zip"'},
        )

    def tts(self, q):
        text = q.get("q", [""])[0].strip()
        slow = q.get("slow", ["0"])[0].lower() in {"1", "true", "yes", "on"}
        try:
            data = tts_audio(text, slow=slow)
        except ApiError as exc:
            return self.send(
                json.dumps({"error": str(exc)}, ensure_ascii=False).encode(),
                502,
                "application/json",
            )
        self.send(data, 200, "audio/mpeg", {"Cache-Control": "public, max-age=86400"})

    def api_translate(self, q):
        text = q.get("q", [""])[0].strip()
        if not text:
            return self.send(
                json.dumps({"error": "Пустой запрос"}).encode(), 400, "application/json"
            )
        try:
            source = detect_language(text)
            target = q.get("to", ["ru" if source == "ja" else "ja"])[0]
            result = translate(text, source, target)
            payload = {
                "result": result,
                "source": source,
                "target": target,
                "romaji": phrase_romaji(result) if target == "ja" else "",
            }
            self.send(
                json.dumps(payload, ensure_ascii=False).encode(),
                200,
                "application/json",
            )
        except ApiError as exc:
            self.send(
                json.dumps({"error": str(exc)}, ensure_ascii=False).encode(),
                502,
                "application/json",
            )

    def download(self, q):
        url = q.get("url", [""])[0]
        if not is_allowed_image_url(url):
            raise ValueError("Скачивание только с AniList, MangaDex и публичных CDN")
        data = fetch_bytes(url)
        name = (
            "".join(
                c
                for c in q.get("name", ["download.jpg"])[0]
                if c.isalnum() or c in "-_."
            )[:80]
            or "download.jpg"
        )
        self.send(
            data,
            200,
            "image/jpeg",
            {"Content-Disposition": f'attachment; filename="{name}"'},
        )


def serve(host: str = "127.0.0.1", port: int = 8765):
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s"
    )
    LOGGER.info("Starting web server on http://%s:%s", host, port)
    server = ThreadingHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    LOGGER.info("Web server stopped")
