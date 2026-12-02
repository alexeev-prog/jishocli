import json
import os
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jishocli import sitegen
from jishocli.api import ApiError


def sample_data() -> dict:
    return {
        "kind": "anime",
        "query": "Frieren",
        "slug": "frieren-beyond-journey-s-end-abc123",
        "generated": "2026-12-01T00:00:00+00:00",
        "title": {
            "native": "葬送のフリーレン",
            "romaji": "Sousou no Frieren",
            "english": "Frieren: Beyond Journey's End",
            "ru": "Провожающая в последний путь Фрирен",
            "en": "Frieren: Beyond Journey's End",
            "ja": "葬送のフリーレン",
        },
        "summary": {
            "ru": "Эльфийка-магичка переживает своих спутников и заново открывает людей.",
            "en": "An elven mage outlives her party and learns what people meant to her.",
            "ja": "勇者一行の旅を終えたエルフの魔法使いが、人を知る旅に出る。",
        },
        "summary_source": {"ru": "machine", "en": "anilist", "ja": "wikipedia"},
        "meta": {
            "year": 2023,
            "format": "TV",
            "status": "FINISHED",
            "score": 9.3,
            "mean_score": 9.2,
            "episodes": 28,
            "chapters": None,
            "volumes": None,
            "duration": 24,
            "studios": ["Madhouse"],
            "genres": ["Adventure", "Drama", "Fantasy"],
            "tags": ["Coming of Age", "Elves", "Time Skip", "Travel"],
            "tag_details": [
                {"name": "Elves", "description": "Elven characters", "rank": 90}
            ],
            "rankings": [
                {
                    "rank": 3,
                    "type": "RATED",
                    "context": "highest rated",
                    "year": 2023,
                    "season": "FALL",
                    "all_time": True,
                }
            ],
            "next_episode": {
                "episode": 5,
                "airingAt": 1767225600,
                "timeUntilAiring": 3600,
            },
            "popularity": 1234567,
            "favourites": 98765,
            "season": "FALL",
            "season_year": 2023,
            "start_date": {"year": 2023, "month": 9, "day": 29},
            "end_date": {"year": 2024, "month": 3, "day": 22},
            "synonyms": ["Frieren at the Funeral", "Sousou no Frieren"],
            "source": "MANGA",
            "trailer": "https://www.youtube.com/watch?v=8Sh0h7Y1Q4E",
        },
        "cover": None,
        "banner": "",
        "characters": [
            {
                "name": "Frieren",
                "native": "フリーレン",
                "role": "main",
                "va": "Atsumi Tanezaki",
                "image": None,
                "description": "A brave elven mage.",
                "age": "1000+",
                "birthday": {"year": None, "month": 4, "day": 2},
                "gender": "Female",
                "blood_type": "A",
                "favourites": 1234,
                "appearances": ["Frieren", "Frieren 2"],
            },
            {
                "name": "Fern",
                "native": "フェルン",
                "role": "main",
                "va": "Kana Ichinose",
                "image": None,
            },
        ],
        "staff": [
            {"name": "Keiichiro Saito", "native": "斎藤圭一郎", "role": "Director"},
            {
                "name": "Kanehito Yamada",
                "native": "山田鐘人",
                "role": "Original Creator",
            },
        ],
        "notes": {
            "ru": [
                {
                    "title": "Эльфы",
                    "extract": "Эльфы в японской фэнтези.",
                    "url": "https://ru.wikipedia.org/wiki/Эльфы",
                }
            ],
            "en": [
                {
                    "title": "Elf",
                    "extract": "Elves in fantasy.",
                    "url": "https://en.wikipedia.org/wiki/Elf",
                }
            ],
            "ja": [
                {
                    "title": "エルフ",
                    "extract": "ファンタジーのエルフ。",
                    "url": "https://ja.wikipedia.org/wiki/エルフ",
                }
            ],
        },
        "links": [{"site": "AniList", "url": "https://anilist.co/anime/154587"}],
        "relations": [
            {
                "relation": "SEQUEL",
                "title": "Frieren 2",
                "format": "TV",
                "url": "https://anilist.co/anime/2",
            }
        ],
        "recommendations": [
            {
                "title": "Mushishi",
                "native": "蟲師",
                "format": "TV",
                "score": 8.7,
                "image": None,
                "url": "https://anilist.co/anime/3",
            }
        ],
        "wiki": {
            "ja": {
                "title": "葬送のフリーレン",
                "url": "https://ja.wikipedia.org/wiki/葬送のフリーレン",
            }
        },
        "audio_title": "葬送のフリーレン",
        "audio_intro": "勇者一行の旅を終えたエルフの魔法使い。",
    }


class BuildTests(unittest.TestCase):
    def test_builds_three_localized_pages(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            manifest = sitegen.build_site(sample_data(), out, audio=False)
            for name in (
                "index.html",
                "en.html",
                "ja.html",
                "style.css",
                "app.js",
                "site.json",
            ):
                self.assertTrue((out / name).is_file(), name)
            ru = (out / "index.html").read_text(encoding="utf-8")
            en = (out / "en.html").read_text(encoding="utf-8")
            ja = (out / "ja.html").read_text(encoding="utf-8")
            self.assertIn('lang="ru"', ru)
            self.assertIn('lang="en"', en)
            self.assertIn('lang="ja"', ja)
            self.assertIn("Провожающая в последний путь Фрирен", ru)
            self.assertIn("Frieren: Beyond Journey&#x27;s End", en)
            self.assertIn("葬送のフリーレン", ja)
            self.assertIn("Персонажи", ru)
            self.assertIn("Characters", en)
            self.assertIn("キャラクター", ja)
            self.assertIn("Создатели", ru)
            self.assertIn("Режиссёр", ru)
            self.assertIn("машинный перевод", ru)
            self.assertIn('href="en.html"', ru)
            self.assertIn('href="ja.html"', ru)
            self.assertIn("data-reveal", ru)
            self.assertIn("フリーレン", ru)
            self.assertNotIn("undefined", ru)
            self.assertIn('class="stats"', ru)
            self.assertEqual(ru.count('<div class="stat">'), 8)
            self.assertIn("Популярность", ru)
            self.assertIn("Осень 2023", ru)
            self.assertIn('class="tags"', ru)
            self.assertIn("Теги", ru)
            self.assertIn("Другие названия", ru)
            self.assertIn('class="person-open"', ru)
            self.assertIn('id="person"', ru)
            self.assertIn("Возраст::1000+", ru)
            self.assertIn('data-appearances="Frieren · Frieren 2"', ru)
            self.assertIn('data-kind="Создатель"', ru)
            self.assertNotIn("A brave elven mage.", ru)
            self.assertIn("День рождения", ru)
            self.assertIn('class="rankings"', ru)
            self.assertIn("#3", ru)
            self.assertIn("Следующая серия", ru)
            self.assertIn('class="recs"', ru)
            self.assertIn("Похожее", ru)
            self.assertIn("Mushishi", ru)
            self.assertIn('class="trailer"', ru)
            self.assertIn("Трейлер", ru)
            self.assertIn("Продолжение", ru)
            self.assertIn("data-theme-toggle", ru)
            self.assertIn("data-accent-toggle", ru)
            self.assertIn('class="swatch"', ru)
            self.assertEqual(ru.count('class="swatch"'), 10)
            self.assertIn("jishocli:site-theme", ru)
            self.assertIn("jishocli:site-accent", ru)
            self.assertIn("data-mobile-nav", ru)
            css = (out / "style.css").read_text(encoding="utf-8")
            self.assertIn("--paper:#121212", css)
            self.assertNotIn("#12100d", css)
            self.assertIn(':root[data-accent="ai"]', css)
            self.assertIn("--accent:#3b5bdb", css)
            self.assertIn("prefers-color-scheme:dark", css)
            self.assertEqual(manifest["languages"], ["ru", "en", "ja"])

    @patch(
        "jishocli.sitegen.cached_image", return_value=b"\x89PNG\r\n\x1a\n" + b"0" * 120
    )
    def test_images_are_saved_locally(self, _cached):
        data = sample_data()
        data["cover"] = "https://s4.anilist.co/file/anilistcdn/media/anime/cover.jpg"
        data["banner"] = "https://s4.anilist.co/file/anilistcdn/media/anime/banner.jpg"
        data["characters"][0]["image"] = (
            "https://s4.anilist.co/file/anilistcdn/character/1.jpg"
        )
        data["staff"][0]["image"] = "https://s4.anilist.co/file/anilistcdn/staff/1.jpg"
        data["recommendations"][0]["image"] = (
            "https://s4.anilist.co/file/anilistcdn/rec/1.jpg"
        )
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            sitegen.build_site(data, out, audio=False)
            for name in (
                "cover.png",
                "banner.png",
                "char-00.png",
                "staff-00.png",
                "rec-00.png",
            ):
                self.assertTrue((out / "assets" / name).is_file(), name)
            page = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('src="assets/cover.png"', page)
            self.assertIn("--banner:url('assets/banner.png')", page)
            self.assertIn('src="assets/staff-00.png"', page)
            self.assertIn('src="assets/rec-00.png"', page)
            self.assertIn('class="gallery"', page)
            self.assertIn('id="lightbox"', page)
            self.assertIn('data-shot="assets/cover.png"', page)
            self.assertIn('data-caption="Провожающая в последний путь Фрирен"', page)
            self.assertIn('data-caption="Frieren"', page)
            self.assertIn('data-kind="Персонаж"', page)
            self.assertIn("Возраст: 1000+", page)
            self.assertIn("Только основные данные — без спойлеров", page)
            gallery = page.split('class="gallery"', 1)[1].split("</div>", 1)[0]
            self.assertNotIn("A brave elven mage.", gallery)

    @patch("jishocli.sitegen.tts_audio", return_value=b"ID3" + b"\0" * 700)
    def test_japanese_voiceover_is_written(self, _tts):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            manifest = sitegen.build_site(sample_data(), out, audio=True)
            self.assertTrue((out / "audio" / "title.mp3").is_file())
            self.assertTrue((out / "audio" / "intro.mp3").is_file())
            self.assertTrue(manifest["audio"])
            page = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('data-audio="audio/title.mp3"', page)

    def test_empty_audio_still_renders(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            sitegen.build_site(sample_data(), out, audio=False)
            self.assertFalse((out / "audio" / "title.mp3").exists())
            self.assertNotIn(
                "data-audio", (out / "index.html").read_text(encoding="utf-8")
            )

    def test_options_control_sections_and_defaults(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            opts = sitegen.normalize_options(
                {
                    "theme": "dark",
                    "accent": "ai",
                    "density": "compact",
                    "sections": ["about", "links"],
                    "characters": 8,
                }
            )
            sitegen.build_site(sample_data(), out, audio=False, options=opts)
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('data-default-theme="dark"', html)
            self.assertIn('data-default-accent="ai"', html)
            self.assertIn('data-default-density="compact"', html)
            self.assertIn('id="about"', html)
            self.assertNotIn('id="characters"', html)
            self.assertNotIn('id="gallery"', html)

    def test_normalize_options_validates(self):
        opts = sitegen.normalize_options(
            {
                "theme": "x",
                "accent": "x",
                "density": "x",
                "characters": 99,
                "sections": ["about", "unknown"],
            }
        )
        self.assertEqual(opts["theme"], "system")
        self.assertEqual(opts["accent"], "shu")
        self.assertEqual(opts["density"], "comfortable")
        self.assertEqual(opts["characters"], 18)
        self.assertEqual(opts["sections"], ["about"])

    def test_layout_option_changes_markup(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            opts = sitegen.normalize_options({"layout": "minimal"})
            sitegen.build_site(sample_data(), out, audio=False, options=opts)
            page = (out / "index.html").read_text(encoding="utf-8")
            css = (out / "style.css").read_text(encoding="utf-8")
            self.assertIn('data-layout="minimal"', page)
            self.assertIn(':root[data-layout="minimal"]', css)
            for needle in (
                ':root[data-theme="sepia"]',
                ':root[data-theme="contrast"]',
                ':root[data-layout="magazine"]',
                ':root[data-layout="brutalist"]',
                ':root[data-layout="zen"]',
                ':root[data-density="spacious"]',
                ':root[data-motion="off"]',
            ):
                self.assertIn(needle, css)

    def test_cli_site_options_are_registered(self):
        from jishocli.cli import _parser

        args = _parser().parse_args(
            [
                "site",
                "Frieren",
                "--layout",
                "cinematic",
                "--theme",
                "dark",
                "--accent",
                "ai",
                "--sections",
                "about,links",
                "--characters",
                "8",
            ]
        )
        self.assertEqual(args.layout, "cinematic")
        self.assertEqual(args.theme, "dark")
        self.assertEqual(args.accent, "ai")
        self.assertEqual(args.sections, "about,links")
        self.assertEqual(args.characters, 8)


class SafetyTests(unittest.TestCase):
    def test_slug_is_filesystem_safe(self):
        self.assertRegex(
            sitegen._slugify("Frieren: Beyond Journey's End", "anime"), r"^[a-z0-9-]+$"
        )
        self.assertRegex(
            sitegen._slugify("葬送のフリーレン", "anime"), r"^site-[0-9a-f]{6}$"
        )
        self.assertRegex(sitegen._slugify("", "fact"), r"^site-[0-9a-f]{6}$")

    def test_list_sites_newest_first(self):
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"JISHOCLI_HOME": tmp}),
        ):
            for slug, title, day in (
                ("a-111111", "Alpha", "01"),
                ("b-222222", "Beta", "02"),
            ):
                folder = Path(tmp) / "sites" / slug
                folder.mkdir(parents=True)
                (folder / "site.json").write_text(
                    json.dumps(
                        {
                            "title": {"ru": title},
                            "kind": "anime",
                            "generated": f"2026-12-{day}T00:00:00+00:00",
                        }
                    ),
                    encoding="utf-8",
                )
            items = sitegen.list_sites(5)
            self.assertEqual([item["slug"] for item in items], ["b-222222", "a-111111"])

    def test_site_file_blocks_traversal(self):
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"JISHOCLI_HOME": tmp}),
        ):
            root = Path(tmp) / "sites" / "frieren-abc"
            (root / "assets").mkdir(parents=True)
            (root / "index.html").write_text("ok", encoding="utf-8")
            self.assertEqual(
                sitegen.site_file("frieren-abc", "index.html").name, "index.html"
            )
            for rel in ("../secret.txt", "../../etc/passwd", "/etc/passwd"):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    sitegen.site_file("frieren-abc", rel)
            for slug in ("../x", "", "UPPER", "a" * 81):
                with self.assertRaises(ValueError):
                    sitegen.site_file(slug, "index.html")

    def test_zip_contains_site_and_blocks_bad_slug(self):
        with (
            TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"JISHOCLI_HOME": tmp}),
        ):
            root = Path(tmp) / "sites" / "abc-123"
            root.mkdir(parents=True)
            (root / "index.html").write_text("ok", encoding="utf-8")
            archive = sitegen.site_zip("abc-123")
            self.assertTrue(archive.is_file())
            with zipfile.ZipFile(archive) as bundle:
                self.assertIn("index.html", bundle.namelist())
            with self.assertRaises(ValueError):
                sitegen.site_zip("../x")


class CollectTests(unittest.TestCase):
    @patch("jishocli.sitegen.anilist_detail")
    @patch("jishocli.sitegen.anilist_cast")
    @patch("jishocli.sitegen.wiki_subject", side_effect=ApiError("нет статьи"))
    @patch("jishocli.sitegen.search_topics", return_value=[])
    @patch(
        "jishocli.sitegen.translate",
        side_effect=lambda text, source, target: f"[{target}] {text}",
    )
    def test_media_falls_back_to_machine_translation(
        self, _translate, _topics, _wiki, cast, detail
    ):
        detail.return_value = {
            "title": "Frieren",
            "title_romaji": "Sousou no Frieren",
            "title_english": "Frieren: Beyond Journey's End",
            "title_japanese": "葬送のフリーレン",
            "synopsis": "An elven mage outlives her party.",
            "image": None,
            "type": "TV",
            "status": "FINISHED",
            "score": 9.3,
            "year": 2023,
            "episodes": 28,
            "chapters": None,
            "volumes": None,
            "studios": ["Madhouse"],
            "genres": [{"name": "Adventure"}],
            "source": "MANGA",
            "links": [],
            "url": "https://anilist.co/anime/1",
            "relations": [],
        }
        cast.return_value = {
            "characters": [
                {
                    "name": "Frieren",
                    "native": "フリーレン",
                    "role": "main",
                    "va": "Atsumi Tanezaki",
                    "image": None,
                }
            ],
            "staff": [
                {"name": "Keiichiro Saito", "native": "斎藤圭一郎", "role": "Director"}
            ],
        }
        data = sitegen.collect_media(
            {"anilist_id": 1, "title": "Frieren"}, "anime", "Frieren"
        )
        self.assertEqual(data["kind"], "anime")
        self.assertEqual(data["summary_source"]["en"], "anilist")
        self.assertEqual(data["summary_source"]["ru"], "machine")
        self.assertTrue(data["summary"]["ru"].startswith("[ru]"))
        self.assertEqual(data["characters"][0]["name"], "Frieren")
        self.assertEqual(data["staff"][0]["role"], "Director")

    @patch("jishocli.sitegen.anilist_detail", side_effect=ApiError("нет"))
    @patch("jishocli.sitegen.anilist_cast", side_effect=ApiError("нет"))
    @patch("jishocli.sitegen.search_topics", return_value=[])
    @patch("jishocli.sitegen.translate", return_value="")
    def test_collect_fact_uses_each_language(self, _translate, _topics, _cast, _detail):
        pages = {
            "ru": {
                "title": "Тиса",
                "extract": "Тиса — чайная церемония. " * 6,
                "url": "https://ru.wikipedia.org/wiki/Тиса",
                "image": "",
                "language": "ru",
            },
            "en": {
                "title": "Japanese tea ceremony",
                "extract": "The Japanese tea ceremony. " * 6,
                "url": "https://en.wikipedia.org/wiki/Japanese_tea_ceremony",
                "image": "https://upload.wikimedia.org/x.jpg",
                "language": "en",
            },
            "ja": {
                "title": "茶道",
                "extract": "茶道は日本の伝統文化である。" * 8,
                "url": "https://ja.wikipedia.org/wiki/茶道",
                "image": "",
                "language": "ja",
            },
        }
        with patch(
            "jishocli.sitegen.wiki_subject",
            side_effect=lambda query, language="ru": pages[language],
        ):
            data = sitegen.collect_fact("чайная церемония")
        self.assertEqual(data["kind"], "fact")
        self.assertEqual(data["title"]["ru"], "Тиса")
        self.assertEqual(data["title"]["ja"], "茶道")
        self.assertEqual(data["title"]["native"], "茶道")
        self.assertEqual(data["summary_source"]["en"], "wikipedia")
        self.assertIn("茶道", data["summary"]["ja"])
        self.assertEqual(data["cover"], "https://upload.wikimedia.org/x.jpg")

    @patch("jishocli.sitegen.wiki_subject", side_effect=ApiError("нет"))
    @patch("jishocli.sitegen.translate", return_value="")
    def test_collect_fact_reports_missing_material(self, _translate, _wiki):
        with self.assertRaises(ApiError):
            sitegen.collect_fact("очень странный запрос")

    @patch("jishocli.sitegen.collect_media")
    @patch("jishocli.sitegen._best_media")
    def test_auto_prefers_media_match(self, best, collect_media):
        def fake_best(query, kind):
            if kind == "anime":
                return ({"anilist_id": 1, "title": "Frieren"}, 0.9, "Frieren")
            return (None, 0.0, "Frieren")

        best.side_effect = fake_best
        collect_media.return_value = {"kind": "anime"}
        self.assertEqual(sitegen.collect("Frieren", "auto"), {"kind": "anime"})
        self.assertEqual(collect_media.call_args[0][1], "anime")


if __name__ == "__main__":
    unittest.main()
