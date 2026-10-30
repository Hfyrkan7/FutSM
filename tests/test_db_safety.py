from pathlib import Path

from src.db_manager import engine


PRODUCTION_DB_PATH = (
    Path(__file__).resolve().parents[1]
    / "database"
    / "football_engine.db"
).resolve()


def test_engine_uses_isolated_test_database():
    """Test motorunun üretim DB'sinden ayrı olduğunu doğrula."""
    engine_db_path = Path(engine.url.database).resolve()

    assert engine.url.get_backend_name() == "sqlite"
    assert engine_db_path != PRODUCTION_DB_PATH
    assert engine_db_path.name == "test_football_engine.db"
    assert engine_db_path.parent.name.startswith("futsm-pytest-")
