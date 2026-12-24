"""Генерирует едкий комментарий Эдика к каждому герою и кладёт его в docs/builds.json (поле "edik").

Нужна работающая нейросеть из .env (по умолчанию локальная Ollama).
Уже написанные нормальные комментарии не трогает (бракованные — с иероглифами, слишком длинные — переписывает); чтобы переписать все, запусти с флагом --all.

Запуск (из папки бота):  .venv\\Scripts\\python tools\\gen_edik_comments.py
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import llm  # noqa: E402
import texts  # noqa: E402

BUILDS = Path(__file__).resolve().parent.parent / "docs" / "builds.json"


def looks_ok(text: str | None) -> bool:
    """Отсекает брак: иероглифы, слишком длинное, много латиницы посреди русского."""
    if not text or len(text) > 200 or len(text) < 25:
        return False
    if re.search(r"[\u3000-\u9fff\uac00-\ud7af]", text):
        return False
    latin_words = re.findall(r"[A-Za-z]{3,}", text)
    return len(latin_words) <= 2


async def main(rewrite_all: bool) -> None:
    data = json.loads(BUILDS.read_text(encoding="utf-8"))
    for hero in data["heroes"]:
        if looks_ok(hero.get("edik")) and not rewrite_all:
            continue
        name = hero.get("ru") or hero["en"]
        prompt = (
            f"Напиши ОДНУ короткую едкую фразу (до 140 символов) про героя {name} ({hero['en']}) из Dota 2 "
            f"для мини-аппки с билдами на «Балаган безумия». Герой в тир-листе режима на уровне {hero.get('tier')}. "
            "Стёб в твоём стиле: мат, сравнение с чем-то из твоей жизни (автосалон, героин, Корж, полёты). "
            "Без кавычек, без обращения к кому-то, без эмодзи."
        )
        text = None
        for _ in range(3):
            text = await llm.ask(prompt, max_tokens=90)
            if text:
                text = texts.first_sentences(text, 2).strip()
                if looks_ok(text):
                    break
        if looks_ok(text):
            hero["edik"] = text
            print(f"{name}: {text}", flush=True)
            BUILDS.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        else:
            print(f"{name}: не получилось", flush=True)


if __name__ == "__main__":
    asyncio.run(main("--all" in sys.argv))
