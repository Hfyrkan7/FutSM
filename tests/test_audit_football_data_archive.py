"""scripts/audit_football_data_archive.py testleri (yalnızca geçici dosyalar)."""

import hashlib
import importlib.util
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_football_data_archive.py"
_spec = importlib.util.spec_from_file_location("audit_fd_archive", SCRIPT)
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)

HEADER = "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,B365H,B365D,B365A\n"


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path


def test_season_code_parsing():
    assert audit.season_from_text("all-euro-data-2025-2026.zip") == "2526"
    assert audit.season_from_text("data_9394.zip") == "9394"
    assert audit.season_from_text("mmz4281/9900/T1.csv") == "9900"
    assert audit.season_from_text("mmz4281/2526/T1.csv") == "2526"
    assert audit.season_from_text("notes_2025.zip") is None


def test_analyze_text_counts_rows_teams_expected_and_fill():
    text = (
        HEADER
        + "T1,01/09/2025,17:00,A,B,1,0,H,2.0,3.0,4.0\n"
        + "T1,02/09/2025,17:00,B,A,0,0,D,2.0,3.0,\n"        # B365A boş
        + "T1,02/09/2025,17:00,B,A,0,0,D,2.0,3.0,\n"        # yinelenen
        + ",,,,,,,,,,\n"                                     # boş satır sayılmaz
    )

    result = audit.analyze_text(text)

    assert (result["rows"], result["teams"], result["expected_rows"]) == (3, 2, 2)
    assert result["row_diff"] == 1
    assert result["duplicates"] == 1
    assert result["date_min"] == "2025-09-01" and result["date_max"] == "2025-09-02"
    assert result["b365_once"] == 33  # 3 satırdan 1'i tam dolu
    assert result["sonuc"] == 100
    assert result["xg"] is None       # sütun yok


def test_scan_handles_cp1252_blank_rows_bad_zip_and_non_csv_members(tmp_path):
    latin = (HEADER + "T1,01/09/2025,17:00,Göztepe,Fenerbahçe,1,0,H,2.0,3.0,4.0\n").encode("cp1252")
    make_zip(tmp_path / "all-euro-data-2025-2026.zip", {"T1.csv": latin, "notes.txt": "x"})
    (tmp_path / "bozuk_2020-2021.zip").write_bytes(b"not a zip")

    inventory, records, warnings = audit.scan_archive(tmp_path)

    assert [i["csv_entries"] for i in inventory] == [1]
    assert records[0]["encoding"] == "cp1252"
    assert records[0]["season"] == "2526" and records[0]["league"] == "T1"
    assert any("Bozuk ZIP" in w for w in warnings)
    assert len(inventory[0]["sha256"]) == 64


def test_main_is_read_only_and_finds_identical_local_csv(tmp_path):
    archive_dir = tmp_path / "raw"
    archive_dir.mkdir()
    csv_text = HEADER + "T1,01/09/2025,17:00,A,B,1,0,H,2.0,3.0,4.0\n"
    zip_path = make_zip(archive_dir / "all-euro-data-2026-2027.zip", {"T1.csv": csv_text})
    local = tmp_path / "TR.csv"
    local.write_text(csv_text, encoding="utf-8")
    before = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    code = audit.main([
        "--archive-dir", str(archive_dir),
        "--report-dir", str(tmp_path / "reports"),
        "--leagues", "T1",
        "--compare-csv", str(local),
    ])

    assert code == 0
    assert hashlib.sha256(zip_path.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in archive_dir.iterdir()) == ["all-euro-data-2026-2027.zip"]
    assert (tmp_path / "reports" / "zip_inventory.csv").is_file()
    assert (tmp_path / "reports" / "league_season_report.csv").is_file()


def test_main_returns_usage_error_for_missing_or_empty_archive(tmp_path):
    assert audit.main(["--archive-dir", str(tmp_path / "yok")]) == 2
    (tmp_path / "bos").mkdir()
    assert audit.main(["--archive-dir", str(tmp_path / "bos")]) == 2
