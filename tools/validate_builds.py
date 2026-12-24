"""Проверяет docs/builds.json и docs/items.json: что файлы читаются и у данных правильная структура.

Запускается автоматически на GitHub при каждой заливке (.github/workflows/validate.yml),
можно и вручную:  .venv\\Scripts\\python tools\\validate_builds.py
Код выхода 1 — есть ошибки (их список печатается).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIERS = {"S", "A", "B", "C", "D"}
LIST_FIELDS = ("souvenirs", "souvenirs_rated", "items", "augments", "upgrades", "sources")


def check() -> list[str]:
    errors: list[str] = []
    try:
        data = json.loads((ROOT / "docs" / "builds.json").read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"builds.json не читается как JSON: {exc}"]

    if not isinstance(data.get("heroes"), list) or not data["heroes"]:
        return ["builds.json: нет списка heroes"]
    for key in ("updated",):
        if not isinstance(data.get(key), str):
            errors.append(f"builds.json: нет поля {key}")
    for i, c in enumerate(data.get("changelog", [])):
        if not (isinstance(c, dict) and c.get("date") and c.get("text")):
            errors.append(f"changelog[{i}]: нужны date и text")

    seen = set()
    for i, h in enumerate(data["heroes"]):
        where = f"heroes[{i}] ({h.get('name', '?') if isinstance(h, dict) else '?'})"
        if not isinstance(h, dict):
            errors.append(f"{where}: должен быть объектом")
            continue
        if not h.get("name"):
            errors.append(f"{where}: нет name")
        elif h["name"] in seen:
            errors.append(f"{where}: герой повторяется")
        seen.add(h.get("name"))
        if h.get("tier") not in TIERS:
            errors.append(f"{where}: tier должен быть одним из {sorted(TIERS)}")
        if not (h.get("ru") or h.get("en")):
            errors.append(f"{where}: нужно ru или en")
        for field in LIST_FIELDS:
            if field in h and not isinstance(h[field], list):
                errors.append(f"{where}: {field} должен быть списком")
        for j, it in enumerate(h.get("items", [])):
            if not (isinstance(it, dict) and (it.get("name") or it.get("en"))):
                errors.append(f"{where}: items[{j}] нужен name или en")
        for j, s in enumerate(h.get("sources", [])):
            if isinstance(s, dict) and not s.get("url") and "анализ" not in str(s.get("what", "")):
                errors.append(f"{where}: sources[{j}] без url")

    items_path = ROOT / "docs" / "items.json"
    if items_path.exists():
        try:
            json.loads(items_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            errors.append(f"items.json не читается как JSON: {exc}")
    return errors


if __name__ == "__main__":
    problems = check()
    if problems:
        print("Ошибки в данных мини-аппки:")
        for p in problems:
            print(" -", p)
        sys.exit(1)
    print("builds.json и items.json в порядке.")
