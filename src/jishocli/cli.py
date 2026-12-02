from __future__ import annotations

import argparse
import os
import platform
import sys
from pathlib import Path
from textwrap import shorten

from . import exam as exam_engine
from . import kana, sitegen
from . import quiz as quiz_engine
from .api import (
    ApiError,
    configure_proxy,
    detect_language,
    download_file,
    kanji_batch,
    kanji_info,
    kanji_strokes,
    kanji_words,
    learn_vocab,
    mangadex_chapters,
    mangadex_languages,
    mangadex_pages,
    mangadex_search,
    ocr_local,
    proxy_status,
    search_books,
    search_jisho,
    search_media,
    search_topics,
    translate,
    translate_to_english,
    translate_to_russian,
    tts_audio,
)
from .course import COURSES, complete, course_by_id, course_progress, get_lesson
from .language import analyze
from .quiz import daily_word
from .renderer import save_svg
from .romaji import phrase_romaji, reading_romaji
from .storage import Store
from .tips import TIPS
from .util import data_dir, dir_size, human_bytes, is_kanji
from .web import serve

BLUE, GREEN, YELLOW, DIM, RESET = (
    "\033[36m",
    "\033[32m",
    "\033[33m",
    "\033[2m",
    "\033[0m",
)
BOLD = "\033[1m"
if not sys.stdout.isatty() or "NO_COLOR" in os.environ:
    BLUE = GREEN = YELLOW = DIM = RESET = BOLD = ""

VERSION = "0.9.0"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="jishocli", description="Японский словарь и тренажёр в терминале"
    )
    p.add_argument("--proxy", help="HTTP(S) proxy для внешних API")
    sub = p.add_subparsers(dest="command")
    s = sub.add_parser(
        "search", aliases=["s"], help="найти слово или выражение в Jisho"
    )
    s.add_argument("query")
    s.add_argument(
        "--lang",
        default="auto",
        help="auto: русский, английский или японский; другие: de, fr…",
    )
    s.add_argument("-n", "--limit", type=int, default=8)
    s.add_argument("--details", action="store_true", help="показать сведения о кандзи")
    s.add_argument(
        "--add", type=int, metavar="N", help="сохранить результат N в карточки"
    )
    f = sub.add_parser(
        "phrase",
        aliases=["translate", "tr"],
        help="перевести фразу и разобрать японский текст",
    )
    f.add_argument("query", help="текст или - для чтения из stdin")
    f.add_argument("--lang", default="auto", help="язык исходного текста")
    f.add_argument(
        "--to",
        choices=["ru", "ja", "en"],
        help="по умолчанию: японский → русский, остальные → японский",
    )
    f.add_argument(
        "--details", action="store_true", help="добавить словарные значения слов"
    )
    f.add_argument(
        "--add", action="store_true", help="сохранить японскую фразу в карточки"
    )
    for kind in ("anime", "manga"):
        m = sub.add_parser(kind, help=f"поиск {kind} в MyAnimeList / Jikan")
        m.add_argument("query")
        m.add_argument("-n", "--limit", type=int, default=3)
        m.add_argument(
            "--details", action="store_true", help="показать полный синопсис"
        )
        m.add_argument("--genre", help="жанр, например Action")
        m.add_argument("--year", type=int, help="не старше года")
        m.add_argument("--status", help="FINISHED / RELEASING")
        m.add_argument("--sort", help="SCORE_DESC / POPULARITY_DESC")
    topics = sub.add_parser(
        "facts", aliases=["explore"], help="темы и факты о Японии из Wikipedia"
    )
    topics.add_argument("query", nargs="?", default="Культура Японии")
    topics.add_argument("--lang", choices=["ru", "en", "ja"], default="ru")
    topics.add_argument("-n", "--limit", type=int, default=3)
    cd = sub.add_parser("cards", help="все сохранённые слова и фразы")
    cd.add_argument(
        "--search", "-s", metavar="Q", help="фильтр по слову, чтению или значению"
    )
    cd.add_argument("--tag", help="только карточки с тегом")
    k = sub.add_parser("kanji", help="сохранить иероглиф как изображение SVG")
    k.add_argument("character")
    k.add_argument("--save", metavar="FILE", required=True)
    k.add_argument(
        "--strokes", action="store_true", help="SVG с порядком черт (KanjiVG)"
    )
    q = sub.add_parser(
        "quiz",
        aliases=["test"],
        help="случайный тест: кана, слова, частицы, грамматика",
    )
    q.add_argument("--type", default="mixed", choices=quiz_engine.TYPES)
    q.add_argument("-n", "--count", type=int, default=10)
    q.add_argument("--seed", type=int, help="seed для повторяемого набора вопросов")
    q.add_argument(
        "--mode",
        choices=["choice", "recall"],
        default="choice",
        help="выбор или ввод ответа",
    )
    kn = sub.add_parser("kana", help="таблицы хираганы и катаканы")
    kn.add_argument("--script", choices=["hira", "kata", "both"], default="both")
    kn.add_argument("--row", choices=["basic", "dakuten", "yoon", "all"], default="all")
    sub.add_parser("daily", help="слово дня")
    ex = sub.add_parser("export", help="экспорт карточек (CSV, Anki или Markdown)")
    ex.add_argument(
        "--format", choices=["csv", "anki", "markdown", "md"], default="csv"
    )
    ex.add_argument("--out", metavar="FILE", help="файл; без него вывод в stdout")
    lf = sub.add_parser(
        "learn-from", help="учить слова из японского текста или аниме/манги"
    )
    lf.add_argument("text", nargs="?", help="японский текст")
    lf.add_argument("--anime", metavar="QUERY")
    lf.add_argument("--manga", metavar="QUERY")
    lf.add_argument("-n", "--limit", type=int, default=8)
    lf.add_argument("--add", action="store_true", help="сохранить слова в карточки")
    rd = sub.add_parser("read", help="читалка манги: главы и страницы (MangaDex)")
    rd.add_argument(
        "query", nargs="?", help="название; без него — продолжить последнюю главу"
    )
    rd.add_argument("--chapter", help="номер главы или next/prev")
    rd.add_argument("--lang", default="en", help="язык перевода главы")
    rd.add_argument("--download", metavar="DIR", help="скачать страницы главы в папку")
    rd.add_argument(
        "--open",
        action="store_true",
        help="открыть страницу в браузере (локальный веб-сервер)",
    )
    rd.add_argument("--page", type=int, help="запомнить страницу как текущую")
    a = sub.add_parser("add", help="добавить карточку вручную")
    a.add_argument("word")
    a.add_argument("--reading", default="")
    a.add_argument("--meaning", default="")
    sub.add_parser("study", aliases=["review"], help="сессия интервального повторения")
    sub.add_parser("due", help="показать карточки на сегодня")
    sub.add_parser("stats", help="статистика обучения")
    learn = sub.add_parser("learn", aliases=["course"], help="учебник японского")
    learn.add_argument(
        "lesson", nargs="?", help="номер урока; без номера — список курса"
    )
    learn.add_argument("--course", default="START", choices=[c["id"] for c in COURSES])
    learn.add_argument("--done", action="store_true", help="отметить урок завершённым")
    sub.add_parser("courses", help="список всех курсов и прогресс")
    bk = sub.add_parser("books", help="поиск японских книг (Open Library)")
    bk.add_argument("query")
    bk.add_argument("-n", "--limit", type=int, default=5)
    ex = sub.add_parser("exam", help="демо-экзамен JLPT N5-N1 с аналитикой")
    ex.add_argument("--level", default="MIXED", choices=["MIXED", *exam_engine.LEVELS])
    ex.add_argument("-n", "--count", type=int, default=20)
    ex.add_argument("--seed", type=int)
    ocr = sub.add_parser("ocr", help="OCR изображения (нужен локальный tesseract)")
    ocr.add_argument("image")
    ocr.add_argument("--lang", default="jpn+eng", help="языки tesseract")
    imp = sub.add_parser("import", help="восстановить карточки из JSON")
    imp.add_argument("file")
    goal = sub.add_parser("goal", help="дневная цель повторений")
    goal.add_argument("count", type=int, nargs="?")
    say = sub.add_parser("speak", help="сохранить японскую озвучку в MP3")
    say.add_argument("text")
    say.add_argument("--out", default="speech.mp3")
    say.add_argument(
        "--slow", action="store_true", help="замедленная запись (для тренировки)"
    )
    st = sub.add_parser(
        "site", help="собрать фан-сайт об аниме, манге или факте Японии (ru/en/ja)"
    )
    st.add_argument("query")
    st.add_argument(
        "--kind", choices=["auto", "anime", "manga", "fact"], default="auto"
    )
    st.add_argument(
        "-o",
        "--out",
        metavar="DIR",
        help="папка для сайта; по умолчанию — новая в текущем каталоге",
    )
    st.add_argument("--no-audio", action="store_true", help="без японской озвучки")
    st.add_argument("--zip", action="store_true", help="упаковать результат в ZIP")
    st.add_argument(
        "--theme",
        choices=["system", "light", "dark", "sepia", "contrast"],
        default="system",
    )
    st.add_argument(
        "--accent", choices=[key for key, _ in sitegen.ACCENTS], default="shu"
    )
    st.add_argument(
        "--density",
        choices=["comfortable", "compact", "spacious"],
        default="comfortable",
    )
    st.add_argument(
        "--layout",
        choices=["editorial", "minimal", "cinematic", "magazine", "brutalist", "zen"],
        default="editorial",
    )
    st.add_argument("--no-motion", action="store_true", help="отключить анимации")
    st.add_argument(
        "--sections",
        default="",
        help="разделы через запятую: about,characters,staff,gallery,facts,"
        "recommendations,relations,trailer,links",
    )
    st.add_argument("--characters", type=int, choices=[8, 12, 18], default=12)
    web = sub.add_parser("web", help="запустить веб-интерфейс")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--proxy", help="HTTP(S) proxy, например http://127.0.0.1:8080")
    sub.add_parser(
        "doctor", help="проверить окружение: Python, Janome, сеть, кэш, tesseract"
    )
    hist = sub.add_parser(
        "history", aliases=["activity"], help="активность учёбы по дням"
    )
    hist.add_argument("--days", type=int, default=14)
    mis = sub.add_parser("mistakes", help="дневник ошибок из тестов")
    mis.add_argument("--clear", action="store_true", help="очистить дневник")
    mis.add_argument("-n", "--limit", type=int, default=15)
    sub.add_parser("tips", help="подсказки для эффективной учёбы")
    ks = sub.add_parser(
        "kanji-search", aliases=["ksearch"], help="разбор кандзи: чтения, слова, JLPT"
    )
    ks.add_argument("query", help="один или несколько кандзи, например 学生")
    ks.add_argument("-n", "--limit", type=int, default=6, help="слов на кандзи")
    sub.add_parser("bench", help="замер скорости локальных операций")
    pr = sub.add_parser(
        "pronounce", aliases=["pron"], help="разбор произношения: моры, долгота, っ, ん"
    )
    pr.add_argument("text", nargs="?", help="слово или фраза каной")
    pr.add_argument("--pairs", action="store_true", help="показать минимальные пары")
    pr.add_argument("--out", metavar="FILE", help="сохранить замедленную озвучку в MP3")
    sub.add_parser(
        "repl",
        aliases=["shell"],
        help="интерактивная оболочка: поиск, перевод, карточки",
    )
    sub.add_parser("version", help="версия и окружение")
    return p


def _print_kanji_notes(text: str) -> None:
    seen: set[str] = set()
    for character in text:
        if character in seen or not ("一" <= character <= "龯"):
            continue
        seen.add(character)
        try:
            info = kanji_info(character)
        except ApiError:
            continue
        meanings = ", ".join(info.get("meanings", [])) or "—"
        on = ", ".join(info.get("on_readings", [])) or "—"
        kun = ", ".join(info.get("kun_readings", [])) or "—"
        print(f"    {BLUE}{character}{RESET}  {meanings} {DIM}({_ru(meanings)}){RESET}")
        print(
            f"       Он: {on} ({reading_romaji(on)})  |  Кун: {kun} ({reading_romaji(kun)})  |  JLPT: {info.get('jlpt', '—')}"
        )


def _ru(text: str) -> str:
    return translate_to_russian(text) or "перевод недоступен"


def print_results(
    results: list[dict],
    translated: str | None = None,
    limit: int = 8,
    phrase: bool = False,
    details: bool = False,
) -> None:
    if translated and translated.lower() != "none":
        print(f"{DIM}Перевод запроса → {translated}{RESET}\n")
    if not results:
        print(f"{YELLOW}Ничего не найдено.{RESET}")
        return
    for i, item in enumerate(results[:limit], 1):
        japanese = item.get("japanese", [{}])[0]
        word = japanese.get("word") or japanese.get("reading", "?")
        reading = japanese.get("reading", "")
        meanings = [
            m
            for sense in item.get("senses", [])
            for m in sense.get("english_definitions", [])
        ]
        english = shorten("; ".join(meanings), width=100, placeholder="…") or "—"
        parts = [
            p
            for sense in item.get("senses", [])
            for p in sense.get("parts_of_speech", [])
        ]
        tags = ", ".join(
            dict.fromkeys(item.get("tags", []) + item.get("jlpt", []) + parts)
        )
        pronunciation = reading_romaji(reading) if reading else reading_romaji(word)
        print(
            f"{GREEN}{i}. {word}{RESET}  {reading if word != reading else ''}  [{pronunciation}]"
        )
        print(f"   RU  {_ru(english)}\n   EN  {english}")
        if item.get("is_common"):
            tags = "частое слово · " + tags
        if tags:
            print(f"   {DIM}{tags}{RESET}")
        variants = [
            j.get("word") or j.get("reading", "") for j in item.get("japanese", [])[1:]
        ]
        if details and variants:
            print(f"   Варианты: {', '.join(variants)}")
        if details:
            _print_kanji_notes(word)
        print()


def translate_phrase(args, store: Store) -> None:
    text = sys.stdin.read().strip() if args.query == "-" else args.query.strip()
    if not text:
        raise ApiError("Введите непустую фразу.")
    source = detect_language(text) if args.lang == "auto" else args.lang
    target = args.to or ("ru" if source == "ja" else "ja")
    result = translate(text, source, target)
    result_reading = phrase_romaji(result) if target == "ja" else ""
    print(f"{DIM}{source} → {target} · MyMemory{RESET}\n{GREEN}{result}{RESET}")
    if result_reading:
        print(f"{DIM}{result_reading}{RESET}")
    print()
    japanese = text if source == "ja" else result if target == "ja" else None
    if japanese:
        print("Разбор")
        for row in analyze(japanese):
            extra = f" · форма: {row['form']}" if args.details and row["form"] else ""
            print(
                f"  {row['word']}  {row['reading']}  [{row['romaji']}] · {row['pos']} · основа: {row['base']}{extra}"
            )
            if row["hint"]:
                print(f"    {row['hint']}")
            if args.details and row["pos"] in {
                "существительное",
                "глагол",
                "прилагательное",
                "наречие",
            }:
                try:
                    matches = search_jisho(row["base"])
                    if matches:
                        senses = matches[0].get("senses", [])
                        gloss = (
                            "; ".join(senses[0].get("english_definitions", []))
                            if senses
                            else ""
                        )
                        if gloss:
                            print(f"    {_ru(gloss)} · {gloss}")
                except ApiError:
                    print("    Словарь временно недоступен.")
        print("\nМорфологический разбор Janome; подсказки частиц зависят от контекста.")
    if args.add:
        if not japanese:
            raise ApiError(
                "Для карточки нужен японский исходный текст или перевод на японский."
            )
        meaning = result if source == "ja" else text
        print(
            "Карточка сохранена."
            if store.add({"word": japanese, "meaning": meaning})
            else "Карточка уже существует."
        )


def discover(args) -> None:
    if args.limit < 1 or not args.query.strip():
        raise ApiError("Нужен непустой запрос и положительный --limit.")
    if args.command in {"anime", "manga"}:
        query = args.query
        if detect_language(query) == "ru":
            query = translate(query, "ru", "en")
            print(f"{DIM}Поиск: {query}{RESET}\n")
        rows = search_media(
            query,
            args.command,
            args.limit,
            genre=getattr(args, "genre", None),
            year=getattr(args, "year", None),
            status=getattr(args, "status", None),
            sort=getattr(args, "sort", None),
        )
        for i, row in enumerate(rows, 1):
            print(f"{GREEN}{i}. {row.get('title')}{RESET}")
            if row.get("title_japanese"):
                print(f"   {row['title_japanese']}")
            count = (
                row.get("episodes") if args.command == "anime" else row.get("chapters")
            )
            unit = "серий" if args.command == "anime" else "глав"
            print(
                f"   {row.get('type') or '—'} · {row.get('status') or '—'} · оценка {row.get('score') or '—'} · {count or '—'} {unit}"
            )
            genres = ", ".join(g["name"] for g in row.get("genres", []))
            if genres:
                print(f"   {genres}")
            synopsis = row.get("synopsis") or "Описание отсутствует."
            print(
                "   "
                + (
                    synopsis
                    if args.details
                    else shorten(synopsis, width=320, placeholder="…")
                )
            )
            print(f"   {row.get('url', '')}\n")
        print(
            "Источник: MyAnimeList через Jikan · фильтр SFW; названия переводятся приблизительно."
        )
    else:
        rows = search_topics(args.query, args.lang, args.limit)
        for i, row in enumerate(rows, 1):
            print(
                f"{GREEN}{i}. {row['title']}{RESET}\n{row.get('extract') or 'Краткое описание отсутствует.'}\n{row.get('fullurl', '')}\n"
            )
        print(
            "Источник: Wikipedia · энциклопедический поиск, проверяйте ссылки и источники статьи."
        )
    if not rows:
        print("Ничего не найдено. Попробуйте оригинальное название или другой запрос.")


def show_course(
    store: Store, course_id: str, lesson_number: str | None, mark_done: bool
) -> None:
    course = course_by_id(course_id) or COURSES[0]
    progress = course_progress(store, course["id"])
    if not lesson_number:
        print(
            f"{course['title']} · {progress['done']}/{progress['total']} уроков завершено\n"
        )
        for item in course["lessons"]:
            status = (
                "+"
                if (
                    item["id"]
                    if "-" in item["id"]
                    else f"N5-{str(item['id']).zfill(2)}"
                )
                in progress["ids"]
                else "-"
            )
            print(f"{status} {item['id']}  {item['title']}  [{item['kind']}]")
        print("\nОткрыть урок: jishocli learn 01 --course N5")
        return
    item = get_lesson(
        lesson_number
        if "-" in lesson_number
        else f"{course['id']}-{str(lesson_number).zfill(2)}"
    )
    if not item or item["id"] not in {l["id"] for l in course["lessons"]}:
        raise ApiError(f"Урок {lesson_number} не найден в курсе {course['id']}.")
    print(
        f"УРОК {item['id']} · {item['title']}\nЦель: {item['goal']}\n\nОбъяснение\n{item['text']}\n\nГрамматика\n{item['grammar']}\n\nСинтаксис\n{item['syntax']}\n\nПроизношение\n{item['pronunciation']}\n\nПримеры и практика\n{item['practice']}\n\nМини-тест"
    )
    for number, (question, answer) in enumerate(item["quiz"], 1):
        print(f"  {number}. {question}\n     Ответ: {answer}")
    print("\nИсточники:")
    for name, url in item["links"]:
        print(f"  {name}: {url}")
    if mark_done:
        complete(store, item["id"])
        print("\nУрок отмечен как завершённый.")
    else:
        print(f"\nОтметить: jishocli learn {item['id']} --done")


def run_books(query: str, limit: int) -> None:
    rows = search_books(query, limit)
    if not rows:
        print("Ничего не найдено.")
        return
    for i, row in enumerate(rows, 1):
        print(f"{i}. {row['title']} — {row['author']} ({row.get('year') or '—'})")
        if row.get("ia"):
            print(f"   читать: http://127.0.0.1:8765/book/read?ia={row['ia']}")
        print(
            f"   {('https://openlibrary.org' + row['key']) if row.get('key') else ''}"
        )


def run_exam(level: str, count: int, seed: int | None) -> None:
    questions = exam_engine.generate_exam(level, count, seed)
    print(
        f"Демо-экзамен {level} · {len(questions)} вопросов. Вводите номер ответа (1-4), q — выход.\n"
    )
    answers: dict[str, str] = {}
    for question in questions:
        print(
            f"{question['number']}. [{question['level']} · {exam_engine.SKILLS[question['skill']]}] {question['prompt']}"
        )
        for i, option in enumerate(question["options"], 1):
            print(f"   {i}) {option}")
        while True:
            value = input("Ответ: ").strip()
            if value.lower() == "q":
                print("Экзамен прерван.")
                return
            if value.isdigit() and 1 <= int(value) <= 4:
                answers[str(question["number"])] = question["options"][int(value) - 1]
                break
            print("Введите число от 1 до 4.")
    result = exam_engine.evaluate(questions, answers)
    print(
        f"\nРезультат: {result['correct']}/{result['total']} ({result['percent']}%) · оценка {result['grade']}"
    )
    print(f"Ориентировочный уровень: {result['estimate']}")
    print("\nПо навыкам:")
    for skill, pct in result["accuracy"].items():
        print(f"  {exam_engine.SKILLS[skill]}: {pct}%")
    print(
        "\nСильные стороны: "
        + ", ".join(exam_engine.SKILLS[s] for s, _ in result["strongest"])
    )
    print(
        "Слабые стороны: "
        + ", ".join(exam_engine.SKILLS[s] for s, _ in result["weakest"])
    )
    print("\nЧто подучить:")
    for line in result["recommendations"]:
        print(f"  - {line}")


def show_courses(store: Store) -> None:
    print("Курсы jishocli:\n")
    for course in COURSES:
        p = course_progress(store, course["id"])
        print(f"{course['id']}  {course['title']} · {p['done']}/{p['total']} уроков")
    print("\nВыбрать: jishocli learn --course N4 01")


def study(store: Store) -> None:
    due = store.due()
    if not due:
        print(
            "На сегодня всё. Добавьте слова: jishocli add 日本語 --reading にほんご --meaning language"
        )
        nxt = store.upcoming(7)
        soon = next(((day, count) for day, count in nxt.items() if count), None)
        if soon:
            print(f"Ближайшие повторения: {soon[0]} — {soon[1]} карточек.")
        return
    total = len(due)
    done = 0
    print(
        f"Карточек к повторению: {total} · сегодня {store.today_count()}/{store.goal} · "
        f"серия {store.streak()} дн."
    )
    print("Enter — показать ответ, 0–5 — оценка, s — пропустить, q — выйти.\n")
    for card in due:
        done += 1
        print(f"\n[{done}/{total}] {GREEN}{card['word']}{RESET}")
        input("Enter — показать ответ: ")
        print(f"{card.get('reading', '')}  —  {card.get('meaning', '')}")
        interval = card.get("interval") or 0
        if interval:
            print(
                f"{DIM}интервал: {interval} дн. · ease {card.get('ease', 2.5)} · "
                f"повторов {card.get('reviews', 0)}{RESET}"
            )
        while True:
            answer = (
                input("Оценка 0–5 (0 забыл, 5 легко; s — пропустить, q — выйти): ")
                .strip()
                .lower()
            )
            if answer == "q":
                print(f"\nОстановлено. Повторено {done - 1} из {total}.")
                return
            if answer == "s":
                break
            if answer.isdigit() and 0 <= int(answer) <= 5:
                quality = int(answer)
                store.review(card, quality)
                if quality < 3:
                    store.add_mistake(
                        card["word"],
                        card.get("meaning", ""),
                        f"оценка {quality}",
                        "study",
                    )
                break
            print("Введите число от 0 до 5.")
    print(
        f"\nСессия завершена: {done}/{total} · серия {store.streak()} дн. Отличная работа!"
    )


def show_kana(script: str, row: str) -> None:
    tables = {"basic": kana.BASIC, "dakuten": kana.DAKUTEN, "yoon": kana.YOON}
    selected = list(tables.items()) if row == "all" else [(row, tables[row])]
    for name, table in selected:
        print(f"— {name} —")
        for h, k, r, hint in table:
            if script == "hira":
                print(f"{h}  {r:5} {hint}")
            elif script == "kata":
                print(f"{k}  {r:5} {hint}")
            else:
                print(f"{h} {k}  {r:5} {hint}")
        print()


def show_daily(store: Store) -> None:
    jp, reading, ru = daily_word()
    print(f"Слово дня: {jp}  {reading}  [{reading_romaji(reading)}]\n{ru}")


def run_export(store: Store, fmt: str, out: str | None) -> None:
    if fmt in {"markdown", "md"}:
        content = store.export_markdown()
    elif fmt == "anki":
        content = store.export_anki()
    else:
        content = store.export_csv()
    if out:
        Path(out).write_text(content, encoding="utf-8")
        print(f"Экспортировано {len(store.cards)} карточек → {out}")
    else:
        print(content, end="")


def run_learn_from(args, store: Store) -> None:
    text = args.text
    if args.anime or args.manga:
        kind = "anime" if args.anime else "manga"
        rows = search_media(args.anime or args.manga, kind, 1)
        if not rows:
            raise ApiError("Ничего не найдено.")
        text = rows[0].get("title_japanese") or rows[0]["title"]
        print(f"Произведение: {rows[0]['title']} ({text})\n")
    if not text:
        raise ApiError("Укажите японский текст или --anime/--manga.")
    vocab = learn_vocab(text, args.limit)
    if not vocab:
        print("Не удалось выделить слова.")
        return
    for v in vocab:
        print(
            f"{v['word']}  {v['reading']}  [{v['romaji']}] · {v['pos']}\n   {v['meaning'] or '—'}"
        )
        if args.add:
            store.add(
                {
                    "word": v["base"],
                    "reading": v["reading"],
                    "romaji": v["romaji"],
                    "meaning": v["meaning"],
                    "source": "learn-from",
                }
            )
    if args.add:
        print("Слова сохранены в карточки.")


def _reading_state(store: Store) -> dict:
    return store.data.setdefault("reading", {})


def run_read(args, store: Store | None = None) -> None:
    store = store or Store()
    state = _reading_state(store)
    last = state.get("last") or {}
    query = (args.query or "").strip()
    if not query:
        if not last.get("manga"):
            raise ApiError(
                "Укажите название манги или прочитайте главу раньше, "
                "чтобы продолжить: jishocli read 'название'"
            )
        query = last.get("title") or "chainsaw man"
        print(
            f"{DIM}Продолжаю: {last.get('title')} · гл. {last.get('chapter_label')}{RESET}"
        )
    results = mangadex_search(query, 3)
    if not results:
        raise ApiError("Манга не найдена на MangaDex.")
    manga = results[0]
    print(
        f"{GREEN}{manga['title']}{RESET} ({manga['title_japanese']}) · "
        f"{manga['status'] or '—'} · {manga['year'] or '—'}"
    )
    langs = []
    try:
        langs = mangadex_languages(manga["id"])
    except ApiError:
        pass
    if langs:
        print(f"{DIM}Языки: {', '.join(langs[:8])}{RESET}")
    chapters = mangadex_chapters(manga["id"], args.lang)
    if not chapters:
        raise ApiError(
            f"Нет доступных глав на языке {args.lang}. "
            f"Попробуйте --lang {'/'.join(langs[:3]) if langs else 'ja'}."
        )
    if not args.chapter:
        print(
            f"Глав: {len(chapters)} · страниц всего: {sum(c['pages'] or 0 for c in chapters)}"
        )
        by_volume: dict[str, list[dict]] = {}
        for c in chapters:
            by_volume.setdefault(str(c.get("volume") or "—"), []).append(c)
        for volume, items in list(by_volume.items())[:6]:
            print(f"\n{BOLD}Том {volume}{RESET} · {len(items)} глав")
            for c in items[:10]:
                title = f" · {c['title']}" if c["title"] else ""
                print(
                    f"  гл. {c['chapter']:>4}{title}  {DIM}{c['pages'] or '?'} стр.{RESET}"
                )
            if len(items) > 10:
                print(f"  {DIM}… и ещё {len(items) - 10}{RESET}")
        print(
            f"\nОткрыть: jishocli read '{query}' --chapter 1 [--download DIR] [--open]"
        )
        print(
            "Дальше: --chapter next / prev — соседняя глава относительно прочитанной."
        )
        return

    requested = str(args.chapter).lower()
    if requested in {"next", "prev", "next!"}:
        current_label = str(last.get("chapter_label") or "")
        index = next(
            (i for i, c in enumerate(chapters) if str(c["chapter"]) == current_label),
            -1,
        )
        if index < 0:
            raise ApiError("Не знаю, где вы остановились. Укажите номер главы.")
        index += 1 if requested.startswith("next") else -1
        if not 0 <= index < len(chapters):
            raise ApiError("Достигнут край списка глав.")
        chapter = chapters[index]
    else:
        chapter = next((c for c in chapters if str(c["chapter"]) == requested), None)
        if not chapter:
            raise ApiError(f"Глава {args.chapter} не найдена в языке {args.lang}.")
    index = next((i for i, c in enumerate(chapters) if c["id"] == chapter["id"]), -1)
    pages = mangadex_pages(chapter["id"])
    print(
        f"\n{BOLD}Глава {chapter['chapter']}{RESET}"
        f"{(' · ' + chapter['title']) if chapter['title'] else ''} · {pages['count']} страниц"
        f"{(' · том ' + str(chapter['volume'])) if chapter.get('volume') else ''}"
    )
    page = args.page or 1
    if args.page:
        page = min(max(args.page, 1), pages["count"])
        print(f"Текущая страница: {page} / {pages['count']}")
    if args.download:
        for i, url in enumerate(pages["urls"], 1):
            size = download_file(url, Path(args.download) / f"{i:03d}.jpg")
            print(f"  {i:03d}.jpg ({size // 1024} КБ)")
        print(f"Сохранено в {args.download}")
    elif args.open:
        import webbrowser

        link = (
            f"http://127.0.0.1:8765/read?id={manga['id']}&chapter={chapter['id']}"
            f"&lang={args.lang}&page={page}"
        )
        print(link)
        print(f"{DIM}Откройте jishocli web, если сервер ещё не запущен.{RESET}")
        webbrowser.open(link)
    else:
        for i, url in enumerate(pages["urls"], 1):
            mark = "*" if i == page else " "
            print(f"{mark}{i:3}. {url}")
    state[manga["id"]] = {
        "title": manga["title"],
        "chapter": chapter["id"],
        "chapter_label": chapter["chapter"],
        "page": page,
        "pages": pages["count"],
        "lang": args.lang,
    }
    state["last"] = dict(state[manga["id"]], manga=manga["id"])
    store.save()
    if index >= 0:
        nxt = chapters[index + 1] if index + 1 < len(chapters) else None
        if nxt:
            print(
                f"{DIM}Дальше: jishocli read '{query}' --chapter next "
                f"(гл. {nxt['chapter']}){RESET}"
            )


def run_quiz(
    kind: str,
    count: int,
    seed: int | None,
    mode: str = "choice",
    store: Store | None = None,
) -> None:
    questions = quiz_engine.generate(kind, count, seed, mode=mode)
    print(
        f"Тест: {kind} · {mode} · {len(questions)} вопросов"
        + (f" · seed {seed}" if seed is not None else "")
    )
    print("q — выход.\n")
    score = 0
    mistakes = []
    for i, question in enumerate(questions, 1):
        prompt = question["prompt"]
        if question["kind"] == "audio" and question.get("speak"):
            prompt = f"Аудио: прочитайте вслух {question['speak']} — {prompt}"
        print(f"{i}. [{question['kind']}] {prompt}")
        if mode == "recall":
            answer = input("Ваш ответ: ").strip()
            chosen = answer
        else:
            for j, option in enumerate(question["options"], 1):
                print(f"   {j}) {option}")
            while True:
                answer = input("Номер ответа: ").strip()
                if answer.lower() == "q":
                    print(f"\nРезультат: {score}/{i - 1}")
                    return
                if answer.isdigit() and 1 <= int(answer) <= 4:
                    break
                print("Введите число от 1 до 4.")
            chosen = question["options"][int(answer) - 1]
        if chosen.lower() == question["answer"].lower():
            score += 1
            print(f"   Верно. {question['explain']}\n")
        else:
            mistakes.append((prompt, question["answer"], question.get("speak", "")))
            if store is not None:
                store.add_mistake(prompt, question["answer"], chosen, "quiz")
            print(
                f"   Неверно. Правильно: {question['answer']}. {question['explain']}\n"
            )
    print(f"Результат: {score}/{len(questions)}")
    if mistakes:
        print("\nОшибки для повторения:")
        for prompt, answer, spoken in mistakes:
            print(f"  {prompt} -> {answer}" + (f" (аудио: {spoken})" if spoken else ""))


def cmd_pronounce(text: str | None, pairs: bool, out: str | None) -> None:
    from .pronunciation import MINIMAL_PAIRS, PITCH_WORDS, analyze

    if pairs or not text:
        print(f"{BOLD}Минимальные пары{RESET}\n")
        for pair in MINIMAL_PAIRS:
            print(f"  {pair['a']}  [{pair['ra']}]  —  {pair['ma']}")
            print(f"  {pair['b']}  [{pair['rb']}]  —  {pair['mb']}")
            print(f"  {DIM}{pair['why']}{RESET}\n")
        print(f"{BOLD}Тон{RESET} (H — высокий, L — низкий)\n")
        for word in PITCH_WORDS:
            print(
                f"  {word['word']} ({word['reading']})  {word['pattern']}  —  {word['meaning']}"
            )
        print(f"\n{DIM}Разбор слова: jishocli pronounce がっこう{RESET}")
        return
    info = analyze(text)
    print(f"{text} · мор: {info['count']}")
    parts = []
    for item in info["items"]:
        if not item["mora"].strip():
            continue
        parts.append(f"{item['mora']}[{item['romaji']}]")
    print("  " + "  ".join(parts))
    for warning in info["warnings"]:
        print(f"  {YELLOW}!{RESET} {warning}")
    if out:
        data = tts_audio(text, slow=True)
        Path(out).write_bytes(data)
        print(f"Замедленная озвучка: {out} ({len(data) // 1024} КБ)")


def cmd_repl(store: Store) -> None:
    """Tiny interactive shell: search, translate, cards and study in one place."""
    print(
        f"{BOLD}jishocli{RESET} · интерактивный режим. help — команды, quit — выход.\n"
    )
    last_results: list[dict] = []
    while True:
        try:
            line = input(f"{BLUE}jisho>{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nВыход.")
            return
        if not line:
            continue
        command, _, rest = line.partition(" ")
        command, rest = command.lower(), rest.strip()
        try:
            if command in {"quit", "exit", "q"}:
                print("Выход.")
                return
            if command in {"help", "?"}:
                print(
                    "  s <слово>         поиск в словаре\n"
                    "  tr <фраза>        перевод и разбор\n"
                    "  add <слово|чтение|значение>  карточка\n"
                    "  cards [фильтр]    список карточек\n"
                    "  due / study / stats / history\n"
                    "  lesson <ID>       урок\n"
                    "  daily / tips / quit"
                )
                continue
            if command in {"s", "search"}:
                if not rest:
                    print("Укажите слово: s 猫")
                    continue
                last_results = search_jisho(rest)
                print_results(last_results, None, 5)
                continue
            if command in {"tr", "translate"}:
                if not rest:
                    print("Укажите фразу: tr ありがとう")
                    continue
                source = detect_language(rest)
                target = "ru" if source == "ja" else "ja"
                result = translate(rest, source, target)
                print(f"{GREEN}{result}{RESET}")
                if target == "ja":
                    print(f"{DIM}{phrase_romaji(result)}{RESET}")
                for row in analyze(rest if source == "ja" else result)[:12]:
                    print(
                        f"  {row['word']} {row['reading']} [{row['romaji']}] · {row['pos']}"
                    )
                continue
            if command == "add":
                parts = [part.strip() for part in rest.split("|")]
                if not parts or not parts[0]:
                    print("Формат: add 猫 | ねこ | кот")
                    continue
                card = {
                    "word": parts[0],
                    "reading": parts[1] if len(parts) > 1 else "",
                    "meaning": parts[2] if len(parts) > 2 else "",
                    "source": "repl",
                }
                print("Добавлено." if store.add(card) else "Такая карточка уже есть.")
                continue
            if command == "cards":
                cards = store.search(rest) if rest else store.cards
                for card in cards[:20]:
                    print(
                        f"  {card['word']}  {card.get('reading', '')}  —  {card.get('meaning', '')}"
                    )
                print(f"{DIM}{len(cards)} карточек{RESET}")
                continue
            if command == "due":
                due = store.due()
                for card in due[:20]:
                    print(
                        f"  {card['word']}  {card.get('reading', '')}  —  {card.get('meaning', '')}"
                    )
                print(f"{DIM}к повторению: {len(due)}{RESET}")
                continue
            if command == "study":
                study(store)
                continue
            if command == "stats":
                summary = store.stats()
                print(
                    f"  карточек {summary['total']} · к повторению {summary['due']} · "
                    f"серия {summary['streak']} · сегодня {summary['today']}/{summary['goal']}"
                )
                continue
            if command in {"history", "activity"}:
                cmd_history(store, 14)
                continue
            if command == "lesson":
                if not rest:
                    print("Укажите номер урока: lesson START-01")
                    continue
                show_course(
                    store,
                    "START" if "-" not in rest else rest.split("-")[0],
                    rest,
                    False,
                )
                continue
            if command == "daily":
                show_daily(store)
                continue
            if command == "tips":
                cmd_tips()
                continue
            print(f"Неизвестная команда: {command}. Введите help.")
        except (ApiError, ValueError) as exc:
            print(f"{YELLOW}{exc}{RESET}")


def sparkline(values: list[int], width: int = 0) -> str:
    """Tiny text chart: one column per day, height from the weekly peak."""
    blocks = "·▁▂▃▄▅▆▇█"
    values = list(values)[-width:] if width else list(values)
    if not values:
        return ""
    peak = max(values) or 1
    out = []
    for value in values:
        if not value:
            out.append(blocks[0])
        else:
            level = min(7, max(1, round(7 * value / peak)))
            out.append(blocks[level])
    return "".join(out)


def cmd_history(store: Store, days: int) -> None:
    days = max(1, min(int(days or 14), 120))
    counts = store.daily_counts(days)
    values = [value for _, value in counts]
    print(
        f"Активность за {days} дн. · всего {sum(values)} повторений · "
        f"серия {store.streak()} (рекорд {store.best_streak()})"
    )
    print(f"\n{BLUE}{sparkline(values)}{RESET}\n")
    peak = max(values) or 1
    for iso, value in counts[-min(days, 14) :]:
        bar = "█" * max(0, round(24 * value / peak)) if value else ""
        print(f"{iso}  {value:3}  {GREEN}{bar}{RESET}")
    if not sum(values):
        print("Пока нет повторений. Начните: jishocli study")


def cmd_mistakes(store: Store, limit: int, clear: bool) -> None:
    if clear:
        removed = store.clear_mistakes()
        print(f"Дневник ошибок очищен: {removed} записей.")
        return
    items = store.mistakes(limit)
    if not items:
        print("Дневник ошибок пуст. Пройдите тест: jishocli quiz -n 10")
        return
    print(
        f"Дневник ошибок · {len(store.data.get('mistakes', []))} всего "
        f"({', '.join(f'{k}: {v}' for k, v in store.mistake_stats().items())})\n"
    )
    for i, item in enumerate(items, 1):
        print(f"{i}. {item.get('prompt')}")
        print(
            f"   {DIM}верно:{RESET} {item.get('answer')}   "
            f"{DIM}ваш ответ:{RESET} {item.get('chosen') or '—'}  {DIM}{item.get('date')}{RESET}"
        )
    print("\nОчистить: jishocli mistakes --clear")


def cmd_tips() -> None:
    print(f"{BOLD}Подсказки для учёбы{RESET}\n")
    for tip in TIPS:
        print(f"  · {tip}")
    print(f"\n{DIM}Случайная подсказка: jishocli tips | shuf -n 1{RESET}")


def cmd_kanji_search(query: str, limit: int) -> None:
    characters = []
    for char in query:
        if is_kanji(char) and char not in characters:
            characters.append(char)
    if not characters:
        raise ApiError(
            "Укажите хотя бы один кандзи, например: jishocli kanji-search 学生"
        )
    rows = kanji_batch(characters)
    if not rows:
        raise ApiError("Не удалось получить сведения о кандзи.")
    found = {row["character"]: row for row in rows}
    for char in characters:
        row = found.get(char)
        print(f"\n{GREEN}{char}{RESET}", end="")
        if not row:
            print(f"  {DIM}нет сведений{RESET}")
            continue
        print(f"  {', '.join(row.get('meanings') or []) or '—'}")
        print(
            f"  Он: {', '.join(row.get('on') or []) or '—'}"
            f"  |  Кун: {', '.join(row.get('kun') or []) or '—'}"
        )
        jlpt = f"N{row.get('jlpt')}" if row.get("jlpt") else "—"
        print(
            f"  {DIM}JLPT {jlpt} · черт {row.get('strokes') or '—'} · "
            f"класс {row.get('grade') or '—'}{RESET}"
        )
        try:
            words = kanji_words(char, limit)
        except ApiError:
            words = []
        for word in words:
            print(f"    {word['word']}  {word['reading']}  —  {word['meaning'][:70]}")
    print(f"\n{DIM}Источники: kanjiapi.dev, Jisho{RESET}")


def cmd_doctor() -> None:
    checks: list[tuple[str, bool, str]] = []
    ok = sys.version_info >= (3, 13)
    checks.append(
        ("Python", ok, platform.python_version() + (" (нужен 3.13+)" if not ok else ""))
    )
    try:
        from .language import analyze

        rows = analyze("日本語を勉強します。")
        checks.append(("Janome", bool(rows), f"токенов: {len(rows)}"))
    except Exception as exc:  # noqa: BLE001 - diagnostics report anything
        checks.append(("Janome", False, str(exc)))
    base = data_dir()
    try:
        base.mkdir(parents=True, exist_ok=True)
        probe = base / ".probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append(("Каталог данных", True, str(base)))
    except OSError as exc:
        checks.append(("Каталог данных", False, str(exc)))
    cards_path = base / "cards.json"
    if cards_path.exists():
        checks.append(
            (
                "Карточки",
                True,
                f"{cards_path.stat().st_size // 1024} КБ, карточек: {len(Store().cards)}",
            )
        )
    else:
        checks.append(
            ("Карточки", True, "файла ещё нет — создастся при первом сохранении")
        )
    import shutil as _shutil

    tesseract = _shutil.which("tesseract")
    checks.append(
        (
            "tesseract (опционально)",
            bool(tesseract),
            tesseract or "не установлен; OCR доступен в web",
        )
    )
    checks.append(("Прокси", True, proxy_status()))
    checks.append(("Кэш", True, human_bytes(dir_size(base / "cache"))))
    import socket

    try:
        with socket.create_connection(("jisho.org", 443), timeout=3):
            net = (True, "jisho.org:443 доступен")
    except OSError as exc:
        net = (False, f"нет соединения: {exc}")
    checks.append(("Сеть", *net))
    print(f"{BOLD}jishocli doctor{RESET}\n")
    for name, good, detail in checks:
        mark = f"{GREEN}✓{RESET}" if good else f"{YELLOW}!{RESET}"
        print(f"  {mark} {name:<22} {DIM}{detail}{RESET}")
    problems = [name for name, good, _ in checks if not good]
    print()
    if problems:
        print(f"{YELLOW}Проверьте: {', '.join(problems)}{RESET}")
    else:
        print(f"{GREEN}Всё готово к работе.{RESET}")


def cmd_bench() -> None:
    import time as _time

    sentence = "私は毎日日本語を勉強しています。漫画も読みます。"
    results: list[tuple[str, float]] = []

    from .language import analyze

    analyze(sentence)  # первый вызов загружает словарь Janome — не измеряем его
    start = _time.perf_counter()
    for _ in range(20):
        tokens = analyze(sentence)
    results.append((f"Janome ×20: {len(tokens)} токенов", _time.perf_counter() - start))

    start = _time.perf_counter()
    for _ in range(200):
        reading_romaji("にほんごをべんきょうします")
    results.append(("ромадзи ×200", _time.perf_counter() - start))

    start = _time.perf_counter()
    quiz_engine.generate("mixed", 30, seed=1)
    results.append(("тест: 30 вопросов", _time.perf_counter() - start))

    start = _time.perf_counter()
    Store()
    results.append(("загрузка карточек", _time.perf_counter() - start))

    print(f"{BOLD}Замер локальных операций{RESET}\n")
    for name, seconds in results:
        print(f"  {name:<28} {seconds * 1000:8.1f} мс")
    print(f"\n{DIM}Сетевые запросы зависят от провайдера и здесь не измеряются.{RESET}")


def cmd_version() -> None:
    print(f"jishocli {VERSION}")
    print(
        f"Python {platform.python_version()} · {platform.system()} {platform.release()}"
    )
    print(f"Данные: {data_dir()}")


def cmd_site(args) -> None:
    sections = [
        part.strip() for part in str(args.sections or "").split(",") if part.strip()
    ]
    options = {
        "theme": args.theme,
        "accent": args.accent,
        "density": args.density,
        "layout": args.layout,
        "sections": sections,
        "characters": args.characters,
        "audio": not args.no_audio,
        "motion": not args.no_motion,
    }
    manifest = sitegen.generate(
        args.query,
        args.kind,
        out_dir=args.out,
        audio=not args.no_audio,
        use_cache=False,
        options=options,
    )
    titles = manifest.get("title") or {}
    name = (
        titles.get("ru") or titles.get("english") or titles.get("native") or args.query
    )
    kind = {"anime": "аниме", "manga": "манга", "fact": "факт о Японии"}.get(
        manifest.get("kind"), "сайт"
    )
    print(f"{BOLD}{name}{RESET}")
    print(
        f"{kind} · {len(manifest.get('languages', []))} языка · "
        f"{manifest.get('characters', 0)} персонажей · {manifest.get('staff', 0)} создателей"
    )
    print(
        f"Стиль: {args.layout} · тема: {args.theme} · акцент: {args.accent} · "
        f"плотность: {args.density} · разделов: {len(sections) or len(sitegen.SECTIONS)}"
    )
    print(f"Папка: {manifest['dir']}")
    print(f"Открыть: {Path(manifest['dir']) / 'index.html'}")
    if manifest.get("audio"):
        print("Японская озвучка: audio/title.mp3, audio/intro.mp3")
    elif not args.no_audio:
        print("Озвучка не создана: сервис синтеза речи недоступен.")
    if args.zip:
        folder = Path(manifest["dir"])
        archive = Path(str(folder) + ".zip")
        sitegen.zip_folder(folder, archive)
        print(f"ZIP: {archive}")


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    if not args.command:
        _parser().print_help()
        return
    store = Store()
    try:
        if getattr(args, "proxy", None) and args.command != "web":
            configure_proxy(args.proxy)
        if args.command in {"phrase", "translate", "tr"}:
            translate_phrase(args, store)
        elif args.command in {"anime", "manga", "facts", "explore"}:
            discover(args)
        elif args.command == "cards":
            cards = store.cards
            if getattr(args, "search", None):
                cards = store.search(args.search)
            if getattr(args, "tag", None):
                cards = [c for c in cards if args.tag in c.get("tags", [])]
            for i, c in enumerate(cards, 1):
                tags = f" · {' '.join(c.get('tags', []))}" if c.get("tags") else ""
                print(
                    f"{i}. {c['word']}  {c['reading']}  "
                    f"[{c.get('romaji') or reading_romaji(c.get('reading', ''))}]\n"
                    f"   {c['meaning']} · box {c.get('box', 0)} · "
                    f"интервал {c.get('interval', 0)} дн. · повтор {c['due']}{tags}"
                )
                if c.get("example"):
                    print(f"   Пример: {c['example']}")
            if not cards:
                print(
                    "Ничего не найдено."
                    if store.cards
                    else "Пока пусто. Используйте search --add N или phrase --add."
                )
        elif args.command in {"search", "s"}:
            if not args.query.strip() or args.limit < 1:
                raise ApiError(
                    "Запрос не должен быть пустым, а --limit должен быть больше нуля."
                )
            language = args.lang.lower()
            if language == "auto":
                language = detect_language(args.query)
            translated = (
                None
                if language in {"en", "ja"}
                else translate_to_english(args.query, language)
            )
            if language not in {"en", "ja"} and not translated:
                raise ApiError(
                    "Перевод запроса недоступен. Повторите позже или введите английский/японский запрос."
                )
            results = search_jisho(translated or args.query)
            print_results(results, translated, args.limit, details=args.details)
            if args.add is not None:
                if not 1 <= args.add <= min(len(results), args.limit):
                    raise ApiError(
                        "--add должен указывать номер показанного результата."
                    )
                item = results[args.add - 1]
                japanese = item["japanese"][0]
                meaning = "; ".join(
                    item.get("senses", [{}])[0].get("english_definitions", [])
                )
                card = {
                    "word": japanese.get("word") or japanese.get("reading"),
                    "reading": japanese.get("reading", ""),
                    "meaning": _ru(meaning) + " · " + meaning,
                }
                print(
                    "Карточка сохранена."
                    if store.add(card)
                    else "Карточка уже существует."
                )
        elif args.command == "kanji":
            if len(args.character) != 1 or not ("一" <= args.character <= "龯"):
                raise ApiError(
                    "Укажите один иероглиф, например: kanji 学 --save gaku.svg"
                )
            character = args.character
            if args.strokes:
                Path(args.save).write_text(kanji_strokes(character), encoding="utf-8")
                print(f"SVG с порядком черт сохранён: {args.save} (KanjiVG, CC BY-SA)")
            else:
                print(f"Изображение сохранено: {save_svg(character, args.save)}")
        elif args.command in {"quiz", "test"}:
            run_quiz(args.type, args.count, args.seed, args.mode, store)
        elif args.command == "kana":
            show_kana(args.script, args.row)
        elif args.command == "daily":
            show_daily(store)
        elif args.command == "export":
            run_export(store, args.format, args.out)
        elif args.command == "learn-from":
            run_learn_from(args, store)
        elif args.command == "read":
            run_read(args, store)
        elif args.command == "doctor":
            cmd_doctor()
        elif args.command in {"history", "activity"}:
            cmd_history(store, args.days)
        elif args.command == "mistakes":
            cmd_mistakes(store, args.limit, args.clear)
        elif args.command == "tips":
            cmd_tips()
        elif args.command in {"kanji-search", "ksearch"}:
            cmd_kanji_search(args.query, args.limit)
        elif args.command == "bench":
            cmd_bench()
        elif args.command in {"pronounce", "pron"}:
            cmd_pronounce(args.text, args.pairs, args.out)
        elif args.command in {"repl", "shell"}:
            cmd_repl(store)
        elif args.command == "version":
            cmd_version()
        elif args.command == "add":
            print(
                "Добавлено."
                if store.add(vars(args))
                else "Это слово уже есть в карточках."
            )
        elif args.command in {"study", "review"}:
            study(store)
        elif args.command == "due":
            due = store.due()
            for c in due:
                print(f"{c['word']}  {c['reading']} — {c['meaning']} (box {c['box']})")
            if not due:
                print("Нет карточек на сегодня.")
        elif args.command == "stats":
            summary = store.stats()
            print(
                f"Всего карточек: {summary['total']}\n"
                f"К повторению: {summary['due']}\n"
                f"Выучено (box 3+): {summary['learned']}\n"
                f"Новых: {summary['new']} · повторений всего: {summary['reviews']}\n"
                f"Серия дней: {summary['streak']} (рекорд {summary['best_streak']})\n"
                f"Сегодня: {summary['today']}/{summary['goal']} · уроков пройдено: {summary['lessons']}"
            )
            activity = [value for _, value in store.daily_counts(14)]
            print(f"\n14 дней: {BLUE}{sparkline(activity)}{RESET}")
            if summary["tags"]:
                print(
                    "\nТеги: "
                    + ", ".join(
                        f"{tag}×{count}" for tag, count in summary["tags"].items()
                    )
                )
        elif args.command in {"learn", "course"}:
            show_course(store, args.course, args.lesson, args.done)
        elif args.command == "courses":
            show_courses(store)
        elif args.command == "books":
            run_books(args.query, args.limit)
        elif args.command == "exam":
            run_exam(args.level, args.count, args.seed)
        elif args.command == "ocr":
            print(ocr_local(args.image, args.lang))
        elif args.command == "import":
            text = Path(args.file).read_text(encoding="utf-8")
            if args.file.lower().endswith(".csv") or text.lstrip().startswith("word,"):
                added = store.import_csv(text)
            else:
                added = store.import_json(text)
            print(f"Импортировано карточек: {added}")
        elif args.command == "goal":
            if args.count is None:
                print(
                    f"Текущая цель: {store.goal} · сегодня повторено: {store.today_count()}"
                )
            else:
                store.set_goal(args.count)
                print(f"Новая цель: {store.goal}")
        elif args.command == "speak":
            data = tts_audio(args.text, slow=args.slow)
            Path(args.out).write_bytes(data)
            print(f"Озвучка сохранена: {args.out} ({len(data) // 1024} КБ)")
        elif args.command == "site":
            cmd_site(args)
        elif args.command == "web":
            configure_proxy(args.proxy)
            serve(args.host, args.port)
    except (ApiError, OSError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        raise SystemExit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nЗавершено. Сохранённый прогресс не потерян.")
