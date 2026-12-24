from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

import bot
import clock
import config
import countries
import db
import image
import persona
import scheduler
import texts
import weather


def make_message(text, chat_type="supergroup", reply_to_bot=False, user_id=10, message_id=1):
    reply = SimpleNamespace(from_user=SimpleNamespace(id=999), photo=None) if reply_to_bot else None
    msg = SimpleNamespace(
        text=text,
        caption=None,
        message_id=message_id,
        chat=SimpleNamespace(id=-100, type=chat_type, title="t"),
        from_user=SimpleNamespace(id=user_id, is_bot=False, first_name="Вася", full_name="Вася П", username="vasya"),
        reply_to_message=reply,
        entities=None,
    )
    msg.reply = AsyncMock()
    return msg


@pytest.fixture(autouse=True)
def setup_bot(monkeypatch):
    bot.BOT_ID = 999
    bot.BOT_USERNAME = "edik_bot"
    bot.bot = SimpleNamespace(send_chat_action=AsyncMock(), send_message=AsyncMock())
    bot._capital_last.clear()
    bot._snap_last.clear()
    bot._convo_last.clear()
    monkeypatch.setattr(scheduler, "is_lunch", lambda now=None: False)
    monkeypatch.setattr(bot.random, "random", lambda: 0.99)  # без спонтанных ответов


# --- Столицы -------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Франция", "Франция"),
        ("я был во Франции", "Франция"),
        ("Китаем правит", "Китай"),
        ("германея", "Германия"),
        ("В Грузии вино", "Грузия"),
        ("на Филиппинах", "Филиппины"),
        ("Абхазия", "Абхазия"),
        ("Южной Кореи", "Южная Корея"),
    ],
)
def test_find_country(text, expected):
    assert [c.name for c in countries.find_countries(text)][0] == expected


@pytest.mark.parametrize("text", ["того гляди", "кубик", "мама мыла раму", "индейка", "испанский"])
def test_no_false_country(text):
    assert countries.find_countries(text) == []


async def test_capital_reply():
    msg = make_message("кто был в Японии?")
    await bot.on_text(msg)
    reply = msg.reply.call_args.args[0]
    assert "Япония — столица Токио" in reply


# --- Погода --------------------------------------------------------------------


def test_weather_city_parse():
    assert weather.extract_city_from_text("какая погода в Казани") == "Казани"
    assert weather.extract_city_from_text("погода") == ""
    assert weather.extract_city_from_text("привет") is None


async def test_weather_message(monkeypatch):
    called = {}

    async def fake(city):
        called["city"] = city
        return "прогноз"

    monkeypatch.setattr(weather, "get_weather_text", fake)
    msg = make_message("погода в Москве")
    await bot.on_text(msg)
    assert called["city"] == "Москве"
    msg.reply.assert_awaited_with("прогноз")


# --- Диалог, обед ----------------------------------------------------------------


async def test_reply_when_addressed_by_name():
    msg = make_message("эдик, ты кто")
    await bot.on_text(msg)
    assert msg.reply.await_count == 1  # без LLM — запасное оскорбление


async def test_reply_to_bot_message():
    msg = make_message("ну и?", reply_to_bot=True)
    await bot.on_text(msg)
    assert msg.reply.await_count == 1


async def test_silent_when_not_addressed():
    msg = make_message("просто болтаем")
    await bot.on_text(msg)
    msg.reply.assert_not_awaited()


async def test_lunch_snap(monkeypatch):
    monkeypatch.setattr(scheduler, "is_lunch", lambda now=None: True)
    msg = make_message("эдик, привет")
    await bot.on_text(msg)
    assert msg.reply.call_args.args[0] in persona._SNAPS


def test_lunch_window():
    import importlib

    mod = importlib.reload(scheduler)
    assert mod.is_lunch(datetime(2026, 12, 24, 14, 0, tzinfo=clock.MSK))
    assert mod.is_lunch(datetime(2026, 12, 24, 14, 59, tzinfo=clock.MSK))
    assert not mod.is_lunch(datetime(2026, 12, 24, 15, 0, tzinfo=clock.MSK))
    assert not mod.is_lunch(datetime(2026, 12, 24, 13, 59, tzinfo=clock.MSK))


# --- Похвала, прожарка -------------------------------------------------------------


async def test_counter_and_praise(monkeypatch):
    monkeypatch.setattr(config, "PRAISE_EVERY", 3)
    praised = []

    async def fake_praise(chat_id):
        praised.append(chat_id)

    monkeypatch.setattr(bot, "praise_random", fake_praise)
    mw = bot.CounterMiddleware()
    handler = AsyncMock()
    from aiogram.types import Chat, Message, User

    for i in range(7):
        m = Message(
            message_id=i,
            date=datetime.now(),
            chat=Chat(id=-100, type="supergroup"),
            from_user=User(id=5, is_bot=False, first_name="A"),
            text="x",
        )
        await mw(handler, m, {})
    import asyncio

    await asyncio.sleep(0)
    assert praised == [-100, -100]
    assert await db.kv_get("main_chat_id") == "-100"


async def test_roast_target():
    await db.save_message(-100, "я сегодня молодец", "Петя", 7, message_id=55)
    await db.save_message(-100, "сообщение бота", "Бот", 999, message_id=56)
    target = await db.get_recent_message_for_roast(-100, 30, 999)
    assert target["message_id"] == 55
    assert await texts.roast(-100, "Петя", target["text"])


# --- Новогодний бред и демотиватор ------------------------------------------------


async def test_ny_bred_min_length():
    text = await texts.ny_bred(datetime(2027, 1, 1, 3, 0, tzinfo=clock.MSK))
    assert len(text) >= config.NY_BRED_MIN_LEN


def test_demotivator_png():
    data = image.make_demotivator(Image.new("RGB", (300, 200), "red"), "строка один", "строка два")
    assert data[:8] == b"\x89PNG\r\n\x1a\n"


def test_strip_affection_tail():
    import texts

    assert texts.strip_affection("Иди нахуй, зайка. Люблю тебя, пиздюк.") == "Иди нахуй, зайка."
    assert texts.strip_affection("Купи Камри, хуйло. Обнимаю!") == "Купи Камри, хуйло."
    assert texts.strip_affection("Ну ты и мудак, дорогуша.") == "Ну ты и мудак, дорогуша."


async def test_reply_prompt_contains_message(monkeypatch):
    import llm
    import texts

    seen = {}

    async def fake_ask(instruction, history=None, max_tokens=300):
        seen["prompt"] = instruction
        return "За «Зенит», дорогуша. Люблю тебя, пиздюк."

    monkeypatch.setattr(llm, "ask", fake_ask)
    answer = await texts.reply(-100, "Вася", "эдик за какую команду болеешь?")
    assert "за какую команду болеешь" in seen["prompt"]
    assert answer == "За «Зенит», дорогуша."


def test_first_sentences():
    import texts

    assert texts.first_sentences("Раз. Два! Три? Четыре.", 3) == "Раз. Два! Три?"
    assert texts.first_sentences("Одно предложение", 3) == "Одно предложение"


# --- Имена, теги, разговор, билды ---------------------------------------------------


async def test_new_alias_and_forget():
    msg = make_message("эдик, теперь откликайся на джарвис")
    await bot.on_text(msg)
    assert "джарвис" in msg.reply.call_args.args[0]
    bot._convo_last.clear()

    called = make_message("джарвис, как дела?", user_id=11)
    await bot.on_text(called)
    assert called.reply.await_count == 1

    forget = make_message("эдик, больше не откликайся на джарвис")
    await bot.on_text(forget)
    bot._convo_last.clear()
    ignored = make_message("джарвис, ау", user_id=12)
    await bot.on_text(ignored)
    ignored.reply.assert_not_awaited()


async def test_alias_not_added_from_insult():
    import names

    assert await names.handle_command("эдик ты теперь дебил") is None
    assert await names.handle_command("эдик отвечай на вопрос") is None


async def test_reply_tags_with_username(monkeypatch):
    seen = {}

    async def fake_reply(chat_id, author, text="", spontaneous=False):
        seen["author"] = author
        return f"{author}, иди нахуй"

    monkeypatch.setattr(bot.texts, "reply", fake_reply)
    msg = make_message("эдик, привет")
    await bot.on_text(msg)
    assert seen["author"] == "@vasya"
    assert msg.reply.call_args.args[0].startswith("@vasya")


async def test_reply_tags_link_without_username(monkeypatch):
    async def fake_reply(chat_id, author, text="", spontaneous=False):
        return f"{author}, иди нахуй"

    monkeypatch.setattr(bot.texts, "reply", fake_reply)
    msg = make_message("эдик, привет")
    msg.from_user.username = None
    await bot.on_text(msg)
    assert 'href="tg://user?id=10"' in msg.reply.call_args.args[0]
    assert msg.reply.call_args.kwargs.get("parse_mode") == "HTML"


async def test_conversation_continues_without_name():
    first = make_message("эдик, привет")
    await bot.on_text(first)
    follow = make_message("а ты кто вообще")
    await bot.on_text(follow)
    assert follow.reply.await_count == 1
    stranger = make_message("а ты кто вообще", user_id=55)
    await bot.on_text(stranger)
    stranger.reply.assert_not_awaited()


async def test_build_from_guide():
    msg = make_message("эдик, собери билд на снэпфаера")
    await bot.on_text(msg)
    text = msg.reply.call_args.args[0]
    assert "Снэпфаер" in text and "Предметы" in text


async def test_build_without_hero_lists_tiers():
    msg = make_message("эдик, кинь билд")
    await bot.on_text(msg)
    assert "S:" in msg.reply.call_args.args[0]


# --- Текстовые команды ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("эдик, сделай демотиватор", None),
        ("эдик сделай демку", None),
        ("эдик, демотиватор с подписью жизнь/боль", ("жизнь", "боль")),
        ("эдик, сделай демотиватор: «я устал»", ("я устал", "")),
    ],
)
def test_demo_captions_from_text(text, expected):
    assert bot.demo_captions_from_text(text) == expected


async def test_text_command_makes_demotivator(monkeypatch):
    calls = {}

    async def fake_make(message, captions):
        calls["captions"] = captions

    monkeypatch.setattr(bot, "make_demotivator", fake_make)
    msg = make_message("эдик, сделай демотиватор с подписью жизнь/боль")
    await bot.on_text(msg)
    assert calls["captions"] == ("жизнь", "боль")


async def test_text_command_needs_address(monkeypatch):
    called = []

    async def fake_make(message, captions):
        called.append(captions)

    monkeypatch.setattr(bot, "make_demotivator", fake_make)
    await bot.on_text(make_message("видел вчера демотиватор смешной"))
    assert called == []


async def test_text_command_stats_and_duel(monkeypatch):
    seen = []

    async def fake_duel(message, text):
        seen.append("duel")

    async def fake_stats(message):
        seen.append("stats")

    monkeypatch.setattr(bot, "run_duel", fake_duel)
    monkeypatch.setattr(bot, "cmd_stats", fake_stats)
    await bot.on_text(make_message("эдик, дуэль @petya @masha"))
    await bot.on_text(make_message("эдик, покажи статистику", user_id=20))
    assert seen == ["duel", "stats"]


async def test_info_question_gets_long_answer(monkeypatch):
    import llm
    import texts

    seen = {}

    async def fake_ask(instruction, history=None, max_tokens=300):
        seen["max_tokens"] = max_tokens
        return "Раз. Два. Три. Четыре. Пять."

    monkeypatch.setattr(llm, "ask", fake_ask)
    answer = await texts.reply(-100, "@vasya", "эдик, объясни что такое инфляция")
    assert seen["max_tokens"] >= 400
    assert answer.endswith("Пять.")
    short = await texts.reply(-100, "@vasya", "эдик ты лох")
    assert short == "Раз. Два. Три."


async def test_lunch_snap_uses_model(monkeypatch):
    import llm
    import texts

    seen = {}

    async def fake_ask(instruction, history=None, max_tokens=300):
        seen["prompt"] = instruction
        return "Я жру котлету, а ты со своей погодой. Отъебись до трёх."

    monkeypatch.setattr(llm, "ask", fake_ask)
    answer = await texts.lunch_snap("@vasya", "эдик какая погода")
    assert "какая погода" in seen["prompt"]
    assert answer.startswith("Я жру котлету")


def test_cut_foreign():
    import llm

    assert llm.cut_foreign("Марси — топ. Только вместо Лады给出的回复") == "Марси — топ."


def test_builds_json_valid():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "tools" / "validate_builds.py"
    spec = importlib.util.spec_from_file_location("validate_builds", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.check() == []


async def test_experimental_build_command(monkeypatch):
    seen = {}

    async def fake_exp(hero):
        seen["hero"] = hero and hero["name"]
        return "🧪 угар"

    monkeypatch.setattr(bot.texts, "experimental_build", fake_exp)
    msg = make_message("эдик, собери экспериментальный билд на марси")
    await bot.on_text(msg)
    assert seen["hero"] == "marci"


async def test_run_help_command(monkeypatch):
    seen = {}

    async def fake_help(hero, text):
        seen["hero"] = hero and hero["name"]
        return "🆘 разбор"

    monkeypatch.setattr(bot.texts, "run_help", fake_help)
    msg = make_message("эдик, помоги, наролилось: снэпфаер, сувениры Spread Shooter и Autocannon")
    await bot.on_text(msg)
    assert seen["hero"] == "snapfire"


async def test_run_help_fallback_without_model():
    import builds
    import texts

    text = await texts.run_help(builds.find_hero("снэпфаер"), "наролилось Spread Shooter")
    assert "Snapfire" in text or "Снэпфаер" in text
