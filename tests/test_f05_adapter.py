"""F-05 DB adapter tests: mock ORM values, never connect to production."""
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
import pytest

from src.f05_adapter import from_db_fixture
from src.f05_comparison import F05Error

UTC = timezone.utc


def fixture(**kwargs):
    values = dict(id=17, source="football_data", league="T1", season="2026-2027",
                  kickoff_date=date(2026, 10, 20), kickoff_utc=datetime(2026, 10, 20, 17),
                  kickoff_tz_basis="verified", home_goals=1, away_goals=0, status="finished")
    values.update(kwargs)
    return NS(**values)


def row(selection, *, bookmaker="Bet365", odds=2.0, captured_at=datetime(2026, 10, 20, 16),
        basis="recorded", odds_type="opening"):
    return NS(bookmaker=bookmaker, market="1X2", selection=selection, odds=odds,
              captured_at=captured_at, captured_at_basis=basis, odds_type=odds_type)


def test_adapter_groups_all_three_selections_on_identical_timestamp_and_provenance():
    result = from_db_fixture(fixture(), [row("1"), row("X", odds=3.5), row("2", odds=4.0)],
                             result_available_at=datetime(2026, 10, 20, 20, tzinfo=UTC))
    assert result["fixture_id"] == "17"
    assert result["kickoff_date"] == "2026-10-20"
    assert result["kickoff_utc"] == "2026-10-20T17:00:00Z"
    assert result["result_available_at"] == "2026-10-20T20:00:00Z"
    assert result["outcome"] == "1"
    assert len(result["market_snapshots"]) == 1
    assert result["market_snapshots"][0]["odds_1x2"] == {"1": 2.0, "X": 3.5, "2": 4.0}
    assert result["market_snapshots"][0]["market_type"] == "pre_match"


def test_adapter_does_not_invent_result_time_or_kickoff():
    no_time = from_db_fixture(fixture(kickoff_utc=None, kickoff_tz_basis="unknown"), [])
    assert no_time["kickoff_utc"] is None
    assert no_time["result_available_at"] is None
    assert no_time["market_snapshots"] == []


def test_adapter_refuses_partial_mixed_timestamp_and_duplicate_groups():
    rows = [row("1"), row("X", captured_at=datetime(2026, 10, 20, 15), odds=3.5), row("2", odds=4)]
    assert from_db_fixture(fixture(), rows)["market_snapshots"] == []
    rows = [row("1"), row("1"), row("X"), row("2")]
    assert from_db_fixture(fixture(), rows)["market_snapshots"] == []


def test_adapter_preserves_unknown_odds_type_instead_of_calling_it_opening():
    rows = [row("1", odds_type="unknown"), row("X", odds_type="unknown"),
            row("2", odds_type="unknown")]
    out = from_db_fixture(fixture(), rows)
    assert out["market_snapshots"][0]["market_type"] == "unknown"


def test_adapter_keeps_proxies_marked_and_does_not_claim_capture():
    rows = [row(s, basis="kickoff_proxy", captured_at=datetime(2026, 10, 20, 17))
            for s in ("1", "X", "2")]
    out = from_db_fixture(fixture(), rows)
    assert out["market_snapshots"][0]["captured_at_basis"] == "kickoff_proxy"
    assert out["market_snapshots"][0]["kickoff_utc"] == "2026-10-20T17:00:00Z"


def test_adapter_rejects_naive_externally_supplied_result_available_timestamp():
    with pytest.raises(F05Error, match="explicit timezone"):
        from_db_fixture(fixture(), [], result_available_at=datetime(2026, 10, 20, 20))
