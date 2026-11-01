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
