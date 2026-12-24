"""«Прогноз» погоды. По заказу — строго на вчера или на неделю назад.

Данные: Open-Meteo (бесплатно, без ключа). Город ищется через их геокодер;
русские падежи («в Казани», «в Москве») пробуем привести к именительному.
"""

from __future__ import annotations

import random
import re
from datetime import date, timedelta

import aiohttp

import clock
import config

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

ALIASES = {
    "питер": "Санкт-Петербург",
    "питере": "Санкт-Петербург",
    "питера": "Санкт-Петербург",
    "спб": "Санкт-Петербург",
    "мск": "Москва",
    "нск": "Новосибирск",
    "екб": "Екатеринбург",
    "ебург": "Екатеринбург",
    "екате": "Екатеринбург",
    "нижнем новгороде": "Нижний Новгород",
    "нижний": "Нижний Новгород",
    "ростове": "Ростов-на-Дону",
    "ростов": "Ростов-на-Дону",
    "санкт-петербурге": "Санкт-Петербург",
}

# Свободная фраза: «какая погода в Казани», «погода Москва», «че там по погоде в питере»
_FREE_RE = re.compile(r"погод[аеуы]\s*(?:(?:в|во|на|по|для)\s+)?(?P<city>[A-Za-zА-Яа-яЁё\- ]{2,40})?", re.IGNORECASE)

WMO = {
    0: "ясно ☀️",
    1: "почти ясно 🌤",
    2: "переменная облачность ⛅",
    3: "пасмурно ☁️",
    45: "туман 🌫",
    48: "изморозь и туман 🌫",
    51: "морось",
    53: "морось",
    55: "сильная морось",
    56: "ледяная морось",
    57: "ледяная морось",
    61: "небольшой дождь 🌦",
    63: "дождь 🌧",
    65: "ливень 🌧",
    66: "ледяной дождь",
    67: "ледяной дождь",
    71: "небольшой снег 🌨",
    73: "снег 🌨",
    75: "сильный снег ❄️",
    77: "снежная крупа",
    80: "ливневый дождь",
    81: "ливни",
    82: "жёсткие ливни",
    85: "снегопад",
    86: "сильный снегопад",
    95: "гроза ⛈",
    96: "гроза с градом",
    99: "гроза с крупным градом",
}

_DATE_PHRASES = [
    "Свежайший прогноз на {date} ({ago}), пользуйся:",
    "Внимание, точнейший прогноз погоды на {date} ({ago}):",
    "Синоптики не ошиблись ни разу: прогноз на {date} ({ago}).",
    "Держи прогноз на {date} ({ago}), гарантия 100%:",
]
_STOP_WORDS = {"сегодня", "завтра", "сейчас", "будет", "какая", "там", "как", "у", "нас", "вообще", "бля", "блять"}


def extract_city_from_text(text: str) -> str | None:
    """Если в сообщении спрашивают погоду — вернуть город ('' = город не указан). Иначе None."""
    m = _FREE_RE.search(text or "")
    if not m:
        return None
    city = (m.group("city") or "").strip()
    words = [w for w in city.split() if w.lower() not in _STOP_WORDS]
    return " ".join(words[:3])


def _candidates(city: str) -> list[str]:
    """Варианты написания города: как есть и попытки вернуть именительный падеж."""
    raw = city.strip().strip("?!.,")
    low = raw.lower()
    if low in ALIASES:
        return [ALIASES[low]]
    out = [raw]
    if len(low) > 4:
        if low.endswith("е"):
            out += [raw[:-1] + "а", raw[:-1], raw[:-1] + "ь", raw[:-1] + "я"]
        elif low.endswith("и"):
            out += [raw[:-1] + "ь", raw[:-1] + "я", raw[:-1] + "а"]
        elif low.endswith(("у", "ю")):
            out += [raw[:-1] + "а", raw[:-1] + "я"]
        elif low.endswith(("а", "я")):
            out += [raw[:-1], raw[:-1] + "ь"]
    return out


async def _geocode(session: aiohttp.ClientSession, city: str) -> dict | None:
    """Сначала ищем точное совпадение названия (геокодер ищет по префиксу,
    и «Москве» иначе превращается в «Москверо»), потом — что нашлось."""
    fallback = None
    for name in _candidates(city):
        params = {"name": name, "count": 10, "language": "ru", "format": "json"}
        async with session.get(GEO_URL, params=params) as r:
            data = await r.json(content_type=None)
        results = data.get("results") or []
        results.sort(key=lambda x: x.get("population") or 0, reverse=True)
        exact = [x for x in results if (x.get("name") or "").lower().replace("ё", "е") == name.lower().replace("ё", "е")]
        if exact:
            return exact[0]
        if results and fallback is None:
            fallback = results[0]
    return fallback


async def get_weather_text(city: str | None) -> str:
    city = (city or "").strip() or config.DEFAULT_CITY
    today = clock.now().date()
    days_ago = random.choice([1, 7])
    target: date = today - timedelta(days=days_ago)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            place = await _geocode(session, city)
            if not place:
                return f"Город «{city}» не нашёл. Ты его сам придумал, долбоёб?"
            params = {
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
                "timezone": "Europe/Moscow",
                "past_days": 7,
                "forecast_days": 1,
            }
            async with session.get(FORECAST_URL, params=params) as r:
                data = await r.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return "Погодный сервис сдох. Выгляни в окно, ленивая жопа."

    daily = data.get("daily") or {}
    days = daily.get("time") or []
    iso = target.isoformat()
    if iso not in days:
        return "Синоптики проебали данные за этот день. Бывает."
    i = days.index(iso)
    code = (daily.get("weather_code") or [None] * len(days))[i]
    t_max = daily["temperature_2m_max"][i]
    t_min = daily["temperature_2m_min"][i]
    rain = daily.get("precipitation_sum", [0] * len(days))[i] or 0
    wind = daily.get("wind_speed_10m_max", [0] * len(days))[i] or 0

    place_name = place.get("name", city)
    if place.get("country") and place.get("country") != "Россия":
        place_name += f", {place['country']}"
    ago = "вчера" if days_ago == 1 else "неделю назад"
    header = random.choice(_DATE_PHRASES).format(date=target.strftime("%d.%m.%Y"), ago=ago)
    return (
        f"{header}\n"
        f"📍 {place_name}\n"
        f"🌡 от {t_min:+.0f}° до {t_max:+.0f}°, {WMO.get(code, 'хуй пойми что')}\n"
        f"💧 осадки: {rain:.1f} мм · 💨 ветер до {wind / 3.6:.0f} м/с"
    )
