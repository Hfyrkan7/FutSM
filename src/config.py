"""Uygulama ayarları ve temel dizin yönetimi."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Ayarları .env dosyasından yükler."""

    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    DATA_DIR: Path = Path("data")
    HISTORICAL_ODDS_DIR: Path = Path("data/historical_odds")
    RAW_FIXTURES_DIR: Path = Path("data/raw_fixtures")

    DATABASE_DIR: Path = Path("database")
    DB_NAME: str = "football_engine.db"

    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    DISCORD_WEBHOOK_URL: str = ""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @staticmethod
    def resolve_path(path: Path) -> Path:
        """Göreli yolları proje köküne göre mutlak yola çevirir."""
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def data_path(self) -> Path:
        return self.resolve_path(self.DATA_DIR)

    @property
    def historical_odds_path(self) -> Path:
        return self.resolve_path(self.HISTORICAL_ODDS_DIR)

    @property
    def raw_fixtures_path(self) -> Path:
        return self.resolve_path(self.RAW_FIXTURES_DIR)

    @property
    def database_dir_path(self) -> Path:
        return self.resolve_path(self.DATABASE_DIR)

    @property
    def database_path(self) -> Path:
        return self.database_dir_path / self.DB_NAME

    @property
    def database_url(self) -> str:
        # SQLite için mutlak dosya yolu kullanılır.
        return f"sqlite:///{self.database_path.as_posix()}"

    def create_directories(self) -> None:
        """Uygulamanın ihtiyaç duyduğu klasörleri oluşturur."""
        for directory in (
            self.data_path,
            self.historical_odds_path,
            self.raw_fixtures_path,
            self.database_dir_path,
        ):
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()
