from datetime import datetime, timedelta, timezone
import json

import pytest

from src.backtest import (
    BacktestError,
    add_paired_rps_comparison,
    run_walk_forward_backtest,
    write_backtest_outputs,
)


BASE = datetime(2020, 8, 1, tzinfo=timezone.utc)


def make_match(fixture_id, season, day, outcome="1", *, feature_time=None, result_day=None):
    kickoff = BASE + timedelta(days=day)
    available = kickoff + timedelta(hours=3) if result_day is None else BASE + timedelta(days=result_day)
    feature_time = kickoff - timedelta(days=1) if feature_time is None else BASE + timedelta(days=feature_time)
    return {
        "fixture_id": fixture_id,
        "season": season,
        "kickoff_utc": kickoff,
        "result_available_at": available,
        "outcome": outcome,
        "features": {"form": 0.5},
        "feature_available_at": {"form": feature_time},
    }


class ConstantModel:
    def __init__(self):
        self.train_ids = ()

    def fit(self, train_matches):
        self.train_ids = tuple(row["fixture_id"] for row in train_matches)
        assert all("outcome" in row for row in train_matches)
        return self

    def predict_proba(self, matches, as_of):
        assert len(matches) == 1
        assert "outcome" not in matches[0]
        assert "result_available_at" not in matches[0]
        assert matches[0]["kickoff_utc"] == as_of
        return [[0.5, 0.25, 0.25]]


def test_first_season_is_warmup_and_expanding_window_uses_completed_results():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
        make_match("d", "S2", 11),
        make_match("e", "S3", 20),
    ]
    trained_counts = []

    class RecordingModel(ConstantModel):
        def fit(self, train_matches):
            super().fit(train_matches)
            trained_counts.append(len(train_matches))

    report = run_walk_forward_backtest(matches, RecordingModel, min_training_matches=0)
    assert report["walk_forward"]["warmup_season"] == "S1"
    assert [row["fixture_id"] for row in report["predictions"]] == ["c", "d", "e"]
    # For d, c's result is known before d; for c, it is not.
    assert trained_counts == [2, 3, 4]


def test_future_fixture_never_enters_training():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
        make_match("d", "S2", 11),
    ]
    seen = []

    class InspectModel(ConstantModel):
        def fit(self, train_matches):
            ids = [row["fixture_id"] for row in train_matches]
            seen.append(ids)
            return super().fit(train_matches)

    run_walk_forward_backtest(matches, InspectModel, min_training_matches=0)
    assert all("d" not in ids for ids in seen[:2])


def test_result_not_available_before_as_of_is_excluded():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10, result_day=10),
        make_match("d", "S2", 11),
    ]
    report = run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)
    # c is not eligible for d because its result timestamp is exactly day 10,
    # while d is day 11, so it is eligible; strict-before is enforced.
    assert report["predictions"][1]["training_match_count"] == 3


def test_future_feature_is_rejected():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10, feature_time=11),
    ]
    with pytest.raises(BacktestError, match="Feature leakage"):
        run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)


def test_missing_or_naive_as_of_timestamp_is_rejected():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
    ]
    matches[0]["kickoff_utc"] = datetime(2020, 8, 2)
    with pytest.raises(BacktestError, match="timezone"):
        run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)


def test_invalid_probabilities_are_rejected():
    class BadModel(ConstantModel):
        def predict_proba(self, matches, as_of):
            return [[0.7, 0.2, 0.2]]

    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
    ]
    with pytest.raises(BacktestError, match="sum to 1"):
        run_walk_forward_backtest(matches, BadModel, min_training_matches=0)


def test_deterministic_predictions_and_report_exports(tmp_path):
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
        make_match("d", "S3", 20, outcome="X"),
    ]
    first = run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)
    second = run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)
    assert first == second
    json_path, csv_path = write_backtest_outputs(first, tmp_path / "trial")
    assert json.loads(json_path.read_text(encoding="utf-8"))["predictions"]
    assert "fixture_id" in csv_path.read_text(encoding="utf-8-sig")


def test_paired_rps_comparison_uses_same_fixtures():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
        make_match("d", "S3", 20, outcome="X"),
    ]
    report = run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)
    baseline = [[1 / 3, 1 / 3, 1 / 3] for _ in report["predictions"]]
    updated = add_paired_rps_comparison(report, baseline, repetitions=100, seed=42)
    assert updated["paired_rps_vs_baseline"]["n_matches"] == 2
    assert updated["paired_rps_vs_baseline"]["seed"] == 42


def test_insufficient_sample_never_allows_performance_claim():
    matches = [
        make_match("a", "S1", 1),
        make_match("b", "S1", 2),
        make_match("c", "S2", 10),
    ]
    report = run_walk_forward_backtest(matches, ConstantModel)
    assert report["status"] == "insufficient_data"
    assert report["performance_claim_allowed"] is False


def test_training_feature_available_only_after_its_kickoff_is_rejected():
    matches = [
        make_match("a", "S1", 1, feature_time=2),
        make_match("b", "S1", 3),
        make_match("c", "S2", 10),
    ]
    with pytest.raises(BacktestError, match="training features"):
        run_walk_forward_backtest(matches, ConstantModel, min_training_matches=0)
