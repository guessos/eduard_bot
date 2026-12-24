"""Точка входа: хэндлеры Telegram.

Что делает бот на входящее сообщение (по порядку):
1. сохраняет участника, текст/фото и реплику в историю; считает сообщения
   и раз в 100 хвалит случайного участника;
2. в обед (14:00–15:00 МСК) огрызается вместо ответа;
3. спрашивают погоду — отвечает «прогнозом» на вчера или неделю назад;
4. в сообщении есть страна — называет столицу;
5. к нему обратились (имя, @username, реплай, личка) — отвечает через нейросеть;
   иначе иногда (10%) сам влезает в разговор.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from PIL import Image

import builds
import clock
import config
import countries
import db
import image as img_module
import names
import scheduler
import texts
import weather

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("bot")

dp = Dispatcher()
bot: Bot | None = None
BOT_ID: int | None = None
BOT_USERNAME = ""

_spontaneous_last: dict[int, float] = {}
_snap_last: dict[int, float] = {}
_capital_last: dict[tuple[int, str], float] = {}
SPONTANEOUS_COOLDOWN = 5 * 60
# Бот ответил человеку — следующие пару минут его сообщения считаются продолжением разговора.
CONVO_WINDOW = 120
_convo_last: dict[tuple[int, int], float] = {}
SNAP_COOLDOWN = 30
CAPITAL_COOLDOWN = 60


def author_name(message: Message) -> str:
    """Как бот называет человека: @username, чтобы в ответе был тег. Без username — по имени,
    а при отправке имя превратится в ссылку-упоминание (см. answer)."""
    u = message.from_user
    if not u:
        return "Аноним"
    if u.username:
        return "@" + u.username
    return u.first_name or u.full_name or "Аноним"


# --- Счётчик всех сообщений и похвала раз в 100 --------------------------------


class CounterMiddleware(BaseMiddleware):
    """Считает вообще все сообщения в группе и запоминает основную беседу."""

    async def __call__(self, handler, event: Message, data: dict):
        if isinstance(event, Message) and event.chat.type in ("group", "supergroup"):
            if not config.MAIN_CHAT_ID and not await db.kv_get("main_chat_id"):
                await db.kv_set("main_chat_id", str(event.chat.id))
                log.info("Основная беседа: %s (%s)", event.chat.id, event.chat.title)
            if event.from_user and not event.from_user.is_bot:
                await db.upsert_user(
                    event.chat.id, event.from_user.id, event.from_user.username, event.from_user.full_name
                )
            count = await db.incr_counter(f"msgcount:{event.chat.id}")
            if count % config.PRAISE_EVERY == 0:
                asyncio.create_task(praise_random(event.chat.id))
        return await handler(event, data)


async def praise_random(chat_id: int) -> None:
    user = await db.get_random_user(chat_id)
    if not user:
        return
    name = "@" + user["username"] if user["username"] else (user["full_name"] or "дружище")
    text = await texts.praise(chat_id, user["user_id"], name)
    if user["username"]:
        await bot.send_message(chat_id, f"🏆 {name}\n\n{text}"[:4096])
    else:
        mention = f'<a href="tg://user?id={user["user_id"]}">{_html(name)}</a>'
        body = _html(text).replace(_html(name), mention)
        await bot.send_message(chat_id, f"🏆 {mention}\n\n{body}", parse_mode="HTML")
    await db.save_turn(chat_id, "assistant", text)


def _html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


dp.message.outer_middleware(CounterMiddleware())


# --- Помощники ------------------------------------------------------------------


async def is_addressed(message: Message, text: str) -> bool:
    if message.chat.type == "private":
        return True
    reply = message.reply_to_message
    if reply and reply.from_user and reply.from_user.id == BOT_ID:
        return True
    low = text.lower()
    if BOT_USERNAME and f"@{BOT_USERNAME.lower()}" in low:
        return True
    return await names.mentioned(text)


def in_conversation(message: Message) -> bool:
    """Человек недавно получил ответ от бота — продолжаем болтать без обращения по имени."""
    if not message.from_user:
        return False
    last = _convo_last.get((message.chat.id, message.from_user.id), 0)
    return time.monotonic() - last < CONVO_WINDOW


async def answer(message: Message, text: str) -> None:
    text = text[:4000]
    u = message.from_user
    if u and not u.username and u.first_name and u.first_name in text:
        # Нет @username — тегаем ссылкой на профиль вместо голого имени.
        mention = f'<a href="tg://user?id={u.id}">{_html(u.first_name)}</a>'
        await message.reply(_html(text).replace(_html(u.first_name), mention), parse_mode="HTML")
    else:
        await message.reply(text)
    if u:
        _convo_last[(message.chat.id, u.id)] = time.monotonic()
    await db.save_turn(message.chat.id, "assistant", text)


async def with_typing(message: Message, coro):
    """Показывает «печатает...», пока генерируется ответ."""

    async def keep_typing():
        while True:
            try:
                await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
            except Exception:
                pass
            await asyncio.sleep(4)

    task = asyncio.create_task(keep_typing())
    try:
        return await coro
    finally:
        task.cancel()


# --- Команды ----------------------------------------------------------------------

HELP_TEXT = f"""Я {config.BOT_DISPLAY_NAME}. Что умею:

/g — демотиватор из случайного фото и фраз чата
/g текст1/текст2 — демотиватор со своими подписями (можно реплаем на фото)
/duel @user1 @user2 — дуэль демотиваторов
/weather город — прогноз погоды (на вчера или неделю назад, самый точный)
/builds — мини-аппка с билдами на «Балаган безумия» (Dota 2)
/build герой — собрать билд прямо в чат (или «эдик, билд на Снэпфаера»)
/names — на какие имена я откликаюсь («эдик, теперь откликайся на джарвис»)
/stats — сколько я накопил фото и сообщений
/h — эта справка

Всё это можно и словами: «эдик, сделай демотиватор», «эдик, демотиватор с подписью жизнь/боль»,
«эдик, дуэль @user1 @user2», «эдик, статистика», «эдик, покажи билды», «эдик, билд на Снэпфаера»,
«эдик, экспериментальный билд на Марси», «эдик, помоги, наролилось: Марси, Tempest Wraps, Springstep Boots».
Можно кинуть фото с подписью «эдик, сделай демотиватор» — сделаю из него.

Ещё: напиши «{config.BOT_NAMES[0] if config.BOT_NAMES else 'бот'}, ...» или ответь на моё сообщение — поболтаем.
Напиши название страны — скажу столицу. «Какая погода в Казани» — тоже пойму."""


@dp.message(CommandStart())
@dp.message(Command("h", "help"))
async def cmd_help(message: Message) -> None:
    await message.reply(HELP_TEXT)


@dp.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    s = await db.count_records(message.chat.id)
    total = await db.kv_get(f"msgcount:{message.chat.id}", "0")
    await message.reply(f"📊 Картинок: {s['photos']}\n💬 Сохранённых фраз: {s['messages']}\n🔢 Всего сообщений: {total}")


@dp.message(Command("weather", "pogoda", "погода"))
async def cmd_weather(message: Message, command: CommandObject) -> None:
    if scheduler.is_lunch():
        await answer(message, await with_typing(message, texts.lunch_snap(author_name(message), message.text or "")))
        return
    await answer(message, await weather.get_weather_text(command.args))


@dp.message(Command("build", "bild"))
async def cmd_build(message: Message, command: CommandObject) -> None:
    hero = builds.find_hero(command.args or "")
    await answer(message, await with_typing(message, texts.build_reply(hero)))


@dp.message(Command("names", "imena"))
async def cmd_names(message: Message) -> None:
    await message.reply(await names.names_text())


@dp.message(Command("builds", "bildy"))
async def cmd_builds(message: Message) -> None:
    if not config.WEBAPP_URL:
        await message.reply("Мини-аппка ещё не настроена: впиши WEBAPP_URL в .env.")
        return
    if message.chat.type == "private":
        button = InlineKeyboardButton(text="🎪 Открыть билды", web_app=WebAppInfo(url=config.WEBAPP_URL))
    else:
        # В группах Telegram не даёт web_app-кнопки — даём ссылку.
        button = InlineKeyboardButton(text="🎪 Открыть билды", url=config.WEBAPP_URL)
    await message.reply(
        "Билды на «Балаган безумия», самые свежие. Не благодари.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]),
    )


# --- Демотиваторы (логика из бота-образца) --------------------------------------


def parse_caption_args(text: str) -> tuple[str, str] | None:
    """«/g строка1/строка2» → две строки; None, если после команды пусто."""
    raw = re.sub(r"^/g(?:@[a-zA-Z0-9_]+)?", "", text.strip(), flags=re.IGNORECASE).strip()
    if not raw:
        return None
    first, _, second = raw.partition("/")
    return first.strip(), second.strip()


async def _download_image(file_id: str) -> Image.Image:
    file = await bot.get_file(file_id)
    return Image.open(await bot.download_file(file.file_path))


@dp.message(Command("g"))
async def cmd_generate(message: Message) -> None:
    if scheduler.is_lunch():
        await answer(message, await with_typing(message, texts.lunch_snap(author_name(message), message.text or "")))
        return
    await make_demotivator(message, parse_caption_args(message.text or ""))


async def make_demotivator(message: Message, captions: tuple[str, str] | None) -> None:
    """Демотиватор: подписи свои или случайные из чата, картинка — из реплая, из самого сообщения или случайная."""
    chat_id = message.chat.id
    if captions is not None:
        line1, line2 = captions
        missing = (not line1) + (not line2)
        if missing:
            extra = await db.get_random_messages(chat_id, count=missing)
            if not line1:
                line1 = extra[0] if extra else "..."
                line2 = extra[1] if len(extra) > 1 else line2
            else:
                line2 = extra[0] if extra else ""
    else:
        found = await db.get_random_messages(chat_id, count=2)
        if not found:
            await message.reply("Пока нет накопленных сообщений. Попиздите в чате — я соберу материал.")
            return
        line1 = found[0]
        line2 = found[1] if len(found) > 1 else ""

    reply = message.reply_to_message
    if getattr(message, "photo", None):
        file_id = message.photo[-1].file_id  # фото с подписью «эдик, сделай демотиватор»
    elif reply and reply.photo:
        file_id = reply.photo[-1].file_id
    else:
        file_id = await db.get_random_photo(chat_id)
        if not file_id:
            await message.reply("Пока нет картинок. Кидайте фотки в чат — я их запомню.")
            return
    try:
        result = img_module.make_demotivator(await _download_image(file_id), line1, line2)
    except Exception:
        log.exception("Ошибка генерации демотиватора")
        await message.reply("Не вышло собрать демотиватор, попробуй ещё раз.")
        return
    await message.reply_photo(BufferedInputFile(result, filename="demotivator.png"))


async def _resolve_mention(message: Message, username: str) -> tuple[int | None, str]:
    for entity in message.entities or ():
        if entity.type == "text_mention" and entity.user:
            return entity.user.id, entity.user.full_name
    uid, name = await db.get_user_by_username(message.chat.id, username)
    return uid, name or username


@dp.message(Command("duel"))
async def cmd_duel(message: Message) -> None:
    await run_duel(message, message.text or "")


async def run_duel(message: Message, text: str) -> None:
    chat_id = message.chat.id
    bot_tag = BOT_USERNAME.lower()
    mentions = [m for m in re.findall(r"@([a-zA-Z0-9_]{3,})", text) if m.lower() != bot_tag]
    if len(mentions) < 2:
        await message.reply("Укажи двух участников: «эдик, дуэль @user1 @user2» или /duel @user1 @user2")
        return
    (uid1, name1), (uid2, name2) = [await _resolve_mention(message, m) for m in mentions[:2]]
    missing = [f"@{m}" for m, uid in ((mentions[0], uid1), (mentions[1], uid2)) if not uid]
    if missing:
        await message.reply(f"Не знаю таких: {', '.join(missing)}. Пусть напишут что-нибудь в чат.")
        return

    async def build(uid: int, name: str) -> bytes | None:
        photo_id = await db.get_random_photo_by_user(chat_id, uid)
        if not photo_id:
            await message.reply(f"У {name} нет фоток в базе.")
            return None
        line1 = await db.get_random_message_by_user(chat_id, uid)
        line2 = await db.get_random_message_by_user(chat_id, uid)
        try:
            return img_module.make_demotivator(await _download_image(photo_id), line1 or name, line2 or "")
        except Exception:
            log.exception("Дуэль: ошибка для %s", name)
            return None

    await message.reply("⚔️ Генерирую дуэль...")
    demo1, demo2 = await build(uid1, name1), await build(uid2, name2)
    if not demo1 or not demo2:
        return
    await message.answer_photo(BufferedInputFile(demo1, "duel1.png"), caption=f"🥊 {name1}")
    await message.answer_photo(BufferedInputFile(demo2, "duel2.png"), caption=f"🥊 {name2}")
    await message.answer_poll(question="Кто обоссался сильнее?", options=[name1, name2], is_anonymous=False)


# --- Текстовые команды: «эдик, сделай демотиватор» ------------------------------

_DEMO_RE = re.compile(r"демотив\w*|\bдем(?:к|ик)\w*", re.IGNORECASE)
_DUEL_RE = re.compile(r"дуэл\w*|баттл\w*|батл\w*", re.IGNORECASE)
_STATS_RE = re.compile(r"статистик|\bстат[ауы]?\b", re.IGNORECASE)
_HELP_RE = re.compile(r"что (?:ты )?умеешь|\bпомощь\b|\bсправк|\bкоманды\b|\bхелп\b", re.IGNORECASE)
_NAMES_RE = re.compile(r"как тебя зовут|на что (?:ты )?откликаешься|на какие имена|твои имена|список имён|список имен", re.IGNORECASE)
_APP_RE = re.compile(r"мини-?ап\w*|\bаппк\w*|\bприложени\w*", re.IGNORECASE)


def demo_captions_from_text(text: str) -> tuple[str, str] | None:
    """«эдик, сделай демотиватор с подписью жизнь/боль» → ("жизнь", "боль"); без подписи — None (случайные фразы)."""
    m = _DEMO_RE.search(text)
    rest = text[m.end():] if m else ""
    rest = re.sub(r"^\s*(?:с\s+)?(?:подпис\w*|текст\w*|надпис\w*)?[\s:\-—«\"]*", "", rest, flags=re.IGNORECASE)
    rest = rest.strip().strip("»\"").strip()
    if not rest:
        return None
    first, _, second = rest.partition("/")
    return first.strip(), second.strip()


async def run_text_command(message: Message, text: str) -> bool:
    """Выполняет команду, сказанную словами. True — команда найдена и выполнена."""
    if _DEMO_RE.search(text):
        if _DUEL_RE.search(text):
            await run_duel(message, text)
        else:
            await make_demotivator(message, demo_captions_from_text(text))
        return True
    if _DUEL_RE.search(text) and len(re.findall(r"@[a-zA-Z0-9_]{3,}", text)) >= 2:
        await run_duel(message, text)
        return True
    if _STATS_RE.search(text):
        await cmd_stats(message)
        return True
    if _NAMES_RE.search(text):
        await cmd_names(message)
        return True
    if _HELP_RE.search(text):
        await cmd_help(message)
        return True
    if _APP_RE.search(text) or re.search(r"\bбилды\b", text, re.IGNORECASE) and not builds.find_hero(text):
        await cmd_builds(message)
        return True
    return False


# --- Обычные сообщения -----------------------------------------------------------


@dp.message(F.photo)
async def on_photo(message: Message) -> None:
    uid = message.from_user.id if message.from_user else None
    await db.save_photo(message.chat.id, message.photo[-1].file_id, uid)
    if message.caption:
        await handle_text(message, message.caption)


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message) -> None:
    await handle_text(message, message.text)


async def handle_text(message: Message, text: str) -> None:
    if not message.from_user or message.from_user.is_bot:
        return
    chat_id = message.chat.id
    name = author_name(message)
    await db.save_message(chat_id, text, name, message.from_user.id, message.message_id)
    await db.save_turn(chat_id, "user", text, name)
    addressed = await is_addressed(message, text)
    # Без обращения, но человек только что болтал с ботом — тоже отвечаем (кроме лички, там и так всё).
    chatting = not addressed and in_conversation(message)

    # 1. Обед: огрызаемся (не чаще раза в 30 секунд на чат).
    if scheduler.is_lunch():
        if addressed and time.monotonic() - _snap_last.get(chat_id, 0) > SNAP_COOLDOWN:
            _snap_last[chat_id] = time.monotonic()
            await answer(message, await with_typing(message, texts.lunch_snap(name, text)))
        return

    # 2. «Эдик, теперь откликайся на джарвис» / «больше не откликайся на джарвис».
    if addressed:
        reply_text = await names.handle_command(text)
        if reply_text:
            await answer(message, reply_text)
            return

    # 3. Команды словами: «эдик, сделай демотиватор», «эдик, дуэль @a @b», «эдик, статистика»…
    if addressed and await run_text_command(message, text):
        return

    # 3а. «Эдик, экспериментальный билд на Марси» и «эдик, помоги, наролилось: …».
    if addressed or chatting:
        if builds.wants_experiment(text):
            await answer(message, await with_typing(message, texts.experimental_build(builds.find_hero(text))))
            return
        if builds.wants_run_help(text) and (builds.find_hero(text) or re.search(r"балаган|забег|сувенир|примочк", text, re.I)):
            await answer(message, await with_typing(message, texts.run_help(builds.find_hero(text), text)))
            return

    # 3б. Билды на «Балаган безумия»: «эдик, собери билд на Снэпфаера».
    if (addressed or chatting) and builds.wants_build(text):
        hero = builds.find_hero(text)
        if hero or "билд" in text.lower():
            await answer(message, await with_typing(message, texts.build_reply(hero)))
            return

    # 4. Погода: по обращению или короткой фразой «погода в Казани».
    city = weather.extract_city_from_text(text)
    if city is not None and (addressed or len(text.split()) <= 6):
        await answer(message, await weather.get_weather_text(city))
        return

    # 5. Столицы.
    found = countries.find_countries(text)
    fresh = []
    for c in found:
        key = (chat_id, c.name)
        if time.monotonic() - _capital_last.get(key, 0) > CAPITAL_COOLDOWN:
            _capital_last[key] = time.monotonic()
            fresh.append(c)
    if fresh:
        lines = [await with_typing(message, texts.capital_line(c)) for c in fresh]
        await answer(message, "\n".join(lines))
        return

    # 6. Диалог.
    if addressed or chatting:
        await answer(message, await with_typing(message, texts.reply(chat_id, name, text)))
        return
    now = time.monotonic()
    if random.random() < config.SPONTANEOUS_CHANCE and now - _spontaneous_last.get(chat_id, 0) > SPONTANEOUS_COOLDOWN:
        _spontaneous_last[chat_id] = now
        await answer(message, await texts.reply(chat_id, name, text, spontaneous=True))


BOT_COMMANDS = [
    BotCommand(command="g", description="демотиватор"),
    BotCommand(command="duel", description="дуэль демотиваторов"),
    BotCommand(command="weather", description="прогноз погоды"),
    BotCommand(command="builds", description="билды на Балаган безумия"),
    BotCommand(command="build", description="собрать билд на героя"),
    BotCommand(command="names", description="мои имена"),
    BotCommand(command="stats", description="статистика"),
    BotCommand(command="h", description="справка"),
]


async def main() -> None:
    global bot, BOT_ID, BOT_USERNAME
    if not config.BOT_TOKEN:
        raise SystemExit("Не задан BOT_TOKEN в .env")
    await db.init_db()
    bot = Bot(token=config.BOT_TOKEN)
    me = await bot.get_me()
    BOT_ID, BOT_USERNAME = me.id, me.username or ""
    scheduler.BOT_USER_ID = me.id
    await bot.set_my_commands(BOT_COMMANDS)
    if config.WEBAPP_URL:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Билды", web_app=WebAppInfo(url=config.WEBAPP_URL))
        )
    log.info("Бот @%s запущен. Время МСК: %s. Модель: %s", BOT_USERNAME, clock.now().strftime("%d.%m %H:%M:%S"),
             config.LLM_MODEL)
    tasks = scheduler.start_all(bot)
    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot)
    finally:
        for t in tasks:
            t.cancel()


if __name__ == "__main__":
    asyncio.run(main())
