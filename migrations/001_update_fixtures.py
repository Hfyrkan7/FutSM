from src.db_manager import engine


def migrate():
    connection = engine.raw_connection()
    cursor = connection.cursor()

    try:
        # Foreign key ayarı işlem başlamadan önce değiştirilmelidir.
        cursor.execute("PRAGMA foreign_keys=OFF")

        cursor.execute("BEGIN IMMEDIATE")

        columns = {
            row[1]
            for row in cursor.execute(
                "PRAGMA table_info(fixtures)"
            ).fetchall()
        }

        required = {"home_goals", "away_goals", "source"}

        if required.issubset(columns):
            raise RuntimeError(
                "Yeni sütunlar zaten mevcut. "
                "Migration tekrar çalıştırılmadı."
            )

        old_count = cursor.execute(
            "SELECT COUNT(*) FROM fixtures"
        ).fetchone()[0]

        cursor.execute("""
            CREATE TABLE fixtures_new (
                id INTEGER NOT NULL PRIMARY KEY,
                external_id VARCHAR(100),
                source VARCHAR(100) NOT NULL DEFAULT 'legacy',
                league VARCHAR(150) NOT NULL,
                season VARCHAR(30),
                home_team VARCHAR(150) NOT NULL,
                away_team VARCHAR(150) NOT NULL,
                kickoff_utc DATETIME NOT NULL,
                home_goals INTEGER,
                away_goals INTEGER,
                status VARCHAR(30) NOT NULL DEFAULT 'scheduled',
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_fixtures_source_external_id
                    UNIQUE (source, external_id)
            )
        """)

        cursor.execute("""
            INSERT INTO fixtures_new (
                id, external_id, source, league, season,
                home_team, away_team, kickoff_utc,
                home_goals, away_goals, status, created_at
            )
            SELECT
                id, external_id, 'legacy', league, season,
                home_team, away_team, kickoff_utc,
                NULL, NULL, status, created_at
            FROM fixtures
        """)

        new_count = cursor.execute(
            "SELECT COUNT(*) FROM fixtures_new"
        ).fetchone()[0]

        if old_count != new_count:
            raise RuntimeError(
                f"Kayıt sayısı uyuşmuyor: "
                f"eski={old_count}, yeni={new_count}"
            )

        cursor.execute("DROP TABLE fixtures")
        cursor.execute(
            "ALTER TABLE fixtures_new RENAME TO fixtures"
        )

        cursor.execute("""
            CREATE INDEX ix_fixtures_kickoff
            ON fixtures (kickoff_utc)
        """)

        cursor.execute("""
            CREATE INDEX ix_fixtures_league_season
            ON fixtures (league, season)
        """)

        cursor.execute("""
            CREATE INDEX ix_fixtures_status
            ON fixtures (status)
        """)

        violations = cursor.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if violations:
            raise RuntimeError(
                f"Yabancı anahtar kontrolü başarısız: {violations}"
            )

        connection.commit()

        print("MIGRATION BAŞARILI")
        print("Korunan maç kaydı sayısı:", new_count)
        print("Yeni sütunlar: home_goals, away_goals, source")
        print("Bileşik benzersizlik: source + external_id")

    except Exception:
        connection.rollback()
        raise

    finally:
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()
            connection.close()


if __name__ == "__main__":
    migrate()
