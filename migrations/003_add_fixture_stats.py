import argparse
import sqlite3
from pathlib import Path


EXPECTED_FIXTURE_COLUMNS = {
    "id",
}


def migrate(database_path: str) -> None:
    db_path = Path(database_path).resolve()

    expected_path = (
        Path(__file__).resolve().parents[1]
        / "database"
        / "scratch_loadtest.db"
    ).resolve()

    if db_path != expected_path:
        raise RuntimeError(
            f"Guvenlik engeli: Yalnizca scratch DB kullanilabilir: "
            f"{expected_path}"
        )

    if not db_path.is_file():
        raise FileNotFoundError(f"Veritabani bulunamadi: {db_path}")

    print("Hedef veritabani:", db_path)

    connection = sqlite3.connect(
        str(db_path),
        timeout=30,
        isolation_level=None,
    )

    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")

        tables = {
            row[0]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                """
            ).fetchall()
        }

        if "fixtures" not in tables:
            raise RuntimeError("fixtures tablosu bulunamadi.")

        fixture_info = connection.execute(
            "PRAGMA table_info(fixtures)"
        ).fetchall()

        fixture_id_column = next(
            (row for row in fixture_info if row[1] == "id"),
            None,
        )

        if fixture_id_column is None or fixture_id_column[5] != 1:
            raise RuntimeError(
                "fixtures.id primary key olarak tanimlanmamis."
            )

        if "fixture_stats" in tables:
            raise RuntimeError(
                "fixture_stats zaten mevcut. "
                "Migration tekrar calistirilmadi."
            )

        fixture_count_before = connection.execute(
            "SELECT COUNT(*) FROM fixtures"
        ).fetchone()[0]

        connection.execute(
            """
            CREATE TABLE fixture_stats (
                id INTEGER PRIMARY KEY,
                fixture_id INTEGER NOT NULL,
                team_side VARCHAR(10) NOT NULL
                    CHECK (team_side IN ('home', 'away')),
                stat_name VARCHAR(100) NOT NULL,
                stat_value REAL,
                provider VARCHAR(100) NOT NULL,
                period VARCHAR(20) NOT NULL DEFAULT 'full_time',
                collected_at DATETIME,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (fixture_id)
                    REFERENCES fixtures(id)
                    ON DELETE CASCADE
            )
            """
        )

        connection.execute(
            """
            CREATE INDEX ix_fixture_stats_fixture_side_name
            ON fixture_stats (fixture_id, team_side, stat_name)
            """
        )

        connection.execute(
            """
            CREATE INDEX ix_fixture_stats_fixture_provider_time
            ON fixture_stats (fixture_id, provider, collected_at)
            """
        )

        fixture_count_after = connection.execute(
            "SELECT COUNT(*) FROM fixtures"
        ).fetchone()[0]

        stats_count = connection.execute(
            "SELECT COUNT(*) FROM fixture_stats"
        ).fetchone()[0]

        if fixture_count_before != fixture_count_after:
            raise RuntimeError("Migration sirasinda fixtures kayit sayisi degisti.")

        if stats_count != 0:
            raise RuntimeError("Yeni fixture_stats tablosu bos degil.")

        indexes = {
            row[0]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'index'
                  AND tbl_name = 'fixture_stats'
                """
            ).fetchall()
        }

        expected_indexes = {
            "ix_fixture_stats_fixture_side_name",
            "ix_fixture_stats_fixture_provider_time",
        }

        if not expected_indexes.issubset(indexes):
            raise RuntimeError("Fixture stats indeksleri eksik.")

        foreign_keys = connection.execute(
            "PRAGMA foreign_key_list(fixture_stats)"
        ).fetchall()

        if not any(
            row[2] == "fixtures"
            and row[3] == "fixture_id"
            and row[4] == "id"
            and row[6].upper() == "CASCADE"
            for row in foreign_keys
        ):
            raise RuntimeError("Fixture foreign key / CASCADE dogrulamasi basarisiz.")

        violations = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if violations:
            raise RuntimeError(
                f"Yabanci anahtar kontrolu basarisiz: {violations}"
            )

        connection.commit()

        print("MIGRATION SUCCESS")
        print("Korunan fixture kaydi:", fixture_count_after)
        print("Yeni fixture_stats kaydi:", stats_count)
        print("Indeks sayisi:", len(expected_indexes))
        print("Foreign key: ON DELETE CASCADE")

    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    finally:
        connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--database",
        required=True,
        help="Migration uygulanacak scratch SQLite DB dosyasi",
    )
    args = parser.parse_args()

    migrate(args.database)
