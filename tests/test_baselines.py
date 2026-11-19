from datetime import datetime, timedelta, timezone

import pytest

from src.baselines import (
    BaselineError, EqualProbabilityBaseline, LeaguePriorBaseline, MarketBaseline,
    evaluate_baseline_sanity, market_probabilities, remove_margin_proportional,
    select_market_snapshot,
)

AS_OF = datetime(2026, 5, 1, 15, 0, tzinfo=timezone.utc)


def test_equal_probability_baseline():
    model = EqualProbabilityBaseline().fit([])
    assert model.predict_proba([{}, {}], AS_OF) == [(1/3, 1/3, 1/3)] * 2
    with pytest.raises(BaselineError):
        model.predict_proba([{}], datetime(2026, 5, 1))


def test_league_prior_is_training_only_and_league_specific():
    train = [
        {"league": "A", "outcome": "1"}, {"league": "A", "outcome": "1"},
        {"league": "A", "outcome": "X"}, {"league": "B", "outcome": "2"},
    ]
    model = LeaguePriorBaseline().fit(train)
    assert model.predict_proba([{"league": "A"}, {"league": "B"}], AS_OF) == [
        (2/3, 1/3, 0.0), (0.0, 0.0, 1.0)
    ]


def test_league_prior_laplace_smoothing_and_unseen_league():
    model = LeaguePriorBaseline(alpha=1).fit([{"league": "A", "outcome": "1"}])
    assert model.predict_proba([{"league": "A"}], AS_OF) == [(0.5, 0.25, 0.25)]
    with pytest.raises(BaselineError, match="unseen"):
        model.predict_proba([{"league": "B"}], AS_OF)


def test_proportional_hand_calculation():
    raw = (0.5, 1/3, 0.25)
    total = sum(raw)
    assert remove_margin_proportional((2, 3, 4)) == pytest.approx(
        tuple(x/total for x in raw)
    )


@pytest.mark.parametrize("method", ["proportional", "power", "shin"])
def test_margin_methods_sum_to_one(method):
    probs = market_probabilities((2.1, 3.4, 3.8), method)
    assert sum(probs) == pytest.approx(1.0)
    assert all(0 <= p <= 1 for p in probs)


def test_invalid_odds_rejected():
    with pytest.raises(BaselineError):
        market_probabilities((2.0, 1.0, 4.0))


def test_recorded_pinnacle_closing_selected():
    snaps = [
        {"bookmaker": "average", "market_type": "closing",
         "captured_at_basis": "recorded", "captured_at": AS_OF-timedelta(minutes=5)},
        {"bookmaker": "pinnacle", "market_type": "pre_match",
         "captured_at_basis": "recorded", "captured_at": AS_OF-timedelta(minutes=2)},
        {"bookmaker": "pinnacle", "market_type": "closing",
         "captured_at_basis": "recorded", "captured_at": AS_OF-timedelta(minutes=10)},
    ]
    selected = select_market_snapshot(snaps, as_of=AS_OF)
    assert selected.bookmaker == "pinnacle" and selected.market_type == "closing"


def test_future_and_unknown_snapshots_excluded():
    snaps = [
        {"bookmaker": "pinnacle", "market_type": "closing",
         "captured_at_basis": "recorded", "captured_at": AS_OF+timedelta(seconds=1)},
        {"bookmaker": "average", "market_type": "closing",
         "captured_at_basis": "unknown", "captured_at": None},
    ]
    assert select_market_snapshot(snaps, as_of=AS_OF) is None


def test_proxy_is_explicit_and_can_be_disabled():
    snap = {"bookmaker": "pinnacle", "market_type": "closing",
            "captured_at_basis": "kickoff_proxy", "kickoff_utc": AS_OF}
    selected = select_market_snapshot([snap], as_of=AS_OF)
    assert selected and selected.is_proxy
    assert "not a recorded capture time" in selected.warning
    assert select_market_snapshot([snap], as_of=AS_OF, allow_kickoff_proxy=False) is None


def test_recorded_snapshot_preferred_to_proxy():
    recorded = {"bookmaker": "pinnacle", "market_type": "pre_match",
                "captured_at_basis": "recorded", "captured_at": AS_OF-timedelta(minutes=1)}
    proxy = {"bookmaker": "pinnacle", "market_type": "closing",
             "captured_at_basis": "kickoff_proxy", "kickoff_utc": AS_OF}
    assert select_market_snapshot([proxy, recorded], as_of=AS_OF).snapshot is recorded


def test_market_baseline_reports_unavailable_without_imputation():
    result = MarketBaseline().predict_available([{"market_snapshots": []}], AS_OF)
    assert result[0]["status"] == "unavailable"
    assert result[0]["probabilities"] is None


def test_market_baseline_marks_proxy_and_generates_probabilities():
    snap = {"bookmaker": "pinnacle", "market_type": "closing",
            "captured_at_basis": "kickoff_proxy", "kickoff_utc": AS_OF,
            "odds_1x2": (2.0, 3.0, 4.0)}
    row = MarketBaseline().predict_available([{"market_snapshots": [snap]}], AS_OF)[0]
    assert row["status"] == "available" and row["is_proxy"]
    assert row["captured_at_basis"] == "kickoff_proxy"
    assert sum(row["probabilities"]) == pytest.approx(1.0)


def test_strict_market_api_raises_when_any_fixture_is_missing():
    with pytest.raises(BaselineError, match="predict_available"):
        MarketBaseline().predict_proba([{"market_snapshots": []}], AS_OF)


def test_sanity_check_is_diagnostic_not_hard_gate():
    result = evaluate_baseline_sanity({"prior": 0.22, "market": 0.24}, 0.23)
    assert result["prior"]["warning"] is None
    assert result["market"]["warning"] is not None
