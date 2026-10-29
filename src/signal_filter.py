"""Sinyal adayları için filtreler ve kontrollü kayıt işlemleri."""

import json
from math import isfinite

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db_manager import Signal


FILTER_VERSION = "1.0"


def filter_signals(
    probabilities: dict,
    odds: dict,
    min_probability: float = 40.0,
    min_odds: float = 1.01,
) -> dict:
    """1X2 olasılıklarını ve oranları kontrol eder; veritabanına yazmaz."""

    selections = ("MS_1", "MS_X", "MS_2")
    odds_keys = {"MS_1": "1", "MS_X": "X", "MS_2": "2"}

    if (
        not isinstance(min_probability, (int, float))
        or isinstance(min_probability, bool)
        or not isfinite(min_probability)
        or not 0 <= min_probability <= 100
    ):
        raise ValueError("min_probability 0 ile 100 arasında olmalıdır.")

    if (
        not isinstance(min_odds, (int, float))
        or isinstance(min_odds, bool)
        or not isfinite(min_odds)
        or min_odds <= 1
    ):
        raise ValueError("min_odds 1'den büyük ve sonlu olmalıdır.")

    candidates = []
    rejected = []

    for selection in selections:
        probability = probabilities.get(selection)
        odd = odds.get(odds_keys[selection])

        if (
            not isinstance(probability, (int, float))
            or isinstance(probability, bool)
            or not isfinite(probability)
            or not 0 <= probability <= 100
        ):
            rejected.append({
                "selection": selection,
                "reason": "Olasılık eksik veya geçersiz.",
            })
            continue

        if (
            not isinstance(odd, (int, float))
            or isinstance(odd, bool)
            or not isfinite(odd)
            or odd < min_odds
        ):
            rejected.append({
                "selection": selection,
                "reason": "Oran eksik veya geçersiz.",
            })
            continue

        if probability < min_probability:
            rejected.append({
                "selection": selection,
                "reason": f"Olasılık %{min_probability:.1f} eşiğinin altında.",
            })
            continue

        candidates.append({
            "selection": selection,
            "probability_pct": round(float(probability), 2),
            "odds": float(odd),
            "status": "candidate",
            "reason": (
                "İlk olasılık ve oran filtrelerini geçti; "
                "henüz değer bahsi doğrulanmadı."
            ),
        })

    return {
        "candidates": candidates,
        "rejected": rejected,
        "filters": {
            "min_probability_pct": min_probability,
            "min_odds": min_odds,
            "version": FILTER_VERSION,
        },
    }




def save_signal_candidates(
    db: Session,
    fixture_id: int,
    candidates: list[dict],
    bookmaker: str,
    analysis_run_id: str,
    analysis_version: str,
    market_margin_pct: float | None = None,
) -> dict:
    """
    Sinyal adaylarını geçmiş kayıtları değiştirmeden kaydeder.

    Aynı maç, sinyal türü, analiz çalışması ve bahis şirketi
    kombinasyonu tekrar gelirse mevcut kayıt korunur.

    Commit/rollback çağıran koda aittir.
    """
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    if not isinstance(fixture_id, int) or isinstance(fixture_id, bool) or fixture_id <= 0:
        raise ValueError("fixture_id pozitif bir tam sayı olmalıdır.")

    for name, value in (
        ("bookmaker", bookmaker),
        ("analysis_run_id", analysis_run_id),
        ("analysis_version", analysis_version),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} boş olmayan bir metin olmalıdır.")

    if market_margin_pct is not None:
        if (
            not isinstance(market_margin_pct, (int, float))
            or isinstance(market_margin_pct, bool)
            or not isfinite(market_margin_pct)
        ):
            raise ValueError("market_margin_pct sonlu bir sayı veya None olmalıdır.")

    inserted = 0
    skipped = 0

    for candidate in candidates:
        selection = candidate.get("selection")

        if selection not in {"MS_1", "MS_X", "MS_2"}:
            raise ValueError(f"Geçersiz 1X2 seçim türü: {selection!r}")

        strength = candidate.get("probability_pct")
        odds_value = candidate.get("odds")

        if (
            not isinstance(strength, (int, float))
            or isinstance(strength, bool)
            or not isfinite(strength)
            or not 0 <= strength <= 100
        ):
            raise ValueError(f"Geçersiz olasılık: {strength!r}")

        if (
            not isinstance(odds_value, (int, float))
            or isinstance(odds_value, bool)
            or not isfinite(odds_value)
            or odds_value <= 1
        ):
            raise ValueError(f"Geçersiz oran: {odds_value!r}")

        signal_type = f"1X2_{selection}"

        payload = {
            "filter_version": FILTER_VERSION,
            "analysis_version": analysis_version,
            "analysis_run_id": analysis_run_id,
            "bookmaker": bookmaker,
            "market": "1X2",
            "selection": selection,
            "probability_pct": round(float(strength), 2),
            "odds": float(odds_value),
            "market_margin_pct": market_margin_pct,
            "status": candidate.get("status", "candidate"),
            "reason": candidate.get("reason", ""),
            "strength_meaning": (
                "normalize edilmiş piyasa olasılığı; bağımsız tahmin değildir"
            ),
        }

        statement = (
            sqlite_insert(Signal)
            .values(
                fixture_id=fixture_id,
                signal_type=signal_type,
                strength=float(strength),
                analysis_run_id=analysis_run_id,
                analysis_version=analysis_version,
                bookmaker=bookmaker,
                odds_captured_at=None,
                payload_json=json.dumps(payload, ensure_ascii=False),
            )
            .on_conflict_do_nothing(
                index_elements=[
                    "fixture_id",
                    "signal_type",
                    "analysis_run_id",
                    "bookmaker",
                ]
            )
        )

        result = db.execute(statement)

        if result.rowcount == 1:
            inserted += 1
        else:
            skipped += 1

    db.flush()

    return {"inserted": inserted, "skipped": skipped}
