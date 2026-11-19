"""CSV üzerinden fikstür, maç sonucu ve tarihsel oran yükleme modülü."""

import csv
import hashlib
import logging
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import MultipleResultsFound

from src.db_manager import (
    Fixture,
    FixtureQualityFlag,
    FixtureStats,
    OddsSnapshot,
    get_session,
)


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
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Maç tarihi boş veya metin değil.")
    value = value.strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Desteklenmeyen maç tarihi: {value!r}")


def _get_timezone(timezone_name: str) -> ZoneInfo | None:
    """IANA saat dilimini doğrular; 'unknown' için dönüşüm yapılmaz."""
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise ValueError("timezone_name boş olmayan bir metin olmalıdır.")
    timezone_name = timezone_name.strip()
    if timezone_name.casefold() == "unknown":
        return None
    try:
        return ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Invalid timezone: {timezone_name!r}") from exc


def _parse_time_value(row: dict) -> str | None:
    """Saati doğrular; kaynakta yoksa yapay gece yarısı üretmez."""
    value = row.get("Time") or row.get("time")
    if value is None or not str(value).strip():
        return None
    raw_time = str(value).strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            datetime.strptime(raw_time, fmt)
            return raw_time
        except ValueError:
            pass
    raise ValueError(f"Desteklenmeyen maç saati: {raw_time!r}")


def _parse_kickoff(row: dict, source_tz: ZoneInfo | None) -> datetime | None:
    """Saat ve saat dilimi biliniyorsa UTC başlangıç zamanını döndürür."""
    date_value = row.get("Date") or row.get("date")
    if not date_value:
        raise ValueError("CSV satırında Date sütunu boş.")
    match_date = _parse_date(date_value)
    raw_time = _parse_time_value(row)
    if raw_time is None or source_tz is None:
        return None
    parsed_time = None
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed_time = datetime.strptime(raw_time, fmt).time()
            break
        except ValueError:
            continue
    if parsed_time is None:  # Defensive; _parse_time_value already validates.
        raise ValueError(f"Desteklenmeyen maç saati: {raw_time!r}")
    # Reject ambiguous/nonexistent wall-clock times rather than selecting a
    # fold or silently inventing a UTC instant. A DST overlap needs separate
    # independent evidence about the intended offset.
    wall = datetime.combine(match_date, parsed_time)
    options = [wall.replace(tzinfo=source_tz, fold=fold) for fold in (0, 1)]
    offsets = {option.utcoffset() for option in options}
    roundtrips = [
        option.astimezone(timezone.utc).astimezone(source_tz).replace(tzinfo=None)
        for option in options
    ]
    if len(offsets) > 1 or any(value != wall for value in roundtrips):
        return None
    return options[0].astimezone(timezone.utc)


def _parse_kickoff_details(
    row: dict,
    timezone_name: str,
) -> tuple[date, str | None, bool, str, str | None, datetime | None]:
    """Şemadaki üç geçerli başlama zamanı durumundan birini üretir."""
    date_value = row.get("Date") or row.get("date")
    if not date_value:
        raise ValueError("CSV satırında Date sütunu boş.")
    match_date = _parse_date(date_value)
    raw_time = _parse_time_value(row)
    source_tz = _get_timezone(timezone_name)

    if raw_time is None:
        return match_date, None, False, "not_applicable", None, None
    if source_tz is None:
        return match_date, raw_time, True, "unknown", None, None
    kickoff_utc = _parse_kickoff(row, source_tz)
    if kickoff_utc is None:
        # No automatic timezone guess for ambiguous/nonexistent local time.
        return match_date, raw_time, True, "unknown", None, None
    local_roundtrip = kickoff_utc.astimezone(source_tz)
    expected = datetime.combine(match_date, datetime.strptime(
        raw_time, "%H:%M:%S" if len(raw_time) == 8 else "%H:%M"
    ).time())
    if local_roundtrip.replace(tzinfo=None) != expected:
        return match_date, raw_time, True, "unknown", None, None
    return match_date, raw_time, True, "verified", timezone_name.strip(), kickoff_utc


def _kickoff_fixture_values(details: tuple) -> dict:
    kickoff_date, raw_time, known, basis, tz_name, kickoff_utc = details
    return {
        "kickoff_date": kickoff_date,
        "kickoff_time_raw": raw_time,
        "kickoff_time_known": known,
        "kickoff_tz_basis": basis,
        "kickoff_tz_name": tz_name,
        "kickoff_utc": kickoff_utc,
    }


def _normalize_text(value: str | None) -> str | None:
    if value is None:
        return None
    return re.sub(r"\s+", " ", value.strip()).casefold()


def _normalize_datetime_utc(value: datetime | None) -> datetime | None:
    """Naive SQLite tarihlerini UTC kabul ederek normalize eder."""
    if value is None:
        return None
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


def _row_external_id(
    row: dict, source: str, match_date: date, home_team: str, away_team: str
) -> str:
    """Boşluklardan oluşan MatchID değerlerini de boş kabul eder."""
    supplied = row.get("MatchID") or row.get("external_id")
    supplied = supplied.strip() if isinstance(supplied, str) else ""
    return supplied or _make_external_id(source, match_date, home_team, away_team)


class FixtureIdentityError(Exception):
    """Bir CSV satırı mevcut fikstür kimliğiyle çeliştiğinde yükseltilir."""


def _apply_kickoff_details(
    fixture: Fixture,
    *,
    kickoff_date: date,
    kickoff_time_raw: str | None,
    kickoff_time_known: bool,
    kickoff_tz_basis: str,
    kickoff_tz_name: str | None,
    kickoff_utc: datetime | None,
) -> bool:
    """Saat hassasiyetini geriye götürmeden gelen bilgiyi uygular."""
    rank = {"not_applicable": 0, "unknown": 1, "verified": 2}
    current_rank = rank.get(fixture.kickoff_tz_basis, -1)
    incoming_rank = rank[kickoff_tz_basis]
    if incoming_rank < current_rank:
        return False

    old_utc = _normalize_datetime_utc(fixture.kickoff_utc)
    new_utc = _normalize_datetime_utc(kickoff_utc)
    changed = (
        fixture.kickoff_date != kickoff_date
        or fixture.kickoff_time_raw != kickoff_time_raw
        or fixture.kickoff_time_known != kickoff_time_known
        or fixture.kickoff_tz_basis != kickoff_tz_basis
        or fixture.kickoff_tz_name != kickoff_tz_name
        or old_utc != new_utc
    )
    if changed:
        fixture.kickoff_date = kickoff_date
        fixture.kickoff_time_raw = kickoff_time_raw
        fixture.kickoff_time_known = kickoff_time_known
        fixture.kickoff_tz_basis = kickoff_tz_basis
        fixture.kickoff_tz_name = kickoff_tz_name
        fixture.kickoff_utc = kickoff_utc
    return changed


def _resolve_fixture(
    session,
    *,
    source: str,
    external_id: str,
    match_date: date,
    kickoff_utc: datetime | None,
    kickoff_time_raw: str | None,
    kickoff_time_known: bool,
    kickoff_tz_basis: str,
    kickoff_tz_name: str | None,
    source_tz: ZoneInfo | None,
    home_team: str,
    away_team: str,
    league: str,
    season: str | None,
    allow_relabel: bool,
) -> Fixture | None:
    """Kimliği, takım/lig etiketlerini ve tarih ikizlerini doğrular."""
    fixture = session.scalar(
        select(Fixture).where(
            Fixture.source == source,
            Fixture.external_id == external_id,
        )
    )

    if fixture is None:
        nearby = session.scalars(
            select(Fixture).where(
                Fixture.source == source,
                Fixture.kickoff_date >= match_date - timedelta(days=1),
                Fixture.kickoff_date <= match_date + timedelta(days=1),
            )
        ).all()
        for candidate in nearby:
            same_teams = (
                _normalize_text(candidate.home_team) == _normalize_text(home_team)
                and _normalize_text(candidate.away_team) == _normalize_text(away_team)
            )
            if not same_teams:
                continue
            candidate_utc = _normalize_datetime_utc(candidate.kickoff_utc)
            incoming_utc = _normalize_datetime_utc(kickoff_utc)
            if candidate_utc is None or incoming_utc is None:
                is_twin = abs((candidate.kickoff_date - match_date).days) <= 1
            else:
                # Preserve the legacy source-local window: previous midnight
                # through (but excluding) midnight two days after match_date.
                local_start = datetime.combine(
                    match_date - timedelta(days=1), datetime.min.time(),
                    tzinfo=source_tz,
                )
                local_end = datetime.combine(
                    match_date + timedelta(days=2), datetime.min.time(),
                    tzinfo=source_tz,
                )
                start_utc = local_start.astimezone(timezone.utc)
                end_utc = local_end.astimezone(timezone.utc)
                is_twin = start_utc <= candidate_utc < end_utc
            if is_twin:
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

    old_utc = _normalize_datetime_utc(fixture.kickoff_utc)
    changed = _apply_kickoff_details(
        fixture,
        kickoff_date=match_date,
        kickoff_time_raw=kickoff_time_raw,
        kickoff_time_known=kickoff_time_known,
        kickoff_tz_basis=kickoff_tz_basis,
        kickoff_tz_name=kickoff_tz_name,
        kickoff_utc=kickoff_utc,
    )
    if changed and old_utc != _normalize_datetime_utc(fixture.kickoff_utc):
        logging.getLogger(__name__).warning(
            "Fikstür başlangıç zamanı güncellendi: %s - %s: %s -> %s",
            fixture.home_team,
            fixture.away_team,
            old_utc.isoformat() if old_utc else None,
            fixture.kickoff_utc.isoformat() if fixture.kickoff_utc else None,
        )
    return fixture


def _optional_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return int(value.strip())


def _optional_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    odds = float(value.strip().replace(",", "."))
    if not math.isfinite(odds) or odds <= 1.0:
        raise ValueError("Oran 1.0'dan büyük ve sonlu olmalıdır.")
    return odds


def _fixture_row_values(row: dict, *, source: str, league: str | None,
                        season: str | None, timezone_name: str):
    home_team = (row.get("HomeTeam") or row.get("home_team") or "").strip()
    away_team = (row.get("AwayTeam") or row.get("away_team") or "").strip()
    row_league = (league or row.get("Div") or row.get("League") or "").strip()
    row_season = season or row.get("Season") or None
    if not home_team or not away_team or not row_league:
        raise ValueError("Lig, ev sahibi veya deplasman takımı eksik.")
    details = _parse_kickoff_details(row, timezone_name)
    match_date, raw_time, time_known, tz_basis, tz_name, kickoff_utc = details
    home_goals = _optional_int(row.get("FTHG") or row.get("home_goals"))
    away_goals = _optional_int(row.get("FTAG") or row.get("away_goals"))
    if (home_goals is None) != (away_goals is None):
        raise ValueError("Ev ve deplasman skorlarının ikisi de dolu veya ikisi de boş olmalıdır.")
    external_id = _row_external_id(row, source, match_date, home_team, away_team)
    return {
        "home_team": home_team, "away_team": away_team, "league": row_league,
        "season": row_season, "details": details, "match_date": match_date,
        "kickoff_utc": kickoff_utc, "raw_time": raw_time,
        "time_known": time_known, "tz_basis": tz_basis, "tz_name": tz_name,
        "home_goals": home_goals, "away_goals": away_goals,
        "external_id": external_id,
    }


def _get_or_create_fixture(session, *, values: dict, source: str,
                           source_tz: ZoneInfo | None, allow_relabel: bool):
    fixture = _resolve_fixture(
        session,
        source=source,
        external_id=values["external_id"],
        match_date=values["match_date"],
        kickoff_utc=values["kickoff_utc"],
        kickoff_time_raw=values["raw_time"],
        kickoff_time_known=values["time_known"],
        kickoff_tz_basis=values["tz_basis"],
        kickoff_tz_name=values["tz_name"],
        source_tz=source_tz,
        home_team=values["home_team"],
        away_team=values["away_team"],
        league=values["league"],
        season=values["season"],
        allow_relabel=allow_relabel,
    )
    if fixture is None:
        fixture = Fixture(
            source=source,
            external_id=values["external_id"],
            league=values["league"],
            season=values["season"],
            home_team=values["home_team"],
            away_team=values["away_team"],
            **_kickoff_fixture_values(values["details"]),
            home_goals=values["home_goals"],
            away_goals=values["away_goals"],
            status="finished" if values["home_goals"] is not None else "scheduled",
        )
        session.add(fixture)
        session.flush()
        return fixture, True

    if values["home_goals"] is not None:
        fixture.home_goals = values["home_goals"]
        fixture.away_goals = values["away_goals"]
        fixture.status = "finished"
    return fixture, False


def _validate_csv(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"CSV dosyası bulunamadı: {path}")


def load_raw_fixtures(
    file_path: str | Path,
    *,
    source: str,
    league: str | None = None,
    season: str | None = None,
    timezone_name: str,
    allow_relabel: bool = False,
) -> dict[str, int]:
    """CSV fikstürlerini ve varsa maç sonuçlarını veritabanına yükler."""
    if not isinstance(allow_relabel, bool):
        raise TypeError("allow_relabel bool olmalıdır.")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source boş olmayan bir metin olmalıdır.")
    source = source.strip()
    path = Path(file_path)
    _validate_csv(path)
    source_tz = _get_timezone(timezone_name)

    inserted = updated = skipped = 0
    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")
        with get_session() as session:
            for line_number, raw_row in enumerate(reader, start=2):
                row = _clean_row(raw_row)
                try:
                    values = _fixture_row_values(
                        row, source=source, league=league, season=season,
                        timezone_name=timezone_name,
                    )
                    _, was_inserted = _get_or_create_fixture(
                        session, values=values, source=source,
                        source_tz=source_tz, allow_relabel=allow_relabel,
                    )
                    if was_inserted:
                        inserted += 1
                    else:
                        updated += 1
                except (ValueError, TypeError) as exc:
                    skipped += 1
                    logging.getLogger(__name__).warning(
                        "Satır %s atlandı: %s", line_number, exc
                    )
    return {"inserted": inserted, "updated": updated, "skipped": skipped}


def load_historical_odds(
    file_path: str | Path,
    *,
    source: str,
    league: str | None = None,
    season: str | None = None,
    timezone_name: str,
    allow_relabel: bool = False,
) -> dict[str, int]:
    """CSV'deki fikstür ve 1-X-2 oranlarını zaman dayanağını koruyarak yükler."""
    if not isinstance(allow_relabel, bool):
        raise TypeError("allow_relabel bool olmalıdır.")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source boş olmayan bir metin olmalıdır.")
    source = source.strip()
    path = Path(file_path)
    _validate_csv(path)
    source_tz = _get_timezone(timezone_name)

    inserted = updated = skipped = 0
    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")
        with get_session() as session:
            for line_number, raw_row in enumerate(reader, start=2):
                row = _clean_row(raw_row)
                try:
                    values = _fixture_row_values(
                        row, source=source, league=league, season=season,
                        timezone_name=timezone_name,
                    )
                    parsed_odds = []
                    for column, odds_info in ODDS_COLUMNS.items():
                        if column in row:
                            odds = _optional_float(row.get(column))
                            if odds is not None:
                                parsed_odds.append((odds_info, odds))
                except (ValueError, TypeError) as exc:
                    skipped += 1
                    logging.getLogger(__name__).warning(
                        "Satır %s atlandı: %s", line_number, exc
                    )
                    continue

                fixture, _ = _get_or_create_fixture(
                    session, values=values, source=source,
                    source_tz=source_tz, allow_relabel=allow_relabel,
                )
                captured_at = values["kickoff_utc"]
                incoming_basis = "kickoff_proxy" if captured_at is not None else "unknown"

                for odds_info, odds in parsed_odds:
                    bookmaker, market, selection = odds_info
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
                            "Birden fazla eşleşen oran kaydı bulundu."
                        )
                    existing = matches[0] if matches else None
                    if existing is None:
                        session.add(OddsSnapshot(
                            fixture_id=fixture.id, bookmaker=bookmaker,
                            market=market, selection=selection, odds=odds,
                            captured_at=captured_at,
                            captured_at_basis=incoming_basis, source=source,
                        ))
                        session.flush()
                        inserted += 1
                        continue

                    # CSV'de gerçek capture zamanı bulunmadığından recorded
                    # snapshot'ın hem odds değerini hem zamanını koru.
                    if existing.captured_at_basis == "recorded":
                        skipped += 1
                        continue
                    rank = {"unknown": 0, "kickoff_proxy": 1, "recorded": 2}
                    if rank[incoming_basis] < rank[existing.captured_at_basis]:
                        skipped += 1
                        continue
                    existing_captured = _normalize_datetime_utc(existing.captured_at)
                    incoming_captured = _normalize_datetime_utc(captured_at)
                    if (
                        existing.odds != odds
                        or existing_captured != incoming_captured
                        or existing.captured_at_basis != incoming_basis
                    ):
                        existing.odds = odds
                        existing.captured_at = captured_at
                        existing.captured_at_basis = incoming_basis
                        updated += 1
                # Make any pending row writes visible to repeated CSV rows.
                session.flush()
    return {"inserted": inserted, "updated": updated, "skipped": skipped}


def _insert_quality_flag(
    session,
    *,
    fixture_id: int,
    provider: str,
    team_side: str,
    flag: str,
    details: dict,
    rule_version: str = "stats_quality_v1",
) -> None:
    """Kalite bayrağını append-only ve idempotent biçimde ekler."""
    import json

    stmt = sqlite_insert(FixtureQualityFlag).values(
        fixture_id=fixture_id,
        provider=provider,
        team_side=team_side,
        flag=flag,
        details_json=json.dumps(details, sort_keys=True, separators=(",", ":")),
        rule_version=rule_version,
    ).on_conflict_do_nothing(
        index_elements=["fixture_id", "provider", "team_side", "flag", "rule_version"]
    )
    session.execute(stmt)


def load_historical_stats(
    file_path: str | Path,
    *,
    source: str,
) -> dict[str, int]:
    """İstatistikleri çakışma koruması ve append-only kalite bayraklarıyla yükler."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source boş olmayan bir metin olmalıdır.")
    source = source.strip()
    path = Path(file_path)
    _validate_csv(path)

    inserted = updated = skipped = 0
    with path.open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if not reader.fieldnames:
            raise ValueError("CSV dosyasında başlık satırı bulunamadı.")
        headers = {name.strip() for name in reader.fieldnames if name}
        missing_stats = set(STAT_COLUMNS) - headers
        if missing_stats:
            raise ValueError(
                "CSV istatistik sütunları eksik: " + ", ".join(sorted(missing_stats))
            )

        with get_session() as session:
            for line_number, raw_row in enumerate(reader, start=2):
                row = _clean_row(raw_row)
                try:
                    home_team = (row.get("HomeTeam") or row.get("home_team") or "").strip()
                    away_team = (row.get("AwayTeam") or row.get("away_team") or "").strip()
                    if not home_team or not away_team:
                        raise ValueError("Ev sahibi veya deplasman takımı eksik.")
                    date_value = row.get("Date") or row.get("date")
                    if not date_value:
                        raise ValueError("CSV satırında Date sütunu boş.")
                    match_date = _parse_date(date_value)

                    parsed_stats = []
                    for column, (side, stat_name) in STAT_COLUMNS.items():
                        raw_value = row.get(column)
                        if raw_value is None or not raw_value.strip():
                            value = None
                        else:
                            value = float(raw_value.strip().replace(",", "."))
                            if not math.isfinite(value):
                                raise ValueError(f"{column} sonlu bir sayı olmalıdır.")
                        parsed_stats.append((side, stat_name, value))
                    external_id = _row_external_id(
                        row, source, match_date, home_team, away_team
                    )
                except (ValueError, TypeError) as exc:
                    skipped += 1
                    logging.getLogger(__name__).warning(
                        "Satır %s atlandı: %s", line_number, exc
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
                    raise FixtureIdentityError(f"Fixture bulunamadı: {external_id}")
                fixture = fixtures[0]
                if (
                    _normalize_text(fixture.home_team) != _normalize_text(home_team)
                    or _normalize_text(fixture.away_team) != _normalize_text(away_team)
                ):
                    raise FixtureIdentityError(f"Takım kimliği uyuşmuyor: {external_id}")

                # Plan first: a conflict aborts the complete CSV transaction
                # before this fixture row mutates any stat.
                plans = []
                for side, stat_name, value in parsed_stats:
                    matches = session.scalars(
                        select(FixtureStats).where(
                            FixtureStats.fixture_id == fixture.id,
                            FixtureStats.team_side == side,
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
                    existing = matches[0] if matches else None
                    if existing is None:
                        action = "insert"
                    elif existing.stat_value is None and value is not None:
                        action = "update"
                    elif existing.stat_value is not None and value is not None:
                        if existing.stat_value != value:
                            raise ValueError(
                                f"Çakışan istatistik değeri: {side}.{stat_name}; "
                                f"mevcut={existing.stat_value}, kaynak={value}"
                            )
                        action = "keep"
                    else:
                        action = "keep"
                    plans.append((side, stat_name, value, existing, action))

                for side, stat_name, value, existing, action in plans:
                    if action == "insert":
                        session.add(FixtureStats(
                            fixture_id=fixture.id, team_side=side,
                            stat_name=stat_name, stat_value=value,
                            provider=source, period="full_time", collected_at=None,
                        ))
                        inserted += 1
                    elif action == "update":
                        existing.stat_value = value
                        updated += 1

                values = {(side, name): value for side, name, value in parsed_stats}
                for side, shots_col, target_col in (
                    ("home", "HS", "HST"), ("away", "AS", "AST")
                ):
                    shots = values[(side, "shots")]
                    shots_on_target = values[(side, "shots_on_target")]
                    if (
                        shots is not None and shots_on_target is not None
                        and shots_on_target > shots
                    ):
                        _insert_quality_flag(
                            session, fixture_id=fixture.id, provider=source,
                            team_side=side,
                            flag=f"{side}_shots_on_target_gt_shots",
                            details={
                                "shots_column": shots_col, "shots": shots,
                                "shots_on_target_column": target_col,
                                "shots_on_target": shots_on_target,
                            },
                        )

                for side in ("home", "away"):
                    negatives = {
                        name: value for (value_side, name), value in values.items()
                        if value_side == side and value is not None and value < 0
                    }
                    if negatives:
                        _insert_quality_flag(
                            session, fixture_id=fixture.id, provider=source,
                            team_side=side, flag="negative_match_stat",
                            details={"negative_values": negatives},
                        )

                # autoflush=False: expose pending rows to subsequent CSV duplicates.
                session.flush()
    return {"inserted": inserted, "updated": updated, "skipped": skipped}
