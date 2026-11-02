"""find_similar_fixtures kullanım örneği (yalnızca okur, veritabanına yazmaz).

Depo kökünden çalıştırın:

    python scripts\\similar_fixtures_demo.py                       # son maçları ve id'lerini listeler
    python scripts\\similar_fixtures_demo.py --fixture-id 12       # id ile analiz
    python scripts\\similar_fixtures_demo.py --home Galatasaray    # takım adıyla ara (kısmi eşleşme)
    python scripts\\similar_fixtures_demo.py --fixture-id 12 --n 10 --margin-weight 0.5
    python scripts\\similar_fixtures_demo.py --fixture-id 12 --as-of 2026-10-20T12:00:00+00:00

Not: Oran zaman damgaları maç başlangıcı vekili olduğundan --as-of, hedef maçın
kickoff zamanından önce verilirse hedefin oranı görünmez ve hata sözlüğü döner.
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from src.db_manager import Fixture, get_session  # noqa: E402
from src.pattern_engine import find_similar_fixtures  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Benzer maç örüntü analizi (salt-okunur).")
    parser.add_argument("--fixture-id", type=int, help="Analiz edilecek maçın fixture id'si.")
    parser.add_argument("--home", help="Ev sahibi takım adı (kısmi eşleşme).")
    parser.add_argument("--away", help="Deplasman takım adı (kısmi eşleşme).")
    parser.add_argument("--n", type=int, default=5, help="Komşu sayısı (varsayılan 5).")
    parser.add_argument("--bookmaker", default="Bet365")
    parser.add_argument("--as-of", help="ISO 8601 zaman (saat dilimi yoksa UTC kabul edilir).")
    parser.add_argument("--margin-weight", type=float, default=1.0)
    args = parser.parse_args()

    with get_session() as session:
        fixture_id = args.fixture_id

        if fixture_id is None:
            statement = select(Fixture).order_by(Fixture.kickoff_utc.desc())
            if args.home:
                statement = statement.where(Fixture.home_team.ilike(f"%{args.home}%"))
            if args.away:
                statement = statement.where(Fixture.away_team.ilike(f"%{args.away}%"))
            matches = list(session.scalars(statement.limit(10)).all())

            if not (args.home or args.away) or len(matches) != 1:
                print("Eşleşen maçlar (en yeniden eskiye):")
                for fixture in matches:
                    print(
                        f"  id={fixture.id:<4} {fixture.kickoff_utc}  "
                        f"{fixture.home_team} - {fixture.away_team}  [{fixture.status}]"
                    )
                print("\nAnaliz için: --fixture-id <id>")
                return 0
            fixture_id = matches[0].id

        as_of = datetime.fromisoformat(args.as_of) if args.as_of else None
        result = find_similar_fixtures(
            session,
            fixture_id,
            n_neighbors=args.n,
            bookmaker=args.bookmaker,
            as_of=as_of,
            margin_weight=args.margin_weight,
        )

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
