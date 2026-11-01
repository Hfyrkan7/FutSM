"""FutSM Faz 5: TR.csv -> temiz rebuild veritabanı -> doğrulama -> (ayrı onayla) üretime terfi.

Kullanım (depo kökünden, ``D:\\futSM``):

    python scripts\\load_tr_csv.py                 # rebuild DB'yi kur ve doğrula
    python scripts\\load_tr_csv.py --verify-only   # mevcut rebuild DB'yi yalnızca doğrula
    python scripts\\load_tr_csv.py --promote       # ayrı onayla üretime geçir

Güvenlik ilkeleri:
  * Varsayılan çalıştırma üretim DB'sine (football_engine.db) hiçbir şekilde dokunmaz;
    başında ve sonunda SHA-256 değerini karşılaştırarak bunu kanıtlar.
  * Hedef DB adı (DB_NAME), hiçbir ``src`` modülü içe aktarılmadan önce ayarlanır.
  * Beklenen fikstür/oran sayıları CSV'den bağımsız hesaplanır (sabit sayı yok).
  * ``skipped > 0`` başarısızlıktır; yükleme sessizce başarılı sayılmaz.
  * Doğrulama yükleyici dönüş değerine değil, salt-okunur açılan DB içeriğine dayanır.
  * Eski DB silinmez; ``database/archive`` altına taşınır, SHA-256 ile doğrulanır.
  * Terfi sırasında bir adım başarısız olursa otomatik geri alma YAPILMAZ; durum ve
    elle geri dönüş komutları yazdırılır.

Çıkış kodları: 0 başarı, 1 doğrulama/yükleme başarısız, 2 güvenlik nedeniyle reddedildi,
3 kritik hata (terfi sırasında; operatör müdahalesi gerekir).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
DB_DIR = ROOT / "database"
ARCHIVE_DIR = DB_DIR / "archive"
DEFAULT_CSV = ROOT / "data" / "historical_odds" / "TR.csv"

PRODUCTION_DB_NAME = "football_engine.db"
DEFAULT_REBUILD_DB_NAME = "football_engine_rebuild.db"
DEFAULT_COMPARE_DB_NAME = "scratch_loadtest.db"
KNOWN_PRODUCTION_SHA256 = (
    "A53B8234C05CDAF0EEEA9B49CCB9FE7C02F29F39A3D803C31DE50AF0187595F0"
)

DEFAULT_SOURCE = "football_data"
DEFAULT_SEASON = "2026-2027"
DEFAULT_TIMEZONE = "Europe/London"
CONFIRMATION_WORD = "PROMOTE"

EXIT_OK = 0
EXIT_VERIFY_FAILED = 1
EXIT_REFUSED = 2
EXIT_CRITICAL = 3

ODDS_TOLERANCE = 1e-9
MAX_PRINTED_PROBLEMS = 40


class RefusedError(Exception):
    """Güvenlik nedeniyle işlem başlamadan reddedildi; hiçbir şey değişmedi."""


class CriticalError(Exception):
    """Terfi sırasında kritik hata; operatör müdahalesi gerekir."""


def out(message: str = "") -> None:
    print(message, flush=True)


# --------------------------------------------------------------------------
# Yardımcılar (yalnızca standart kütüphane; src içe aktarılmaz)
# --------------------------------------------------------------------------


def normalize_text(value: str | None) -> str | None:
    """Yükleyicideki _normalize_text ile aynı kural: boşlukları sadeleştir, casefold."""
    if value is None:
        return None
    return re.sub(r"\s+", " ", value.strip()).casefold()


def parse_date(value: str) -> date:
    value = value.strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Desteklenmeyen maç tarihi: {value!r}")


def check_time(value: str | None) -> None:
    value = (value or "00:00").strip()
    if not value:
        return
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            datetime.strptime(value, fmt)
            return
        except ValueError:
            continue
    raise ValueError(f"Desteklenmeyen maç saati: {value!r}")


def opt_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return int(value.strip())


def opt_float(value: str | None) -> float | None:
    """Yükleyicinin (Faz 4b) katı oran kuralıyla aynı: boş None, geçersiz ValueError."""
    if value is None or not value.strip():
        return None
    odds = float(value.strip().replace(",", "."))
    if not math.isfinite(odds) or odds <= 1.0:
        raise ValueError("Oran 1.0'dan büyük ve sonlu olmalıdır.")
    return odds


def clean_row(row: dict) -> dict:
    return {
        str(key).strip(): value.strip() if isinstance(value, str) else value
        for key, value in row.items()
        if key is not None
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def sidecar_files(db_path: Path) -> list[Path]:
    db_path = Path(db_path)
    found = []
    for suffix in ("-wal", "-shm", "-journal"):
        candidate = db_path.with_name(db_path.name + suffix)
        if candidate.exists():
            found.append(candidate)
    return found


def open_readonly(db_path: Path) -> sqlite3.Connection:
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"Veritabanı dosyası bulunamadı: {path}")
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def parse_db_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def resolve_db_path(value: str) -> Path:
    path = Path(value)
    if len(path.parts) == 1:
        return DB_DIR / path
    return path


def print_problems(problems: list[str], limit: int = MAX_PRINTED_PROBLEMS) -> None:
    for problem in problems[:limit]:
        out(f"  - {problem}")
    if len(problems) > limit:
        out(f"  ... ve {len(problems) - limit} sorun daha.")


# --------------------------------------------------------------------------
# CSV'den bağımsız beklenen sayılar
# --------------------------------------------------------------------------


def analyze_csv(csv_path: Path, odds_columns: dict, league: str | None = None) -> dict:
    """CSV'den beklenen benzersiz fikstür ve oran sayısını hesaplar.

    Yükleyiciyi çağırmaz. Yükleyicinin atlayacağı satırlar ``problems`` içinde raporlanır.
    """
    fixture_keys: set = set()
    odds_keys: set = set()
    problems: list[str] = []
    rows = 0

    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")

        for line_number, raw_row in enumerate(reader, start=2):
            rows += 1
            row = clean_row(raw_row)
            try:
                home = (row.get("HomeTeam") or row.get("home_team") or "").strip()
                away = (row.get("AwayTeam") or row.get("away_team") or "").strip()
                row_league = (league or row.get("Div") or row.get("League") or "").strip()
                if not home or not away or not row_league:
                    raise ValueError("Ev sahibi, deplasman veya lig bilgisi eksik.")

                date_value = row.get("Date") or row.get("date")
                if not date_value:
                    raise ValueError("Date sütunu boş.")
                match_date = parse_date(date_value)
                check_time(row.get("Time") or row.get("time"))

                home_goals = opt_int(row.get("FTHG") or row.get("home_goals"))
                away_goals = opt_int(row.get("FTAG") or row.get("away_goals"))
                if (home_goals is None) != (away_goals is None):
                    raise ValueError("Skorların ikisi de dolu veya ikisi de boş olmalı.")

                row_odds = []
                for column, odds_info in odds_columns.items():
                    if column not in row:
                        continue
                    if opt_float(row.get(column)) is not None:
                        row_odds.append(tuple(odds_info))

                external = (row.get("MatchID") or row.get("external_id") or "").strip()
                if external:
                    key = ("id", external)
                else:
                    key = (normalize_text(home), normalize_text(away), match_date.isoformat())
            except (ValueError, TypeError) as exc:
                problems.append(f"CSV satır {line_number}: {exc}")
                continue

            fixture_keys.add(key)
            for odds_info in row_odds:
                odds_keys.add((key,) + odds_info)

    return {
        "rows": rows,
        "fixtures": len(fixture_keys),
        "odds": len(odds_keys),
        "problems": problems,
    }


# --------------------------------------------------------------------------
# Salt-okunur DB doğrulaması ve karşılaştırma
# --------------------------------------------------------------------------


def load_db_snapshot(db_path: Path, timezone_name: str) -> dict:
    """DB'yi salt-okunur okur; maçları (ev sahibi, deplasman, yerel tarih) ile anahtarlar."""
    tz = ZoneInfo(timezone_name)
    con = open_readonly(db_path)
    try:
        fixtures: dict = {}
        id_to_key: dict = {}
        duplicate_fixtures: list = []

        for fid, home, away, league, season, kickoff, hg, ag in con.execute(
            "SELECT id, home_team, away_team, league, season, kickoff_utc, "
            "home_goals, away_goals FROM fixtures ORDER BY id"
        ):
            kickoff_dt = parse_db_datetime(kickoff)
            key = (
                normalize_text(home),
                normalize_text(away),
                kickoff_dt.astimezone(tz).date().isoformat(),
            )
            id_to_key[fid] = key
            if key in fixtures:
                duplicate_fixtures.append(key)
                continue
            fixtures[key] = {
                "league": league,
                "season": season,
                "kickoff": kickoff_dt,
                "home_goals": hg,
                "away_goals": ag,
                "odds": {},
            }

        duplicate_odds: list = []
        orphan_odds = 0
        for fid, bookmaker, market, selection, odds, captured_at in con.execute(
            "SELECT fixture_id, bookmaker, market, selection, odds, captured_at "
            "FROM odds_snapshots ORDER BY id"
        ):
            key = id_to_key.get(fid)
            if key is None:
                orphan_odds += 1
                continue
            odds_key = (bookmaker, market, selection)
            if odds_key in fixtures[key]["odds"]:
                duplicate_odds.append((key, odds_key))
                continue
            fixtures[key]["odds"][odds_key] = (float(odds), parse_db_datetime(captured_at))

        return {
            "fixtures": fixtures,
            "duplicate_fixtures": duplicate_fixtures,
            "duplicate_odds": duplicate_odds,
            "orphan_odds": orphan_odds,
        }
    finally:
        con.close()


def describe_key(key: tuple) -> str:
    return f"{key[0]} - {key[1]} ({key[2]})"


def compare_snapshots(name_a: str, snap_a: dict, name_b: str, snap_b: dict) -> list[str]:
    """İki DB içeriğini kimlik kullanmadan karşılaştırır; her farkı açıkça yazar."""
    problems: list[str] = []

    for name, snap in ((name_a, snap_a), (name_b, snap_b)):
        for key in snap["duplicate_fixtures"]:
            problems.append(
                f"{name}: aynı maç için birden fazla kayıt (belirsiz eşleşme): {describe_key(key)}"
            )
        for key, odds_key in snap["duplicate_odds"]:
            problems.append(
                f"{name}: aynı oran anahtarı için birden fazla kayıt: {describe_key(key)} {odds_key}"
            )
        if snap["orphan_odds"]:
            problems.append(f"{name}: maçı bulunmayan {snap['orphan_odds']} oran kaydı var.")

    keys_a = set(snap_a["fixtures"])
    keys_b = set(snap_b["fixtures"])

    for key in sorted(keys_a - keys_b):
        problems.append(f"Yalnızca {name_a} içinde var: {describe_key(key)}")
    for key in sorted(keys_b - keys_a):
        problems.append(f"Yalnızca {name_b} içinde var: {describe_key(key)}")

    for key in sorted(keys_a & keys_b):
        fix_a = snap_a["fixtures"][key]
        fix_b = snap_b["fixtures"][key]
        label = describe_key(key)

        for field in ("kickoff", "home_goals", "away_goals", "league", "season"):
            if fix_a[field] != fix_b[field]:
                problems.append(
                    f"{label}: {field} farklı ({name_a}={fix_a[field]!r}, {name_b}={fix_b[field]!r})"
                )

        odds_a = fix_a["odds"]
        odds_b = fix_b["odds"]
        for odds_key in sorted(set(odds_a) - set(odds_b)):
            problems.append(f"{label}: oran yalnızca {name_a} içinde var {odds_key}")
        for odds_key in sorted(set(odds_b) - set(odds_a)):
            problems.append(f"{label}: oran yalnızca {name_b} içinde var {odds_key}")
        for odds_key in sorted(set(odds_a) & set(odds_b)):
            value_a, captured_a = odds_a[odds_key]
            value_b, captured_b = odds_b[odds_key]
            if abs(value_a - value_b) > ODDS_TOLERANCE:
                problems.append(
                    f"{label}: oran değeri farklı {odds_key} ({name_a}={value_a}, {name_b}={value_b})"
                )
            if captured_a != captured_b:
                problems.append(
                    f"{label}: captured_at farklı {odds_key} "
                    f"({name_a}={captured_a.isoformat()}, {name_b}={captured_b.isoformat()})"
                )

    return problems


def verify_db(
    db_path: Path,
    expected_fixtures: int,
    expected_odds: int,
    compare_path: Path | None,
    timezone_name: str,
) -> tuple[list[str], dict]:
    """Rebuild DB'yi salt-okunur doğrular: bütünlük, sayılar ve referans DB karşılaştırması."""
    problems: list[str] = []

    con = open_readonly(db_path)
    try:
        integrity = [row[0] for row in con.execute("PRAGMA integrity_check")]
        if integrity != ["ok"]:
            problems.append(f"PRAGMA integrity_check başarısız: {integrity[:3]}")

        fk_violations = list(con.execute("PRAGMA foreign_key_check"))
        if fk_violations:
            problems.append(f"Yabancı anahtar ihlali sayısı: {len(fk_violations)}")

        fixtures = con.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0]
        odds = con.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0]
        leagues = [r[0] for r in con.execute("SELECT DISTINCT league FROM fixtures ORDER BY 1")]
        seasons = [r[0] for r in con.execute("SELECT DISTINCT season FROM fixtures ORDER BY 1")]
    finally:
        con.close()

    info = {"fixtures": fixtures, "odds": odds, "leagues": leagues, "seasons": seasons}

    if fixtures != expected_fixtures:
        problems.append(f"Fikstür sayısı farklı: DB={fixtures}, beklenen={expected_fixtures}")
    if odds != expected_odds:
        problems.append(f"Oran sayısı farklı: DB={odds}, beklenen={expected_odds}")

    if compare_path is not None:
        snap_new = load_db_snapshot(db_path, timezone_name)
        snap_ref = load_db_snapshot(compare_path, timezone_name)
        problems.extend(
            compare_snapshots(Path(db_path).name, snap_new, Path(compare_path).name, snap_ref)
        )

    return problems, info


# --------------------------------------------------------------------------
# Hedef güvenliği ve terfi (dosya işlemleri; src içe aktarılmaz)
# --------------------------------------------------------------------------


def check_rebuild_name(rebuild_name: str, compare_name: str | None = None) -> None:
    """Rebuild adının üretim veya referans DB'ye çözümlenmesini engeller."""
    if Path(rebuild_name).name != rebuild_name or "/" in rebuild_name or "\\" in rebuild_name:
        raise RefusedError(f"--rebuild-db-name yalnızca dosya adı olmalıdır: {rebuild_name!r}")
    if not rebuild_name.lower().endswith(".db"):
        raise RefusedError("--rebuild-db-name .db ile bitmelidir.")
    if rebuild_name.lower() == PRODUCTION_DB_NAME.lower():
        raise RefusedError("Rebuild hedefi üretim veritabanıyla (football_engine.db) aynı olamaz.")
    if compare_name and rebuild_name.lower() == Path(compare_name).name.lower():
        raise RefusedError("Rebuild hedefi karşılaştırma (scratch) DB'siyle aynı olamaz.")


def do_promote(
    prod_path: Path,
    rebuild_path: Path,
    archive_dir: Path,
    archive_name: str,
    expected_prod_sha256: str,
) -> dict:
    """Eski üretim DB'yi arşivler, hash'ini doğrular ve rebuild DB'yi üretim adına taşır.

    Hiçbir dosya silinmez. İlk taşımadan önceki her hata RefusedError'dır (hiçbir şey
    değişmemiştir). Sonrasındaki hatalar CriticalError'dır ve otomatik geri alma yapılmaz.
    """
    prod_path = Path(prod_path)
    rebuild_path = Path(rebuild_path)
    archive_dir = Path(archive_dir)

    if not prod_path.is_file():
        raise RefusedError(f"Üretim DB bulunamadı: {prod_path}")
    if not rebuild_path.is_file():
        raise RefusedError(f"Rebuild DB bulunamadı: {rebuild_path}")
    if prod_path.resolve() == rebuild_path.resolve():
        raise RefusedError("Üretim ve rebuild DB aynı dosyaya çözümleniyor.")
    if Path(archive_name).name != archive_name or not archive_name:
        raise RefusedError(f"Arşiv adı yalnızca dosya adı olmalıdır: {archive_name!r}")

    for path in (prod_path, rebuild_path):
        leftovers = sidecar_files(path)
        if leftovers:
            names = ", ".join(p.name for p in leftovers)
            raise RefusedError(
                f"{path.name} için açık işlem artıkları var ({names}); "
                "dosyayı kullanan programları kapatıp tekrar deneyin."
            )

    archive_path = archive_dir / archive_name
    sha_path = archive_path.with_name(archive_path.name + ".sha256")
    if archive_path.exists() or sha_path.exists():
        raise RefusedError(f"Arşivde aynı ad zaten var, üzerine yazılmaz: {archive_path}")

    prod_hash = sha256_file(prod_path)
    if prod_hash != expected_prod_sha256.strip().upper():
        raise RefusedError(
            "Üretim DB SHA-256 değeri beklenenle uyuşmuyor; terfi yapılmadı.\n"
            f"  beklenen: {expected_prod_sha256.strip().upper()}\n"
            f"  bulunan : {prod_hash}"
        )
    rebuild_hash = sha256_file(rebuild_path)

    archive_dir.mkdir(parents=True, exist_ok=True)

    try:
        prod_path.rename(archive_path)
    except OSError as exc:
        raise RefusedError(
            f"Üretim DB taşınamadı ({exc}). Dosya başka bir program tarafından açık olabilir. "
            "Hiçbir dosya taşınmadı."
        ) from exc

    archived_hash = sha256_file(archive_path)
    if archived_hash != prod_hash:
        raise CriticalError(
            "Arşivlenen dosyanın SHA-256 değeri taşımadan önceki değerle uyuşmuyor!\n"
            f"  önce : {prod_hash}\n  sonra: {archived_hash}\n"
            "Yeni DB ETKİNLEŞTİRİLMEDİ. Üretim DB şu an arşiv konumundadır:\n"
            f"  {archive_path}\n"
            "Geri almak için (kontrol ettikten sonra):\n"
            f"  Move-Item -LiteralPath '{archive_path}' -Destination '{prod_path}'"
        )

    try:
        sha_path.write_text(f"{prod_hash.lower()} *{archive_path.name}\n", encoding="utf-8")
    except OSError as exc:
        raise CriticalError(
            f".sha256 dosyası yazılamadı ({exc}). Eski DB arşivde: {archive_path}. "
            f"Yeni DB henüz {rebuild_path.name} adında; üretim adı şu an boş."
        ) from exc

    try:
        rebuild_path.rename(prod_path)
    except OSError as exc:
        raise CriticalError(
            f"Rebuild DB üretim adına taşınamadı ({exc}).\n"
            f"Eski DB arşivde: {archive_path}\n"
            f"Yeni DB şu anda: {rebuild_path}\n"
            f"Üretim adı ({prod_path.name}) şu an BOŞ. Elle tamamlamak için:\n"
            f"  Move-Item -LiteralPath '{rebuild_path}' -Destination '{prod_path}'\n"
            "Ya da eski DB'yi geri almak için:\n"
            f"  Move-Item -LiteralPath '{archive_path}' -Destination '{prod_path}'"
        ) from exc

    new_hash = sha256_file(prod_path)
    if new_hash != rebuild_hash:
        raise CriticalError(
            "Yeni üretim DB'nin SHA-256 değeri rebuild DB ile uyuşmuyor! "
            f"({rebuild_hash} -> {new_hash}). Dosyaları elle inceleyin; "
            f"eski DB arşivde: {archive_path}"
        )

    return {
        "archive_path": archive_path,
        "sha256_path": sha_path,
        "archived_sha256": archived_hash,
        "new_production_sha256": new_hash,
    }


# --------------------------------------------------------------------------
# Komut satırı ve akışlar
# --------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="TR.csv'yi temiz bir rebuild DB'ye yükler, doğrular ve (ayrı onayla) üretime geçirir.",
    )
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="Yüklenecek CSV dosyası.")
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--season", default=DEFAULT_SEASON)
    parser.add_argument("--timezone", default=DEFAULT_TIMEZONE, help="CSV saatlerinin saat dilimi.")
    parser.add_argument("--rebuild-db-name", default=DEFAULT_REBUILD_DB_NAME)
    parser.add_argument(
        "--allow-existing",
        action="store_true",
        help="Var olan rebuild DB'yi silmeden üzerine (idempotent) yüklemeye izin verir.",
    )
    parser.add_argument("--expect-fixtures", type=int, help="CSV'den hesaplanan değer yerine bu sayıyı bekle.")
    parser.add_argument("--expect-odds", type=int, help="CSV'den hesaplanan değer yerine bu sayıyı bekle.")
    parser.add_argument(
        "--compare-db",
        default=DEFAULT_COMPARE_DB_NAME,
        help="Karşılaştırma referansı DB (varsayılan: scratch_loadtest.db).",
    )
    parser.add_argument("--no-compare", action="store_true", help="Referans DB karşılaştırmasını atla.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--promote", action="store_true", help="Doğrulanmış rebuild DB'yi üretime geçir.")
    mode.add_argument("--verify-only", action="store_true", help="Yüklemeden, mevcut rebuild DB'yi doğrula.")
    parser.add_argument("--prod-sha256", default=KNOWN_PRODUCTION_SHA256, help="Beklenen eski üretim DB SHA-256.")
    parser.add_argument("--archive-name", default=None, help="Arşiv dosya adı (varsayılan tarihli ad).")
    parser.add_argument("--yes", action="store_true", help="--promote için etkileşimli onayı atla.")
    return parser.parse_args(argv)


def import_project(rebuild_name: str, rebuild_path: Path, prod_path: Path):
    """DB_NAME'i ayarlar ve ANCAK SONRA src modüllerini içe aktarır."""
    already = [name for name in sys.modules if name == "src" or name.startswith("src.")]
    if already:
        raise RefusedError(
            "src modülleri DB_NAME ayarlanmadan önce içe aktarılmış; betik doğrudan çalıştırılmalıdır."
        )

    sys.path.insert(0, str(ROOT))
    os.environ["DATABASE_DIR"] = str(DB_DIR)
    os.environ["DB_NAME"] = rebuild_name

    from src.config import settings  # noqa: PLC0415 (bilerek geç içe aktarma)

    target = Path(settings.database_path).resolve()
    if target != rebuild_path.resolve():
        raise RefusedError(f"Ayarlanan hedef beklenenden farklı: {target} != {rebuild_path.resolve()}")
    if target == prod_path.resolve():
        raise RefusedError("Hedef üretim DB'siyle aynı dosyaya çözümleniyor.")
    out(f"Hedef rebuild DB : {target}")

    from src.data_loader import ODDS_COLUMNS, load_historical_odds  # noqa: PLC0415
    from src.db_manager import engine, init_db  # noqa: PLC0415

    return engine, init_db, ODDS_COLUMNS, load_historical_odds


def setup(args: argparse.Namespace) -> dict:
    """Ortak ön kontroller. Henüz src içe aktarılmaz, DB açılmaz."""
    try:
        ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError as exc:
        raise RefusedError(f"Geçersiz saat dilimi: {args.timezone!r}") from exc

    compare_path = None if args.no_compare else resolve_db_path(args.compare_db)
    check_rebuild_name(args.rebuild_db_name, None if args.no_compare else compare_path.name)

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        raise RefusedError(f"CSV dosyası bulunamadı: {csv_path}")

    return {
        "csv_path": csv_path,
        "rebuild_path": DB_DIR / args.rebuild_db_name,
        "prod_path": DB_DIR / PRODUCTION_DB_NAME,
        "compare_path": compare_path,
    }


def compute_expectation(args, csv_path: Path, odds_columns: dict) -> tuple[int, int]:
    analysis = analyze_csv(csv_path, odds_columns)
    out(f"CSV analizi      : {analysis['rows']} satır, {analysis['fixtures']} benzersiz maç, "
        f"{analysis['odds']} geçerli oran")
    if analysis["problems"]:
        out("CSV'de yükleyicinin atlayacağı satırlar var; yükleme başlatılmadı:")
        print_problems(analysis["problems"])
        raise RefusedError(f"CSV'de {len(analysis['problems'])} sorunlu satır var.")

    expected_fixtures = analysis["fixtures"] if args.expect_fixtures is None else args.expect_fixtures
    expected_odds = analysis["odds"] if args.expect_odds is None else args.expect_odds
    if args.expect_fixtures is not None or args.expect_odds is not None:
        out(f"Beklenen değerler komut satırından geçersiz kılındı: fikstür={expected_fixtures}, oran={expected_odds}")
    return expected_fixtures, expected_odds


def run_verification(args, paths: dict, expected: tuple[int, int]) -> list[str]:
    compare_path = paths["compare_path"]
    if compare_path is not None and not compare_path.is_file():
        return [f"Karşılaştırma DB'si bulunamadı: {compare_path} (atlamak için --no-compare)"]

    problems, info = verify_db(
        paths["rebuild_path"], expected[0], expected[1], compare_path, args.timezone
    )
    out(f"Rebuild DB içeriği: {info['fixtures']} maç, {info['odds']} oran, "
        f"lig={info['leagues']}, sezon={info['seasons']}")
    if compare_path is None:
        out("Referans DB karşılaştırması atlandı (--no-compare).")
    else:
        out(f"Karşılaştırılan   : {compare_path.name}")
    return problems


def run_build(args: argparse.Namespace) -> int:
    paths = setup(args)
    rebuild_path, prod_path = paths["rebuild_path"], paths["prod_path"]

    if rebuild_path.exists() and not args.allow_existing:
        raise RefusedError(
            f"Rebuild DB zaten var: {rebuild_path}\n"
            "Üzerine sessizce yazılmaz. Bilinçli olarak devam etmek için --allow-existing kullanın "
            "(mevcut dosya silinmez; yükleme idempotenttir)."
        )

    prod_hash_before = sha256_file(prod_path) if prod_path.is_file() else None
    if prod_hash_before is None:
        out(f"Uyarı: üretim DB bulunamadı: {prod_path}")
    else:
        same = prod_hash_before == args.prod_sha256.strip().upper()
        out(f"Üretim DB SHA-256: {prod_hash_before} ({'beklenenle eşleşiyor' if same else 'BEKLENENLE EŞLEŞMİYOR'})")

    engine, init_db, odds_columns, load_historical_odds = import_project(
        args.rebuild_db_name, rebuild_path, prod_path
    )
    try:
        expected = compute_expectation(args, paths["csv_path"], odds_columns)

        init_db()
        out("Yükleme başlıyor...")
        try:
            result = load_historical_odds(
                paths["csv_path"],
                source=args.source,
                league=None,
                season=args.season,
                timezone_name=args.timezone,
            )
        except Exception as exc:  # noqa: BLE001 (her hata raporlanıp işlem durdurulur)
            out(f"YÜKLEME HATASI ({type(exc).__name__}): {exc}")
            out(f"Rebuild DB incelemek için yerinde bırakıldı: {rebuild_path}")
            return EXIT_VERIFY_FAILED
        out(f"Yükleyici sonucu : {result}")
    finally:
        engine.dispose()

    if result.get("skipped", 0) != 0:
        out(f"BAŞARISIZ: skipped = {result['skipped']} (0 olmalı). Atlanan satırlar yukarıda yazıldı.")
        out(f"Rebuild DB incelemek için yerinde bırakıldı: {rebuild_path}")
        return EXIT_VERIFY_FAILED

    problems = run_verification(args, paths, expected)

    if prod_hash_before is not None:
        prod_hash_after = sha256_file(prod_path)
        if prod_hash_after != prod_hash_before:
            raise CriticalError("Üretim DB'nin SHA-256 değeri çalışma sırasında DEĞİŞTİ! Hemen durun ve yedeği kontrol edin.")
        out("Üretim DB değişmedi (SHA-256 başlangıçla aynı).")

    if problems:
        out(f"DOĞRULAMA BAŞARISIZ: {len(problems)} sorun")
        print_problems(problems)
        out(f"Rebuild DB incelemek için yerinde bırakıldı: {rebuild_path}")
        return EXIT_VERIFY_FAILED

    out("")
    out("BAŞARILI: yükleme ve tüm doğrulamalar geçti. Üretim DB'sine dokunulmadı.")
    out("Üretime geçiş için ayrı bir adım gerekir:  python scripts\\load_tr_csv.py --promote")
    return EXIT_OK


def run_verify_only(args: argparse.Namespace) -> int:
    paths = setup(args)
    rebuild_path, prod_path = paths["rebuild_path"], paths["prod_path"]
    if not rebuild_path.is_file():
        raise RefusedError(f"Rebuild DB bulunamadı: {rebuild_path}")

    engine, _init_db, odds_columns, _loader = import_project(args.rebuild_db_name, rebuild_path, prod_path)
    engine.dispose()
    expected = compute_expectation(args, paths["csv_path"], odds_columns)
    problems = run_verification(args, paths, expected)
    if problems:
        out(f"DOĞRULAMA BAŞARISIZ: {len(problems)} sorun")
        print_problems(problems)
        return EXIT_VERIFY_FAILED
    out("DOĞRULAMA BAŞARILI.")
    return EXIT_OK


def confirm_promotion(plan: list[str], assume_yes: bool) -> bool:
    for line in plan:
        out(line)
    if assume_yes:
        out("--yes verildi; etkileşimli onay atlandı.")
        return True
    if not sys.stdin.isatty():
        raise RefusedError("Etkileşimli onay için bir terminal gerekir (ya da --yes kullanın).")
    return input(f"Devam etmek için {CONFIRMATION_WORD} yazın: ").strip() == CONFIRMATION_WORD


def run_promote(args: argparse.Namespace) -> int:
    paths = setup(args)
    rebuild_path, prod_path = paths["rebuild_path"], paths["prod_path"]
    if not rebuild_path.is_file():
        raise RefusedError(f"Rebuild DB bulunamadı: {rebuild_path}")
    if not prod_path.is_file():
        raise RefusedError(f"Üretim DB bulunamadı: {prod_path}")

    engine, _init_db, odds_columns, _loader = import_project(args.rebuild_db_name, rebuild_path, prod_path)
    engine.dispose()

    out("Terfi öncesi yeniden doğrulama (salt-okunur):")
    expected = compute_expectation(args, paths["csv_path"], odds_columns)
    problems = run_verification(args, paths, expected)
    if problems:
        out(f"DOĞRULAMA BAŞARISIZ: {len(problems)} sorun; terfi yapılmadı.")
        print_problems(problems)
        return EXIT_VERIFY_FAILED

    archive_name = args.archive_name or (
        f"football_engine_pre_rebuild_{datetime.now(timezone.utc).strftime('%Y%m%d')}.db"
    )
    plan = [
        "",
        "ÜRETİME GEÇİŞ PLANI",
        f"  1. Üretim DB SHA-256 doğrulanır (beklenen {args.prod_sha256.strip().upper()[:16]}...)",
        f"  2. {prod_path.name} -> {ARCHIVE_DIR / archive_name} (taşınır, silinmez)",
        "  3. Arşivin SHA-256 değeri yeniden doğrulanır ve .sha256 dosyası yazılır",
        f"  4. {rebuild_path.name} -> {prod_path.name}",
        "  Bir adım başarısız olursa otomatik geri alma yapılmaz; durum ve elle komutlar yazdırılır.",
        "  Açık bir DB bağlantısı (VS Code eklentisi, başka terminal) varsa önce kapatın.",
        "",
    ]
    if not confirm_promotion(plan, args.yes):
        out("Onay verilmedi; hiçbir dosya değiştirilmedi.")
        return EXIT_REFUSED

    engine.dispose()
    result = do_promote(prod_path, rebuild_path, ARCHIVE_DIR, archive_name, args.prod_sha256)

    out("")
    out("TERFİ TAMAMLANDI")
    out(f"  Arşiv            : {result['archive_path']}")
    out(f"  Arşiv SHA-256    : {result['archived_sha256']}")
    out(f"  Hash dosyası     : {result['sha256_path']}")
    out(f"  Yeni üretim DB   : {prod_path}")
    out(f"  Yeni üretim SHA  : {result['new_production_sha256']}")

    con = open_readonly(prod_path)
    try:
        fixtures = con.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0]
        odds = con.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0]
    finally:
        con.close()
    out(f"  Yeni üretim DB içeriği: {fixtures} maç, {odds} oran")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args(argv)
    try:
        if args.promote:
            return run_promote(args)
        if args.verify_only:
            return run_verify_only(args)
        return run_build(args)
    except RefusedError as exc:
        out(f"REDDEDİLDİ: {exc}")
        return EXIT_REFUSED
    except CriticalError as exc:
        out(f"KRİTİK HATA: {exc}")
        return EXIT_CRITICAL
    except KeyboardInterrupt:
        out("Kullanıcı tarafından durduruldu.")
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
