import ast
from pathlib import Path

target = Path("src/db_manager.py")
original = target.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: beklenen 1 eşleşme, bulunan {count}. "
            "Dosya değiştirilmedi."
        )
    updated = updated.replace(old, new, 1)

replace_once(
    """    kickoff_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    kickoff_time_known: Mapped[bool] = mapped_column(
""",
    """    kickoff_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    kickoff_tz_name: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    kickoff_time_known: Mapped[bool] = mapped_column(
""",
    "Fixture kickoff_tz_name",
)

replace_once(
    """        CheckConstraint(
            "kickoff_tz_basis IN ('verified', 'unknown', 'not_applicable')",
            name="ck_fixtures_kickoff_tz_basis",
        ),
        Index("ix_fixtures_kickoff", "kickoff_utc"),
        Index("ix_fixtures_kickoff_date", "kickoff_date"),
        Index("ix_fixtures_league_season", "league", "season"),
""",
    """        CheckConstraint(
            "("
            "(kickoff_time_known = 0 "
            "AND kickoff_time_raw IS NULL "
            "AND kickoff_tz_basis = 'not_applicable' "
            "AND kickoff_tz_name IS NULL "
            "AND kickoff_utc IS NULL)"
            " OR "
            "(kickoff_time_known = 1 "
            "AND kickoff_time_raw IS NOT NULL "
            "AND kickoff_tz_basis = 'unknown' "
            "AND kickoff_tz_name IS NULL "
            "AND kickoff_utc IS NULL)"
            " OR "
            "(kickoff_time_known = 1 "
            "AND kickoff_time_raw IS NOT NULL "
            "AND kickoff_tz_basis = 'verified' "
            "AND kickoff_tz_name IS NOT NULL "
            "AND kickoff_utc IS NOT NULL)"
            ")",
            name="ck_fixtures_kickoff_consistency",
        ),
        Index("ix_fixtures_kickoff", "kickoff_utc"),
        Index("ix_fixtures_kickoff_date_id", "kickoff_date", "id"),
        Index(
            "ix_fixtures_league_season_kickoff_date",
            "league", "season", "kickoff_date",
        ),
""",
    "Fixture constraints and indexes",
)

replace_once(
    """    quality_flags_json: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
""",
    "",
    "Remove obsolete FixtureStats quality_flags_json",
)

quality_model = '''

class FixtureQualityFlag(Base):
    """Degismez mac kalite denetimi isaretleri."""

    __tablename__ = "fixture_quality_flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    fixture_id: Mapped[int] = mapped_column(
        ForeignKey("fixtures.id", ondelete="CASCADE"),
        nullable=False,
    )

    provider: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    team_side: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    flag: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    details_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="{}",
        server_default=text("'{}'"),
    )

    rule_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "team_side IN ('home', 'away', 'match')",
            name="ck_fixture_quality_flags_team_side",
        ),
        CheckConstraint(
            "json_valid(details_json)",
            name="ck_fixture_quality_flags_details_json",
        ),
        UniqueConstraint(
            "fixture_id",
            "provider",
            "team_side",
            "flag",
            "rule_version",
            name="uq_fixture_quality_flags_identity",
        ),
        Index(
            "ix_fixture_quality_flags_fixture",
            "fixture_id",
        ),
    )


'''

replace_once(
    "\n\nclass OddsSnapshot(Base):",
    quality_model + 'class OddsSnapshot(Base):',
    "Insert FixtureQualityFlag model",
)

try:
    ast.parse(updated)
except SyntaxError:
    raise RuntimeError("AST doğrulaması başarısız. Dosya değiştirilmedi.")

if updated == original:
    raise RuntimeError("Hiçbir değişiklik yapılmadı.")

target.write_text(updated, encoding="utf-8", newline="")
print("Updated:", target)
print("AST validation: passed")
print("Database files modified: none")
