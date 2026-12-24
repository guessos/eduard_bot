"""Всё, что бот делает сам по расписанию (время — московское):

* обед с 14:00 до 15:00 каждый день;
* сам пишет в чат раз в 60–90 минут;
* раз в 30 минут унижает кого-то реплаем на его сообщение;
* 31.12 в 23:59:00 — отсчёт до Нового года, в 00:00 — поздравление;
* с 01:00 01.01 до конца 08.01 — каждый час новогодний бред.
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, time, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import ReplyParameters

import clock
import config
import db
import persona
import texts

log = logging.getLogger(__name__)

# Сюда bot.py кладёт id самого бота, чтобы не прожаривать самого себя.
BOT_USER_ID: int | None = None


def _hm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


LUNCH_START = _hm(config.LUNCH_START)
LUNCH_END = _hm(config.LUNCH_END)


def is_lunch(now: datetime | None = None) -> bool:
    t = (now or clock.now()).time()
    return LUNCH_START <= t < LUNCH_END


async def get_main_chat() -> int | None:
    if config.MAIN_CHAT_ID:
        return config.MAIN_CHAT_ID
    value = await db.kv_get("main_chat_id")
    return int(value) if value else None


async def send(bot: Bot, chat_id: int, text: str, reply_to: int | None = None) -> int | None:
    """Отправляет сообщение, пишет его в историю диалога, возвращает message_id."""
    params = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True) if reply_to else None
    for _ in range(3):
        try:
            msg = await bot.send_message(chat_id, text[:4096], reply_parameters=params)
            await db.save_turn(chat_id, "assistant", text)
            return msg.message_id
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 0.5)
        except Exception:
            log.exception("Не удалось отправить сообщение в %s", chat_id)
            return None
    return None


# --- Обед ------------------------------------------------------------------------


def _next_at(t: time) -> datetime:
    now = clock.now()
    moment = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    return moment if moment > now else moment + timedelta(days=1)


async def lunch_loop(bot: Bot) -> None:
    while True:
        if not is_lunch():
            await clock.sleep_until(_next_at(LUNCH_START))
        today = clock.now().date().isoformat()
        chat = await get_main_chat()
        if chat and await db.kv_get("lunch_announced") != today:
            await db.kv_set("lunch_announced", today)
            await send(bot, chat, texts.lunch_start())
        await clock.sleep_until(_next_at(LUNCH_END))
        chat = await get_main_chat()
        if chat:
            await send(bot, chat, texts.lunch_end())
        await asyncio.sleep(5)


# --- Сам пишет в чат ------------------------------------------------------------


async def self_post_loop(bot: Bot) -> None:
    while True:
        await asyncio.sleep(random.uniform(config.SELF_POST_MIN_MIN, config.SELF_POST_MAX_MIN) * 60)
        chat = await get_main_chat()
        if not chat or is_lunch():
            continue
        try:
            await send(bot, chat, await texts.self_post(chat))
        except Exception:
            log.exception("Ошибка самостоятельного поста")


# --- Прожарка раз в 30 минут ------------------------------------------------------


async def roast_loop(bot: Bot) -> None:
    while True:
        await asyncio.sleep(config.ROAST_EVERY_MIN * 60)
        chat = await get_main_chat()
        if not chat or is_lunch():
            continue
        target = await db.get_recent_message_for_roast(chat, config.ROAST_EVERY_MIN, BOT_USER_ID)
        if not target:
            continue  # в чате было тихо — некого унижать реплаем
        try:
            text = await texts.roast(chat, target["author"] or "чмо", target["text"])
            await send(bot, chat, text, reply_to=target["message_id"])
        except Exception:
            log.exception("Ошибка прожарки")


# --- Новый год --------------------------------------------------------------------

COUNTDOWN_HEADER = "🎄 ДО НОВОГО 2027 ГОДА ОСТАЛОСЬ:"
EDIT_UNTIL_SEC = 10  # до 10 секунд редактируем одно сообщение, последние 10 — отдельными


async def run_countdown(bot: Bot, chat: int, ny: datetime) -> None:
    """С 23:59:00 одно сообщение редактируется каждую секунду, последние 10 секунд
    летят отдельными сообщениями, в 00:00:00 — поздравление."""
    start = ny - timedelta(seconds=60)
    # Поздравление генерируем заранее: нейросеть может думать долго.
    wishes_task = asyncio.create_task(texts.ny_wishes())

    await clock.sleep_until(start)
    left = max(1, round((ny - clock.now()).total_seconds()))
    msg_id = None
    if left > EDIT_UNTIL_SEC:
        msg = await bot.send_message(chat, f"{COUNTDOWN_HEADER}\n\n⏱ {left} сек")
        msg_id = msg.message_id
    for sec in range(left - 1, 0, -1):
        await clock.sleep_until(ny - timedelta(seconds=sec))
        if sec > EDIT_UNTIL_SEC and msg_id:
            try:
                await bot.edit_message_text(f"{COUNTDOWN_HEADER}\n\n⏱ {sec} сек", chat_id=chat, message_id=msg_id)
            except TelegramRetryAfter:
                pass  # телега попросила притормозить — пропускаем эту секунду
            except TelegramBadRequest:
                pass
        elif sec <= EDIT_UNTIL_SEC:
            try:
                await bot.send_message(chat, f"{'🔥' * (11 - sec)} {sec}")
            except TelegramRetryAfter:
                pass
    await clock.sleep_until(ny)
    await bot.send_message(chat, "🎆🎆🎆 С НОВЫМ 2027 ГОДОМ, СУКИ! 🎆🎆🎆")
    try:
        wishes = await asyncio.wait_for(wishes_task, timeout=90)
    except Exception:
        wishes = persona.fallback_ny_wishes()
    await send(bot, chat, wishes)


async def new_year_loop(bot: Bot) -> None:
    ny = clock.parse_msk(config.NY_MOMENT)
    until = clock.parse_msk(config.NY_BRED_UNTIL)

    if clock.now() < ny and await db.kv_get("ny_countdown_done") != ny.isoformat():
        await clock.sleep_until(ny - timedelta(minutes=3))
        chat = await get_main_chat()
        if chat:
            log.info("Новогодний отсчёт: запуск в чате %s", chat)
            await run_countdown(bot, chat, ny)
            await db.kv_set("ny_countdown_done", ny.isoformat())
        else:
            log.warning("Новогодний отсчёт пропущен: бот не знает id беседы")

    # Каждый час новогодний бред.
    hour = ny + timedelta(hours=1)
    while hour < until:
        if clock.now() > hour + timedelta(minutes=5):
            hour += timedelta(hours=1)
            continue
        await clock.sleep_until(hour - timedelta(minutes=3))
        text_task = asyncio.create_task(texts.ny_bred(hour))
        await clock.sleep_until(hour)
        chat = await get_main_chat()
        try:
            text = await asyncio.wait_for(text_task, timeout=150)
        except Exception:
            text = persona.fallback_ny_bred(config.NY_BRED_MIN_LEN)
        if chat:
            await send(bot, chat, text)
        hour += timedelta(hours=1)


def start_all(bot: Bot) -> list[asyncio.Task]:
    loops = [lunch_loop, self_post_loop, roast_loop, new_year_loop]
    return [asyncio.create_task(_guard(loop, bot), name=loop.__name__) for loop in loops]


async def _guard(loop, bot: Bot) -> None:
    """Если цикл упал — логируем и перезапускаем через минуту."""
    while True:
        try:
            await loop(bot)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Цикл %s упал, перезапуск через 60 с", loop.__name__)
            await asyncio.sleep(60)
