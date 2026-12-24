"""Все настройки бота. Читаются из .env (см. .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _flag(name: str, default: bool) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in ("1", "true", "yes", "да")


# --- Telegram ---------------------------------------------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
# ID основной беседы. Если пусто — бот запомнит первую группу, где увидит сообщение.
MAIN_CHAT_ID = _int("MAIN_CHAT_ID", 0) or None

# Как зовут бота в чате: на эти слова он реагирует как на обращение.
BOT_NAMES = [n.strip().lower() for n in os.getenv("BOT_NAMES", "эдик,эдуард,эдуардик").split(",") if n.strip()]
BOT_DISPLAY_NAME = os.getenv("BOT_DISPLAY_NAME", "Эдуард")

# --- LLM (любой OpenAI-совместимый сервер: Ollama, OpenRouter, LM Studio...) --
LLM_ENABLED = _flag("LLM_ENABLED", True)
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "ollama")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b")
LLM_TIMEOUT_SEC = _int("LLM_TIMEOUT_SEC", 120)
LLM_TEMPERATURE = _float("LLM_TEMPERATURE", 1.0)
# Только для Ollama: считать на процессоре, а не на видеокарте (медленнее, но работает при проблемах с CUDA).
LLM_FORCE_CPU = _flag("LLM_FORCE_CPU", False)
HISTORY_LIMIT = _int("HISTORY_LIMIT", 30)

# --- Поведение ----------------------------------------------------------------
SPONTANEOUS_CHANCE = _float("SPONTANEOUS_CHANCE", 0.10)  # влезть в разговор без обращения
SELF_POST_MIN_MIN = _int("SELF_POST_MIN_MIN", 60)  # сам пишет раз в 60–90 минут
SELF_POST_MAX_MIN = _int("SELF_POST_MAX_MIN", 90)
ROAST_EVERY_MIN = _int("ROAST_EVERY_MIN", 30)  # унижает кого-то раз в 30 минут
PRAISE_EVERY = _int("PRAISE_EVERY", 100)  # хвалит раз в 100 сообщений
LUNCH_START = os.getenv("LUNCH_START", "14:00")
LUNCH_END = os.getenv("LUNCH_END", "15:00")

# --- Погода -------------------------------------------------------------------
DEFAULT_CITY = os.getenv("DEFAULT_CITY", "Санкт-Петербург")

# --- Новый год ----------------------------------------------------------------
NY_MOMENT = os.getenv("NY_MOMENT", "2027-01-01T00:00:00")  # по Москве
NY_BRED_UNTIL = os.getenv("NY_BRED_UNTIL", "2027-01-09T00:00:00")  # последний бред — 08.01 в 23:00
NY_BRED_MIN_LEN = _int("NY_BRED_MIN_LEN", 250)

# --- Мини-аппка ---------------------------------------------------------------
WEBAPP_URL = os.getenv("WEBAPP_URL", "")  # https://<логин>.github.io/<репо>/

# --- Тестовые часы --------------------------------------------------------------
# Например FAKE_NOW=2026-12-31T23:58:30 — бот будет думать, что сейчас это время,
# и время пойдёт дальше нормально. Нужно, чтобы заранее проверить новогодний отсчёт.
FAKE_NOW = os.getenv("FAKE_NOW", "")

DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "bot_data.db"))
DEMOTIVATOR_FONT = os.getenv("DEMOTIVATOR_FONT", "C:/Windows/Fonts/times.ttf")
