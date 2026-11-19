"""football-data.co.uk tarihsel ZIP arşivi için SALT-OKUNUR kapsam ve kalite denetimi.

Kullanım (depo kökünden):

    python scripts\\audit_football_data_archive.py
    python scripts\\audit_football_data_archive.py --archive-dir D:\\futSM_data_archive\\football_data\\raw
    python scripts\\audit_football_data_archive.py --compare-csv data\\historical_odds\\TR.csv

Güvenlik ilkeleri:
  * ZIP dosyaları yalnızca okunur; hiçbir dosya çıkarılmaz, değiştirilmez veya silinmez.
  * Veritabanına bağlanılmaz, ``src`` içe aktarılmaz.
  * Raporlar yalnızca ``--report-dir`` içine yazılır (varsayılan: arşiv klasörünün yanındaki
    ``reports``); proje dizinine ve ham arşive hiçbir şey yazılmaz.

Üretilen dosyalar: zip_inventory.csv (ZIP adı, boyut, SHA-256, CSV sayısı) ve
league_season_report.csv (her lig-sezon için satır sayısı, beklenen satır, tarih aralığı,
alan doluluk yüzdeleri).

"Beklenen satır" çift devreli lig varsayımıyla takım_sayısı x (takım_sayısı - 1) hesaplanır.
Play-off veya ayrılma formatlı ligler (ör. B1, SC0) ve devam eden sezonlar farklı çıkabilir;
bu bir hata değil, incelenecek bir işarettir.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import zipfile
from datetime import date, datetime
from pathlib import Path

DEFAULT_ARCHIVE = Path(r"D:\futSM_data_archive\football_data\raw")
DEFAULT_LEAGUES = ("T1", "E0", "D1", "SP1", "I1", "F1", "N1", "P1", "B1", "SC0", "G1")
SPECIAL_FORMAT_LEAGUES = {"B1", "SC0"}
MAX_PRINTED_ROWS = 40

# Her grup için alternatif sütun kümeleri (eski ve yeni adlandırmalar).
FIELD_GROUPS = {
    "sonuc": [("FTHG", "FTAG", "FTR")],
    "saat": [("Time",)],
    "b365_once": [("B365H", "B365D", "B365A")],
    "b365_kapanis": [("B365CH", "B365CD", "B365CA")],
    "pinnacle_once": [("PSH", "PSD", "PSA"), ("PH", "PD", "PA"), ("PPH", "PPD", "PPA")],
    "pinnacle_kapanis": [("PSCH", "PSCD", "PSCA"), ("PCH", "PCD", "PCA"), ("PPCH", "PPCD", "PPCA")],
    "ort_kapanis": [("AvgCH", "AvgCD", "AvgCA")],
    "xg": [("HxG", "AxG")],
    "sut": [("HS", "AS")],
    "isabetli_sut": [("HST", "AST")],
    "korner": [("HC", "AC")],
    "faul": [("HF", "AF")],
    "kart": [("HY", "AY", "HR", "AR")],
}
GROUP_ORDER = list(FIELD_GROUPS)


def out(message: str = "") -> None:
    print(message, flush=True)


def normalize_name(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def parse_date(value: str | None) -> date | None:
    value = (value or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def season_from_text(text: str) -> str | None:
    """'2025-2026' -> '2526', 'data_2526' -> '2526', '9394' -> '9394'."""
    for match in re.finditer(r"(?<!\d)((?:19|20)\d{2})[-_/]((?:19|20)\d{2})(?!\d)", text):
        if int(match.group(2)) == int(match.group(1)) + 1:
            return match.group(1)[2:] + match.group(2)[2:]
    for match in re.finditer(r"(?<!\d)(\d{2})(\d{2})(?!\d)", text):
        first, second = int(match.group(1)), int(match.group(2))
        if second - first == 1 or (first == 99 and second == 0):
            return match.group(1) + match.group(2)
    return None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def decode_bytes(raw: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


def read_valid_rows(text: str) -> tuple[list[str], list[dict]]:
    """Başlıkları ve geçerli maç satırlarını döndürür (takımları ve tarihi olan satırlar)."""
    reader = csv.DictReader(text.splitlines())
    fieldnames = [str(name).strip() for name in (reader.fieldnames or []) if name is not None]
    rows = []
    for raw in reader:
        row = {
            str(key).strip(): (value.strip() if isinstance(value, str) else value)
            for key, value in raw.items()
            if key is not None
        }
        home = row.get("HomeTeam") or row.get("Home") or ""
        away = row.get("AwayTeam") or row.get("Away") or ""
        if home and away and parse_date(row.get("Date")) is not None:
            row["_home"], row["_away"] = home, away
            rows.append(row)
    return fieldnames, rows


def group_fill_pct(rows: list[dict], alternatives: list[tuple]) -> int | None:
    """Alternatiflerden en dolu olanın, tüm sütunları dolu satır yüzdesi; sütun yoksa None."""
    if not rows:
        return None
    best = None
    for columns in alternatives:
        if not all(column in rows[0] for column in columns):
            continue
        filled = sum(1 for r in rows if all((r.get(c) or "").strip() for c in columns))
        pct = round(filled / len(rows) * 100)
        best = pct if best is None else max(best, pct)
    return best


def analyze_text(text: str) -> dict:
    fieldnames, rows = read_valid_rows(text)
    teams = {normalize_name(r["_home"]) for r in rows} | {normalize_name(r["_away"]) for r in rows}
    dates = [parse_date(r.get("Date")) for r in rows]
    keys = [(d, normalize_name(r["_home"]), normalize_name(r["_away"])) for d, r in zip(dates, rows)]
    n_teams = len(teams)
    result = {
        "columns": len(fieldnames),
        "rows": len(rows),
        "teams": n_teams,
        "expected_rows": n_teams * (n_teams - 1),
        "date_min": min(dates).isoformat() if dates else "",
        "date_max": max(dates).isoformat() if dates else "",
        "duplicates": len(keys) - len(set(keys)),
        "team_names": sorted(teams),
    }
    result["row_diff"] = result["rows"] - result["expected_rows"]
    for group, alternatives in FIELD_GROUPS.items():
        result[group] = group_fill_pct(rows, alternatives)
    return result


def row_keys(text: str) -> set[tuple]:
    _, rows = read_valid_rows(text)
    return {
        (
            parse_date(r.get("Date")).isoformat(),
            normalize_name(r["_home"]),
            normalize_name(r["_away"]),
            (r.get("FTHG") or "").strip(),
            (r.get("FTAG") or "").strip(),
        )
        for r in rows
    }


def scan_archive(archive_dir: Path) -> tuple[list[dict], list[dict], list[str]]:
    """ZIP'leri çıkarmadan tarar. Dönüş: (envanter, lig-sezon kayıtları, uyarılar)."""
    inventory, records, warnings = [], [], []
    zip_paths = sorted(Path(archive_dir).glob("*.zip"))
    for zip_path in zip_paths:
        try:
            with zipfile.ZipFile(zip_path) as archive:
                members = [i for i in archive.infolist() if not i.is_dir() and i.filename.lower().endswith(".csv")]
                inventory.append(
                    {
                        "zip": zip_path.name,
                        "bytes": zip_path.stat().st_size,
                        "sha256": sha256_file(zip_path),
                        "csv_entries": len(members),
                    }
                )
                for info in members:
                    season = season_from_text(zip_path.name) or season_from_text(info.filename)
                    if season is None:
                        warnings.append(f"Sezon kodu çıkarılamadı: {zip_path.name}/{info.filename}")
                        season = "?"
                    raw = archive.read(info)
                    text, encoding = decode_bytes(raw)
                    record = analyze_text(text)
                    record.update(
                        {
                            "zip": zip_path.name,
                            "member": info.filename,
                            "league": Path(info.filename).stem.upper(),
                            "season": season,
                            "encoding": encoding,
                            "member_sha256": sha256_bytes(raw),
                        }
                    )
                    if record["rows"] == 0:
                        warnings.append(f"Geçerli maç satırı yok: {zip_path.name}/{info.filename}")
                    records.append(record)
        except zipfile.BadZipFile:
            warnings.append(f"Bozuk ZIP: {zip_path.name}")
    return inventory, records, warnings


def write_reports(report_dir: Path, inventory: list[dict], records: list[dict]) -> tuple[Path, Path]:
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    inventory_path = report_dir / "zip_inventory.csv"
    report_path = report_dir / "league_season_report.csv"

    with inventory_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["zip", "bytes", "sha256", "csv_entries"])
        writer.writeheader()
        writer.writerows(inventory)

    columns = (
        ["zip", "member", "league", "season", "encoding", "rows", "teams", "expected_rows", "row_diff",
         "date_min", "date_max", "columns", "duplicates"]
        + GROUP_ORDER
        + ["member_sha256"]
    )
    with report_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for record in sorted(records, key=lambda r: (r["league"], r["season"])):
            writer.writerow({k: ("" if v is None else v) for k, v in record.items()})
    return inventory_path, report_path


def season_sort_key(code: str) -> int:
    if not code.isdigit():
        return 10**6
    first = int(code[:2])
    return first + (100 if first < 50 else 0)


def print_summary(inventory, records, warnings, leagues, compare_csv=None):
    total_bytes = sum(i["bytes"] for i in inventory)
    out(f"ZIP sayısı: {len(inventory)} | toplam boyut: {total_bytes / 1024 / 1024:.2f} MB | "
        f"CSV girdisi: {sum(i['csv_entries'] for i in inventory)}")

    all_seasons = sorted({r["season"] for r in records if r["season"] != "?"}, key=season_sort_key)
    out(f"Sezonlar ({len(all_seasons)}): {all_seasons[0] if all_seasons else '-'} ... "
        f"{all_seasons[-1] if all_seasons else '-'}")

    out("\n== HEDEF LİG KAPSAMI ==")
    expected_total = found_total = 0
    for league in leagues:
        present = {r["season"] for r in records if r["league"] == league}
        missing = [s for s in all_seasons if s not in present]
        expected_total += len(all_seasons)
        found_total += len(all_seasons) - len(missing)
        out(f"{league:4s} {len(all_seasons) - len(missing):2d}/{len(all_seasons)}  eksik: {missing or '-'}")
    out(f"Toplam: {found_total}/{expected_total} lig-sezon mevcut, {expected_total - found_total} eksik")

    out("\n== SATIR SAYISI İNCELEMESİ (hedef ligler; satır != takım x (takım-1)) ==")
    flagged = [
        r for r in sorted(records, key=lambda r: (r["league"], season_sort_key(r["season"])))
        if r["league"] in leagues and r["row_diff"] != 0
    ]
    for r in flagged[:MAX_PRINTED_ROWS]:
        note = " (play-off/ayrılma formatı olabilir)" if r["league"] in SPECIAL_FORMAT_LEAGUES else ""
        out(f"{r['league']:4s} {r['season']}  satır={r['rows']:3d} takım={r['teams']:2d} "
            f"beklenen={r['expected_rows']:3d} fark={r['row_diff']:+d}{note}")
    if len(flagged) > MAX_PRINTED_ROWS:
        out(f"... ve {len(flagged) - MAX_PRINTED_ROWS} kayıt daha (tam liste league_season_report.csv)")
    if not flagged:
        out("Tüm hedef ligler beklenen satır sayısıyla uyumlu.")

    out("\n== T1 (Süper Lig) ALAN DOLULUĞU (%) ==")
    header = ["sezon", "satır", "takım", "beklenen"] + [g[:11] for g in GROUP_ORDER]
    out("  ".join(f"{h:>7s}" for h in header))
    for r in sorted((r for r in records if r["league"] == "T1"), key=lambda r: season_sort_key(r["season"])):
        cells = [r["season"], str(r["rows"]), str(r["teams"]), str(r["expected_rows"])]
        cells += ["-" if r[g] is None else str(r[g]) for g in GROUP_ORDER]
        out("  ".join(f"{c:>7s}" for c in cells))

    encodings = {}
    for r in records:
        encodings[r["encoding"]] = encodings.get(r["encoding"], 0) + 1
    out(f"\nKodlamalar: {encodings}")
    dup = [r for r in records if r["duplicates"] > 0]
    out(f"Yinelenen (tarih, ev, deplasman) içeren dosya sayısı: {len(dup)}")
    for r in dup[:10]:
        out(f"  {r['zip']}/{r['member']}: {r['duplicates']} yinelenen")
    if warnings:
        out("\n== UYARILAR ==")
        for w in warnings[:MAX_PRINTED_ROWS]:
            out(f"  - {w}")

    if compare_csv is not None:
        compare_with_file(Path(compare_csv), records, leagues[0])


def compare_with_file(csv_path: Path, records: list[dict], league: str) -> None:
    """Yerel bir CSV'nin (ör. TR.csv) arşivdeki hangi girdiyle örtüştüğünü bulur."""
    out(f"\n== {csv_path.name} KÖKEN KARŞILAŞTIRMASI ({league}) ==")
    if not csv_path.is_file():
        out(f"Dosya bulunamadı: {csv_path}")
        return
    local_hash = sha256_file(csv_path)
    local_text, _ = decode_bytes(csv_path.read_bytes())
    local_keys = row_keys(local_text)
    out(f"Yerel dosya SHA-256: {local_hash} | geçerli satır: {len(local_keys)}")

    identical = [r for r in records if r["member_sha256"] == local_hash]
    if identical:
        for r in identical:
            out(f"BİREBİR AYNI: {r['zip']}/{r['member']}")
        return

    best = None
    for r in records:
        if r["league"] != league:
            continue
        # Girdinin satır anahtarlarını yeniden okumak için ZIP açılır (yalnızca okuma).
        archive_dir = Path(r["_archive_dir"])
        with zipfile.ZipFile(archive_dir / r["zip"]) as archive:
            text, _ = decode_bytes(archive.read(r["member"]))
        overlap = len(local_keys & row_keys(text))
        if best is None or overlap > best[0]:
            best = (overlap, r)
    if best is None or best[0] == 0:
        out("Arşivde bu dosyayla örtüşen bir girdi bulunamadı.")
    else:
        out(f"Birebir aynı değil; en yakın girdi: {best[1]['zip']}/{best[1]['member']} "
            f"(satır örtüşmesi {best[0]}/{len(local_keys)}). Arşiv sonradan güncellenmiş olabilir.")


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="football-data.co.uk ZIP arşivi için salt-okunur denetim.")
    parser.add_argument("--archive-dir", default=str(DEFAULT_ARCHIVE))
    parser.add_argument("--report-dir", default=None, help="Varsayılan: arşiv klasörünün yanındaki 'reports'.")
    parser.add_argument("--leagues", default=",".join(DEFAULT_LEAGUES))
    parser.add_argument("--compare-csv", default=None, help="Örn. data\\historical_odds\\TR.csv")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)

    archive_dir = Path(args.archive_dir)
    if not archive_dir.is_dir():
        out(f"Arşiv klasörü bulunamadı: {archive_dir}")
        return 2
    report_dir = Path(args.report_dir) if args.report_dir else archive_dir.parent / "reports"
    leagues = [x.strip().upper() for x in args.leagues.split(",") if x.strip()]

    inventory, records, warnings = scan_archive(archive_dir)
    if not inventory:
        out(f"Klasörde ZIP dosyası yok: {archive_dir}")
        return 2
    for record in records:
        record["_archive_dir"] = str(archive_dir)

    inventory_path, report_path = write_reports(report_dir, inventory, records)
    print_summary(inventory, records, warnings, leagues, args.compare_csv)
    out(f"\nRaporlar yazıldı:\n  {inventory_path}\n  {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
