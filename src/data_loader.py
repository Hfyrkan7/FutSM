"""CSV üzerinden fikstür, maç sonucu ve tarihsel oran yükleme modülü."""

import csv
import hashlib
import logging
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import MultipleResultsFound

from src.db_manager import Fixture, FixtureStats, OddsSnapshot, get_session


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

STAT_COLUMNS = {
    "HxG": ("home", "xg"),
    "AxG": ("away", "xg"),
    "HS": ("home", "shots"),
    "AS": ("away", "shots"),
    "HST": ("home", "shots_on_target"),
    "AST": ("away", "shots_on_target"),
    "HF": ("home", "fouls"),
    "AF": ("away", "fouls"),
    "HC": ("home", "corners"),
    "AC": ("away", "corners"),
    "HY": ("home", "yellow_cards"),
    "AY": ("away", "yellow_cards"),
    "HR": ("home", "red_cards"),
    "AR": ("away", "red_cards"),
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


class FixtureIdentityError(Exception):
    """Bir CSV satırı mevcut fikstür kimliğiyle çeliştiğinde yükseltilir."""


def _normalize_text(value: str | None) -> str | None:
    if value is None:
        return None
    return re.sub(r"\s+", " ", value.strip()).casefold()


def _normalize_datetime_utc(value: datetime) -> datetime:
    """Naive SQLite tarihlerini UTC kabul ederek normalize eder."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _make_external_id(
    source: str,
    match_date: date,
    home_team: str,
    away_team: str,
) -> str:
    """Yerel maç tarihine dayalı kararlı doğal kimlik üretir."""
    identity = "|".join(
        [
            _normalize_text(source) or "",
            _normalize_text(home_team) or "",
            _normalize_text(away_team) or "",
            match_date.isoformat(),
        ]
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:40]


def _resolve_fixture(
    session,
    *,
    source: str,
    external_id: str,
    match_date: date,
    source_tz: ZoneInfo,
    home_team: str,
    away_team: str,
    league: str,
    season: str | None,
    kickoff_utc: datetime,
    allow_relabel: bool,
) -> Fixture | None:
    """Fikstür kimliğini ve etiketlerini doğrular."""
    fixture = session.scalar(
        select(Fixture).where(
            Fixture.source == source,
            Fixture.external_id == external_id,
        )
    )

    if fixture is None:
        local_start = datetime.combine(
            match_date - timedelta(days=1),
            time.min,
            tzinfo=source_tz,
        )
        local_end = datetime.combine(
            match_date + timedelta(days=2),
            time.min,
            tzinfo=source_tz,
        )
        start_utc = local_start.astimezone(timezone.utc)
        end_utc = local_end.astimezone(timezone.utc)

        nearby = session.scalars(
            select(Fixture).where(
                Fixture.source == source,
                Fixture.kickoff_utc >= start_utc,
                Fixture.kickoff_utc < end_utc,
            )
        ).all()

        for candidate in nearby:
            if (
                _normalize_text(candidate.home_team)
                == _normalize_text(home_team)
                and _normalize_text(candidate.away_team)
                == _normalize_text(away_team)
            ):
                raise FixtureIdentityError(
                    "Aynı kaynak, takımlar ve yakın maç tarihi için "
                    "farklı external_id bulundu; mükerrer kayıt engellendi."
                )
        return None

    if (
        _normalize_text(fixture.home_team) != _normalize_text(home_team)
        or _normalize_text(fixture.away_team) != _normalize_text(away_team)
    ):
        raise FixtureIdentityError(
            f"external_id {external_id!r} farklı takımlarla eşleşiyor."
        )

    labels_changed = (
        _normalize_text(fixture.league) != _normalize_text(league)
        or _normalize_text(fixture.season) != _normalize_text(season)
    )

    if labels_changed and not allow_relabel:
        raise FixtureIdentityError(
            f"external_id {external_id!r} için lig/sezon uyuşmazlığı var. "
            "Değişiklik için allow_relabel=True gereklidir."
        )

    if labels_changed:
        fixture.league = league
        fixture.season = season

    old_kickoff = _normalize_datetime_utc(fixture.kickoff_utc)
    new_kickoff = _normalize_datetime_utc(kickoff_utc)

    if old_kickoff != new_kickoff:
        logging.getLogger(__name__).warning(
            "Fikstür başlangıç zamanı güncellendi: %s - %s: %s -> %s",
            fixture.home_team,
            fixture.away_team,
            old_kickoff.isoformat(),
            new_kickoff.isoformat(),
        )
        fixture.kickoff_utc = kickoff_utc

    return fixture

def _optional_int(value: str | None) -> int | None:
    """Boş veya geçersiz olmayan skor değerini tam sayıya dönüştürür."""
    if value is None or not value.strip():
        return None

    return int(value.strip())


def _optional_float(value: str | None) -> float | None:
    """Boş oranı None, geçersiz oranı ValueError olarak döndürür."""
    if value is None or not value.strip():
        return None

    odds = float(value.strip().replace(",", "."))

    if not math.isfinite(odds) or odds <= 1.0:
        raise ValueError("Oran 1.0'dan büyük ve sonlu olmalıdır.")

    return odds


def load_raw_fixtures(
    file_path: str | Path,
    *,
    source: str,
    league: str | None = None,
    season: str | None = None,
    timezone_name: str,
    allow_relabel: bool = False,
) -> dict[str, int]:
    """CSV fikstürlerini ve varsa maç sonuçlarını veritabanına yükler.

    Beklenen sütunlar: Date, HomeTeam, AwayTeam.
    Opsiyonel sütunlar: Div, Season, FTHG, FTAG.

    timezone_name, CSV içindeki Date/Time değerlerinin saat dilimidir.
    Örneğin İngiltere yerel saatleri için Europe/London kullanılabilir.
    """
    if not isinstance(allow_relabel, bool):
        raise TypeError("allow_relabel bool olmalıdır.")

    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(f"CSV dosyası bulunamadı: {path}")

    source_tz = _get_timezone(timezone_name)

    inserted = 0
    updated = 0
    skipped = 0

    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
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
                            "HomeTeam, AwayTeam veya lig bilgisi eksik."
                        )

                    date_value = row.get("Date") or row.get("date")
                    if not date_value:
                        raise ValueError("CSV satırında Date sütunu boş.")

                    match_date = _parse_date(date_value)
                    kickoff_utc = _parse_kickoff(row, source_tz)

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
                            match_date,
                            home_team,
                            away_team,
                        )
                    ).strip()

                    fixture = _resolve_fixture(
                        session,
                        source=source,
                        external_id=external_id,
                        match_date=match_date,
                        source_tz=source_tz,
                        home_team=home_team,
                        away_team=away_team,
                        league=row_league,
                        season=row_season,
                        kickoff_utc=kickoff_utc,
                        allow_relabel=allow_relabel,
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
                        if home_goals is not None:
                            fixture.home_goals = home_goals
                            fixture.away_goals = away_goals
                            fixture.status = "finished"

                        updated += 1

                except (ValueError, TypeError) as exc:
                    skipped += 1
                    print(f"Satır {line_number} atlandı: {exc}")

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
    allow_relabel: bool = False,
) -> dict[str, int]:
    """CSV'deki fikstürleri ve desteklenen 1-X-2 oranlarını yükler.

    Oran dosyası maç bilgilerini de içermelidir. Bu sayede oranlar
    doğru fixture kaydıyla eşleştirilir.

    Kaynakta oranların gerçek kaydedilme zamanı yoksa captured_at
    için maç başlangıç zamanı kullanılır; bu değer gerçek oran
    yakalama zamanı olarak yorumlanmamalıdır.
    """
    if not isinstance(allow_relabel, bool):
        raise TypeError("allow_relabel bool olmalıdır.")

    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(f"CSV dosyası bulunamadı: {path}")

    source_tz = _get_timezone(timezone_name)

    inserted = 0
    updated = 0
    skipped = 0

    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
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

                    date_value = row.get("Date") or row.get("date")
                    if not date_value:
                        raise ValueError("CSV satırında Date sütunu boş.")

                    match_date = _parse_date(date_value)
                    kickoff_utc = _parse_kickoff(row, source_tz)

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

                    # Validate odds before changing the fixture.
                    parsed_odds = []
                    for column, odds_info in ODDS_COLUMNS.items():
                        if column not in row:
                            continue
                        odds = _optional_float(row.get(column))
                        if odds is not None:
                            parsed_odds.append((odds_info, odds))

                    external_id = (
                        row.get("MatchID")
                        or row.get("external_id")
                        or _make_external_id(
                            source,
                            match_date,
                            home_team,
                            away_team,
                        )
                    ).strip()

                    fixture = _resolve_fixture(
                        session,
                        source=source,
                        external_id=external_id,
                        match_date=match_date,
                        source_tz=source_tz,
                        home_team=home_team,
                        away_team=away_team,
                        league=row_league,
                        season=row_season,
                        kickoff_utc=kickoff_utc,
                        allow_relabel=allow_relabel,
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
                    elif home_goals is not None:
                        fixture.home_goals = home_goals
                        fixture.away_goals = away_goals
                        fixture.status = "finished"

                    for odds_info, odds in parsed_odds:
                        bookmaker, market, selection = odds_info

                        # Gerçek yakalama zamanı yoksa maç zamanı proxy'dir.
                        captured_at = kickoff_utc

                        matches = session.scalars(
                            select(OddsSnapshot).where(
                                OddsSnapshot.fixture_id == fixture.id,
                                OddsSnapshot.bookmaker == bookmaker,
                                OddsSnapshot.market == market,
                                OddsSnapshot.selection == selection,
                                OddsSnapshot.source == source,
                            ).limit(2)
                        ).all()

                        if len(matches) > 1:
                            raise MultipleResultsFound(
                                "Birden fazla eslesen oran kaydi bulundu."
                            )

                        existing = matches[0] if matches else None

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
                            existing.captured_at = captured_at
                            updated += 1

                except (ValueError, TypeError) as exc:
                    skipped += 1
                    print(f"Satır {line_number} atlandı: {exc}")

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
    }


def load_historical_stats(
    file_path: str | Path,
    *,
    source: str,
) -> dict[str, int]:
    """Mevcut fikstürlerle eşleşen maç istatistiklerini yükler.

    Fixture kayıtları oluşturulmaz veya güncellenmez.
    İstatistik sağlayıcısı olarak source değeri kullanılır.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source boş olmayan bir metin olmalıdır.")

    source = source.strip()
    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(f"CSV dosyası bulunamadı: {path}")

    inserted = 0
    updated = 0
    skipped = 0

    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)

        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")

        headers = {name.strip() for name in reader.fieldnames if name}
        required_stats = set(STAT_COLUMNS)

        missing_stats = required_stats - headers
        if missing_stats:
            raise ValueError(
                "CSV istatistik sütunları eksik: "
                + ", ".join(sorted(missing_stats))
            )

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

                    if not home_team or not away_team:
                        raise ValueError(
                            "Ev sahibi veya deplasman takımı eksik."
                        )

                    date_value = row.get("Date") or row.get("date")
                    if not date_value:
                        raise ValueError("CSV satırında Date sütunu boş.")

                    match_date = _parse_date(date_value)

                    parsed_stats = []
                    for column, (team_side, stat_name) in STAT_COLUMNS.items():
                        raw_value = row.get(column)

                        if raw_value is None or not raw_value.strip():
                            stat_value = None
                        else:
                            stat_value = float(
                                raw_value.strip().replace(",", ".")
                            )
                            if not math.isfinite(stat_value):
                                raise ValueError(
                                    f"{column} sonlu bir sayı olmalıdır."
                                )

                        parsed_stats.append(
                            (team_side, stat_name, stat_value)
                        )

                    external_id = (
                        row.get("MatchID")
                        or row.get("external_id")
                        or ""
                    ).strip()

                    if not external_id:
                        external_id = _make_external_id(
                            source,
                            match_date,
                            home_team,
                            away_team,
                        )

                except (ValueError, TypeError) as exc:
                    skipped += 1
                    logging.getLogger(__name__).warning(
                        "Satir %s atlandi: %s", line_number, exc
                    )
                    continue

                fixtures = session.scalars(
                    select(Fixture).where(
                        Fixture.source == source,
                        Fixture.external_id == external_id,
                    ).limit(2)
                ).all()

                if len(fixtures) > 1:
                    raise FixtureIdentityError(
                        f"Birden fazla fixture eşleşti: {external_id}"
                    )

                if not fixtures:
                    raise FixtureIdentityError(
                        f"Fixture bulunamadı: {external_id}"
                    )

                fixture = fixtures[0]

                if (
                    _normalize_text(fixture.home_team)
                    != _normalize_text(home_team)
                    or _normalize_text(fixture.away_team)
                    != _normalize_text(away_team)
                ):
                    raise FixtureIdentityError(
                        f"Takım kimliği uyuşmuyor: {external_id}"
                    )

                for team_side, stat_name, stat_value in parsed_stats:
                    matches = session.scalars(
                        select(FixtureStats).where(
                            FixtureStats.fixture_id == fixture.id,
                            FixtureStats.team_side == team_side,
                            FixtureStats.stat_name == stat_name,
                            FixtureStats.provider == source,
                            FixtureStats.period == "full_time",
                            FixtureStats.collected_at.is_(None),
                        ).limit(2)
                    ).all()

                    if len(matches) > 1:
                        raise MultipleResultsFound(
                            "Birden fazla eşleşen istatistik kaydı bulundu."
                        )

                    if not matches:
                        session.add(
                            FixtureStats(
                                fixture_id=fixture.id,
                                team_side=team_side,
                                stat_name=stat_name,
                                stat_value=stat_value,
                                provider=source,
                                period="full_time",
                                collected_at=None,
                            )
                        )
                        inserted += 1
                    else:
                        matches[0].stat_value = stat_value
                        updated += 1

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
    }
