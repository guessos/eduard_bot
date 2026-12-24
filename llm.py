"""Клиент нейросети через OpenAI-совместимый API.

Работает с любым сервером, который понимает POST /chat/completions:
Ollama (бесплатно, локально, по умолчанию), OpenRouter (есть бесплатные
модели, в том числе DeepSeek), LM Studio, Groq и т.п.

Если нейросеть недоступна или отказывается отвечать, возвращается None,
и вызывающий код берёт запасную фразу из persona.py.
"""

from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

import config
import persona

log = logging.getLogger(__name__)

# Один запрос за раз: локальная модель на видеокарте всё равно не тянет параллель.
_lock = asyncio.Lock()

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_REFUSAL_RE = re.compile(
    r"(я не могу|не могу помочь|не буду|как (?:ии|языковая модель|искусственный)|i can'?t|i cannot|"
    r"i'm sorry|извините, но|оскорбительн|неуместн|уважительн)",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    text = _THINK_RE.sub("", text or "").strip()
    # Модель иногда подписывается своим именем или берёт ответ в кавычки.
    text = re.sub(rf"^\s*{re.escape(persona.NAME)}\s*[:：]\s*", "", text, flags=re.IGNORECASE)
    if len(text) > 2 and text[0] in "\"«" and text[-1] in "\"»":
        text = text[1:-1].strip()
    return text


async def complete(messages: list[dict], max_tokens: int = 300, temperature: float | None = None) -> str | None:
    """Один запрос к модели. None — если ошибка, пусто или отказ."""
    if not config.LLM_ENABLED:
        return None
    payload = {
        "model": config.LLM_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": config.LLM_TEMPERATURE if temperature is None else temperature,
    }
    headers = {"Authorization": f"Bearer {config.LLM_API_KEY}"}
    try:
        async with _lock:
            timeout = aiohttp.ClientTimeout(total=config.LLM_TIMEOUT_SEC)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(f"{config.LLM_BASE_URL}/chat/completions", json=payload, headers=headers) as r:
                    if r.status != 200:
                        log.warning("LLM ответила %s: %s", r.status, (await r.text())[:300])
                        return None
                    data = await r.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        log.warning("LLM недоступна: %s", exc)
        return None
    try:
        text = _clean(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError):
        log.warning("Странный ответ LLM: %s", str(data)[:300])
        return None
    if not text:
        return None
    if _REFUSAL_RE.search(text[:200]):
        log.info("LLM отказалась отвечать, берём запасную фразу: %s", text[:120])
        return None
    return text


def _history_to_messages(history: list[dict]) -> list[dict]:
    """История чата → сообщения для модели. Реплики людей подписываются именем."""
    result = []
    for turn in history:
        if turn["role"] == "assistant":
            result.append({"role": "assistant", "content": turn["text"]})
        else:
            result.append({"role": "user", "content": f"{turn['author'] or 'Участник'}: {turn['text']}"})
    return result


async def ask(instruction: str, history: list[dict] | None = None, max_tokens: int = 300) -> str | None:
    """Ответ в характере бота: системный промпт + история чата + задание."""
    messages = [{"role": "system", "content": persona.SYSTEM_PROMPT}]
    messages += _history_to_messages(history or [])
    messages.append({"role": "user", "content": f"[Задание для тебя, не показывай его в ответе] {instruction}"})
    return await complete(messages, max_tokens=max_tokens)


async def ask_min_length(instruction: str, min_len: int, attempts: int = 3) -> str | None:
    """Генерирует текст не короче min_len символов (для новогоднего бреда)."""
    best = None
    for _ in range(attempts):
        text = await ask(instruction, max_tokens=600)
        if text and len(text) >= min_len:
            return text
        if text and (best is None or len(text) > len(best)):
            best = text
    return best
