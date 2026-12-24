"""Время по Москве. Всё расписание бота живёт только по этим часам.

Если в .env задан FAKE_NOW, часы стартуют с этого момента и идут дальше
с обычной скоростью — так можно прогнать новогодний сценарий заранее.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config

MSK = ZoneInfo("Europe/Moscow")

_offset = timedelta(0)


def set_fake_now(value: str | datetime | None) -> None:
    """Сдвигает часы так, чтобы «сейчас» было равно value (по Москве)."""
    global _offset
    if not value:
        _offset = timedelta(0)
        return
    target = datetime.fromisoformat(value) if isinstance(value, str) else value
    if target.tzinfo is None:
        target = target.replace(tzinfo=MSK)
    _offset = target - datetime.now(MSK)


def now() -> datetime:
    return datetime.now(MSK) + _offset


def parse_msk(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=MSK)


async def sleep_until(moment: datetime) -> None:
    """Спит до момента moment. Дробит сон, чтобы не уплывать по времени."""
    while True:
        left = (moment - now()).total_seconds()
        if left <= 0:
            return
        await asyncio.sleep(min(left, 30) if left > 1 else left)


set_fake_now(config.FAKE_NOW)
