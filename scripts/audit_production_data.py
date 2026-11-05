"""FutSM Faz 8c — salt-okunur üretim veri denetimi."""
from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
import sys
import os
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DB_PATH = ROOT / "database" / "football_engine.db"

EXPECTED_INDEX = "uq_fixture_stats_untimestamped"
EXPECTED_INDEX_COLUMNS = (
    "fixture_id",
    "team_side",
    "stat_name",
    "provider",
    "period",
)

EXIT_OK = 0
EXIT_DATA_ERROR = 1
EXIT_SCHEMA_ERROR = 2
EXIT_USAGE_ERROR = 3


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_expected_metadata() -> Any:
    """ORM metadata'sını geçici dizinlerle, DB bağlantısı açmadan yükle."""
    if any(
        name == "src" or name.startswith("src.")
        for name in sys.modules
    ):
        raise RuntimeError(
            "src modülü zaten yüklenmiş; güvenli metadata yüklemesi yapılamıyor."
        )

    env_names = (
        "DATABASE_DIR",
        "DATA_DIR",
        "HISTORICAL_ODDS_DIR",
        "RAW_FIXTURES_DIR",
        "DB_NAME",
    )
    previous = {name: os.environ.get(name) for name in env_names}

    with tempfile.TemporaryDirectory(prefix="futsm_metadata_") as temp:
        temp_path = Path(temp)
        temporary_values = {
            "DATABASE_DIR": str(temp_path / "database"),
            "DATA_DIR": str(temp_path / "data"),
            "HISTORICAL_ODDS_DIR": str(temp_path / "historical_odds"),
            "RAW_FIXTURES_DIR": str(temp_path / "raw_fixtures"),
            "DB_NAME": "metadata_only.db",
        }

        try:
            os.environ.update(temporary_values)

            from src.db_manager import Base

            return Base.metadata
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


def quote_identifier(value: str) -> str:
    """SQLite identifier değerini güvenli biçimde tırnaklar."""
    return '"' + value.replace('"', '""') + '"'


def check_schema(
    conn: sqlite3.Connection,
    metadata: Any,
) -> tuple[bool, list[str]]:
    """ORM metadata ile gerçek SQLite tablo ve kolonlarını karşılaştır."""
    problems: list[str] = []

    actual_tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }

    for table_name, table in metadata.tables.items():
        if table_name not in actual_tables:
            problems.append(f"Eksik tablo: {table_name}")
            continue

        actual_columns = {
            row["name"]
            for row in conn.execute(
                f"PRAGMA table_info({quote_identifier(table_name)})"
            )
        }

        for column in table.columns:
            if column.name not in actual_columns:
                problems.append(
                    f"Eksik kolon: {table_name}.{column.name}"
                )

    if "fixture_stats" in actual_tables:
        index_ok, index_message = check_fixture_stats_index(conn)
        if not index_ok:
            problems.append(index_message)

    return not problems, problems


def check_fixture_stats_index(
    conn: sqlite3.Connection,
) -> tuple[bool, str]:
    """Kısmi unique index'in gerçek SQLite tanımını doğrula."""
    index_row = conn.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'index' AND name = ?
        """,
        (EXPECTED_INDEX,),
    ).fetchone()

    if index_row is None or not index_row["sql"]:
        return False, "FixtureStats kısmi unique index'i eksik."

    index_list = conn.execute(
        "PRAGMA index_list('fixture_stats')"
    ).fetchall()

    matching = next(
        (row for row in index_list if row["name"] == EXPECTED_INDEX),
        None,
    )

    if matching is None:
        return False, "FixtureStats index listesinde beklenen index yok."

    if matching["unique"] != 1:
        return False, "FixtureStats index'i UNIQUE değil."

    if matching["partial"] != 1:
        return False, "FixtureStats index'i kısmi (partial) değil."

    columns = tuple(
        row["name"]
        for row in conn.execute(
            f"PRAGMA index_info({quote_identifier(EXPECTED_INDEX)})"
        )
    )

    if columns != EXPECTED_INDEX_COLUMNS:
        return False, f"FixtureStats index kolonları yanlış: {columns}"

    normalized = re.sub(
        r'[\s"`\[\]]+',
        "",
        index_row["sql"],
    ).lower()

    if "wherecollected_atisnull" not in normalized:
        return False, "FixtureStats index koşulu yanlış."

    return True, "FixtureStats kısmi unique index doğrulandı."


def audit_database(
    db_path: str | Path,
    metadata: Any | None = None,
) -> int:
    """SQLite veritabanını salt-okunur olarak denetle."""
    path = Path(db_path).resolve()

    print("FutSM FAZ 8c — SALT-OKUNUR ÜRETİM VERİ DENETİMİ")
    print(f"Proje kökü: {ROOT}")
    print(f"DB: {path}")

    if not path.is_file():
        print("HATA: Veritabanı bulunamadı.")
        return EXIT_USAGE_ERROR

    try:
        digest = sha256(path)
        print(f"SHA-256: {digest}")

        if metadata is None:
            metadata = load_expected_metadata()

        uri = path.as_uri() + "?mode=ro"

        with sqlite3.connect(uri, uri=True, timeout=10) as conn:
            conn.row_factory = sqlite3.Row

            data_error = False
            schema_error = False

            integrity = conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

            print(f"integrity_check: {integrity}")

            if integrity != "ok":
                data_error = True

            fk = conn.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()

            print(f"foreign_key_check issue count: {len(fk)}")

            if fk:
                data_error = True

            schema_ok, schema_problems = check_schema(conn, metadata)

            for problem in schema_problems:
                print(f"ŞEMA HATASI: {problem}")

            if not schema_ok:
                schema_error = True

            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }


            print("\n=== TABLO SATIR SAYILARI ===")

            for table in sorted(tables):
                count = conn.execute(
                    f"SELECT COUNT(*) FROM {quote_identifier(table)}"
                ).fetchone()[0]
                print(f"{table}: {count}")

            if "fixtures" in tables:
                fixture_columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info('fixtures')"
                    )
                }

                if {"league", "season"}.issubset(fixture_columns):
                    print("\n=== FIXTURE DAĞILIMI ===")

                    for row in conn.execute(
                        """
                        SELECT league, season, COUNT(*) AS n
                        FROM fixtures
                        GROUP BY league, season
                        ORDER BY league, season
                        """
                    ):
                        print(
                            f"league={row['league']!r} "
                            f"season={row['season']!r} count={row['n']}"
                        )

            if "odds_snapshots" in tables:
                odds_columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info('odds_snapshots')"
                    )
                }

                odds_required = {
                    "bookmaker",
                    "market",
                    "selection",
                }

                if odds_required.issubset(odds_columns):
                    print("\n=== ODDS DAĞILIMI ===")

                    for row in conn.execute(
                        """
                        SELECT bookmaker, market, selection, COUNT(*) AS n
                        FROM odds_snapshots
                        GROUP BY bookmaker, market, selection
                        ORDER BY bookmaker, market, selection
                        """
                    ):
                        print(
                            f"bookmaker={row['bookmaker']!r} "
                            f"market={row['market']!r} "
                            f"selection={row['selection']!r} "
                            f"count={row['n']}"
                        )
                else:
                    print(
                        "Odds dağılımı atlandı: gerekli kolonlar eksik."
                    )


            stats_required = {
                "fixture_id",
                "team_side",
                "stat_name",
                "stat_value",
                "provider",
                "period",
                "collected_at",
            }

            if "fixture_stats" in tables:
                stats_columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info('fixture_stats')"
                    )
                }

                if stats_required.issubset(stats_columns):
                    print("\n=== FIXTURE STATS DENETİMİ ===")

                    total = conn.execute(
                        "SELECT COUNT(*) FROM fixture_stats"
                    ).fetchone()[0]

                    print(f"total: {total}")

                    print("by team_side:")
                    for row in conn.execute(
                        """
                        SELECT team_side, COUNT(*) AS n
                        FROM fixture_stats
                        GROUP BY team_side
                        ORDER BY team_side
                        """
                    ):
                        print(
                            f"team_side={row['team_side']!r} "
                            f"count={row['n']}"
                        )

                    print("by stat_name:")
                    for row in conn.execute(
                        """
                        SELECT stat_name, COUNT(*) AS n
                        FROM fixture_stats
                        GROUP BY stat_name
                        ORDER BY stat_name
                        """
                    ):
                        print(
                            f"stat_name={row['stat_name']!r} "
                            f"count={row['n']}"
                        )

                    print("by provider / period:")
                    for row in conn.execute(
                        """
                        SELECT provider, period, COUNT(*) AS n
                        FROM fixture_stats
                        GROUP BY provider, period
                        ORDER BY provider, period
                        """
                    ):
                        print(
                            f"provider={row['provider']!r} "
                            f"period={row['period']!r} count={row['n']}"
                        )

                    null_count = conn.execute(
                        """
                        SELECT COUNT(*) FROM fixture_stats
                        WHERE stat_value IS NULL
                        """
                    ).fetchone()[0]

                    zero_count = conn.execute(
                        """
                        SELECT COUNT(*) FROM fixture_stats
                        WHERE stat_value = 0.0
                        """
                    ).fetchone()[0]

                    print(f"stat_value NULL count: {null_count}")
                    print(f"stat_value 0.0 count: {zero_count}")

                    duplicates = conn.execute(
                        """
                        SELECT COUNT(*) FROM (
                            SELECT fixture_id, team_side, stat_name,
                                   provider, period, collected_at
                            FROM fixture_stats
                            GROUP BY fixture_id, team_side, stat_name,
                                     provider, period, collected_at
                            HAVING COUNT(*) > 1
                        )
                        """
                    ).fetchone()[0]

                    print(
                        "duplicate natural-key + timestamp groups: "
                        f"{duplicates}"
                    )

                    different_timestamps = conn.execute(
                        """
                        SELECT COUNT(*) FROM (
                            SELECT fixture_id, team_side, stat_name,
                                   provider, period
                            FROM fixture_stats
                            WHERE collected_at IS NOT NULL
                            GROUP BY fixture_id, team_side, stat_name,
                                     provider, period
                            HAVING COUNT(DISTINCT collected_at) > 1
                        )
                        """
                    ).fetchone()[0]

                    print(
                        "ayn? do?al anahtar, farkl? collected_at: "
                        f"{different_timestamps} (bilgi)"
                    )

                    if duplicates:
                        data_error = True

                    bad_side = conn.execute(
                        """
                        SELECT COUNT(*) FROM fixture_stats
                        WHERE team_side IS NULL
                           OR team_side NOT IN ('home', 'away')
                        """
                    ).fetchone()[0]

                    print(f"invalid team_side rows: {bad_side}")

                    if bad_side:
                        data_error = True
                    
                    if "fixtures" in tables:
                        orphan = conn.execute(
                            """
                            SELECT COUNT(*)
                            FROM fixture_stats s
                            LEFT JOIN fixtures f ON f.id = s.fixture_id
                            WHERE f.id IS NULL
                            """
                        ).fetchone()[0]

                        print(f"orphan fixture_stats rows: {orphan}")

                        if orphan:
                            data_error = True
                    else:
                        print(
                            "Orphan kontrolü atlandı: "
                            "fixtures tablosu eksik."
                        )

            print("\n=== DENETİM SONUCU ===")

            if data_error:
                print("Veri bütünlüğü sorunu bulundu.")
                return EXIT_DATA_ERROR

            if schema_error:
                print("Şema doğrulaması başarısız.")
                return EXIT_SCHEMA_ERROR

            print("Denetim başarılı. Üretim DB salt-okunur kaldı.")
            return EXIT_OK

    except (OSError, sqlite3.Error, RuntimeError, ImportError) as exc:
        print(f"DENETİM HATASI: {exc}")
        return EXIT_USAGE_ERROR


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="FutSM salt-okunur üretim verisi denetimi"
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DB_PATH,
        help="Denetlenecek SQLite veritabanı",
    )

    args = parser.parse_args(argv)
    return audit_database(args.db)


if __name__ == "__main__":
    raise SystemExit(main())