import math

from numbers import Integral

from sqlalchemy.orm import Session
from sklearn.neighbors import NearestNeighbors

from src.db_manager import OddsSnapshot, Fixture


def calculate_1x2_probabilities(odds_home: float, odds_draw: float, odds_away: float) -> dict:
    """
    1X2 oranlarını alır, ham olasılıkları hesaplar, piyasa marjını (vig)
    ve normalize edilmiş piyasa olasılıklarını döner.
    """
    if not all(
        odds > 0 and math.isfinite(odds)
        for odds in (odds_home, odds_draw, odds_away)
    ):
        raise ValueError("Oranlar sıfırdan büyük olmalıdır.")

    p_home_raw = 1.0 / odds_home
    p_draw_raw = 1.0 / odds_draw
    p_away_raw = 1.0 / odds_away

    total_raw = p_home_raw + p_draw_raw + p_away_raw
    market_margin = total_raw - 1.0

    p_home_norm = p_home_raw / total_raw
    p_draw_norm = p_draw_raw / total_raw
    p_away_norm = p_away_raw / total_raw

    return {
        "raw_probabilities": {
            "MS_1": round(p_home_raw * 100, 2),
            "MS_X": round(p_draw_raw * 100, 2),
            "MS_2": round(p_away_raw * 100, 2),
            "total_sum": round(total_raw * 100, 2),
        },
        "market_margin_pct": round(market_margin * 100, 2),
        "normalized_probabilities": {
            "MS_1": round(p_home_norm * 100, 2),
            "MS_X": round(p_draw_norm * 100, 2),
            "MS_2": round(p_away_norm * 100, 2),
            "total_sum": round(
                (p_home_norm + p_draw_norm + p_away_norm) * 100, 2
            ),
        },
    }


def analyze_fixture_1x2_from_db(
    db: Session,
    fixture_id: int,
    bookmaker: str = "Bet365",
):
    """
    Maç ve bahis şirketi için aynı zaman grubundaki tam 1X2 setini analiz eder.
    """
    snapshots = (
        db.query(OddsSnapshot)
        .filter(
            OddsSnapshot.fixture_id == fixture_id,
            OddsSnapshot.market == "1X2",
            OddsSnapshot.bookmaker == bookmaker,
        )
        .order_by(OddsSnapshot.captured_at.desc(), OddsSnapshot.id.desc())
        .all()
    )

    if not snapshots:
        return {
            "error": (
                f"Maç ID {fixture_id} için "
                f"{bookmaker} 1X2 oranları bulunamadı."
            )
        }

    groups = {}
    for snapshot in snapshots:
        groups.setdefault(snapshot.captured_at, {})[snapshot.selection] = (
            snapshot.odds
        )

    required_selections = {"1", "X", "2"}
    complete_groups = [
        (captured_at, odds)
        for captured_at, odds in groups.items()
        if required_selections.issubset(odds)
    ]

    if not complete_groups:
        return {
            "error": (
                f"Maç ID {fixture_id} için {bookmaker} "
                "şirketinde aynı zaman grubunda tam 1X2 oran seti bulunamadı."
            )
        }

    captured_at, odds_dict = max(
        complete_groups,
        key=lambda item: item[0],
    )

    odds_home = odds_dict["1"]
    odds_draw = odds_dict["X"]
    odds_away = odds_dict["2"]

    analysis = calculate_1x2_probabilities(
        odds_home,
        odds_draw,
        odds_away,
    )

    fixture = db.query(Fixture).filter(Fixture.id == fixture_id).first()

    return {
        "fixture_id": fixture_id,
        "fixture": (
            f"{fixture.home_team} vs {fixture.away_team}"
            if fixture
            else "Bilinmiyor"
        ),
        "bookmaker": bookmaker,
        "odds_captured_at": captured_at.isoformat(),
        "odds_used": {
            "1": odds_home,
            "X": odds_draw,
            "2": odds_away,
        },
        "analysis": analysis,
    }


def find_similar_fixtures(
    db: Session,
    fixture_id: int,
    n_neighbors: int = 5,
    bookmaker: str = "Bet365",
) -> dict:
    """
    Normalize edilmiş 1X2 olasılıklarına göre benzer tamamlanmış maçları bulur.

    Yalnızca football_data kaynaklı maçları ve oran kayıtlarını kullanır.
    Veritabanına yazma işlemi yapmaz.
    """
    if (
        isinstance(n_neighbors, bool)
        or not isinstance(n_neighbors, Integral)
        or n_neighbors <= 0
    ):
        raise ValueError("n_neighbors pozitif bir tam sayı olmalıdır.")

    if not isinstance(fixture_id, Integral) or isinstance(fixture_id, bool):
        raise ValueError("fixture_id bir tam sayı olmalıdır.")

    if not isinstance(bookmaker, str) or not bookmaker.strip():
        raise ValueError("bookmaker boş olmayan bir metin olmalıdır.")

    fixture_query = db.query(Fixture).filter(
        Fixture.id == int(fixture_id),
        Fixture.source == "football_data",
        Fixture.status == "finished",
        Fixture.home_goals.isnot(None),
        Fixture.away_goals.isnot(None),
    )
    target = fixture_query.first()

    if target is None:
        return {
            "error": (
                f"ID {fixture_id} için uygun, tamamlanmış gerçek maç "
                "bulunamadı."
            )
        }

    required = {"1", "X", "2"}

    def get_latest_complete_odds(candidate_id):
        rows = (
            db.query(OddsSnapshot)
            .filter(
                OddsSnapshot.fixture_id == candidate_id,
                OddsSnapshot.source == "football_data",
                OddsSnapshot.bookmaker == bookmaker,
                OddsSnapshot.market == "1X2",
            )
            .order_by(
                OddsSnapshot.captured_at.desc(),
                OddsSnapshot.id.desc(),
            )
            .all()
        )

        groups = {}
        for row in rows:
            groups.setdefault(row.captured_at, {})[row.selection] = row.odds

        complete = [
            (timestamp, odds)
            for timestamp, odds in groups.items()
            if required.issubset(odds)
        ]

        if not complete:
            return None

        return max(complete, key=lambda item: item[0])

    target_group = get_latest_complete_odds(target.id)
    if target_group is None:
        return {
            "error": (
                f"Hedef maç ID {target.id} için {bookmaker} "
                "aynı zaman grubunda tam 1X2 oran seti bulunamadı."
            )
        }

    target_timestamp, target_odds = target_group

    def probability_vector(odds):
        values = [1.0 / odds["1"], 1.0 / odds["X"], 1.0 / odds["2"]]
        total = sum(values)
        return [value / total for value in values]

    target_vector = probability_vector(target_odds)
    candidates = []

    fixtures = (
        db.query(Fixture)
        .filter(
            Fixture.source == "football_data",
            Fixture.status == "finished",
            Fixture.home_goals.isnot(None),
            Fixture.away_goals.isnot(None),
            Fixture.id != target.id,
        )
        .order_by(Fixture.id.asc())
        .all()
    )

    for fixture in fixtures:
        latest_group = get_latest_complete_odds(fixture.id)
        if latest_group is None:
            continue

        captured_at, odds = latest_group
        candidates.append(
            {
                "fixture": fixture,
                "captured_at": captured_at,
                "odds": odds,
                "vector": probability_vector(odds),
            }
        )

    if not candidates:
        return {
            "fixture_id": target.id,
            "fixture": f"{target.home_team} vs {target.away_team}",
            "bookmaker": bookmaker,
            "odds_captured_at": target_timestamp.isoformat(),
            "target_probabilities": {
                "MS_1": round(target_vector[0] * 100, 2),
                "MS_X": round(target_vector[1] * 100, 2),
                "MS_2": round(target_vector[2] * 100, 2),
            },
            "requested_neighbors": int(n_neighbors),
            "found_neighbors": 0,
            "neighbors": [],
        }

    vectors = [candidate["vector"] for candidate in candidates]
    model = NearestNeighbors(metric="euclidean", algorithm="brute")
    model.fit(vectors)

    count = min(int(n_neighbors), len(candidates))
    distances, indices = model.kneighbors(
        [target_vector],
        n_neighbors=count,
    )

    neighbors = []
    for distance, index in zip(distances[0], indices[0]):
        fixture = candidates[int(index)]["fixture"]
        home_goals = fixture.home_goals
        away_goals = fixture.away_goals

        if home_goals > away_goals:
            result = "1"
        elif home_goals == away_goals:
            result = "X"
        else:
            result = "2"

        neighbors.append(
            {
                "fixture_id": fixture.id,
                "home_team": fixture.home_team,
                "away_team": fixture.away_team,
                "home_goals": home_goals,
                "away_goals": away_goals,
                "result": result,
                "distance": round(float(distance), 6),
            }
        )

    return {
        "fixture_id": target.id,
        "fixture": f"{target.home_team} vs {target.away_team}",
        "bookmaker": bookmaker,
        "odds_captured_at": target_timestamp.isoformat(),
        "target_probabilities": {
            "MS_1": round(target_vector[0] * 100, 2),
            "MS_X": round(target_vector[1] * 100, 2),
            "MS_2": round(target_vector[2] * 100, 2),
        },
        "requested_neighbors": int(n_neighbors),
        "found_neighbors": len(neighbors),
        "neighbors": neighbors,
    }
