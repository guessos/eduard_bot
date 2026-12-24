"""Генерация всех текстов бота: сначала нейросеть, при неудаче — запасные фразы."""

from __future__ import annotations

import random
import re
from datetime import datetime

import config
import db
import llm
import persona
from countries import Country

# Нежная концовка в обычном диалоге: «Люблю тебя, пиздюк.», «Обнимаю, зайка!» и т.п.
_AFFECTION_TAIL = re.compile(
    r"(?:(?<=[.!?…)])|^)\s*[^.!?…]*\b(?:люблю\s+(?:тебя|вас)|обнимаю|целую|чмок\w*|целу[ею]м)\b[^.!?…]*[.!?…)]*\s*$",
    re.IGNORECASE,
)


_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def first_sentences(text: str, limit: int) -> str:
    """Маленькая модель любит растекаться мыслью — оставляем первые limit предложений."""
    parts = _SENTENCE_END.split(text.strip())
    return " ".join(parts[:limit])


def strip_affection(text: str) -> str:
    """Отрезает последнее предложение, если это признание в любви. Если других предложений нет — оставляет как есть."""
    cut = _AFFECTION_TAIL.sub("", text).rstrip()
    return cut if len(cut) >= 10 else text


async def reply(chat_id: int, author: str, text: str = "", spontaneous: bool = False) -> str:
    history = await db.get_history(chat_id, config.HISTORY_LIMIT)
    # Последняя реплика уже есть в истории, но модель лучше держит тему, если повторить её в задании.
    template = persona.PROMPT_SPONTANEOUS if spontaneous else persona.PROMPT_REPLY
    prompt = template.format(author=author, text=(text or "…")[:500])
    answer = await llm.ask(prompt, history, max_tokens=160)
    return first_sentences(strip_affection(answer), 3) if answer else persona.fallback_insult(author)


async def roast(chat_id: int, author: str, text: str) -> str:
    history = await db.get_history(chat_id, 10)
    prompt = persona.PROMPT_ROAST.format(author=author, text=text[:300])
    return await llm.ask(prompt, history, max_tokens=200) or persona.fallback_insult(author)


async def self_post(chat_id: int) -> str:
    history = await db.get_history(chat_id, 8)
    return await llm.ask(persona.PROMPT_SELF_POST, history) or persona.fallback_korzh()


async def praise(chat_id: int, user_id: int, name: str) -> str:
    recent = await db.get_user_messages(chat_id, user_id, 5)
    facts = "; ".join(f"«{m[:80]}»" for m in recent) or "ничего не известно"
    text = await llm.ask(persona.PROMPT_PRAISE.format(name=name, facts=facts), max_tokens=250)
    return text or persona.fallback_praise(name)


async def capital_line(country: Country) -> str:
    joke = await llm.ask(
        persona.PROMPT_CAPITAL_JOKE.format(country=country.name, capital=country.capital), max_tokens=120
    )
    if not joke or len(joke) > 300:
        joke = persona.fallback_capital_joke()
    return f"🏛 {country.name} — столица {country.capital}. {joke}"


async def lunch_snap() -> str:
    # Огрызаемся без нейросети: быстро и не грузим видеокарту, пока «обедаем».
    return persona.fallback_snap()


LUNCH_START_TEXTS = [
    "Всё, сучата, 14:00. Я на обед. Час меня не трогать, я буду жрать и слушать Коржа. Кто напишет — проклят.",
    "Обед, блять! Улетаю в столовую. До трёх часов я для вас мёртв, зайки.",
    "Пора жрать. Закрываю автосалон, закрываю рот для вас и открываю для котлет. Вернусь в 15:00.",
]
LUNCH_END_TEXTS = [
    "Я вернулся, пожрал как свинья. Можете снова меня бесить, уёбки.",
    "15:00, обед окончен. Котлета была божественная, вы — нет. Продолжаем.",
    "Вернулся с обеда. Скучали, пупсики? Я по вам — нихуя.",
]


def lunch_start() -> str:
    return random.choice(LUNCH_START_TEXTS)


def lunch_end() -> str:
    return random.choice(LUNCH_END_TEXTS)


async def ny_wishes() -> str:
    return await llm.ask(persona.PROMPT_NY_WISHES, max_tokens=500) or persona.fallback_ny_wishes()


async def ny_bred(moment: datetime) -> str:
    """Новогодний бред длиной не меньше NY_BRED_MIN_LEN символов."""
    min_len = config.NY_BRED_MIN_LEN
    prompt = persona.PROMPT_NY_BRED.format(
        time=moment.strftime("%H:%M"), date=moment.strftime("%d.%m.%Y"), topic=random.choice(persona.NY_BRED_TOPICS)
    )
    text = await llm.ask_min_length(prompt, min_len)
    if not text:
        return persona.fallback_ny_bred(min_len)
    if len(text) < min_len:
        # Модель не дотянула до нужной длины — добиваем запасным бредом.
        text = text + " " + persona.fallback_ny_bred(min_len - len(text))
    return text
