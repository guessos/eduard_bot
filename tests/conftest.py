import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LLM_ENABLED", "0")  # тесты не ходят в нейросеть
os.environ.setdefault("BOT_TOKEN", "123:TEST")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
async def fresh_db(tmp_path, monkeypatch):
    import db

    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    await db.init_db()
    yield
