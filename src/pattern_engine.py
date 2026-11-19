import math
import re

from datetime import date, datetime, timedelta, timezone
from numbers import Integral

import numpy as np
from sqlalchemy import select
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
    *,
    as_of: datetime | date | None = None,
    odds_time_policy: str = "kickoff_convention",
):
    """Read-only single-fixture market analysis with explicit time provenance."""
    if odds_time_policy not in {"kickoff_convention", "strict"}:
        raise ValueError("odds_time_policy 'kickoff_convention' veya 'strict' olmalıdır.")
    fixture = db.scalar(select(Fixture).where(Fixture.id == fixture_id))
    if fixture is None:
        return {"error": f"Maç ID {fixture_id} bulunamadı."}
    if as_of is not None and not isinstance(as_of, (date, datetime)):
        raise ValueError("as_of date veya datetime olmalıdır.")
    if isinstance(as_of, datetime) and as_of.tzinfo is None:
        raise ValueError("Açık as_of datetime saat dilimi içermelidir.")
    mode = "date" if (isinstance(as_of, date) and not isinstance(as_of, datetime)) or (
        as_of is None and fixture.kickoff_utc is None
    ) else "utc"
    if mode == "utc":
        cutoff_utc = _as_utc(as_of if as_of is not None else fixture.kickoff_utc)
        cutoff_date = cutoff_utc.date()
    else:
        cutoff_utc = None
        cutoff_date = as_of if as_of is not None else _fixture_date(fixture)
    snapshots = list(db.scalars(
        select(OddsSnapshot).where(
            OddsSnapshot.fixture_id == fixture_id,
            OddsSnapshot.market == "1X2",
            OddsSnapshot.bookmaker == bookmaker,
        ).order_by(OddsSnapshot.id.asc())
    ).all())
    group = _select_policy_odds(
        snapshots, fixture, mode=mode, as_of_utc=cutoff_utc,
        as_of_date=cutoff_date, policy=odds_time_policy,
    )
    if group is None:
        return {"error": (
            f"Maç ID {fixture_id} için {bookmaker} "
            f"({odds_time_policy}) politikasına uygun tam 1X2 oran seti bulunamadı."
        )}
    captured_at, odds_dict, basis = group
    analysis = calculate_1x2_probabilities(
        odds_dict["1"], odds_dict["X"], odds_dict["2"]
    )
    return {
        "fixture_id": fixture_id,
        "fixture": f"{fixture.home_team} vs {fixture.away_team}",
        "bookmaker": bookmaker,
        "odds_captured_at": captured_at.isoformat() if captured_at else None,
        "odds_captured_at_basis": basis,
        "as_of_mode": mode,
        "odds_time_policy": odds_time_policy,
        "odds_used": {key: odds_dict[key] for key in _REQUIRED_SELECTIONS},
        "analysis": analysis,
        "warnings": (["Oran gerçek yakalama zamanı olarak doğrulanmadı."]
                     if basis != "recorded" else []),
    }


SIMILARITY_ANALYSIS_VERSION = "similar-fixtures-2.1-r2"
SIMILARITY_DEFAULT_SOURCE = "football_data"
SIMILARITY_MIN_RELIABLE_POOL = 30
SIMILARITY_FEATURE_NAMES = (
    "p_home_norm_pct",
    "p_draw_norm_pct",
    "p_away_norm_pct",
    "market_margin_pct",
)

_REQUIRED_SELECTIONS = ("1", "X", "2")
_ODDS_QUERY_CHUNK = 500
_TWIN_WINDOW = timedelta(days=2)

# "Test" yalnızca ayrı bir sözcük olarak aranır ("Test Istanbul", "football_data_test").
# "Contest", "latest" gibi sözcükler yanlışlıkla test verisi sayılmaz.
_TEST_TOKEN_PATTERN = re.compile(r"(?<![^\W_])test(?![^\W_])", re.IGNORECASE)


def _as_utc(value: datetime) -> datetime:
    """SQLite saat dilimsiz (UTC) döndürür; hepsini saat dilimli UTC'ye çevirir."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_name(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def _is_test_fixture(fixture) -> bool:
    """Takım, lig veya kaynak adında ayrı sözcük olarak "test" geçen maçlar yapaydır."""
    return any(
        _TEST_TOKEN_PATTERN.search(text or "")
        for text in (
            fixture.home_team,
            fixture.away_team,
            fixture.league,
            fixture.source,
        )
    )


def _similarity_feature_vector(
    odds_home: float, odds_draw: float, odds_away: float
) -> list[float]:
    """[p_home_norm, p_draw_norm, p_away_norm, market_margin_pct] (hepsi yüzde puan).

    Vig arındırma, calculate_1x2_probabilities ile aynı formüldür; burada yuvarlama
    yapılmaz. Geçersiz oranlarda ValueError verir.
    """
    calculate_1x2_probabilities(odds_home, odds_draw, odds_away)

    raw = [1.0 / odds_home, 1.0 / odds_draw, 1.0 / odds_away]
    total = sum(raw)
    return [
        raw[0] / total * 100.0,
        raw[1] / total * 100.0,
        raw[2] / total * 100.0,
        (total - 1.0) * 100.0,
    ]


def _latest_complete_odds(rows, as_of: datetime):
    """as_of anına kadar (dahil) alınmış en son TAM 1X2 oran grubunu döndürür.

    rows, id sırasına göre sıralı OddsSnapshot benzeri nesnelerdir. Dönüş:
    (captured_at_utc, {"1": ..., "X": ..., "2": ...}) veya None.
    """
    groups: dict = {}
    for row in rows:
        captured_at = _as_utc(row.captured_at)
        if captured_at > as_of:
            continue
        groups.setdefault(captured_at, {})[row.selection] = row.odds

    complete = [
        (captured_at, odds)
        for captured_at, odds in groups.items()
        if all(selection in odds for selection in _REQUIRED_SELECTIONS)
    ]
    if not complete:
        return None
    return max(complete, key=lambda item: item[0])


def _fixture_date(fixture):
    """Use the *source-local* match date; never invent a kickoff time."""
    value = getattr(fixture, "kickoff_date", None)
    if value is not None:
        return value
    kickoff = getattr(fixture, "kickoff_utc", None)
    if kickoff is None:
        raise ValueError("Fixture has neither kickoff_date nor kickoff_utc.")
    return _as_utc(kickoff).date()


def _select_policy_odds(rows, fixture, *, mode, as_of_utc, as_of_date, policy):
    """Pick a complete 1X2 group without treating proxies as recorded observations.

    Return (time_used, odds, captured_at_basis) or None. A date-only cutoff
    cannot establish an ordering within its calendar day: recorded snapshots
    are therefore usable only if dated before the cutoff day.
    """
    eligible = {}
    fixture_utc = getattr(fixture, "kickoff_utc", None)
    fixture_utc = _as_utc(fixture_utc) if fixture_utc is not None else None
    fixture_date = _fixture_date(fixture)
    for row in rows:
        basis = getattr(row, "captured_at_basis", None)
        # Legacy pure-function test doubles only: a timestamp means recorded.
        if basis is None:
            basis = "recorded" if row.captured_at is not None else "unknown"
        if basis not in {"recorded", "kickoff_proxy", "unknown"}:
            continue
        captured = getattr(row, "captured_at", None)
        captured_utc = _as_utc(captured) if captured is not None else None
        if policy == "strict" and (basis != "recorded" or captured_utc is None):
            continue
        if basis == "recorded":
            if captured_utc is None:
                continue
            if mode == "utc":
                if captured_utc > as_of_utc:
                    continue
            elif captured_utc.date() >= as_of_date:
                continue
            time_used = captured_utc
        else:
            if policy != "kickoff_convention":
                continue
            # Proxy/unknown basis denotes a market attached to kickoff by
            # convention, NOT an independently recorded capture time.
            if mode == "utc":
                if fixture_utc is None:
                    if fixture_date > as_of_date:
                        continue
                elif fixture_utc > as_of_utc:
                    continue
            elif fixture_date > as_of_date:
                continue
            time_used = fixture_utc if basis == "kickoff_proxy" else None
        # Never mix rows with different bases or timestamps into one set.
        group_key = (basis, captured_utc if basis == "recorded" else time_used)
        group = eligible.setdefault(group_key, {})
        group[row.selection] = row.odds

    completed = []
    for (basis, time_used), odds in eligible.items():
        if all(selection in odds for selection in _REQUIRED_SELECTIONS):
            # Prefer recorded evidence, then latest eligible time.
            priority = 2 if basis == "recorded" else (1 if basis == "kickoff_proxy" else 0)
            completed.append((priority, time_used or datetime.min.replace(tzinfo=timezone.utc),
                              time_used, odds, basis))
    if not completed:
        return None
    _, _, time_used, odds, basis = max(completed, key=lambda record: record[:2])
    return time_used, odds, basis


def _result_label(home_goals: int, away_goals: int) -> str:
    if home_goals > away_goals:
        return "1"
    if home_goals == away_goals:
        return "X"
    return "2"


def _build_candidate_pool(target, fixtures, odds_by_fixture, as_of, result_lag,
                          *, as_of_mode="utc", as_of_date=None):
    """Exclude unavailable results, test fixtures, and same-match copies.

    With an exact UTC cutoff, verified kicks use result_lag. A fixture without
    verified UTC uses conservative source-local calendar-date comparison;
    never guess its hour. Date mode requires a strictly earlier kickoff_date.
    """
    excluded = {
        "same_fixture": 0,
        "test_data": 0,
        "twin_fixture": 0,
        "result_not_yet_known": 0,
        "no_complete_odds": 0,
        "invalid_odds": 0,
    }
    if as_of_date is None:
        if as_of is None:
            raise ValueError("as_of_date is required when as_of is unavailable.")
        as_of_date = as_of.date()
    target_home = _normalize_name(target.home_team)
    target_away = _normalize_name(target.away_team)
    target_kickoff = getattr(target, "kickoff_utc", None)
    target_kickoff = _as_utc(target_kickoff) if target_kickoff is not None else None
    target_date = _fixture_date(target)

    candidates = []
    for fixture in fixtures:
        if fixture.id == target.id:
            excluded["same_fixture"] += 1
            continue
        if _is_test_fixture(fixture):
            excluded["test_data"] += 1
            continue
        fixture_date = _fixture_date(fixture)
        kickoff = getattr(fixture, "kickoff_utc", None)
        kickoff = _as_utc(kickoff) if kickoff is not None else None
        same_teams = (
            _normalize_name(fixture.home_team) == target_home
            and _normalize_name(fixture.away_team) == target_away
        )
        if same_teams and (
            (target_kickoff is not None and kickoff is not None
             and abs(kickoff - target_kickoff) < _TWIN_WINDOW)
            or ((target_kickoff is None or kickoff is None)
                and abs((fixture_date - target_date).days) <= 1)
        ):
            excluded["twin_fixture"] += 1
            continue

        if as_of_mode == "utc" and kickoff is not None:
            result_available = kickoff + result_lag < as_of
        else:
            result_available = fixture_date < as_of_date
        if not result_available:
            excluded["result_not_yet_known"] += 1
            continue

        group = odds_by_fixture.get(fixture.id)
        if group is None:
            excluded["no_complete_odds"] += 1
            continue
        captured_at, odds, basis = (group if len(group) == 3
                                    else (group[0], group[1], "recorded"))
        try:
            vector = _similarity_feature_vector(odds["1"], odds["X"], odds["2"])
        except (ValueError, TypeError, ZeroDivisionError):
            excluded["invalid_odds"] += 1
            continue
        candidates.append({
            "fixture": fixture, "kickoff": kickoff,
            "kickoff_date": fixture_date, "captured_at": captured_at,
            "captured_at_basis": basis, "vector": vector,
        })
    return candidates, excluded


def _rank_candidates(target_vector, candidates, margin_weight: float):
    """scikit-learn NearestNeighbors ile Öklid mesafesine göre tüm adayları sıralar.

    Eşit mesafelerde sıra deterministiktir: önce eski kickoff, sonra küçük fixture id.
    """
    weights = np.array([1.0, 1.0, 1.0, float(margin_weight)])
    matrix = np.array([c["vector"] for c in candidates], dtype=float) * weights
    query = np.array([target_vector], dtype=float) * weights

    model = NearestNeighbors(metric="euclidean", algorithm="brute")
    model.fit(matrix)
    _, indices = model.kneighbors(query, n_neighbors=len(candidates))
    order = indices[0]

    # scikit-learn'ün kare açılımlı mesafesi özdeş vektörlerde 1e-7 mertebesinde gürültü
    # üretebilir; raporlanan ve eşitlik bozmada kullanılan mesafe doğrudan farktan hesaplanır.
    exact = np.sqrt(((matrix[order] - query) ** 2).sum(axis=1))

    return sorted(
        zip(exact.tolist(), order.tolist()),
        key=lambda pair: (
            round(pair[0], 9),
            candidates[pair[1]].get("kickoff_date")
            or (candidates[pair[1]]["kickoff"].date()
                if candidates[pair[1]].get("kickoff") is not None
                else _fixture_date(candidates[pair[1]]["fixture"])),
            candidates[pair[1]]["fixture"].id,
        ),
    )


def _summarize_neighbors(neighbors: list[dict]) -> dict | None:
    if not neighbors:
        return None

    count = len(neighbors)
    result_counts = {"1": 0, "X": 0, "2": 0}
    total_goals = []
    both_scored = 0
    for neighbor in neighbors:
        result_counts[neighbor["result"]] += 1
        total_goals.append(neighbor["home_goals"] + neighbor["away_goals"])
        if neighbor["home_goals"] > 0 and neighbor["away_goals"] > 0:
            both_scored += 1

    return {
        "n": count,
        "result_counts": result_counts,
        "result_pct": {
            key: round(value / count * 100.0, 1) for key, value in result_counts.items()
        },
        "avg_total_goals": round(sum(total_goals) / count, 2),
        "over_2_5_pct": round(
            sum(1 for goals in total_goals if goals > 2) / count * 100.0, 1
        ),
        "btts_pct": round(both_scored / count * 100.0, 1),
    }


def _rounded_probabilities(vector: list[float]) -> dict:
    return {
        "MS_1": round(vector[0], 2),
        "MS_X": round(vector[1], 2),
        "MS_2": round(vector[2], 2),
    }


def _compute_similarity_result(
    target,
    target_odds_rows,
    fixtures,
    odds_rows_by_fixture,
    *,
    n_neighbors: int,
    bookmaker: str,
    source: str | None,
    as_of: datetime | None,
    as_of_date,
    as_of_mode: str,
    odds_time_policy: str,
    as_of_defaulted: bool,
    result_lag: timedelta,
    margin_weight: float,
) -> dict:
    """Build a provenance-aware, read-only similarity result."""
    target_group = _select_policy_odds(
        target_odds_rows, target, mode=as_of_mode, as_of_utc=as_of,
        as_of_date=as_of_date, policy=odds_time_policy,
    )
    cutoff_label = as_of.isoformat() if as_of_mode == "utc" else as_of_date.isoformat()
    if target_group is None:
        return {"error": (
            f"Hedef maç ID {target.id} için {bookmaker}, {cutoff_label} "
            f"anına kadar {odds_time_policy} politikasına uygun "
            "tam bir 1X2 oran seti bulunamadı."
        )}
    target_captured_at, target_odds, target_basis = target_group
    try:
        target_vector = _similarity_feature_vector(
            target_odds["1"], target_odds["X"], target_odds["2"]
        )
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        return {"error": f"Hedef maçın oranları geçersiz: {exc}"}

    odds_by_fixture = {}
    for fixture in fixtures:
        group = _select_policy_odds(
            odds_rows_by_fixture.get(fixture.id, ()), fixture,
            mode=as_of_mode, as_of_utc=as_of, as_of_date=as_of_date,
            policy=odds_time_policy,
        )
        if group is not None:
            odds_by_fixture[fixture.id] = group

    candidates, excluded = _build_candidate_pool(
        target, fixtures, odds_by_fixture, as_of, result_lag,
        as_of_mode=as_of_mode, as_of_date=as_of_date,
    )
    neighbors = []
    if candidates:
        ranked = _rank_candidates(target_vector, candidates, margin_weight)
        for distance, index in ranked[:n_neighbors]:
            candidate = candidates[index]
            fixture = candidate["fixture"]
            neighbors.append({
                "fixture_id": fixture.id,
                "home_team": fixture.home_team,
                "away_team": fixture.away_team,
                "home_goals": fixture.home_goals,
                "away_goals": fixture.away_goals,
                "result": _result_label(fixture.home_goals, fixture.away_goals),
                "distance": round(float(distance), 6),
                "kickoff_date": candidate["kickoff_date"].isoformat(),
                "kickoff_utc": (
                    candidate["kickoff"].isoformat()
                    if candidate["kickoff"] is not None else None
                ),
                "probabilities": _rounded_probabilities(candidate["vector"]),
                "market_margin_pct": round(candidate["vector"][3], 2),
                "odds_captured_at": (
                    candidate["captured_at"].isoformat()
                    if candidate["captured_at"] is not None else None
                ),
                "odds_captured_at_basis": candidate["captured_at_basis"],
            })

    warnings = []
    pool_size = len(candidates)
    if not pool_size:
        warnings.append("Benzerlik havuzu boş: bu as_of anında uygun geçmiş maç yok.")
    elif pool_size < SIMILARITY_MIN_RELIABLE_POOL:
        warnings.append(
            f"Aday havuzu küçük ({pool_size} < {SIMILARITY_MIN_RELIABLE_POOL}): "
            "benzerlik sonuçları istatistiksel olarak güvenilir değildir."
        )
    if 0 < len(neighbors) < n_neighbors:
        warnings.append(
            f"İstenen {n_neighbors} komşudan yalnızca {len(neighbors)} tanesi bulundu."
        )
    if as_of_mode == "date" or any(c["kickoff"] is None for c in candidates):
        warnings.append(
            "Tarih hassasiyetinde karşılaştırma kullanıldı; "
            "doğrulanmış kickoff UTC saati olmayan maçlarda sonuç saati varsayılmadı."
        )
    if target_basis != "recorded" or any(
        c["captured_at_basis"] != "recorded" for c in candidates
    ):
        warnings.append(
            "Oran zamanı gerçek kayıt olarak doğrulanmadı: "
            "kickoff_convention bir piyasa konvansiyonudur, gerçek capture zamanı değildir."
        )

    return {
        "analysis_version": SIMILARITY_ANALYSIS_VERSION,
        "fixture_id": target.id,
        "fixture": f"{target.home_team} vs {target.away_team}",
        "bookmaker": bookmaker,
        "odds_captured_at": (
            target_captured_at.isoformat()
            if target_captured_at is not None else None
        ),
        "odds_captured_at_basis": target_basis,
        "target_probabilities": _rounded_probabilities(target_vector),
        "target_market_margin_pct": round(target_vector[3], 2),
        "target_result": (
            _result_label(target.home_goals, target.away_goals)
            if target.home_goals is not None and target.away_goals is not None
            else None
        ),
        "requested_neighbors": n_neighbors,
        "found_neighbors": len(neighbors),
        "pool_size": pool_size,
        "neighbors": neighbors,
        "summary": _summarize_neighbors(neighbors),
        "parameters": {
            "n_neighbors": n_neighbors,
            "bookmaker": bookmaker,
            "source": source,
            "as_of": cutoff_label,
            "as_of_mode": as_of_mode,
            "odds_time_policy": odds_time_policy,
            "as_of_defaulted_to_target_kickoff": as_of_defaulted,
            "result_lag_hours": result_lag.total_seconds() / 3600.0,
            "margin_weight": margin_weight,
            "metric": "euclidean",
            "features": list(SIMILARITY_FEATURE_NAMES),
        },
        "excluded": excluded,
        "warnings": warnings,
    }


def find_similar_fixtures(
    db: Session,
    fixture_id: int,
    n_neighbors: int = 5,
    bookmaker: str = "Bet365",
    *,
    as_of: datetime | date | None = None,
    as_of_mode: str | None = None,
    odds_time_policy: str = "kickoff_convention",
    source: str | None = SIMILARITY_DEFAULT_SOURCE,
    result_lag_hours: float = 3.0,
    margin_weight: float = 1.0,
) -> dict:
    """Hedef maça piyasa görünümü bakımından en benzer GEÇMİŞ maçları bulur.

    Özellik vektörü (yüzde puan): [p_home_norm, p_draw_norm, p_away_norm,
    market_margin_pct]. Benzerlik, scikit-learn NearestNeighbors ile Öklid mesafesidir.

    Zaman sızıntısı koruması: as_of anında sonucu bilinemeyen maçlar havuza girmez
    (kickoff + result_lag_hours < as_of). as_of verilmezse hedef maçın kickoff zamanı
    kullanılır. Oran zaman damgaları şimdilik maç başlangıcı vekili olduğundan, hedef
    maçın oranının görülebilmesi için as_of >= hedef kickoff olmalıdır.

    Havuzdan hariç tutulanlar: hedefin kendisi ve kopyaları, takım/lig/kaynak adında
    ayrı sözcük olarak "test" geçen yapay maçlar, tamamlanmamış maçlar ve tam 1X2
    oranı olmayan maçlar. Hedef maçın tamamlanmış olması gerekmez.

    margin_weight, marj sütununun mesafedeki ağırlığıdır (1.0 = şartnamedeki ham vektör).

    Veritabanına yazma yapmaz. Dönen sözlük JSON'a çevrilebilir; "analysis_version",
    "parameters", "excluded" ve "warnings" alanları denetim izi (audit trail) içindir:
    sonucu kalıcılaştırmak sinyal katmanının işidir (append-only).

    Örnek:
        with get_session() as session:
            result = find_similar_fixtures(session, 120, n_neighbors=5)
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

    if source is not None and (not isinstance(source, str) or not source.strip()):
        raise ValueError("source None veya boş olmayan bir metin olmalıdır.")

    if as_of is not None and not isinstance(as_of, (date, datetime)):
        raise ValueError("as_of datetime veya date olmalıdır.")
    if as_of_mode is not None and as_of_mode not in {"utc", "date"}:
        raise ValueError("as_of_mode 'utc' veya 'date' olmalıdır.")
    if odds_time_policy not in {"kickoff_convention", "strict"}:
        raise ValueError("odds_time_policy 'kickoff_convention' veya 'strict' olmalıdır.")
    if isinstance(as_of, datetime) and as_of.tzinfo is None:
        raise ValueError("Açık as_of datetime saat dilimi bilgisi içermelidir.")
    if isinstance(as_of, date) and not isinstance(as_of, datetime) and as_of_mode == "utc":
        raise ValueError("as_of_mode='utc' için saat dilimli datetime gereklidir.")

    if (
        isinstance(result_lag_hours, bool)
        or not isinstance(result_lag_hours, (int, float))
        or not math.isfinite(result_lag_hours)
        or result_lag_hours < 0
    ):
        raise ValueError("result_lag_hours sonlu ve negatif olmayan bir sayı olmalıdır.")

    if (
        isinstance(margin_weight, bool)
        or not isinstance(margin_weight, (int, float))
        or not math.isfinite(margin_weight)
        or margin_weight < 0
    ):
        raise ValueError("margin_weight sonlu ve negatif olmayan bir sayı olmalıdır.")

    n_neighbors = int(n_neighbors)
    fixture_id = int(fixture_id)

    target = db.scalar(select(Fixture).where(Fixture.id == fixture_id))
    if target is None:
        return {"error": f"ID {fixture_id} için maç bulunamadı."}
    if _is_test_fixture(target):
        return {"error": f"ID {fixture_id} yapay/test verisi; benzerlik analizi yapılmaz."}
    if source is not None and target.source != source:
        return {
            "error": (
                f"ID {fixture_id} kaynağı ({target.source!r}) istenen kaynakla "
                f"({source!r}) uyuşmuyor."
            )
        }

    as_of_defaulted = as_of is None
    target_utc = target.kickoff_utc
    mode = as_of_mode or (
        "date" if (isinstance(as_of, date) and not isinstance(as_of, datetime))
        or (as_of is None and target_utc is None) else "utc"
    )
    if mode == "utc":
        if as_of is None:
            if target_utc is None:
                raise ValueError("UTC modu için doğrulanmış hedef kickoff saati gereklidir.")
            as_of_utc = _as_utc(target_utc)
        else:
            as_of_utc = _as_utc(as_of)
        as_of_date = as_of_utc.date()
    else:
        as_of_utc = None
        as_of_date = (
            _fixture_date(target) if as_of is None
            else (_as_utc(as_of).date() if isinstance(as_of, datetime) else as_of)
        )

    def odds_statement(fixture_ids):
        statement = select(OddsSnapshot).where(
            OddsSnapshot.fixture_id.in_(fixture_ids),
            OddsSnapshot.market == "1X2",
            OddsSnapshot.bookmaker == bookmaker,
        )
        if source is not None:
            statement = statement.where(OddsSnapshot.source == source)
        return statement.order_by(OddsSnapshot.id.asc())

    target_odds_rows = list(db.scalars(odds_statement([target.id])).all())

    fixture_statement = select(Fixture).where(
        Fixture.status == "finished",
        Fixture.home_goals.is_not(None),
        Fixture.away_goals.is_not(None),
        Fixture.id != target.id,
    )
    if source is not None:
        fixture_statement = fixture_statement.where(Fixture.source == source)
    fixtures = list(db.scalars(fixture_statement.order_by(Fixture.id.asc())).all())

    odds_rows_by_fixture: dict = {}
    fixture_ids = [fixture.id for fixture in fixtures]
    for start in range(0, len(fixture_ids), _ODDS_QUERY_CHUNK):
        chunk = fixture_ids[start : start + _ODDS_QUERY_CHUNK]
        for row in db.scalars(odds_statement(chunk)).all():
            odds_rows_by_fixture.setdefault(row.fixture_id, []).append(row)

    return _compute_similarity_result(
        target,
        target_odds_rows,
        fixtures,
        odds_rows_by_fixture,
        n_neighbors=n_neighbors,
        bookmaker=bookmaker,
        source=source,
        as_of=as_of_utc,
        as_of_date=as_of_date,
        as_of_mode=mode,
        odds_time_policy=odds_time_policy,
        as_of_defaulted=as_of_defaulted,
        result_lag=timedelta(hours=float(result_lag_hours)),
        margin_weight=float(margin_weight),
    )
