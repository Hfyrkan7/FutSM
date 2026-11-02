"""SQLite veritabanı modelleri ve oturum yönetimi."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
    create_engine,
    event,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from src.config import settings


class Base(DeclarativeBase):
    """Tüm SQLAlchemy modellerinin temel sınıfı."""


class Fixture(Base):
    """Maç bilgileri, sonuçları ve veri kaynağı kimliği."""

    __tablename__ = "fixtures"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    external_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    source: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="legacy",
        server_default="legacy",
    )

    league: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    season: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    home_team: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    away_team: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    kickoff_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    home_goals: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    away_goals: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="scheduled",
        server_default="scheduled",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "source",
            "external_id",
            name="uq_fixtures_source_external_id",
        ),
        Index("ix_fixtures_kickoff", "kickoff_utc"),
        Index("ix_fixtures_league_season", "league", "season"),
        Index("ix_fixtures_status", "status"),
    )


class TeamStat(Base):
    """Takımların belirli tarihe ait istatistikleri."""

    __tablename__ = "team_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    team_name: Mapped[str] = mapped_column(String(150), nullable=False)
    league: Mapped[str | None] = mapped_column(String(150))
    season: Mapped[str | None] = mapped_column(String(30))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    matches_played: Mapped[int | None] = mapped_column(Integer)
    goals_scored: Mapped[int | None] = mapped_column(Integer)
    goals_conceded: Mapped[int | None] = mapped_column(Integer)
    xg_for: Mapped[float | None] = mapped_column(Float)
    xg_against: Mapped[float | None] = mapped_column(Float)
    form: Mapped[str | None] = mapped_column(String(20))
    extra_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_team_stats_team_as_of", "team_name", "as_of"),
        Index("ix_team_stats_league_season", "league", "season"),
    )


class FixtureStats(Base):
    """Mac bazli, takim tarafina ait ham istatistik olcumleri."""

    __tablename__ = "fixture_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fixture_id: Mapped[int] = mapped_column(
        ForeignKey("fixtures.id", ondelete="CASCADE"),
        nullable=False,
    )
    team_side: Mapped[str] = mapped_column(String(10), nullable=False)
    stat_name: Mapped[str] = mapped_column(String(100), nullable=False)
    stat_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    period: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="full_time",
        server_default="full_time",
    )
    collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "team_side IN ('home', 'away')",
            name="ck_fixture_stats_team_side",
        ),
        Index(
            "ix_fixture_stats_fixture_side_name",
            "fixture_id", "team_side", "stat_name",
        ),
        Index(
            "ix_fixture_stats_fixture_provider_time",
            "fixture_id", "provider", "collected_at",
        ),
        Index(
            "uq_fixture_stats_untimestamped",
            "fixture_id", "team_side", "stat_name", "provider", "period",
            unique=True,
            sqlite_where=text("collected_at IS NULL"),
        ),
    )



class OddsSnapshot(Base):
    """Bir maç için belirli anda alınan oranlar."""

    __tablename__ = "odds_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fixture_id: Mapped[int] = mapped_column(
        ForeignKey("fixtures.id", ondelete="CASCADE"), nullable=False
    )
    bookmaker: Mapped[str] = mapped_column(String(100), nullable=False)
    market: Mapped[str] = mapped_column(String(100), nullable=False)
    selection: Mapped[str] = mapped_column(String(100), nullable=False)
    odds: Mapped[float] = mapped_column(Float, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str | None] = mapped_column(String(150))
    odds_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_odds_fixture_captured", "fixture_id", "captured_at"),
        Index("ix_odds_market_selection", "market", "selection"),
    )


class Feature(Base):
    """Maç için hesaplanmış sayısal özellikler."""

    __tablename__ = "features"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fixture_id: Mapped[int] = mapped_column(
        ForeignKey("fixtures.id", ondelete="CASCADE"), nullable=False
    )
    feature_name: Mapped[str] = mapped_column(String(150), nullable=False)
    feature_value: Mapped[float] = mapped_column(Float, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0")

    __table_args__ = (
        Index("ix_features_fixture_name", "fixture_id", "feature_name"),
    )


class Signal(Base):
    """Üretilen, geçmişi korunan istatistiksel sinyaller."""

    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    fixture_id: Mapped[int] = mapped_column(
        ForeignKey("fixtures.id", ondelete="CASCADE"),
        nullable=False,
    )

    signal_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    strength: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    analysis_run_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    analysis_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    bookmaker: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    odds_captured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    payload_json: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        Index(
            "ix_signals_fixture_created",
            "fixture_id",
            "created_at",
        ),
        Index(
            "ix_signals_type",
            "signal_type",
        ),
        UniqueConstraint(
            "fixture_id",
            "signal_type",
            "analysis_run_id",
            "bookmaker",
            name="uq_signals_run_identity",
        ),
    )
class ApiCache(Base):
    """Harici API yanıtları için önbellek."""

    __tablename__ = "api_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cache_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    endpoint: Mapped[str] = mapped_column(String(500), nullable=False)
    params_json: Mapped[str | None] = mapped_column(Text)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_api_cache_expires", "expires_at"),)


settings.create_directories()

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False, "timeout": 30},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, connection_record) -> None:
    """SQLite bağlantılarında yabancı anahtar denetimini etkinleştir."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    expire_on_commit=False,
)


def init_db() -> None:
    """Tanımlı ve henüz bulunmayan tabloları oluştur."""
    Base.metadata.create_all(bind=engine)


@contextmanager
def get_session() -> Iterator[Session]:
    """Veritabanı oturumunu commit/rollback ve kapatma ile yönet."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
