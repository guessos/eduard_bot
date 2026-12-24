"""Обновляет docs/items.json: справочник предметов из билдов для подсказок в мини-аппке.

Данные берутся из бесплатного справочника OpenDota (/api/constants/items). В файл попадают
только предметы, которые упомянуты в docs/builds.json, чтобы аппка грузилась быстро.

Запуск (из папки бота):  .venv\\Scripts\\python tools\\update_items.py
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILDS = ROOT / "docs" / "builds.json"
OUT = ROOT / "docs" / "items.json"
URL = "https://api.opendota.com/api/constants/items"


def _clean(text: str) -> str:
    return " ".join(str(text or "").replace("\\n", "\n").split())


def main() -> int:
    builds = json.loads(BUILDS.read_text(encoding="utf-8"))
    wanted = {i["name"] for h in builds["heroes"] for i in h.get("items", []) if i.get("name")}
    req = urllib.request.Request(URL, headers={"User-Agent": "balagan-builds-app"})
    with urllib.request.urlopen(req, timeout=60) as r:
        all_items = json.load(r)

    def dname(key: str) -> str:
        return (all_items.get(key) or {}).get("dname") or key

    result = {}
    for key in sorted(wanted):
        it = all_items.get(key)
        if not it:
            print(f"нет в OpenDota: {key}")
            continue
        attrib = []
        for a in it.get("attrib") or []:
            disp = a.get("display")
            val = a.get("value")
            if disp and val is not None:
                attrib.append(_clean(disp.replace("{value}", str(val))))
        abilities = [
            {"type": a.get("type", ""), "title": _clean(a.get("title")), "text": _clean(a.get("description"))}
            for a in it.get("abilities") or []
        ]
        result[key] = {
            "name": it.get("dname") or key,
            "cost": it.get("cost"),
            "components": [dname(c) for c in it.get("components") or [] if c],
            "attrib": attrib,
            "abilities": abilities,
        }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Записано предметов: {len(result)} из {len(wanted)} → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
