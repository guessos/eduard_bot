"""Прогон новогоднего сценария без Telegram: выводит в консоль, что и когда бот отправил бы.

Запуск из корня проекта:
    python tools/simulate_new_year.py            # отсчёт (≈70 секунд) + 2 часовых бреда в ускоренном виде

Часы ставятся на 31.12.2026 23:58:55 МСК и идут с нормальной скоростью.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import clock  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import scheduler  # noqa: E402
import texts  # noqa: E402


class FakeMessage:
    def __init__(self, message_id: int):
        self.message_id = message_id


class FakeBot:
    def __init__(self):
        self.n = 0

    def _stamp(self) -> str:
        return clock.now().strftime("%H:%M:%S.%f")[:-3]

    async def send_message(self, chat_id, text, **kwargs):
        self.n += 1
        print(f"[{self._stamp()}] SEND #{self.n}: {text!r}")
        return FakeMessage(self.n)

    async def edit_message_text(self, text, chat_id=None, message_id=None, **kwargs):
        print(f"[{self._stamp()}] EDIT #{message_id}: {text.splitlines()[-1]!r}")


async def main() -> None:
    await db.init_db()
    ny = clock.parse_msk(config.NY_MOMENT)
    clock.set_fake_now(ny - timedelta(seconds=65))
    bot = FakeBot()
    print("=== Отсчёт ===")
    await scheduler.run_countdown(bot, chat=1, ny=ny)
    print("\n=== Часовой бред (генерация без ожидания) ===")
    for h in (1, 2):
        text = await texts.ny_bred(ny + timedelta(hours=h))
        print(f"[{h:02d}:00] ({len(text)} символов) {text}\n")
        assert len(text) >= config.NY_BRED_MIN_LEN


if __name__ == "__main__":
    asyncio.run(main())
