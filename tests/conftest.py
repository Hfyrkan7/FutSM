"""Test ortamı için güvenli ve izole SQLite yapılandırması."""

import os
import tempfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_DB_PATH = (
    PROJECT_ROOT / "database" / "football_engine.db"
).resolve()

# Bu değişkenler src.db_manager içe aktarılmadan önce ayarlanmalıdır.
TEST_DB_DIR = Path(
    tempfile.mkdtemp(prefix="futsm-pytest-")
).resolve()

os.environ["APP_ENV"] = "testing"
os.environ["DATABASE_DIR"] = str(TEST_DB_DIR)
os.environ["DB_NAME"] = "test_football_engine.db"

from src.config import settings

configured_db_path = settings.database_path.resolve()

if configured_db_path == PRODUCTION_DB_PATH:
    raise RuntimeError(
        "GÜVENLİK HATASI: Test veritabanı üretim veritabanıyla aynı!"
    )

if not configured_db_path.is_relative_to(TEST_DB_DIR):
    raise RuntimeError(
        "GÜVENLİK HATASI: Test veritabanı geçici test dizininin dışında!"
    )

# Motor ancak test DB yolu doğrulandıktan sonra oluşturulur.
from src.db_manager import Base, engine


@pytest.fixture(autouse=True)
def reset_test_database():
    """Her test öncesinde yalnızca test DB tablolarını sıfırlar."""
    engine_db_path = Path(engine.url.database).resolve()

    assert engine_db_path != PRODUCTION_DB_PATH, (
        "GÜVENLİK HATASI: SQLAlchemy motoru üretim DB'sine bağlı!"
    )
    assert engine_db_path.is_relative_to(TEST_DB_DIR), (
        "GÜVENLİK HATASI: SQLAlchemy motoru test dizini dışında!"
    )

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    yield
