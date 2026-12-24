"""Имена, на которые откликается бот: из .env плюс добавленные в чате («эдик, теперь откликайся на джарвис»)."""

from __future__ import annotations

import json
import re

import config
import db

_KV_KEY = "bot_aliases"
MAX_ALIASES = 30

_NAME = r"[«\"'“]?([а-яёa-z][а-яёa-z0-9_-]{1,19})[»\"'”]?"
_ADD_RE = re.compile(
    r"(?:откликайся|отзывайся)\s+(?:теперь\s+|ещё\s+|еще\s+|также\s+|и\s+)*на\s+(?:имя\s+)?" + _NAME,
    re.IGNORECASE,
)
# Только «тебя зовут X»: «ты теперь X» слишком часто оказывается оскорблением, а не именем.
_ADD_RE2 = re.compile(r"тебя\s+(?:теперь\s+|ещё\s+|еще\s+|также\s+)*зовут\s+" + _NAME, re.IGNORECASE)
_DEL_RE = re.compile(
    r"(?:не\s+откликайся|не\s+отзывайся|больше\s+не\s+(?:откликайся|отзывайся)|забудь\s+(?:имя\s+)?)\s*(?:на\s+)?(?:имя\s+)?"
    + _NAME,
    re.IGNORECASE,
)
_STOP_WORDS = {"меня", "него", "нее", "неё", "них", "это", "все", "всё", "всех", "всем", "тебя", "себя", "мне", "нас"}


async def custom_aliases() -> list[str]:
    raw = await db.kv_get(_KV_KEY, "[]")
    try:
        return [a for a in json.loads(raw) if isinstance(a, str)]
    except ValueError:
        return []


async def all_names() -> list[str]:
    return list(dict.fromkeys(config.BOT_NAMES + await custom_aliases()))


def _word_matches(word: str, name: str) -> bool:
    """«джарвис» откликается и на «джарвиса», «джарвису»; короткие имена — только точно."""
    if word == name:
        return True
    return len(name) >= 4 and word.startswith(name) and len(word) - len(name) <= 2


async def mentioned(text: str) -> bool:
    words = re.findall(r"[а-яёa-z0-9]+", text.lower())
    names = await all_names()
    return any(_word_matches(w, n) for w in words for n in names)


async def handle_command(text: str) -> str | None:
    """Если в сообщении просьба добавить/убрать имя — выполняет и возвращает ответ, иначе None."""
    m = _DEL_RE.search(text)
    if m:
        name = m.group(1).lower()
        aliases = await custom_aliases()
        if name in config.BOT_NAMES:
            return f"«{name}» — моё родное имя, его хуй отнимешь."
        if name not in aliases:
            return f"Я и так не откликаюсь на «{name}», долбоёб."
        aliases.remove(name)
        await db.kv_set(_KV_KEY, json.dumps(aliases, ensure_ascii=False))
        return f"Всё, «{name}» больше не я. Ищите себе другого раба."
    m = _ADD_RE.search(text) or _ADD_RE2.search(text)
    if not m:
        return None
    name = m.group(1).lower()
    if name in _STOP_WORDS:
        return None
    if name in await all_names():
        return f"Я и так откликаюсь на «{name}», глухой ты хуй."
    aliases = await custom_aliases()
    if len(aliases) >= MAX_ALIASES:
        return "У меня уже дохуя имён, я вам не Даздраперма. Сначала скажи, на какое больше не откликаться."
    aliases.append(name)
    await db.kv_set(_KV_KEY, json.dumps(aliases, ensure_ascii=False))
    return f"Ладно, теперь я ещё и «{name}». Зовите, суки, прилечу."


async def names_text() -> str:
    custom = await custom_aliases()
    base = ", ".join(config.BOT_NAMES)
    extra = ", ".join(custom) if custom else "пока нет"
    return f"Откликаюсь на: {base}.\nКлички от вас: {extra}."
