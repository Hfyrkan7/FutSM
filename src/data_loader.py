"""CSV üzerinden fikstür, maç sonucu ve tarihsel oran yükleme modülü."""

import csv
import hashlib
import re
from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select

from src.db_manager import Fixture, OddsSnapshot, get_session


# Football-Data CSV dosyalarında yaygın kullanılan 1-X-2 oran sütunları.
ODDS_COLUMNS = {
    "B365H": ("Bet365", "1X2", "1"),
    "B365D": ("Bet365", "1X2", "X"),
    "B365A": ("Bet365", "1X2", "2"),
    "BWH": ("Betway", "1X2", "1"),
    "BWD": ("Betway", "1X2", "X"),
    "BWA": ("Betway", "1X2", "2"),
    "WHH": ("William Hill", "1X2", "1"),
    "WHD": ("William Hill", "1X2", "X"),
    "WHA": ("William Hill", "1X2", "2"),
    "PSH": ("Pinnacle", "1X2", "1"),
    "PSD": ("Pinnacle", "1X2", "X"),
    "PSA": ("Pinnacle", "1X2", "2"),
    "VCH": ("VC Bet", "1X2", "1"),
    "VCD": ("VC Bet", "1X2", "X"),
    "VCA": ("VC Bet", "1X2", "2"),
}


def _clean_row(row: dict) -> dict:
    """CSV sütun adlarının başındaki/sonundaki boşlukları temizler."""
    return {
        str(key).strip(): value.strip() if isinstance(value, str) else value
        for key, value in row.items()
        if key is not None
    }


def _parse_date(value: str) -> date:
    """Yaygın CSV tarih biçimlerini tarihe dönüştürür."""
    value = value.strip()

    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Desteklenmeyen maç tarihi: {value!r}")


def _get_timezone(timezone_name: str) -> ZoneInfo:
    """Validate the timezone name and return its ZoneInfo object."""
    try:
        return ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Invalid timezone: {timezone_name!r}"
        ) from exc


def _parse_kickoff(
    row: dict,
    source_tz: ZoneInfo,
) -> datetime:
    """CSV tarih ve saatini UTC zaman damgasına dönüştürür.

    source_tz, CSV'deki yerel saatlerin saat dilimidir.
    Saat sütunu yoksa yerel saat 00:00 kabul edilir.
    """
    date_value = row.get("Date") or row.get("date")
    if not date_value:
        raise ValueError("CSV satırında Date sütunu boş.")

    match_date = _parse_date(date_value)

    time_value = (
        row.get("Time")
        or row.get("time")
        or "00:00"
    ).strip()

    if time_value:
        parsed_time = None
        for fmt in ("%H:%M", "%H:%M:%S"):
            try:
                parsed_time = datetime.strptime(
                    time_value, fmt
                ).time()
                break
            except ValueError:
                continue

        if parsed_time is None:
            raise ValueError(
                f"Desteklenmeyen maç saati: {time_value!r}"
            )
    else:
        parsed_time = time(0, 0)

    local_dt = datetime.combine(
        match_date,
        parsed_time,
    ).replace(tzinfo=source_tz)

    return local_dt.astimezone(timezone.utc)


def _make_external_id(
    source: str,
    league: str,
    season: str | None,
    kickoff_utc: datetime,
    home_team: str,
    away_team: str,
) -> str:
    """Kaynakta maç kimliği yoksa kararlı bir kimlik üretir."""
    identity = "|".join(
        [
            source.strip().lower(),
            league.strip().lower(),
            (season or "").strip().lower(),
            kickoff_utc.isoformat(),
            home_team.strip().lower(),
            away_team.strip().lower(),
        ]
    )

    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:40]


def _optional_int(value: str | None) -> int | None:
    """Boş veya geçersiz olmayan skor değerini tam sayıya dönüştürür."""
    if value is None or not value.strip():
        return None

    return int(value.strip())


def _optional_float(value: str | None) -> float | None:
    """Boş olmayan ve pozitif oran değerini döndürür."""
    if value is None or not value.strip():
        return None

    odds = float(value.strip().replace(",", "."))

    if odds <= 1.0:
        return None

    return odds


def load_raw_fixtures(
    file_path: str | Path,
    *,
    source: str,
    league: str | None = None,
    season: str | None = None,
    timezone_name: str,
) -> dict[str, int]:
    """CSV fikstürlerini ve varsa maç sonuçlarını veritabanına yükler.

    Beklenen sütunlar: Date, HomeTeam, AwayTeam.
    Opsiyonel sütunlar: Div, Season, FTHG, FTAG.

    timezone_name, CSV içindeki Date/Time değerlerinin saat dilimidir.
    Örneğin İngiltere yerel saatleri için Europe/London kullanılabilir.
    """
    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(f"CSV dosyası bulunamadı: {path}")

    source_tz = _get_timezone(timezone_name)

    inserted = 0
    updated = 0
    skipped = 0

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as csv_file:
        reader = csv.DictReader(csv_file)

        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")

        with get_session() as session:
            for line_number, raw_row in enumerate(reader, start=2):
                row = _clean_row(raw_row)

                try:
                    home_team = (
                        row.get("HomeTeam")
                        or row.get("home_team")
                        or ""
                    ).strip()

                    away_team = (
                        row.get("AwayTeam")
                        or row.get("away_team")
                        or ""
                    ).strip()

                    row_league = (
                        league
                        or row.get("Div")
                        or row.get("League")
                        or ""
                    ).strip()

                    row_season = (
                        season
                        or row.get("Season")
                        or None
                    )

                    if not home_team or not away_team or not row_league:
                        raise ValueError(
                            "HomeTeam, AwayTeam veya lig bilgisi eksik."
                        )

                    kickoff_utc = _parse_kickoff(
                        row,
                        source_tz,
                    )

                    home_goals = _optional_int(
                        row.get("FTHG") or row.get("home_goals")
                    )
                    away_goals = _optional_int(
                        row.get("FTAG") or row.get("away_goals")
                    )

                    if (home_goals is None) != (away_goals is None):
                        raise ValueError(
                            "Ev ve deplasman skorlarının ikisi de "
                            "dolu veya ikisi de boş olmalıdır."
                        )

                    external_id = (
                        row.get("MatchID")
                        or row.get("external_id")
                        or _make_external_id(
                            source,
                            row_league,
                            row_season,
                            kickoff_utc,
                            home_team,
                            away_team,
                        )
                    ).strip()

                    fixture = session.scalar(
                        select(Fixture).where(
                            Fixture.source == source,
                            Fixture.external_id == external_id,
                        )
                    )

                    if fixture is None:
                        fixture = Fixture(
                            source=source,
                            external_id=external_id,
                            league=row_league,
                            season=row_season,
                            home_team=home_team,
                            away_team=away_team,
                            kickoff_utc=kickoff_utc,
                            home_goals=home_goals,
                            away_goals=away_goals,
                            status=(
                                "finished"
                                if home_goals is not None
                                else "scheduled"
                            ),
                        )
                        session.add(fixture)
                        session.flush()
                        inserted += 1
                    else:
                        fixture.league = row_league
                        fixture.season = row_season
                        fixture.home_team = home_team
                        fixture.away_team = away_team
                        fixture.kickoff_utc = kickoff_utc

                        if home_goals is not None:
                            fixture.home_goals = home_goals
                            fixture.away_goals = away_goals
                            fixture.status = "finished"

                        updated += 1

                except (ValueError, TypeError) as exc:
                    skipped += 1
                    print(
                        f"Satır {line_number} atlandı: {exc}"
                    )

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
    }


def load_historical_odds(
    file_path: str | Path,
    *,
    source: str,
    league: str | None = None,
    season: str | None = None,
    timezone_name: str,
) -> dict[str, int]:
    """CSV'deki fikstürleri ve desteklenen 1-X-2 oranlarını yükler.

    Oran dosyası maç bilgilerini de içermelidir. Bu sayede oranlar
    doğru fixture kaydıyla eşleştirilir.

    Kaynakta oranların gerçek kaydedilme zamanı yoksa captured_at
    için maç başlangıç zamanı kullanılır; bu değer gerçek oran
    yakalama zamanı olarak yorumlanmamalıdır.
    """
    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(f"CSV dosyası bulunamadı: {path}")

    source_tz = _get_timezone(timezone_name)

    inserted = 0
    updated = 0
    skipped = 0

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as csv_file:
        reader = csv.DictReader(csv_file)

        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")

        with get_session() as session:
            for line_number, raw_row in enumerate(reader, start=2):
                row = _clean_row(raw_row)

                try:
                    home_team = (
                        row.get("HomeTeam")
                        or row.get("home_team")
                        or ""
                    ).strip()

                    away_team = (
                        row.get("AwayTeam")
                        or row.get("away_team")
                        or ""
                    ).strip()

                    row_league = (
                        league
                        or row.get("Div")
                        or row.get("League")
                        or ""
                    ).strip()

                    row_season = season or row.get("Season") or None

                    if not home_team or not away_team or not row_league:
                        raise ValueError(
                            "Maçın lig/ev sahibi/deplasman bilgisi eksik."
                        )

                    kickoff_utc = _parse_kickoff(
                        row,
                        source_tz,
                    )

                    external_id = (
                        row.get("MatchID")
                        or row.get("external_id")
                        or _make_external_id(
                            source,
                            row_league,
                            row_season,
                            kickoff_utc,
                            home_team,
                            away_team,
                        )
                    ).strip()

                    fixture = session.scalar(
                        select(Fixture).where(
                            Fixture.source == source,
                            Fixture.external_id == external_id,
                        )
                    )

                    if fixture is None:
                        home_goals = _optional_int(
                            row.get("FTHG") or row.get("home_goals")
                        )
                        away_goals = _optional_int(
                            row.get("FTAG") or row.get("away_goals")
                        )

                        fixture = Fixture(
                            source=source,
                            external_id=external_id,
                            league=row_league,
                            season=row_season,
                            home_team=home_team,
                            away_team=away_team,
                            kickoff_utc=kickoff_utc,
                            home_goals=home_goals,
                            away_goals=away_goals,
                            status=(
                                "finished"
                                if home_goals is not None
                                and away_goals is not None
                                else "scheduled"
                            ),
                        )
                        session.add(fixture)
                        session.flush()

                    for column, odds_info in ODDS_COLUMNS.items():
                        if column not in row:
                            continue

                        bookmaker, market, selection = odds_info
                        odds = _optional_float(row.get(column))

                        if odds is None:
                            continue

                        # Standart tarihsel CSV'de gerçek oran yakalama
                        # zamanı olmayabilir; bu nedenle maç zamanı proxy'dir.
                        captured_at = kickoff_utc

                        existing = session.scalar(
                            select(OddsSnapshot).where(
                                OddsSnapshot.fixture_id == fixture.id,
                                OddsSnapshot.bookmaker == bookmaker,
                                OddsSnapshot.market == market,
                                OddsSnapshot.selection == selection,
                                OddsSnapshot.captured_at == captured_at,
                                OddsSnapshot.source == source,
                            )
                        )

                        if existing is None:
                            session.add(
                                OddsSnapshot(
                                    fixture_id=fixture.id,
                                    bookmaker=bookmaker,
                                    market=market,
                                    selection=selection,
                                    odds=odds,
                                    captured_at=captured_at,
                                    source=source,
                                )
                            )
                            session.flush()
                            inserted += 1
                        else:
                            existing.odds = odds
                            updated += 1

                except (ValueError, TypeError) as exc:
                    skipped += 1
                    print(
                        f"Satır {line_number} atlandı: {exc}"
                    )

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
    }
