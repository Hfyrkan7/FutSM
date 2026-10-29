"""futSM uygulamasının başlangıç noktası."""

from src.config import settings
from src.db_manager import init_db


def main() -> None:
    settings.create_directories()
    init_db()
    print("futSM başlangıç kontrolleri tamamlandı.")
    print(f"SQLite veritabanı: {settings.database_path}")


if __name__ == "__main__":
    main()
