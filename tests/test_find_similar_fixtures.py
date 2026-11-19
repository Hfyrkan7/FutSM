"""find_similar_fixtures testleri.

test_unit_*: veritabanı gerektirmeyen saf hesaplama testleri.
test_db_*  : tests/conftest.py'nin geçici SQLite veritabanında çalışan entegrasyon testleri.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import func, select

from src.db_manager import Fixture, OddsSnapshot, get_session
from src.pattern_engine import (
    _build_candidate_pool,
    _is_test_fixture,
    _latest_complete_odds,
    _rank_candidates,
    _similarity_feature_vector,
    _summarize_neighbors,
    calculate_1x2_probabilities,
    find_similar_fixtures,
)

UTC = timezone.utc
TARGET_KICKOFF = datetime(2026, 10, 20, 17, 0, tzinfo=UTC)
TARGET_ODDS = (2.0, 3.4, 3.8)


# ----------------------------------------------------------------- yardımcılar


def make_fixture(fixture_id, home="A", away="B", kickoff=None, league="T1",
                 source="football_data", goals=(1, 0)):
    return NS(
        id=fixture_id,
        home_team=home,
        away_team=away,
        league=league,
        source=source,
        kickoff_utc=kickoff or datetime(2026, 10, 1, 17, 0, tzinfo=UTC),
        home_goals=goals[0],
        away_goals=goals[1],
    )


def make_rows(odds, captured_at, start_id=1):
    return [
        NS(id=start_id + index, selection=selection, odds=value, captured_at=captured_at)
        for index, (selection, value) in enumerate(zip(("1", "X", "2"), odds))
    ]


def add_fixture(session, home, away, kickoff, goals=None, status="finished",
                league="T1", source="football_data", odds=None):
    fixture = Fixture(
        source=source,
        external_id=f"{home}|{away}|{kickoff.isoformat()}",
        league=league,
        season="2026-2027",
        home_team=home,
        away_team=away,
        kickoff_date=kickoff.astimezone(UTC).date(),
        kickoff_time_raw=kickoff.astimezone(UTC).strftime("%H:%M"),
        kickoff_utc=kickoff,
        kickoff_tz_name="UTC",
        kickoff_time_known=True,
        kickoff_tz_basis="verified",
        home_goals=None if goals is None else goals[0],
        away_goals=None if goals is None else goals[1],
        status=status,
    )
    session.add(fixture)
    session.flush()
    if odds is not None:
        for selection, value in zip(("1", "X", "2"), odds):
            session.add(
                OddsSnapshot(
                    fixture_id=fixture.id,
                    bookmaker="Bet365",
                    market="1X2",
                    selection=selection,
                    odds=value,
                    captured_at=kickoff,
                    captured_at_basis="kickoff_proxy",
                    source=source,
                )
            )
        session.flush()
    return fixture.id


def seed_basic_pool(session):
    """Hedef + dört geçmiş maç. Dönüş: (hedef_id, {ad: id})."""
    target = add_fixture(session, "Hedef", "Rakip", TARGET_KICKOFF, goals=(2, 1), odds=TARGET_ODDS)
    ids = {
        "A": add_fixture(session, "A1", "A2", datetime(2026, 10, 1, 17, 0, tzinfo=UTC),
                         goals=(2, 1), odds=(2.0, 3.4, 3.8)),
        "B": add_fixture(session, "B1", "B2", datetime(2026, 10, 2, 17, 0, tzinfo=UTC),
                         goals=(1, 1), odds=(2.1, 3.4, 3.6)),
        "C": add_fixture(session, "C1", "C2", datetime(2026, 10, 3, 17, 0, tzinfo=UTC),
                         goals=(3, 0), odds=(1.5, 4.5, 7.0)),
        "D": add_fixture(session, "D1", "D2", datetime(2026, 10, 4, 17, 0, tzinfo=UTC),
                         goals=(0, 2), odds=(3.5, 3.4, 2.1)),
    }
    return target, ids


# ------------------------------------------------------------ birim testleri


def test_unit_test_data_detection_matches_whole_words_only():
    assert _is_test_fixture(make_fixture(1, home="Test Istanbul", away="Ankara"))
    assert _is_test_fixture(make_fixture(2, home="TEST Ankara"))
    assert _is_test_fixture(make_fixture(3, league="Test League"))
    assert _is_test_fixture(make_fixture(4, source="football_data_test"))
    assert not _is_test_fixture(make_fixture(5, home="Contest FC", away="Latest United"))
    assert not _is_test_fixture(make_fixture(6, home="Galatasaray", away="Fenerbahce"))


def test_unit_feature_vector_matches_calculate_1x2_probabilities():
    vector = _similarity_feature_vector(*TARGET_ODDS)
    reference = calculate_1x2_probabilities(*TARGET_ODDS)

    assert round(vector[0], 2) == reference["normalized_probabilities"]["MS_1"]
    assert round(vector[1], 2) == reference["normalized_probabilities"]["MS_X"]
    assert round(vector[2], 2) == reference["normalized_probabilities"]["MS_2"]
    assert round(vector[3], 2) == reference["market_margin_pct"]
    assert abs(sum(vector[:3]) - 100.0) < 1e-9

    for bad in ((0.0, 3.0, 4.0), (float("nan"), 3.0, 4.0), (2.0, float("inf"), 4.0)):
        with pytest.raises(ValueError):
            _similarity_feature_vector(*bad)


def test_unit_latest_complete_odds_respects_as_of_and_completeness():
    t1 = datetime(2026, 10, 1, 12, 0)  # SQLite gibi saat dilimsiz (UTC)
    t2 = datetime(2026, 10, 2, 12, 0)
    t3 = datetime(2026, 10, 3, 12, 0)
    rows = (
        make_rows((2.0, 3.0, 4.0), t1, start_id=1)
        + make_rows((2.5, 3.5, 4.5), t2, start_id=4)[:2]  # eksik grup: "2" yok
        + make_rows((9.0, 9.0, 9.0), t3, start_id=7)
    )

    captured_at, odds = _latest_complete_odds(rows, datetime(2026, 10, 2, 18, 0, tzinfo=UTC))

    assert captured_at == t1.replace(tzinfo=UTC)
    assert odds == {"1": 2.0, "X": 3.0, "2": 4.0}
    assert _latest_complete_odds(rows, datetime(2026, 9, 30, tzinfo=UTC)) is None


def test_unit_candidate_pool_reports_every_exclusion_reason():
    target = make_fixture(100, home="Hedef", away="Rakip", kickoff=TARGET_KICKOFF)
    good_odds = (TARGET_ODDS[0], TARGET_ODDS[1], TARGET_ODDS[2])
    old = datetime(2026, 10, 1, 17, 0, tzinfo=UTC)

    fixtures = [
        make_fixture(100, home="Hedef", away="Rakip", kickoff=TARGET_KICKOFF),  # kendisi
        make_fixture(1, home="Test Istanbul", kickoff=old),  # yapay veri
        make_fixture(2, home="hedef", away=" RAKIP ", kickoff=TARGET_KICKOFF - timedelta(hours=30)),  # kopya
        make_fixture(3, kickoff=TARGET_KICKOFF - timedelta(hours=1)),  # sonucu henüz bilinmiyor
        make_fixture(4, kickoff=old),  # oranı yok
        make_fixture(5, kickoff=old),  # geçersiz oran
        make_fixture(6, kickoff=old),  # geçerli
    ]
    odds_by_fixture = {
        1: (old, {"1": 2.0, "X": 3.0, "2": 4.0}),
        2: (old, {"1": 2.0, "X": 3.0, "2": 4.0}),
        3: (old, {"1": 2.0, "X": 3.0, "2": 4.0}),
        5: (old, {"1": 0.0, "X": 3.0, "2": 4.0}),
        6: (old, {"1": good_odds[0], "X": good_odds[1], "2": good_odds[2]}),
    }

    candidates, excluded = _build_candidate_pool(
        target, fixtures, odds_by_fixture, TARGET_KICKOFF, timedelta(hours=3)
    )

    assert [c["fixture"].id for c in candidates] == [6]
    assert excluded == {
        "same_fixture": 1,
        "test_data": 1,
        "twin_fixture": 1,
        "result_not_yet_known": 1,
        "no_complete_odds": 1,
        "invalid_odds": 1,
    }


def test_unit_ranking_is_ordered_and_tie_break_is_deterministic():
    vector = [50.0, 25.0, 25.0, 5.0]
    candidates = [
        {"fixture": make_fixture(5), "kickoff": datetime(2026, 10, 2, tzinfo=UTC), "vector": vector},
        {"fixture": make_fixture(9), "kickoff": datetime(2026, 10, 1, tzinfo=UTC), "vector": vector},
        {"fixture": make_fixture(3), "kickoff": datetime(2026, 10, 1, tzinfo=UTC), "vector": vector},
        {"fixture": make_fixture(7), "kickoff": datetime(2026, 10, 1, tzinfo=UTC),
         "vector": [40.0, 30.0, 30.0, 5.0]},
    ]

    ranked = _rank_candidates(vector, candidates, margin_weight=1.0)
    order = [candidates[index]["fixture"].id for _distance, index in ranked]

    assert order == [3, 9, 5, 7]
    assert [d for d, _ in ranked] == sorted(d for d, _ in ranked)

    # Yalnızca marjı farklı adaylar margin_weight=0 iken aynı uzaklıktadır.
    by_margin = [
        {"fixture": make_fixture(1), "kickoff": datetime(2026, 10, 1, tzinfo=UTC), "vector": [50, 25, 25, 5.0]},
        {"fixture": make_fixture(2), "kickoff": datetime(2026, 10, 1, tzinfo=UTC), "vector": [50, 25, 25, 9.0]},
    ]
    zero_weight = _rank_candidates([50, 25, 25, 5.0], by_margin, margin_weight=0.0)
    assert [d for d, _ in zero_weight] == [0.0, 0.0]
    full_weight = _rank_candidates([50, 25, 25, 5.0], by_margin, margin_weight=1.0)
    assert full_weight[0][0] == 0.0 and full_weight[1][0] == 4.0


def test_unit_summary_counts_results_and_goal_markets():
    neighbors = [
        {"result": "1", "home_goals": 2, "away_goals": 1},
        {"result": "X", "home_goals": 0, "away_goals": 0},
        {"result": "2", "home_goals": 0, "away_goals": 3},
        {"result": "1", "home_goals": 1, "away_goals": 0},
    ]

    summary = _summarize_neighbors(neighbors)

    assert summary["n"] == 4
    assert summary["result_counts"] == {"1": 2, "X": 1, "2": 1}
    assert summary["result_pct"]["1"] == 50.0
    assert summary["avg_total_goals"] == 1.75
    assert summary["over_2_5_pct"] == 50.0
    assert summary["btts_pct"] == 25.0
    assert _summarize_neighbors([]) is None


# ------------------------------------------------- veritabanı entegrasyon testleri


def test_db_returns_nearest_past_fixtures_and_keeps_existing_keys():
    with get_session() as session:
        target, ids = seed_basic_pool(session)

        result = find_similar_fixtures(session, target, n_neighbors=2)

    assert {
        "fixture_id", "fixture", "bookmaker", "odds_captured_at",
        "target_probabilities", "requested_neighbors", "found_neighbors", "neighbors",
    } <= set(result)
    assert [n["fixture_id"] for n in result["neighbors"]] == [ids["A"], ids["B"]]
    assert result["neighbors"][0]["distance"] == 0.0  # özdeş oran: doğrudan fark, gürültü yok
    assert {"fixture_id", "home_team", "away_team", "home_goals", "away_goals",
            "result", "distance"} <= set(result["neighbors"][0])
    assert result["neighbors"][0]["result"] == "1"
    assert result["pool_size"] == 4
    assert result["summary"]["n"] == 2
    assert result["target_result"] == "1"
    assert result["parameters"]["as_of_defaulted_to_target_kickoff"] is True
    json.dumps(result)  # denetim izi için JSON'a çevrilebilmeli


def test_db_target_and_its_duplicate_copy_are_never_neighbors():
    with get_session() as session:
        target, ids = seed_basic_pool(session)
        twin = add_fixture(
            session, "hedef", "RAKIP", TARGET_KICKOFF - timedelta(hours=30),
            goals=(2, 1), league="Turkey", odds=TARGET_ODDS,
        )

        result = find_similar_fixtures(session, target, n_neighbors=10)

    neighbor_ids = [n["fixture_id"] for n in result["neighbors"]]
    assert target not in neighbor_ids
    assert twin not in neighbor_ids
    assert result["excluded"]["twin_fixture"] == 1
    assert sorted(neighbor_ids) == sorted(ids.values())


def test_db_test_data_is_excluded_from_pool():
    with get_session() as session:
        target, ids = seed_basic_pool(session)
        fake_by_name = add_fixture(
            session, "Test Istanbul", "Test Ankara", datetime(2026, 10, 5, 17, 0, tzinfo=UTC),
            goals=(1, 0), league="Test League", odds=TARGET_ODDS,
        )
        fake_by_source = add_fixture(
            session, "Gercek", "Takim", datetime(2026, 10, 6, 17, 0, tzinfo=UTC),
            goals=(1, 0), source="football_data_test", odds=TARGET_ODDS,
        )

        default = find_similar_fixtures(session, target, n_neighbors=10)
        wide = find_similar_fixtures(session, target, n_neighbors=10, source=None)

    for result in (default, wide):
        neighbor_ids = {n["fixture_id"] for n in result["neighbors"]}
        assert fake_by_name not in neighbor_ids
        assert fake_by_source not in neighbor_ids
        assert neighbor_ids == set(ids.values())
    assert default["excluded"]["test_data"] == 1  # kaynak süzgeci ikinciyi zaten eler
    assert wide["excluded"]["test_data"] == 2


def test_db_future_and_unfinished_results_do_not_leak():
    with get_session() as session:
        target, ids = seed_basic_pool(session)
        # Hedeften sonra oynanmış, oranı hedefle aynı: asla komşu olmamalı.
        future = add_fixture(session, "F1", "F2", TARGET_KICKOFF + timedelta(days=1),
                             goals=(1, 0), odds=TARGET_ODDS)
        # Hedeften 1 saat önce başlamış: sonucu hedef anında bilinemez.
        too_recent = add_fixture(session, "R1", "R2", TARGET_KICKOFF - timedelta(hours=1),
                                 goals=(1, 0), odds=TARGET_ODDS)
        # Henüz oynanmamış (sonuç yok).
        unplayed = add_fixture(session, "U1", "U2", datetime(2026, 10, 7, 17, 0, tzinfo=UTC),
                               goals=None, status="scheduled", odds=TARGET_ODDS)

        result = find_similar_fixtures(session, target, n_neighbors=10)

    neighbor_ids = {n["fixture_id"] for n in result["neighbors"]}
    assert not neighbor_ids & {future, too_recent, unplayed}
    assert result["excluded"]["result_not_yet_known"] == 2  # future + too_recent


def test_db_pool_only_contains_matches_finished_before_the_target():
    with get_session() as session:
        _, ids = seed_basic_pool(session)
        # 2 Ekim 18:00'de oynanan hedef: yalnızca 1 Ekim maçı (A) bilinen sonuçludur;
        # B 2 Ekim 17:00'de başladığından sonucu henüz bilinmez.
        early_target = add_fixture(session, "E1", "E2", datetime(2026, 10, 2, 18, 0, tzinfo=UTC),
                                   goals=(1, 0), odds=TARGET_ODDS)

        result = find_similar_fixtures(session, early_target, n_neighbors=10)

    assert [n["fixture_id"] for n in result["neighbors"]] == [ids["A"]]
    assert result["excluded"]["result_not_yet_known"] >= 1


def test_db_explicit_as_of_controls_the_cutoff():
    with get_session() as session:
        target, ids = seed_basic_pool(session)
        later = add_fixture(session, "L1", "L2", TARGET_KICKOFF + timedelta(days=1),
                            goals=(1, 0), odds=TARGET_ODDS)

        default = find_similar_fixtures(session, target, n_neighbors=10)
        widened = find_similar_fixtures(
            session, target, n_neighbors=10, as_of=TARGET_KICKOFF + timedelta(days=2)
        )
        # Oran zaman damgası maç başlangıcı vekili olduğundan, hedef kickoff'tan önceki
        # bir as_of'ta hedefin oranı görünmez.
        too_early = find_similar_fixtures(
            session, target, as_of=TARGET_KICKOFF - timedelta(hours=1)
        )

    assert later not in {n["fixture_id"] for n in default["neighbors"]}
    assert later in {n["fixture_id"] for n in widened["neighbors"]}
    assert widened["parameters"]["as_of_defaulted_to_target_kickoff"] is False
    assert "error" in too_early


def test_db_target_may_be_an_unplayed_upcoming_fixture():
    with get_session() as session:
        _, ids = seed_basic_pool(session)
        upcoming = add_fixture(session, "Yeni", "Mac", datetime(2026, 10, 25, 17, 0, tzinfo=UTC),
                               goals=None, status="scheduled", odds=TARGET_ODDS)

        result = find_similar_fixtures(session, upcoming, n_neighbors=3)

    assert "error" not in result
    assert result["target_result"] is None
    assert result["neighbors"][0]["fixture_id"] == ids["A"]


def test_db_missing_target_odds_and_unknown_fixture_return_error_dicts():
    with get_session() as session:
        no_odds = add_fixture(session, "O1", "O2", TARGET_KICKOFF, goals=(1, 0), odds=None)
        fake = add_fixture(session, "Test Istanbul", "Test Ankara", TARGET_KICKOFF,
                           goals=(1, 0), odds=TARGET_ODDS)

        missing_odds = find_similar_fixtures(session, no_odds)
        unknown = find_similar_fixtures(session, 999999)
        test_target = find_similar_fixtures(session, fake)

    assert "1X2" in missing_odds["error"]
    assert "bulunamadı" in unknown["error"]
    assert "test" in test_target["error"].lower()


def test_db_is_read_only_and_reports_small_pool_warning():
    def counts(session):
        return (
            session.scalar(select(func.count()).select_from(Fixture)),
            session.scalar(select(func.count()).select_from(OddsSnapshot)),
        )

    with get_session() as session:
        target, _ = seed_basic_pool(session)
        before = counts(session)

        result = find_similar_fixtures(session, target, n_neighbors=10)

        assert counts(session) == before

    assert any("Aday havuzu küçük" in w for w in result["warnings"])
    assert any("doğrulanmadı" in w for w in result["warnings"])
    assert result["found_neighbors"] == 4


def test_db_invalid_arguments_raise_value_error():
    with get_session() as session:
        target, _ = seed_basic_pool(session)

        for kwargs in (
            {"n_neighbors": 0},
            {"n_neighbors": True},
            {"bookmaker": "  "},
            {"as_of": "2026-10-20"},
            {"margin_weight": -1},
            {"margin_weight": float("nan")},
            {"result_lag_hours": -1},
            {"source": ""},
        ):
            with pytest.raises(ValueError):
                find_similar_fixtures(session, target, **kwargs)

        with pytest.raises(ValueError):
            find_similar_fixtures(session, "1")
