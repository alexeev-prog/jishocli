import io
import json
import os
import threading
import unittest
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from jishocli import cli, pronunciation
from jishocli.course import COURSES, all_lessons, get_lesson, lesson_neighbors
from jishocli.storage import Store
from jishocli.util import DiskCache, TTLMemo, cached_romaji, parallel_map


class UtilTests(unittest.TestCase):
    def test_ttl_memo_expires(self):
        memo = TTLMemo(ttl=0)
        memo.put("a", 1)
        self.assertIsNone(memo.get("a"))

    def test_parallel_map_preserves_order_and_handles_errors(self):
        def fail(value):
            raise RuntimeError("boom")

        self.assertEqual(parallel_map(lambda x: x * 2, [1, 2, 3]), [2, 4, 6])
        self.assertEqual(parallel_map(fail, [1]), [None])

    def test_disk_cache_roundtrip_isolated_home(self):
        with (
            TemporaryDirectory() as home,
            patch.dict(os.environ, {"JISHOCLI_HOME": home}),
        ):
            cache = DiskCache("unit", ttl=60)
            cache.put("k", {"v": 1})
            self.assertEqual(cache.get("k"), {"v": 1})
            self.assertEqual(cache.purge(), 1)
            self.assertIsNone(cache.get("k"))

    def test_cached_romaji(self):
        self.assertEqual(cached_romaji("ねこ"), "neko")
        self.assertEqual(cached_romaji("ねこ"), "neko")


class PronunciationTests(unittest.TestCase):
    def test_mora_splitting(self):
        self.assertEqual(pronunciation.morae("がっこう"), ["が", "っ", "こ", "う"])
        self.assertEqual(pronunciation.morae("きゃく"), ["きゃ", "く"])
        self.assertEqual(pronunciation.morae("コーヒー"), ["コ", "ー", "ヒ", "ー"])
        self.assertEqual(pronunciation.morae("しんぶん"), ["し", "ん", "ぶ", "ん"])
        self.assertEqual(pronunciation.mora_count("がっこう"), 4)
        self.assertEqual(pronunciation.mora_count("きゃく"), 2)

    def test_analyze_warnings_and_kinds(self):
        info = pronunciation.analyze("がっこう")
        self.assertEqual(info["count"], 4)
        self.assertEqual(
            [item["kind"] for item in info["items"]], ["mora", "pause", "mora", "mora"]
        )
        self.assertTrue(info["warnings"])
        long_info = pronunciation.analyze("コーヒー")
        self.assertIn("long", [item["kind"] for item in long_info["items"]])
        n_info = pronunciation.analyze("しんぶん")
        self.assertIn("n", [item["kind"] for item in n_info["items"]])

    def test_pitch_patterns_match_mora_counts(self):
        for word in pronunciation.PITCH_WORDS:
            self.assertEqual(
                len(pronunciation.morae(word["reading"])),
                len(word["pattern"]),
                word["word"],
            )

    def test_pronounce_cli(self):
        with (
            TemporaryDirectory() as home,
            redirect_stdout(io.StringIO()) as out,
            patch.dict(
                os.environ,
                {"HOME": home, "JISHOCLI_HOME": os.path.join(home, ".jishocli")},
            ),
        ):
            cli.main(["pronounce", "がっこう"])
            cli.main(["pronounce", "--pairs"])
        text = out.getvalue()
        self.assertIn("мор: 4", text)
        self.assertIn("おばあさん", text)


class TTSAndUITests(unittest.TestCase):
    def test_slow_tts_uses_provider_speed_and_separate_cache(self):
        import io

        from jishocli import api

        audio = b"\xff\xf3" + b"x" * 1000
        captured = []

        def fake_open(request, timeout=0):
            captured.append(request.full_url)
            return io.BytesIO(audio)

        with (
            TemporaryDirectory() as home,
            patch.dict(os.environ, {"HOME": home}),
            patch("jishocli.api._open", side_effect=fake_open),
        ):
            api.tts_audio("ありがとう", slow=True)
            api.tts_audio("ありがとう")
        self.assertTrue(any("ttsspeed=0.5" in url for url in captured))
        self.assertTrue(any("ttsspeed=1" in url for url in captured))

    def test_drawing_and_motion_js(self):
        from jishocli.web import JS

        for needle in (
            "nearMask",
            "scoreDrawing",
            "Math.pow(blend,0.85)",
            "initMotion",
            "IntersectionObserver",
            "prefers-reduced-motion",
            "translate3d(0,",
        ):
            self.assertIn(needle, JS)

    def test_theme_presets_and_settings_boot(self):
        from jishocli.web import page

        html = page("Тест", "").decode()
        for preset in (
            "sepia",
            "forest",
            "ocean",
            "lavender",
            "sakura",
            "night",
            "midnight",
            "coffee",
            "contrast",
        ):
            self.assertIn(f':root[data-theme="{preset}"]', html)
        self.assertIn(":root{color-scheme:light", html)
        self.assertIn("--font-size:15px", html)
        self.assertIn("--field-scale:1", html)
        self.assertIn("jishocli:settings", html)

    def test_page_has_palette_crumbs_and_loadbar(self):
        from jishocli.web import page

        rendered = page("Тест", "", "/search").decode()
        for needle in (
            'id="cmd-input"',
            'id="palette-dialog"',
            'id="loadbar"',
            'class="crumbs"',
            "PALETTE_ITEMS",
            "Ctrl/⌘ + K",
        ):
            self.assertIn(needle, rendered)
        home = page("Главная", "", "/").decode()
        self.assertNotIn('class="crumbs"', home)
        self.assertIn("openPalette", rendered)
        self.assertIn("renderHomeProgress", rendered)


class ContentV08Tests(unittest.TestCase):
    def test_vocab_base_is_broad_and_unique(self):
        from jishocli.quiz import VOCAB

        self.assertGreaterEqual(len(VOCAB), 150)
        words = [word for word, _reading, _ru in VOCAB]
        self.assertEqual(len(words), len(set(words)))
        for word, reading, meaning in VOCAB:
            self.assertTrue(word and reading and meaning)

    def test_travel_and_work_have_writing_tasks(self):
        from jishocli.course import get_lesson

        for lesson_id in ("TRAVEL-10", "WORK-10"):
            lesson = get_lesson(lesson_id)
            self.assertIn("word_order", lesson)
            self.assertTrue(lesson["word_order"]["answer"])


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "cards.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_tags_search_and_stats(self):
        self.assertTrue(
            self.store.add({"word": "猫", "meaning": "кот", "tags": "n5 animals"})
        )
        self.assertFalse(self.store.add({"word": "猫", "meaning": "кот"}))
        self.assertEqual(self.store.tags(), {"animals": 1, "n5": 1})
        self.assertEqual(len(self.store.search("кот")), 1)
        self.assertEqual(len(self.store.search("n5")), 1)
        self.assertEqual(self.store.stats()["new"], 1)

    def test_sm2_grows_and_lapses(self):
        self.store.add({"word": "水", "meaning": "вода"})
        card = self.store.get("水")
        self.store.review(card, 5)
        first = card["interval"]
        self.assertGreaterEqual(first, 1)
        self.store.review(card, 5)
        self.assertGreaterEqual(card["interval"], first)
        self.assertGreaterEqual(card["ease"], 1.3)
        card["due"] = "2000-01-01"
        self.store.review(card, 1)
        self.assertEqual(card["interval"], 1)
        self.assertEqual(card["lapses"], 1)

    def test_mistakes_journal(self):
        self.store.add_mistake("Вопрос", "ответ", "неверно", "quiz")
        self.store.add_mistake("Вопрос", "ответ", "неверно", "quiz")
        self.assertEqual(len(self.store.mistakes()), 1)
        self.assertEqual(self.store.mistake_stats(), {"quiz": 1})
        self.assertEqual(self.store.clear_mistakes(), 1)
        self.assertEqual(self.store.mistakes(), [])

    def test_lesson_notes(self):
        self.store.set_lesson_note("N4-01", "  помнить про ている  ")
        self.assertEqual(self.store.lesson_note("N4-01"), "помнить про ている")
        self.store.set_lesson_note("N4-01", "")
        self.assertEqual(self.store.lesson_note("N4-01"), "")

    def test_export_and_import(self):
        self.store.add(
            {"word": "犬", "reading": "いぬ", "meaning": "собака", "tags": ["n5"]}
        )
        markdown = self.store.export_markdown()
        self.assertIn("собака", markdown)
        self.assertIn("n5", markdown)
        csv_text = self.store.export_csv()
        self.assertIn("tags", csv_text.splitlines()[0])
        other = Store(Path(self.tmp.name) / "other.json")
        self.assertEqual(other.import_csv(csv_text), 1)
        self.assertEqual(other.cards[0]["word"], "犬")
        anki = self.store.export_anki()
        self.assertIn("jishocli::n5", anki)

    def test_history_helpers(self):
        self.store.add({"word": "空", "meaning": "небо"})
        card = self.store.get("空")
        self.store.review(card, 4)
        self.assertEqual(self.store.today_count(), 1)
        self.assertEqual(self.store.streak(), 1)
        self.assertEqual(len(self.store.daily_counts(7)), 7)
        self.assertTrue(
            all(isinstance(v, int) for v in self.store.upcoming(7).values())
        )


class CourseV05Tests(unittest.TestCase):
    def test_courses_and_lessons(self):
        ids = [c["id"] for c in COURSES]
        for expected in ("LISTEN", "READ", "N2", "TRAVEL", "WORK"):
            self.assertIn(expected, ids)
        self.assertEqual(len(COURSES), 14)
        lessons = all_lessons()
        self.assertGreaterEqual(len(lessons), 150)
        self.assertEqual(len({l["id"] for l in lessons}), len(lessons))
        required = {
            "goal",
            "text",
            "grammar",
            "syntax",
            "practice",
            "pronunciation",
            "quiz",
            "links",
        }
        for lesson in lessons:
            self.assertTrue(required.issubset(lesson), lesson["id"])
            self.assertGreaterEqual(len(lesson["quiz"]), 2, lesson["id"])

    def test_new_lesson_navigation(self):
        self.assertEqual(get_lesson("LISTEN-03")["id"], "LISTEN-03")
        nav = lesson_neighbors("READ-02")
        self.assertEqual(nav["course"]["id"], "READ")
        self.assertEqual(nav["prev"], "READ-01")
        self.assertEqual(nav["next"], "READ-03")


class CliV05Tests(unittest.TestCase):
    def test_offline_commands(self):
        with (
            TemporaryDirectory() as home,
            redirect_stdout(io.StringIO()) as out,
            patch.dict(
                os.environ,
                {"HOME": home, "JISHOCLI_HOME": os.path.join(home, ".jishocli")},
            ),
        ):
            cli.main(["tips"])
            cli.main(["version"])
            cli.main(["history"])
            cli.main(["mistakes"])
            cli.main(["stats"])
        text = out.getvalue()
        self.assertIn("Подсказки", text)
        self.assertIn("jishocli", text)
        self.assertIn("Активность", text)
        self.assertIn("Дневник ошибок", text)

    def test_export_markdown_and_cards_filter(self):
        with (
            TemporaryDirectory() as home,
            redirect_stdout(io.StringIO()) as out,
            patch.dict(
                os.environ,
                {"HOME": home, "JISHOCLI_HOME": os.path.join(home, ".jishocli")},
            ),
        ):
            cli.main(["add", "猫", "--reading", "ねこ", "--meaning", "кот"])
            cli.main(
                [
                    "export",
                    "--format",
                    "markdown",
                    "--out",
                    os.path.join(home, "cards.md"),
                ]
            )
            cli.main(["cards", "--search", "кот"])
            saved = Path(home, "cards.md").read_text(encoding="utf-8")
        self.assertIn("кот", saved)
        self.assertIn("猫", out.getvalue())

    def test_read_uses_chapters_and_saves_progress(self):
        chapters = [
            {
                "id": "c1",
                "chapter": "1",
                "volume": "1",
                "title": "",
                "pages": 2,
                "language": "en",
            },
            {
                "id": "c2",
                "chapter": "2",
                "volume": "1",
                "title": "",
                "pages": 2,
                "language": "en",
            },
        ]
        pages = {"urls": ["https://x/1.jpg", "https://x/2.jpg"], "count": 2}
        with (
            TemporaryDirectory() as home,
            redirect_stdout(io.StringIO()) as out,
            patch.dict(
                os.environ,
                {"HOME": home, "JISHOCLI_HOME": os.path.join(home, ".jishocli")},
            ),
            patch(
                "jishocli.cli.mangadex_search",
                return_value=[
                    {
                        "id": "m1",
                        "title": "Test",
                        "title_japanese": "テスト",
                        "status": "ONGOING",
                        "year": 2020,
                    }
                ],
            ),
            patch(
                "jishocli.cli.mangadex_manga",
                return_value={"title": "Test", "title_japanese": "テスト"},
            ),
            patch("jishocli.cli.mangadex_languages", return_value=["en"]),
            patch("jishocli.cli.mangadex_chapters", return_value=chapters),
            patch("jishocli.cli.mangadex_pages", return_value=pages),
        ):
            cli.main(["read", "Test"])
            cli.main(["read", "Test", "--chapter", "1", "--page", "2"])
            cli.main(["read", "Test", "--chapter", "next"])
            saved = json.loads(
                Path(home, ".jishocli", "cards.json").read_text(encoding="utf-8")
            )
        text = out.getvalue()
        self.assertIn("Глава 1", text)
        self.assertIn("Глава 2", text)
        self.assertEqual(saved["reading"]["m1"]["chapter_label"], "2")

    def test_doctor_reports_checks(self):
        with (
            TemporaryDirectory() as home,
            redirect_stdout(io.StringIO()) as out,
            patch.dict(
                os.environ,
                {"HOME": home, "JISHOCLI_HOME": os.path.join(home, ".jishocli")},
            ),
            patch("socket.create_connection", side_effect=OSError("offline")),
        ):
            cli.main(["doctor"])
        text = out.getvalue()
        self.assertIn("Python", text)
        self.assertIn("Janome", text)
        self.assertIn("нет соединения", text)


class WebV05Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cli_web_handler())
        cls.server.RequestHandlerClass.store = Store(Path(cls.tmp.name) / "cards.json")
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.tmp.cleanup()

    def get(self, path):
        with urlopen(self.base + path, timeout=30) as response:
            return response.read().decode()

    def post(self, path, data):
        request = Request(
            self.base + path, data=urlencode(data).encode(), method="POST"
        )
        with urlopen(request, timeout=30) as response:
            return response.read().decode()

    def test_daily_word_card_feedback(self):
        import re

        home = self.get("/")
        match = re.search(
            r'class="panel daily".*?name="word" value="([^"]*)"'
            r'.*?name="reading" value="([^"]*)".*?name="meaning" value="([^"]*)"',
            home,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        word, reading, meaning = match.groups()
        first = self.post(
            "/card",
            {
                "word": word,
                "reading": reading,
                "meaning": meaning,
                "source": "daily",
                "next": "/",
            },
        )
        self.assertIn("добавлено в карточки", first)
        second = self.post(
            "/card",
            {
                "word": word,
                "reading": reading,
                "meaning": meaning,
                "source": "daily",
                "next": "/",
            },
        )
        self.assertIn("уже есть", second)

    def test_write_page(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 109 109">'
            '<path d="M20 20L80 80"/></svg>'
        )
        with patch("jishocli.web.kanji_strokes", return_value=svg):
            page_text = self.get("/write?q=%E6%97%A5%E6%9C%AC")
        for needle in (
            'id="write-grid"',
            "user-canvas",
            "checkWriting",
            "write-total",
            "draw-block",
            "data-char",
        ):
            self.assertIn(needle, page_text)

    def test_settings_page(self):
        page_text = self.get("/settings")
        for needle in (
            'id="settings-page"',
            "set-accent",
            "set-accent2",
            "set-ink",
            "set-paper",
            "font-card",
            "data-font-kind",
            "swatch",
            "set-fontSize",
            "set-fieldScale",
            "set-radius",
            "set-maxw",
            "set-density",
            "set-motion",
            "set-smooth",
            "theme-card",
            "settings-preview",
        ):
            self.assertIn(needle, page_text)
        home = self.get("/")
        self.assertIn('href="/settings"', home)
        self.assertIn("jishocli:settings", home)

    def test_markdown_export_and_tag_filters(self):
        store = self.server.RequestHandlerClass.store
        store.add({"word": "猫", "reading": "ねこ", "meaning": "кот", "tags": ["n5"]})
        store.add(
            {"word": "犬", "reading": "いぬ", "meaning": "собака", "tags": ["animals"]}
        )
        with urlopen(self.base + "/export.md", timeout=20) as response:
            body = response.read().decode()
            self.assertIn("markdown", response.headers.get("Content-Type", ""))
        self.assertIn("кот", body)
        tagged = self.get("/study?tag=animals")
        self.assertIn("собака", tagged)
        self.assertNotIn("猫", tagged)
        flashcards = self.get("/flashcards?tag=animals")
        self.assertIn("собака", flashcards)

    def test_pronunciation_page(self):
        page_text = self.get("/pronunciation?q=%E3%81%8C%E3%81%A3%E3%81%93%E3%81%86")
        self.assertIn("мор:", page_text)
        self.assertIn("mora-row", page_text)
        self.assertIn("Минимальные пары", page_text)
        self.assertIn("Высота тона", page_text)

    def test_translate_page_card(self):
        with patch("jishocli.web.translate", return_value="Привет"):
            page_text = self.get(
                "/translate?q=%E3%81%93%E3%82%93%E3%81%AB%E3%81%A1%E3%81%AF"
            )
        self.assertIn("trans-card", page_text)
        self.assertIn("data-translation", page_text)
        self.assertIn("Привет", page_text)
        self.assertIn("trans-history", page_text)

    def test_new_pages(self):
        self.assertIn("совет дня", self.get("/tips"))
        self.assertIn("Активность", self.get("/history"))
        self.assertIn("Дневник ошибок", self.get("/mistakes"))

    def test_lesson_note_roundtrip(self):
        with patch("jishocli.web.save_svg"):
            self.post("/lesson-note", {"id": "N4-01", "note": "повторить ている"})
            self.assertIn("повторить ている", self.get("/lesson/N4-01"))

    def test_reader_pages(self):
        chapters = [
            {
                "id": "c1",
                "chapter": "1",
                "volume": "1",
                "title": "",
                "pages": 3,
                "language": "en",
            },
            {
                "id": "c2",
                "chapter": "2",
                "volume": "1",
                "title": "",
                "pages": 3,
                "language": "en",
            },
        ]
        pages = {"urls": [f"https://x/{i}.jpg" for i in range(1, 4)], "count": 3}
        with (
            patch(
                "jishocli.web.mangadex_manga",
                return_value={
                    "title": "Test",
                    "title_japanese": "テスト",
                    "status": "ONGOING",
                    "year": 2020,
                    "genres": [],
                    "description": "",
                },
            ),
            patch("jishocli.web.mangadex_chapters", return_value=chapters),
            patch("jishocli.web.mangadex_languages", return_value=["en"]),
            patch("jishocli.web.mangadex_pages", return_value=pages),
        ):
            chapters_page = self.get("/read?id=m1&lang=en")
            single = self.get("/read?id=m1&chapter=c1&page=2")
            double = self.get("/read?id=m1&chapter=c1&page=2&mode=double")
        self.assertIn("Начать с главы 1", chapters_page)
        self.assertIn("data-progress", single)
        self.assertIn("reader-head", single)
        self.assertIn("reader-pair", double)
        self.assertIn("гл. 2", single)

    def test_design_layer_on_pages(self):
        page_text = self.get("/")
        self.assertIn("backdrop-filter", page_text)
        self.assertIn("score-ring", page_text)


def cli_web_handler():
    from jishocli.web import Handler

    return Handler


if __name__ == "__main__":
    unittest.main()


class DesignV09Tests(unittest.TestCase):
    def test_design_layer_and_motion_guards(self):
        from jishocli.web import CSS, JS

        for needle in (
            "modern design layer",
            "backdrop-filter:blur(20px)",
            "prefers-reduced-motion:reduce",
            "*::before,*::after",
            "score-ring",
            "ringIn",
            "pageIn",
            "backdrop-filter:none",
        ):
            self.assertIn(needle, CSS)
        for needle in ("animateScore", "draw-ring", "write-ring", "no-motion"):
            self.assertIn(needle, JS)
