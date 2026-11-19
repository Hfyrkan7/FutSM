"""F-06 synthetic-only safety, provenance and numerical tests."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import pytest

from src.f06_signal_engine import F06Error, run_f06_signal_engine

BASE = datetime(2026, 10, 20, 12, tzinfo=timezone.utc)


def report():
    return {
        "schema_version": "f05-1.0", "performance_claim_allowed": True,
        "policy": {
            "odds_time_policy": "strict", "margin_method": "proportional",
            "bookmaker_preferences": ["Pinnacle", "Bet365"],
            "source_evidence_approved": True,
        },
        "sample_sufficiency": {"sufficient": True},
        "comparison": {
            "metrics": {"model": {"rps": 0.18}, "market": {"rps": 0.21}},
            "paired_rps": {"market": {
                "mean_difference_model_minus_baseline": -0.03, "ci_upper": -0.005,
            }},
            "rows": [{
                "fixture_id": "historical-17", "source": "audited_source", "league": "T1",
                "market": {"status": "available", "is_proxy": False,
                           "captured_at_basis": "recorded", "market_type": "pre_match"},
            }],
        },
    }


def target():
    return {
        "fixture_id": "upcoming-01", "source": "audited_source", "league": "T1",
        "season": "S4", "kickoff_tz_basis": "verified",
        "kickoff_utc": BASE + timedelta(hours=8),
        "as_of": BASE + timedelta(hours=2),
        "model_generated_at": BASE + timedelta(hours=1),
        "model_training_cutoff": BASE - timedelta(hours=24),
        "model_version": "model-proof-1",
        "model_probabilities": {"1": 0.50, "X": 0.30, "2": 0.20},
        "probability_lower_bounds": {"1": 0.46, "X": 0.24, "2": 0.15},
        "uncertainty_method": "independently_backtested_lower_bounds",
        "market_snapshots": [{
            "bookmaker": "Pinnacle", "market_type": "pre_match",
            "captured_at_basis": "recorded", "captured_at": BASE + timedelta(hours=1),
            "kickoff_utc": BASE + timedelta(hours=8),
            "odds_1x2": {"1": 2.4, "X": 3.3, "2": 3.8},
        }],
    }


def evaluate(t=None, r=None, **kw):
    return run_f06_signal_engine(
        report() if r is None else r,
        [target() if t is None else t],
        approved_model_version="model-proof-1", model_identity_verified=True,
        uncertainty_evidence_verified=True, **kw,
    )


def test_positive_path_is_manual_review_only():
    out = evaluate()
    row = out["rows"][0]
    assert out["schema_version"] == "f06-1.0"
    assert out["status"] == "review_candidates_present"
    assert row["status"] == "candidate_for_manual_review"
    assert row["selected"]["selection"] == "1"
    assert row["selected"]["ev"] == pytest.approx(0.2)
    assert row["selected"]["conservative_ev"] == pytest.approx(0.104)
    assert row["selected"]["market_edge"] > 0
    assert out["execution_permitted"] is False
    assert out["publication_permitted"] is False
    assert out["performance_claim_allowed"] is False


def test_default_no_evidence_flags_fail_closed():
    out = run_f06_signal_engine(report(), [target()])
    assert out["status"] == "no_signal"
    assert out["rows"][0]["selected"] is None
    assert "model_identity_not_independently_verified" in out["rows"][0]["reasons"]
    assert "uncertainty_method_not_independently_verified" in out["rows"][0]["reasons"]


@pytest.mark.parametrize("field,value,reason", [
    ("performance_claim_allowed", False, "f05_performance_not_approved"),
])
def test_historical_gates_fail_closed(field, value, reason):
    r = report()
    r[field] = value
    assert reason in evaluate(r=r)["rows"][0]["reasons"]


@pytest.mark.parametrize("change,reason", [
    (lambda r: r["policy"].update(odds_time_policy="kickoff_convention"), "f05_not_strict_recorded"),
    (lambda r: r["policy"].update(source_evidence_approved=False), "source_evidence_not_approved"),
    (lambda r: r["sample_sufficiency"].update(sufficient=False), "historical_sample_insufficient"),
    (lambda r: r["comparison"]["metrics"]["model"].update(rps=0.22), "model_not_better_than_market"),
    (lambda r: r["comparison"]["paired_rps"]["market"].update(ci_upper=0), "market_superiority_not_established"),
    (lambda r: r["comparison"].update(paired_rps=None), "paired_market_confidence_missing"),
    (lambda r: r["comparison"]["rows"][0]["market"].update(is_proxy=True), "f05_comparison_contains_unsafe_market"),
    (lambda r: r["comparison"]["rows"][0]["market"].update(market_type="unknown"), "f05_comparison_contains_unsafe_market"),
    (lambda r: r["comparison"].update(rows=[]), "f05_comparison_scope_missing"),
])
def test_f05_gate_failures(change, reason):
    r = report()
    change(r)
    out = evaluate(r=r)
    assert out["rows"][0]["status"] == "no_signal"
    assert reason in out["rows"][0]["reasons"]


@pytest.mark.parametrize("mutation, reason", [
    (lambda t: t.update(kickoff_tz_basis="unknown"), "target_kickoff_not_verified"),
    (lambda t: t.update(source="different_source"), "target_outside_f05_source_league_scope"),
    (lambda t: t.update(league="E0"), "target_outside_f05_source_league_scope"),
    (lambda t: t.update(model_version="unvalidated_model"), "target_model_version_mismatch"),
    (lambda t: t.update(probability_lower_bounds=None), "uncertainty_lower_bounds_missing"),
    (lambda t: t.update(uncertainty_method=""), "uncertainty_method_missing"),
    (lambda t: t.update(fixture_id="historical-17"), "target_overlaps_f05_validation_sample"),
    (lambda t: t.update(market_snapshots=[]), "no_verified_pre_analysis_quote"),
])
def test_target_safety_gates(mutation, reason):
    t = target()
    mutation(t)
    out = evaluate(t=t)
    assert out["rows"][0]["status"] == "no_signal"
    assert reason in out["rows"][0]["reasons"]


@pytest.mark.parametrize("mutation", [
    lambda t: t["market_snapshots"][0].update(captured_at_basis="kickoff_proxy"),
    lambda t: t["market_snapshots"][0].update(captured_at_basis="unknown"),
    lambda t: t["market_snapshots"][0].update(market_type="unknown"),
    lambda t: t["market_snapshots"][0].update(captured_at=t["as_of"] + timedelta(seconds=1)),
    lambda t: t["market_snapshots"][0].update(captured_at=t["kickoff_utc"]),
    lambda t: t["market_snapshots"][0].update(kickoff_utc=t["kickoff_utc"] + timedelta(hours=1)),
    lambda t: t["market_snapshots"][0].update(odds_1x2={"1": 2.4, "X": 3.3}),
    lambda t: t["market_snapshots"][0].update(odds_1x2=[float("nan"), 3.3, 3.8]),
])
def test_ineligible_quotes_never_generate_review_candidate(mutation):
    t = target()
    mutation(t)
    row = evaluate(t=t)["rows"][0]
    assert row["market"]["status"] == "unavailable"
    assert row["status"] == "no_signal"


def test_quote_at_asof_is_eligible_but_never_at_kickoff():
    t = target()
    t["market_snapshots"][0]["captured_at"] = t["as_of"]
    assert evaluate(t=t)["rows"][0]["status"] == "candidate_for_manual_review"


def test_prefers_closing_then_bookmaker_then_latest_time():
    t = target()
    s = t["market_snapshots"][0]
    t["market_snapshots"] = [
        {**s, "bookmaker": "Bet365", "market_type": "closing", "odds_1x2": [1.9, 3.3, 4]},
        {**s, "bookmaker": "Pinnacle", "market_type": "closing", "odds_1x2": [2.1, 3.3, 4]},
        s,
        {**s, "bookmaker": "Pinnacle", "market_type": "closing", "captured_at": t["as_of"], "odds_1x2": [2.5, 3.3, 4]},
    ]
    row = evaluate(t=t)["rows"][0]
    assert row["market"]["bookmaker"] == "Pinnacle"
    assert row["market"]["odds_1x2"][0] == 2.5


def test_all_selections_report_diagnostics_even_if_no_threshold_passes():
    out = evaluate(min_ev=1.0, min_market_edge=0.9, min_conservative_ev=0.9)
    row = out["rows"][0]
    assert row["status"] == "no_signal"
    assert len(row["selection_diagnostics"]) == 3
    assert "no_selection_clears_thresholds" in row["reasons"]


def test_conservative_ev_gate_can_block_optimistic_positive_ev():
    t = target()
    t["probability_lower_bounds"] = [0.40, 0.24, 0.15]
    row = evaluate(t=t)["rows"][0]
    assert row["selection_diagnostics"][0]["ev"] > 0
    assert row["selection_diagnostics"][0]["conservative_ev"] < 0
    assert row["status"] == "no_signal"


def test_expected_value_is_not_market_margin_adjusted():
    row = evaluate()["rows"][0]
    first = row["selection_diagnostics"][0]
    assert first["implied_break_even_probability"] == pytest.approx(1 / 2.4)
    assert first["ev"] == pytest.approx(0.5*2.4-1)
    assert sum(row["market"]["probabilities"]) == pytest.approx(1)


@pytest.mark.parametrize("change", [
    lambda t: t.update(as_of=t["kickoff_utc"]),
    lambda t: t.update(as_of=t["kickoff_utc"] + timedelta(seconds=1)),
    lambda t: t.update(model_generated_at=t["as_of"] + timedelta(seconds=1)),
    lambda t: t.update(model_training_cutoff=t["model_generated_at"]),
    lambda t: t.update(outcome="1"),
    lambda t: t.update(home_goals=3),
    lambda t: t.update(model_probabilities=[0.8, 0.3, -0.1]),
    lambda t: t.update(model_probabilities=[0.6, 0.3, 0.2]),
    lambda t: t.update(model_probabilities=[float("nan"), 0.3, 0.2]),
    lambda t: t.update(probability_lower_bounds=[0.6, 0.2, 0.1]),
    lambda t: t.update(kickoff_utc="2026-10-20 20:00:00"),
    lambda t: t.update(market_snapshots="not-a-list"),
])
def test_broken_target_contract_rejected(change):
    t = target()
    change(t)
    with pytest.raises(F06Error):
        evaluate(t=t)


@pytest.mark.parametrize("bad", [float("nan"), -0.01, 1.01, True, "abc"])
def test_invalid_threshold_rejected(bad):
    with pytest.raises(F06Error):
        evaluate(min_ev=bad)


def test_wrong_report_schema_rejected():
    r = report()
    r["schema_version"] = "f05-0.9"
    with pytest.raises(F06Error):
        evaluate(r=r)


def test_duplicate_fixture_ids_rejected():
    with pytest.raises(F06Error, match="Duplicate"):
        run_f06_signal_engine(report(), [target(), target()])


def test_empty_targets_is_safe_and_silent():
    out = run_f06_signal_engine(report(), [])
    assert out["status"] == "no_signal"
    assert out["counts"]["targets"] == 0


def test_deterministic_result_and_no_input_mutation():
    t, r = target(), report()
    original_t, original_r = deepcopy(t), deepcopy(r)
    one = evaluate(t=t, r=r)
    assert one == evaluate(t=t, r=r)
    assert t == original_t and r == original_r


def test_multiple_targets_sorted_in_input_order_not_backfilled():
    first, second = target(), target()
    second["fixture_id"] = "upcoming-02"
    second["market_snapshots"] = []
    out = run_f06_signal_engine(report(), [first, second], approved_model_version="model-proof-1",
                                model_identity_verified=True, uncertainty_evidence_verified=True)
    assert out["counts"] == {"targets": 2, "manual_review_candidates": 1,
                             "no_signal": 1, "recorded_market_available": 1}
    assert [row["fixture_id"] for row in out["rows"]] == ["upcoming-01", "upcoming-02"]


def test_stale_market_quote_is_not_accepted():
    t=target()
    t["market_snapshots"][0]["captured_at"]=BASE-timedelta(days=1)
    row=evaluate(t=t)["rows"][0]
    assert row["status"]=="no_signal"
    assert row["market"]["status"]=="unavailable"


def test_stale_model_forecast_blocks_review_candidate():
    t=target()
    t["model_generated_at"]=BASE-timedelta(hours=3)
    row=evaluate(t=t)["rows"][0]
    assert row["status"]=="no_signal"
    assert "model_forecast_stale" in row["reasons"]


def test_age_caps_are_explicit_and_adjustable():
    t=target()
    t["market_snapshots"][0]["captured_at"]=BASE-timedelta(hours=3)
    assert evaluate(t=t)["rows"][0]["market"]["status"]=="unavailable"
    assert evaluate(t=t,max_quote_age_minutes=400)["rows"][0]["status"]=="candidate_for_manual_review"
    assert evaluate(t=t,max_quote_age_minutes=400)["rows"][0]["market"]["quote_age_minutes"]==300
