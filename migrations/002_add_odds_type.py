
import argparse
import sqlite3
from pathlib import Path


EXPECTED_COLUMNS = {
    "id",
    "fixture_id",
    "bookmaker",
    "market",
    "selection",
    "odds",
    "captured_at",
    "source",
    "created_at",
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

    print("Hedef veritabani:", db_path)

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Veritabanı bulunamadı: {db_path}"
        )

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

        if "odds_snapshots" not in tables:
            raise RuntimeError(
                "odds_snapshots tablosu bulunamadı."
            )

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(odds_snapshots)"
            ).fetchall()
        }

        missing = EXPECTED_COLUMNS - columns

        if missing:
            raise RuntimeError(
                f"Eksik sütunlar: {sorted(missing)}"
            )

        if "odds_type" in columns:
            raise RuntimeError(
                "odds_type zaten mevcut. "
                "Migration tekrar çalıştırılmadı."
            )

        old_count = connection.execute(
            "SELECT COUNT(*) FROM odds_snapshots"
        ).fetchone()[0]

        connection.execute(
            """
            ALTER TABLE odds_snapshots
            ADD COLUMN odds_type VARCHAR(20)
            NOT NULL DEFAULT 'unknown'
            """
        )

        connection.execute(
            """
            UPDATE odds_snapshots
            SET odds_type = 'opening'
            """
        )

        new_count = connection.execute(
            "SELECT COUNT(*) FROM odds_snapshots"
        ).fetchone()[0]

        if old_count != new_count:
            raise RuntimeError(
                f"Kayıt sayısı uyuşmuyor: "
                f"eski={old_count}, yeni={new_count}"
            )

        invalid_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM odds_snapshots
            WHERE odds_type IS NULL
               OR odds_type NOT IN ('opening', 'closing', 'unknown')
            """
        ).fetchone()[0]

        if invalid_count:
            raise RuntimeError(
                f"Geçersiz odds_type kayıt sayısı: {invalid_count}"
            )

        opening_count = connection.execute(
            """
            SELECT COUNT(*)
            FROM odds_snapshots
            WHERE odds_type = 'opening'
            """
        ).fetchone()[0]

        if opening_count != old_count:
            raise RuntimeError(
                "Mevcut kayıtların tamamı opening olarak işaretlenemedi."
            )

        violations = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if violations:
            raise RuntimeError(
                f"Yabancı anahtar kontrolü başarısız: {violations}"
            )

        connection.commit()

        print("MIGRATION SUCCESS")
        print("Preserved records:", new_count)
        print("Opening records:", opening_count)
        print("New record default: unknown")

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
        help="Migration uygulanacak mevcut SQLite DB dosyası",
    )
    args = parser.parse_args()

    migrate(args.database)
