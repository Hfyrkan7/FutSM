"""scripts/load_tr_csv.py için testler.

Yalnızca geçici dizinler ve geçici SQLite dosyaları kullanılır; betiğin ``src``
içe aktarması gerektiren akışları (gerçek yükleme) burada çalıştırılmaz.
"""

import importlib.util
import sqlite3
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "load_tr_csv.py"
_spec = importlib.util.spec_from_file_location("load_tr_csv_script", SCRIPT_PATH)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

SCHEMA = """
CREATE TABLE fixtures (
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
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE fixture_stats (
    id INTEGER NOT NULL PRIMARY KEY,
    fixture_id INTEGER NOT NULL,
    team_side VARCHAR(10) NOT NULL CHECK (team_side IN ('home', 'away')),
    stat_name VARCHAR(100) NOT NULL,
    stat_value FLOAT,
    provider VARCHAR(100) NOT NULL,
    period VARCHAR(20) NOT NULL DEFAULT 'full_time',
    collected_at DATETIME,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(fixture_id) REFERENCES fixtures (id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX uq_fixture_stats_untimestamped
ON fixture_stats (fixture_id, team_side, stat_name, provider, period)
WHERE collected_at IS NULL;
CREATE INDEX ix_fixture_stats_fixture_side_name
ON fixture_stats (fixture_id, team_side, stat_name);
CREATE INDEX ix_fixture_stats_fixture_provider_time
ON fixture_stats (fixture_id, provider, collected_at);
CREATE TABLE odds_snapshots (
    id INTEGER NOT NULL PRIMARY KEY,
    fixture_id INTEGER NOT NULL,
    bookmaker VARCHAR(100) NOT NULL,
    market VARCHAR(100) NOT NULL,
    selection VARCHAR(100) NOT NULL,
    odds FLOAT NOT NULL,
    captured_at DATETIME NOT NULL,
    source VARCHAR(150),
    odds_type VARCHAR(20) NOT NULL DEFAULT 'unknown',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    FOREIGN KEY(fixture_id) REFERENCES fixtures (id) ON DELETE CASCADE
);
"""

ODDS_COLUMNS = {
    "B365H": ("Bet365", "1X2", "1"),
    "B365D": ("Bet365", "1X2", "X"),
    "B365A": ("Bet365", "1X2", "2"),
}


def make_db(path, fixtures):
    """fixtures: [(home, away, kickoff, league, season, hg, ag, {(bm, mk, sel): odds})]"""
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    for home, away, kickoff, league, season, hg, ag, odds in fixtures:
        cursor = con.execute(
            "INSERT INTO fixtures (league, season, home_team, away_team, kickoff_utc, "
            "home_goals, away_goals) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (league, season, home, away, kickoff, hg, ag),
        )
        for (bookmaker, market, selection), value in odds.items():
            con.execute(
                "INSERT INTO odds_snapshots (fixture_id, bookmaker, market, selection, "
                "odds, captured_at) VALUES (?, ?, ?, ?, ?, ?)",
                (cursor.lastrowid, bookmaker, market, selection, value, kickoff),
            )
    con.commit()
    con.close()
    return path


def sample_fixtures(kickoff="2026-08-14 18:30:00.000000", odds_value=2.0):
    odds = {
        ("Bet365", "1X2", "1"): odds_value,
        ("Bet365", "1X2", "X"): 3.0,
        ("Bet365", "1X2", "2"): 4.0,
    }
    return [("Galatasaray", "Corum", kickoff, "T1", "2026-2027", 2, 2, odds)]


def write_csv(tmp_path, content, name="data.csv"):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


# ---------------------------------------------------------------- CSV analizi


def test_analyze_csv_counts_distinct_fixtures_and_odds(tmp_path):
    csv_path = write_csv(
        tmp_path,
        "Date,Time,HomeTeam,AwayTeam,Div,B365H,B365D,B365A\n"
        "14/08/2026,19:30,Galatasaray,Corum,T1,2.0,3.0,4.0\n"
        "15/08/2026,17:00,Kasimpasa,Trabzonspor,T1,3.0,3.5,2.0\n"
        # Aynı maç tekrar: benzersiz sayıyı artırmamalı
        "14/08/2026,19:30,  galatasaray ,CORUM,T1,2.1,3.1,4.1\n",
    )

    stats_columns = {f"S{i}": ("home", f"stat_{i}") for i in range(14)}
    # Bu testte istatistik sütunları da CSV başlığında bulunmalı.
    csv_path.write_text(
        csv_path.read_text(encoding="utf-8").replace(
            "Date,Time,HomeTeam,AwayTeam,Div,B365H,B365D,B365A",
            "Date,Time,HomeTeam,AwayTeam,Div,B365H,B365D,B365A," + ",".join(stats_columns),
        ).replace("\n", "," + ",".join([""] * 14) + "\n"),
        encoding="utf-8",
    )
    result = script.analyze_csv(csv_path, ODDS_COLUMNS, stats_columns)

    assert result["problems"] == []
    assert result["rows"] == 3
    assert result["fixtures"] == 2
    assert result["odds"] == 6


def test_analyze_csv_reports_invalid_rows_and_excludes_them(tmp_path):
    csv_path = write_csv(
        tmp_path,
        "Date,Time,HomeTeam,AwayTeam,Div,FTHG,FTAG,B365H,B365D,B365A\n"
        "14/08/2026,19:30,A,B,T1,1,0,2.0,3.0,4.0\n"
        "99/99/2026,19:30,C,D,T1,1,0,2.0,3.0,4.0\n"
        "15/08/2026,19:30,E,F,T1,1,0,nan,3.0,4.0\n"
        "16/08/2026,19:30,G,H,T1,1,,2.0,3.0,4.0\n"
        "17/08/2026,25:99,I,J,T1,1,0,2.0,3.0,4.0\n",
    )

    stats_columns = {f"S{i}": ("home", f"stat_{i}") for i in range(14)}
    content = csv_path.read_text(encoding="utf-8").splitlines()
    content[0] += "," + ",".join(stats_columns)
    content[1:] = [line + "," + ",".join([""] * 14) for line in content[1:]]
    csv_path.write_text("\n".join(content) + "\n", encoding="utf-8")
    result = script.analyze_csv(csv_path, ODDS_COLUMNS, stats_columns)

    assert result["fixtures"] == 1
    assert result["odds"] == 3
    assert len(result["problems"]) == 4
    assert "satır 3" in result["problems"][0]



def test_analyze_csv_counts_stats_and_preserves_null_vs_zero(tmp_path):
    stats_columns = {"HS": ("home", "shots"), "AS": ("away", "shots")}
    csv_path = write_csv(
        tmp_path,
        "Date,Time,HomeTeam,AwayTeam,Div,B365H,B365D,B365A,HS,AS\n"
        "14/08/2026,19:30,A,B,T1,2.0,3.0,4.0,0,\n",
    )
    result = script.analyze_csv(csv_path, ODDS_COLUMNS, stats_columns)
    assert result["stats"] == 2
    assert result["stats_nulls"] == 1
    assert result["stats_zeros"] == 1


# ------------------------------------------------------------ hedef güvenliği


def test_check_rebuild_name_refuses_unsafe_names():
    script.check_rebuild_name("football_engine_rebuild.db", "scratch_loadtest.db")

    for bad in ("football_engine.db", "FOOTBALL_ENGINE.DB", "scratch_loadtest.db",
                "sub\\x.db", "../x.db", "rebuild.txt"):
        with pytest.raises(script.RefusedError):
            script.check_rebuild_name(bad, "scratch_loadtest.db")


def test_sha256_and_sidecar_detection(tmp_path):
    db = tmp_path / "a.db"
    db.write_bytes(b"hello")
    # sha256("hello") bilinen değer, büyük harf
    assert script.sha256_file(db) == (
        "2CF24DBA5FB0A30E26E83B2AC5B9E29E1B161E5C1FA7425E73043362938B9824"
    )

    assert script.sidecar_files(db) == []
    (tmp_path / "a.db-journal").write_bytes(b"x")
    assert [p.name for p in script.sidecar_files(db)] == ["a.db-journal"]


# ------------------------------------------------------------- karşılaştırma


def test_compare_identical_snapshots_ignores_row_ids(tmp_path):
    # İkinci DB'de önce bir dolgu maç var: ID'ler farklı olsa da eşleşmeli.
    a = make_db(tmp_path / "a.db", sample_fixtures())
    b = make_db(
        tmp_path / "b.db",
        [("Dolgu", "Takim", "2026-08-01 10:00:00.000000", "T1", "2026-2027", 0, 0, {})]
        + sample_fixtures(),
    )
    snap_a = script.load_db_snapshot(a, "Europe/London")
    snap_b = script.load_db_snapshot(b, "Europe/London")

    problems = script.compare_snapshots("a.db", snap_a, "b.db", snap_b)

    assert problems == ["Yalnızca b.db içinde var: dolgu - takim (2026-08-01)"]


def test_compare_detects_kickoff_score_and_odds_differences(tmp_path):
    a = make_db(tmp_path / "a.db", sample_fixtures())
    other = sample_fixtures(kickoff="2026-08-14 19:30:00.000000", odds_value=2.5)
    other = [(h, aw, k, "T2", s, 3, 2, o) for h, aw, k, _l, s, _hg, _ag, o in other]
    b = make_db(tmp_path / "b.db", other)

    problems = script.compare_snapshots(
        "a.db",
        script.load_db_snapshot(a, "Europe/London"),
        "b.db",
        script.load_db_snapshot(b, "Europe/London"),
    )
    text = "\n".join(problems)

    assert "kickoff farklı" in text
    assert "home_goals farklı" in text
    assert "league farklı" in text
    assert "oran değeri farklı" in text
    assert "captured_at farklı" in text


def test_compare_reports_duplicate_fixture_keys(tmp_path):
    # Aynı maç iki kez (T1 ve Turkey kopyası gibi): belirsiz eşleşme hatası.
    duplicated = sample_fixtures() + [
        ("Galatasaray", "Corum", "2026-08-14 16:30:00.000000", "Turkey", "2025-2026", 2, 2, {})
    ]
    a = make_db(tmp_path / "a.db", duplicated)
    b = make_db(tmp_path / "b.db", sample_fixtures())

    problems = script.compare_snapshots(
        "a.db",
        script.load_db_snapshot(a, "Europe/London"),
        "b.db",
        script.load_db_snapshot(b, "Europe/London"),
    )

    assert any("birden fazla kayıt" in p and p.startswith("a.db") for p in problems)


def test_verify_db_reports_count_mismatch_and_passes_when_equal(tmp_path):
    db = make_db(tmp_path / "r.db", sample_fixtures())
    ref = make_db(tmp_path / "ref.db", sample_fixtures())

    problems, info = script.verify_db(db, 1, 3, ref, "Europe/London")
    assert problems == []
    assert info["fixtures"] == 1 and info["odds"] == 3

    problems, _ = script.verify_db(db, 2, 4, None, "Europe/London")
    assert any("Fikstür sayısı farklı" in p for p in problems)
    assert any("Oran sayısı farklı" in p for p in problems)



def test_prod_sha256_has_no_stale_default():
    args = script.parse_args([])
    assert args.prod_sha256 is None
    args = script.parse_args(["--promote", "--prod-sha256", "a" * 64])
    assert args.prod_sha256 == "a" * 64



def test_verify_db_checks_stats_counts_null_zero_and_duplicate_groups(tmp_path):
    db = make_db(tmp_path / "stats.db", sample_fixtures())
    con = sqlite3.connect(db)
    fixture_id = con.execute("SELECT id FROM fixtures").fetchone()[0]
    con.executemany(
        "INSERT INTO fixture_stats (fixture_id, team_side, stat_name, stat_value, provider, period) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            (fixture_id, "home", "shots", 0.0, "football_data", "full_time"),
            (fixture_id, "away", "shots", None, "football_data", "full_time"),
        ],
    )
    con.commit()
    con.close()

    problems, info = script.verify_db(
        db, 1, 3, None, "Europe/London",
        expected_stats=2, expected_stats_nulls=1, expected_stats_zeros=1,
    )
    assert problems == []
    assert info["stats"] == 2
    assert info["stats_nulls"] == 1
    assert info["stats_zeros"] == 1

    problems, _ = script.verify_db(
        db, 1, 3, None, "Europe/London", expected_stats=3,
        expected_stats_nulls=0, expected_stats_zeros=0,
    )
    assert any("İstatistik sayısı farklı" in problem for problem in problems)
    assert any("NULL istatistik sayısı farklı" in problem for problem in problems)
    assert any("0.0 istatistik sayısı farklı" in problem for problem in problems)


def test_verify_schema_matches_metadata_uses_memory_database(tmp_path):
    sqlalchemy = pytest.importorskip("sqlalchemy")
    from sqlalchemy import Column, Integer, MetaData, Table, Index
    from sqlalchemy import create_engine

    metadata = MetaData()
    table = Table("example", metadata, Column("id", Integer, primary_key=True))
    Index("ix_example_id", table.c.id)
    db = tmp_path / "schema.db"
    engine = create_engine(f"sqlite:///{db}")
    metadata.create_all(engine)
    engine.dispose()
    assert script.verify_schema_matches_metadata(db, metadata) == []

    con = sqlite3.connect(db)
    con.execute("CREATE TABLE unexpected (id INTEGER PRIMARY KEY)")
    con.commit()
    con.close()
    assert any("ORM metadata dışında" in item for item in script.verify_schema_matches_metadata(db, metadata))


# ------------------------------------------------------------------- terfi


def make_promote_files(tmp_path):
    prod = tmp_path / "football_engine.db"
    rebuild = tmp_path / "football_engine_rebuild.db"
    prod.write_bytes(b"old production database")
    rebuild.write_bytes(b"new rebuilt database")
    return prod, rebuild, tmp_path / "archive"


def test_do_promote_archives_old_db_and_activates_new_one(tmp_path):
    prod, rebuild, archive_dir = make_promote_files(tmp_path)
    old_hash = script.sha256_file(prod)
    new_hash = script.sha256_file(rebuild)

    result = script.do_promote(prod, rebuild, archive_dir, "old_pre_rebuild.db", old_hash)

    archived = archive_dir / "old_pre_rebuild.db"
    assert archived.read_bytes() == b"old production database"
    assert script.sha256_file(archived) == old_hash
    assert prod.read_bytes() == b"new rebuilt database"
    assert script.sha256_file(prod) == new_hash
    assert not rebuild.exists()
    assert result["archived_sha256"] == old_hash

    sha_file = archive_dir / "old_pre_rebuild.db.sha256"
    assert sha_file.read_text(encoding="utf-8") == f"{old_hash.lower()} *old_pre_rebuild.db\n"


def test_do_promote_refuses_wrong_hash_without_moving_anything(tmp_path):
    prod, rebuild, archive_dir = make_promote_files(tmp_path)

    with pytest.raises(script.RefusedError, match="SHA-256"):
        script.do_promote(prod, rebuild, archive_dir, "x.db", "0" * 64)

    assert prod.read_bytes() == b"old production database"
    assert rebuild.read_bytes() == b"new rebuilt database"
    assert not archive_dir.exists()


def test_do_promote_refuses_existing_archive_name(tmp_path):
    prod, rebuild, archive_dir = make_promote_files(tmp_path)
    archive_dir.mkdir()
    (archive_dir / "x.db").write_bytes(b"earlier archive")

    with pytest.raises(script.RefusedError, match="üzerine yazılmaz"):
        script.do_promote(prod, rebuild, archive_dir, "x.db", script.sha256_file(prod))

    assert (archive_dir / "x.db").read_bytes() == b"earlier archive"
    assert prod.exists() and rebuild.exists()


def test_do_promote_refuses_when_sidecar_files_exist(tmp_path):
    prod, rebuild, archive_dir = make_promote_files(tmp_path)
    (tmp_path / "football_engine.db-wal").write_bytes(b"x")

    with pytest.raises(script.RefusedError, match="artıkları"):
        script.do_promote(prod, rebuild, archive_dir, "x.db", script.sha256_file(prod))

    assert prod.exists() and rebuild.exists()


def test_do_promote_refuses_missing_files_and_same_file(tmp_path):
    prod, rebuild, archive_dir = make_promote_files(tmp_path)

    with pytest.raises(script.RefusedError):
        script.do_promote(prod, tmp_path / "missing.db", archive_dir, "x.db", "0" * 64)
    with pytest.raises(script.RefusedError, match="aynı dosya"):
        script.do_promote(prod, prod, archive_dir, "x.db", script.sha256_file(prod))

def test_verify_db_detects_duplicate_timestamped_stats(tmp_path):
    db = make_db(tmp_path / "duplicate_timestamped.db", sample_fixtures())
    con = sqlite3.connect(db)
    fixture_id = con.execute(
        "SELECT id FROM fixtures"
    ).fetchone()[0]

    con.executemany(
        """
        INSERT INTO fixture_stats
        (fixture_id, team_side, stat_name, stat_value,
         provider, period, collected_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (fixture_id, "home", "shots", 5.0, "provider_a",
             "full_time", "2026-08-14 12:00:00"),
            (fixture_id, "home", "shots", 6.0, "provider_a",
             "full_time", "2026-08-14 12:05:00"),
        ],
    )
    con.commit()
    con.close()

    problems, info = script.verify_db(
        db, 1, 3, None, "Europe/London"
    )

    assert info["duplicate_stats"] == 1
    assert any("Tekrarlı fixture_stats" in p for p in problems)

@pytest.mark.parametrize(
    "prod_sha256",
    [
        None,
        "a" * 63,
        "g" * 64,
    ],
    ids=[
        "missing-hash",
        "short-hash",
        "non-hex-hash",
    ],
)
def test_promote_rejects_invalid_hash_before_import_or_db_open(
    tmp_path, monkeypatch, prod_sha256
):
    csv_path = tmp_path / "input.csv"
    csv_path.write_text(
        "Date,Time,HomeTeam,AwayTeam,Div,B365H,B365D,B365A\n"
        "14/08/2026,19:30,A,B,T1,2.0,3.0,4.0\n",
        encoding="utf-8",
    )

    db_dir = tmp_path / "database"
    db_dir.mkdir()
    (db_dir / "football_engine.db").write_bytes(b"production")
    (db_dir / "football_engine_rebuild.db").write_bytes(b"rebuild")

    monkeypatch.setattr(script, "DB_DIR", db_dir)

    def unexpected_call(*args, **kwargs):
        pytest.fail("Geçersiz hash durumunda bu fonksiyon çağrılmamalı.")

    monkeypatch.setattr(script, "import_project", unexpected_call)
    monkeypatch.setattr(script, "open_readonly", unexpected_call)

    argv = [
        "--promote",
        "--no-compare",
        "--csv",
        str(csv_path),
    ]

    if prod_sha256 is not None:
        argv.extend(["--prod-sha256", prod_sha256])

    result = script.main(argv)

    assert result == script.EXIT_REFUSED
    assert (db_dir / "football_engine.db").read_bytes() == b"production"
    assert (db_dir / "football_engine_rebuild.db").read_bytes() == b"rebuild"