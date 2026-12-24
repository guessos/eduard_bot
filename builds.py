"""Билды на «Балаган безумия» для бота: те же данные, что в мини-аппке (docs/builds.json)."""

from __future__ import annotations

import json
import re
from pathlib import Path

BUILDS_PATH = Path(__file__).with_name("docs") / "builds.json"

# Как герои называются в чате, кроме официальных имён из builds.json.
_EXTRA_ALIASES = {
    "legion_commander": ["лк", "легионка", "легион", "lc"],
    "snapfire": ["снеп", "снэп", "бабка", "снепфаер", "снэпфаир"],
    "windrunner": ["винда", "вр", "виндраннер", "виндрейнджер", "wr"],
    "troll_warlord": ["тролль", "троль", "тролль варлорд"],
    "gyrocopter": ["гиро", "гирокоптер", "гиркоптер"],
    "kunkka": ["кунка", "адмирал"],
    "ursa": ["урса", "медведь"],
    "marci": ["марси"],
    "kez": ["кез"],
    "oracle": ["оракл", "оракул"],
}

_BUILD_WORDS = re.compile(r"билд|сборк|собер|собрать|собира|что брать|как играть|шмот", re.IGNORECASE)

_cache: tuple[float, dict] | None = None


def load() -> dict:
    """Читает builds.json; перечитывает, если файл обновили."""
    global _cache
    mtime = BUILDS_PATH.stat().st_mtime
    if _cache is None or _cache[0] != mtime:
        _cache = (mtime, json.loads(BUILDS_PATH.read_text(encoding="utf-8")))
    return _cache[1]


def wants_build(text: str) -> bool:
    return bool(_BUILD_WORDS.search(text))


def _keys(hero: dict) -> list[str]:
    keys = [hero.get("ru", ""), hero.get("en", ""), hero.get("name", "").replace("_", " ")]
    keys += _EXTRA_ALIASES.get(hero.get("name", ""), [])
    return [k.lower() for k in keys if k]


def find_hero(text: str) -> dict | None:
    """Ищет героя в тексте: по русскому/английскому имени, сленгу и падежам («на Снэпфаера»)."""
    low = text.lower().replace("ё", "е")
    words = re.findall(r"[а-яa-z0-9]+", low)
    best: tuple[tuple[int, int], dict] | None = None
    for hero in load()["heroes"]:
        for key in _keys(hero):
            key = key.replace("ё", "е")
            score = _match(key, low, words)
            if score and (best is None or (score, len(key)) > best[0]):
                best = ((score, len(key)), hero)
    return best[1] if best else None


_VOWELS = "аяоеыиуюьй"


def _match(key: str, low: str, words: list[str]) -> int:
    """0 — нет; 3 — слово совпало; 2 — слово = имя + окончание; 1 — совпала основа (урса → урсу)."""
    if " " in key or "-" in key:
        return 3 if key in low else 0
    score = 0
    stem = key[:-1] if len(key) >= 4 and key[-1] in _VOWELS else None
    for w in words:
        if w == key:
            return 3
        if len(key) >= 4 and w.startswith(key) and len(w) - len(key) <= 2:
            score = max(score, 2)
        elif stem and w.startswith(stem) and len(w) - len(stem) <= 3:
            score = max(score, 1)
    return score


_EXPERIMENT_RE = re.compile(r"эксперимент\w*|угарн\w*|рофл\w*|прикольн\w* билд|забавн\w* билд|ебанут\w* билд", re.IGNORECASE)
_HELP_RE = re.compile(r"наролил\w*|нароллил\w*|выпал\w*|выпало|предложил\w*|дали на выбор|на выбор|что брать из", re.IGNORECASE)


def wants_experiment(text: str) -> bool:
    return bool(_EXPERIMENT_RE.search(text))


def wants_run_help(text: str) -> bool:
    """«эдик, помоги: наролилось Марси, Tempest Wraps и Springstep Boots» — совет по факту забега."""
    return bool(_HELP_RE.search(text))


def item_pool() -> list[str]:
    """Все предметы и реликвии, которые встречаются в билдах, — сырьё для экспериментов."""
    seen: dict[str, None] = {}
    for h in load()["heroes"]:
        for i in h.get("items", []):
            name = i.get("en") or i.get("name")
            if name:
                seen.setdefault(name, None)
    return list(seen)


def has_full_build(hero: dict) -> bool:
    return bool(hero.get("items"))


def tier_list() -> str:
    by_tier: dict[str, list[str]] = {}
    for h in load()["heroes"]:
        by_tier.setdefault(h.get("tier", "?"), []).append(h.get("ru") or h.get("en"))
    return "\n".join(f"{t}: {', '.join(names)}" for t, names in sorted(by_tier.items(), key=lambda x: "SABCD?".find(x[0])))


def format_build(hero: dict) -> str:
    """Готовый билд из гайда — текстом для чата."""
    lines = [f"🎪 Билд на {hero.get('ru') or hero['en']} ({hero['en']}), тир {hero.get('tier', '?')}"]
    if hero.get("souvenirs"):
        sv = "; ".join(f"{s['en']}" + (f" — {s['note']}" if s.get("note") else "") for s in hero["souvenirs"])
        lines.append(f"🎁 Сувенир: {sv}")
    if hero.get("items"):
        lines.append("🗡 Предметы: " + ", ".join(i["en"] for i in hero["items"]))
    if hero.get("augments"):
        lines.append("✨ Примочки:\n" + "\n".join(f"  • {a}" for a in hero["augments"][:6]))
    if hero.get("upgrades"):
        lines.append("📈 Улучшения: " + ", ".join(hero["upgrades"]))
    if hero.get("tip"):
        lines.append(f"💡 {hero['tip']}")
    if hero.get("analysis"):
        lines.append("🧠 Часть билда собрана по анализу механик, готового гайда на героя пока нет.")
    return "\n".join(lines)


def hero_facts(hero: dict) -> str:
    """Всё, что известно о герое, — для нейросети, которая сама собирает билд."""
    data = load()
    parts = [f"Герой: {hero.get('ru')} ({hero['en']}), тир {hero.get('tier')}."]
    if hero.get("souvenirs_rated"):
        parts.append("Сувениры героя с рейтингом: " + "; ".join(f"{s['en']} — {s['rating']}" for s in hero["souvenirs_rated"]))
    if hero.get("tip"):
        parts.append(f"Совет из гайда: {hero['tip']}")
    parts.append("Общие советы по режиму: " + " ".join(data.get("tips", [])[:6]))
    return "\n".join(parts)
