import sqlite3

import pytest
from sqlalchemy import create_engine

from src.db_manager import Base
from scripts.audit_production_data import (
    EXIT_OK,
    EXIT_DATA_ERROR,
    EXIT_SCHEMA_ERROR,
    audit_database,
)


@pytest.fixture
def database(tmp_path):
    """ORM şemasını geçici SQLite veritabanında oluştur."""
    path = tmp_path / "audit_test.db"
    engine = create_engine(f"sqlite:///{path}")

    Base.metadata.create_all(engine)
    engine.dispose()

    return path


def insert_fixture(conn):
    cursor = conn.execute(
        """
        INSERT INTO fixtures (
            source,
            league,
            season,
            home_team,
            away_team,
            kickoff_date,
            kickoff_time_raw,
            kickoff_utc,
            kickoff_tz_name,
            kickoff_time_known,
            kickoff_tz_basis,
            status
        )
        VALUES (
            'test',
            'Test League',
            '2026',
            'Home FC',
            'Away FC',
            '2026-01-01',
            '15:00',
            '2026-01-01 15:00:00',
            'UTC',
            1,
            'verified',
            'finished'
        )
        """
    )
    return cursor.lastrowid


def insert_stat(conn, fixture_id, collected_at):
    conn.execute(
        """
        INSERT INTO fixture_stats (
            fixture_id,
            team_side,
            stat_name,
            stat_value,
            provider,
            period,
            collected_at
        )
        VALUES (?, 'home', 'shots', 10, 'test-provider', 'full_time', ?)
        """,
        (fixture_id, collected_at),
    )


def run_audit(path, capsys):
    result = audit_database(path, metadata=Base.metadata)
    output = capsys.readouterr().out
    return result, output


def test_healthy_database_returns_zero(database, capsys):
    result, output = run_audit(database, capsys)

    assert result == EXIT_OK
    assert "Denetim başarılı" in output
    assert "by team_side:" in output
    assert "by stat_name:" in output
    assert "by provider / period:" in output


def test_foreign_key_violation_returns_one(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute(
            """
            INSERT INTO odds_snapshots (
                fixture_id,
                bookmaker,
                market,
                selection,
                odds,
                captured_at,
                captured_at_basis,
                odds_type
            )
            VALUES (
                999999,
                'test',
                '1X2',
                'home',
                2.0,
                '2026-01-01 12:00:00',
                'recorded',
                'unknown'
            )
            """
        )

    result, output = run_audit(database, capsys)

    assert result == EXIT_DATA_ERROR
    assert "foreign_key_check issue count: 1" in output


def test_missing_table_returns_two(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE features")

    result, output = run_audit(database, capsys)

    assert result == EXIT_SCHEMA_ERROR
    assert "Eksik tablo: features" in output


def test_missing_column_returns_two(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP INDEX ix_fixtures_league_season_kickoff_date")
        conn.execute("ALTER TABLE fixtures DROP COLUMN season")

    result, output = run_audit(database, capsys)

    assert result == EXIT_SCHEMA_ERROR
    assert "Eksik kolon: fixtures.season" in output

def test_missing_fixtures_table_skips_orphan_check(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE fixtures")

    result, output = run_audit(database, capsys)

    assert result == EXIT_SCHEMA_ERROR
    assert "Eksik tablo: fixtures" in output
    assert "Orphan kontrolü atlandı" in output

def test_missing_odds_column_returns_two(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE odds_snapshots")
        conn.execute(
            """
            CREATE TABLE odds_snapshots (
                id INTEGER PRIMARY KEY,
                bookmaker TEXT,
                market TEXT
            )
            """
        )

    result, output = run_audit(database, capsys)

    assert result == EXIT_SCHEMA_ERROR
    assert "Eksik kolon: odds_snapshots.selection" in output
    assert "Odds dağılımı atlandı" in output

def test_invalid_team_side_returns_one(database, capsys):
    with sqlite3.connect(database) as conn:
        fixture_id = insert_fixture(conn)
        insert_stat(
            conn,
            fixture_id,
            "2026-01-01 12:00:00",
        )

    with sqlite3.connect(database) as conn:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(
            """
            UPDATE fixture_stats
            SET team_side = 'invalid'
            WHERE fixture_id = ?
            """,
            (fixture_id,),
        )

    result, output = run_audit(database, capsys)

    assert result == EXIT_DATA_ERROR
    assert "invalid team_side rows: 1" in output

def test_different_timestamps_are_not_duplicates(database, capsys):
    with sqlite3.connect(database) as conn:
        fixture_id = insert_fixture(conn)
        insert_stat(conn, fixture_id, "2026-01-01 12:00:00")
        insert_stat(conn, fixture_id, "2026-01-01 12:05:00")

    result, output = run_audit(database, capsys)

    assert result == EXIT_OK
    assert "duplicate natural-key + timestamp groups: 0" in output
    assert "ayn? do?al anahtar, farkl? collected_at: 1 (bilgi)" in output

def test_same_timestamp_duplicates_return_one(database, capsys):
    with sqlite3.connect(database) as conn:
        fixture_id = insert_fixture(conn)
        timestamp = "2026-01-01 12:00:00"

        insert_stat(conn, fixture_id, timestamp)
        insert_stat(conn, fixture_id, timestamp)

    result, output = run_audit(database, capsys)

    assert result == EXIT_DATA_ERROR
    assert "duplicate natural-key + timestamp groups: 1" in output

def test_null_timestamp_duplicates_return_one(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute(
            "DROP INDEX uq_fixture_stats_untimestamped"
        )

        fixture_id = insert_fixture(conn)
        insert_stat(conn, fixture_id, None)
        insert_stat(conn, fixture_id, None)

    result, output = run_audit(database, capsys)

    assert result == EXIT_DATA_ERROR
    assert "duplicate natural-key + timestamp groups: 1" in output


def test_missing_partial_unique_index_returns_two(database, capsys):
    with sqlite3.connect(database) as conn:
        conn.execute(
            "DROP INDEX uq_fixture_stats_untimestamped"
        )

    result, output = run_audit(database, capsys)

    assert result == EXIT_SCHEMA_ERROR
    assert "kısmi unique index'i eksik" in output

def test_missing_database_returns_three(tmp_path, capsys):
    missing_path = tmp_path / "missing.db"

    result = audit_database(missing_path, metadata=Base.metadata)
    output = capsys.readouterr().out

    assert result == 3
    assert "Veritabanı bulunamadı" in output