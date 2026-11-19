from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from src.data_loader import (
    FixtureIdentityError,
    load_historical_odds,
    load_raw_fixtures,
)
from src.db_manager import Fixture, OddsSnapshot, get_session
from sqlalchemy.exc import MultipleResultsFound

def write_csv(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def get_counts():
    with get_session() as session:
        fixtures = session.scalar(
            select(func.count()).select_from(Fixture)
        )
        odds = session.scalar(
            select(func.count()).select_from(OddsSnapshot)
        )
    return fixtures, odds


def test_kickoff_change_updates_existing_fixture_and_odds(tmp_path):
    first = write_csv(
        tmp_path,
        "first.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,2.0,3.0,4.0\n",
    )
    second = write_csv(
        tmp_path,
        "second.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,B365H,B365D,B365A\n"
        "24/10/2026,18:00,Home,Away,E0,2026-2027,2.1,3.1,4.1\n",
    )

    load_historical_odds(
        first,
        source="football_data",
        timezone_name="Europe/London",
    )
    load_historical_odds(
        second,
        source="football_data",
        timezone_name="Europe/London",
    )

    assert get_counts() == (1, 3)

    with get_session() as session:
        fixture = session.scalar(select(Fixture))
        snapshots = list(session.scalars(select(OddsSnapshot)))

        assert fixture.kickoff_utc.replace(tzinfo=timezone.utc) == datetime(
            2026, 10, 24, 17, 0, tzinfo=timezone.utc
        )
        assert len(snapshots) == 3
        assert all(
            snapshot.captured_at == fixture.kickoff_utc
            for snapshot in snapshots
        )
        assert sorted(snapshot.odds for snapshot in snapshots) == [
            2.1, 3.1, 4.1
        ]


@pytest.mark.parametrize(
    "loader",
    [load_raw_fixtures, load_historical_odds],
)
def test_league_mismatch_requires_explicit_relabel(
    tmp_path, loader
):
    first = write_csv(
        tmp_path,
        "original.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1\n",
    )
    changed = write_csv(
        tmp_path,
        "changed.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID\n"
        "24/10/2026,17:00,Home,Away,E1,2026-2027,match-1\n",
    )

    loader(
        first,
        source="football_data",
        timezone_name="Europe/London",
    )

    with pytest.raises(FixtureIdentityError):
        loader(
            changed,
            source="football_data",
            timezone_name="Europe/London",
        )

    assert get_counts()[0] == 1


def test_allow_relabel_explicitly_updates_league_and_season(tmp_path):
    first = write_csv(
        tmp_path,
        "original.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1\n",
    )
    changed = write_csv(
        tmp_path,
        "changed.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID\n"
        "24/10/2026,17:00,Home,Away,E1,2027-2028,match-1\n",
    )

    load_raw_fixtures(
        first,
        source="football_data",
        timezone_name="Europe/London",
    )
    load_raw_fixtures(
        changed,
        source="football_data",
        timezone_name="Europe/London",
        allow_relabel=True,
    )

    with get_session() as session:
        fixture = session.scalar(select(Fixture))
        assert fixture.league == "E1"
        assert fixture.season == "2027-2028"


def test_identity_error_rolls_back_entire_odds_csv(tmp_path):
    csv_path = write_csv(
        tmp_path,
        "rollback.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,2.0,3.0,4.0\n"
        "24/10/2026,17:00,Home,Away,E1,2026-2027,match-1,2.1,3.1,4.1\n",
    )

    with pytest.raises(FixtureIdentityError):
        load_historical_odds(
            csv_path,
            source="football_data",
            timezone_name="Europe/London",
        )

    assert get_counts() == (0, 0)


@pytest.mark.parametrize(
    "loader",
    [load_raw_fixtures, load_historical_odds],
)
def test_allow_relabel_must_be_boolean(tmp_path, loader):
    csv_path = write_csv(
        tmp_path,
        "invalid_relabel.csv",
        "Date,Time,HomeTeam,AwayTeam,Div\n"
        "24/10/2026,17:00,Home,Away,E0\n",
    )

    with pytest.raises(TypeError, match="allow_relabel"):
        loader(
            csv_path,
            source="test",
            timezone_name="UTC",
            allow_relabel="not-a-boolean",
        )

def test_allow_relabel_explicitly_updates_odds_fixture_labels(tmp_path):
    first = write_csv(
        tmp_path,
        "original_odds.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,2.0,3.0,4.0\n",
    )
    changed = write_csv(
        tmp_path,
        "changed_odds.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E1,2027-2028,match-1,2.1,3.1,4.1\n",
    )

    load_historical_odds(
        first,
        source="football_data",
        timezone_name="Europe/London",
    )
    load_historical_odds(
        changed,
        source="football_data",
        timezone_name="Europe/London",
        allow_relabel=True,
    )

    with get_session() as session:
        fixture = session.scalar(select(Fixture))
        assert fixture.league == "E1"
        assert fixture.season == "2027-2028"

    assert get_counts() == (1, 3)

def test_different_match_id_cannot_duplicate_same_fixture(tmp_path):
    first = write_csv(
        tmp_path,
        "first_id.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1\n",
    )
    second = write_csv(
        tmp_path,
        "second_id.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID\n"
        "24/10/2026,17:00, home , AWAY ,E0,2026-2027,match-2\n",
    )

    load_raw_fixtures(
        first,
        source="football_data",
        timezone_name="Europe/London",
    )

    with pytest.raises(FixtureIdentityError):
        load_raw_fixtures(
            second,
            source="football_data",
            timezone_name="Europe/London",
        )

    assert get_counts() == (1, 0)

def test_multiple_matching_odds_snapshots_raise_and_rollback(tmp_path):
    csv_path = write_csv(
        tmp_path,
        "multiple_odds.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,2.1,3.1,4.1\n",
    )

    load_raw_fixtures(
        csv_path,
        source="football_data",
        timezone_name="Europe/London",
    )

    with get_session() as session:
        fixture = session.scalar(select(Fixture))
        session.add_all(
            [
                OddsSnapshot(
                    fixture_id=fixture.id,
                    bookmaker="Bet365",
                    market="1X2",
                    selection="1",
                    odds=2.0,
                    captured_at=datetime(
                        2026, 10, 24, 16, 0, tzinfo=timezone.utc
                    ),
                    captured_at_basis="recorded",
                    source="football_data",
                ),
                OddsSnapshot(
                    fixture_id=fixture.id,
                    bookmaker="Bet365",
                    market="1X2",
                    selection="1",
                    odds=2.2,
                    captured_at=datetime(
                        2026, 10, 24, 16, 30, tzinfo=timezone.utc
                    ),
                    captured_at_basis="recorded",
                    source="football_data",
                ),
            ]
        )

    with pytest.raises(MultipleResultsFound):
        load_historical_odds(
            csv_path,
            source="football_data",
            timezone_name="Europe/London",
        )

    with get_session() as session:
        snapshots = list(session.scalars(select(OddsSnapshot)))
        assert len(snapshots) == 2
        assert sorted(snapshot.odds for snapshot in snapshots) == [2.0, 2.2]

def test_invalid_odds_row_does_not_partially_update_fixture(tmp_path):
    original = write_csv(
        tmp_path,
        "original.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,FTHG,FTAG,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,1,0,2.0,3.0,4.0\n",
    )
    invalid = write_csv(
        tmp_path,
        "invalid.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,FTHG,FTAG,B365H,B365D,B365A\n"
        "24/10/2026,18:00,Home,Away,E1,2027-2028,match-1,2,0,invalid,3.5,4.5\n",
    )

    load_historical_odds(
        original,
        source="football_data",
        timezone_name="Europe/London",
    )

    result = load_historical_odds(
        invalid,
        source="football_data",
        timezone_name="Europe/London",
        allow_relabel=True,
    )

    assert result["skipped"] == 1

    with get_session() as session:
        fixture = session.scalar(select(Fixture))
        snapshots = list(session.scalars(select(OddsSnapshot)))

        assert fixture.league == "E0"
        assert fixture.season == "2026-2027"
        assert fixture.kickoff_utc.replace(tzinfo=timezone.utc) == datetime(
            2026, 10, 24, 16, 0, tzinfo=timezone.utc
        )
        assert fixture.home_goals == 1
        assert fixture.away_goals == 0
        assert len(snapshots) == 3
        assert sorted(snapshot.odds for snapshot in snapshots) == [
            2.0, 3.0, 4.0
        ]


@pytest.mark.parametrize(
    "loader",
    [load_raw_fixtures, load_historical_odds],
)
def test_reloading_same_csv_does_not_increase_counts(tmp_path, loader):
    csv_path = write_csv(
        tmp_path,
        "repeat.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,FTHG,FTAG,"
        "B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,1,0,"
        "2.0,3.0,4.0\n",
    )

    loader(
        csv_path,
        source="football_data",
        timezone_name="Europe/London",
    )
    first_counts = get_counts()

    second = loader(
        csv_path,
        source="football_data",
        timezone_name="Europe/London",
    )

    assert second["inserted"] == 0
    assert get_counts() == first_counts

    if loader is load_raw_fixtures:
        assert first_counts == (1, 0)
    else:
        assert first_counts == (1, 3)


def test_reloading_csv_without_match_id_does_not_increase_counts(tmp_path):
    # TR.csv'de MatchID sütunu yok; kimlik tarih ve takımlardan üretilir.
    csv_path = write_csv(
        tmp_path,
        "no_match_id.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,T1,2.0,3.0,4.0\n"
        "25/10/2026,17:00,Home2,Away2,T1,2.5,3.5,4.5\n",
    )
    kwargs = dict(
        source="football_data",
        season="2026-2027",
        timezone_name="Europe/London",
    )

    first = load_historical_odds(csv_path, **kwargs)
    counts = get_counts()
    second = load_historical_odds(csv_path, **kwargs)

    assert first["inserted"] == 6
    assert first["skipped"] == 0
    assert second["inserted"] == 0
    assert second["skipped"] == 0
    assert counts == (2, 6)
    assert get_counts() == counts


@pytest.mark.parametrize("invalid_odds", ["nan", "inf", "-inf", "1.0", "0.9"])
def test_invalid_odds_are_skipped_with_value_error(tmp_path, invalid_odds):
    csv_path = write_csv(
        tmp_path,
        "invalid_odds.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        f"24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,{invalid_odds},3.0,4.0\n",
    )

    result = load_historical_odds(
        csv_path,
        source="football_data",
        timezone_name="Europe/London",
    )

    assert result["skipped"] == 1
    assert get_counts() == (0, 0)


def test_different_match_id_cannot_duplicate_same_fixture_in_odds_loader(
    tmp_path,
):
    first = write_csv(
        tmp_path,
        "first_odds_id.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        "24/10/2026,17:00,Home,Away,E0,2026-2027,match-1,2.0,3.0,4.0\n",
    )
    second = write_csv(
        tmp_path,
        "second_odds_id.csv",
        "Date,Time,HomeTeam,AwayTeam,Div,Season,MatchID,B365H,B365D,B365A\n"
        "24/10/2026,17:00, home , AWAY ,E0,2026-2027,match-2,2.1,3.1,4.1\n",
    )

    load_historical_odds(
        first,
        source="football_data",
        timezone_name="Europe/London",
    )

    with pytest.raises(FixtureIdentityError):
        load_historical_odds(
            second,
            source="football_data",
            timezone_name="Europe/London",
        )

    assert get_counts() == (1, 3)


def test_tr_style_csv_loads_only_supported_non_c_odds_columns(tmp_path):
    # Gerçek TR.csv başlık adları: B365/BW/PP/Avg ve kapanış (...C...) sütunları.
    # Yükleyici yalnızca Bet365 ve Betway'in C'siz sütunlarını okumalıdır.
    columns = [
        "B365H", "B365D", "B365A", "BWH", "BWD", "BWA",
        "PPH", "PPD", "PPA", "AvgH", "AvgD", "AvgA",
        "B365CH", "B365CD", "B365CA", "BWCH", "BWCD", "BWCA",
        "PPCH", "PPCD", "PPCA", "AvgCH", "AvgCD", "AvgCA",
    ]
    header = "Date,Time,HomeTeam,AwayTeam,Div,Season," + ",".join(columns) + "\n"

    def row(date, home, away, base):
        values = ",".join(f"{base + i * 0.01:.2f}" for i in range(len(columns)))
        return f"{date},17:00,{home},{away},T1,2026-2027,{values}\n"

    csv_path = write_csv(
        tmp_path,
        "tr_style.csv",
        header + row("24/10/2026", "Home", "Away", 2.0)
        + row("25/10/2026", "Home2", "Away2", 3.0),
    )

    result = load_historical_odds(
        csv_path,
        source="football_data",
        timezone_name="Europe/London",
    )

    assert result["skipped"] == 0
    assert get_counts() == (2, 12)

    with get_session() as session:
        rows = list(session.scalars(select(OddsSnapshot)))
        assert {r.bookmaker for r in rows} == {"Bet365", "Betway"}
        assert {r.selection for r in rows} == {"1", "X", "2"}

        fixture = session.scalar(select(Fixture).where(Fixture.home_team == "Home"))
        values = {
            (r.bookmaker, r.selection): r.odds
            for r in rows
            if r.fixture_id == fixture.id
        }

    # Beklenen değerler C'siz sütunlardandır (indeks 0-5), kapanış sütunlarından değil.
    expected = {
        ("Bet365", "1"): 2.00, ("Bet365", "X"): 2.01, ("Bet365", "2"): 2.02,
        ("Betway", "1"): 2.03, ("Betway", "X"): 2.04, ("Betway", "2"): 2.05,
    }
    assert values.keys() == expected.keys()
    for key, value in expected.items():
        assert abs(values[key] - value) < 1e-9
