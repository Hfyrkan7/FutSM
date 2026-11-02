"""FutSM: compare SQLite databases with the current ORM schema.

Production, scratch and rebuild databases are opened read-only.
The only database created is a temporary reference database generated from
Base.metadata; it is removed automatically when the script exits.
"""
from __future__ import annotations

import ast
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_DB = ROOT / "database" / "football_engine.db"
SCRATCH_DB = ROOT / "database" / "scratch_loadtest.db"
REBUILD_DB = ROOT / "database" / "football_engine_rebuild.db"


def open_readonly(path: Path) -> sqlite3.Connection:
    """Open an existing SQLite file without permitting writes."""
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def sqlite_affinity(declared_type: str) -> str:
    """Return SQLite's effective type affinity."""
    value = (declared_type or "").upper()
    if "INT" in value:
        return "INTEGER"
    if any(token in value for token in ("CHAR", "CLOB", "TEXT")):
        return "TEXT"
    if not value or "BLOB" in value:
        return "BLOB"
    if any(token in value for token in ("REAL", "FLOA", "DOUB")):
        return "REAL"
    return "NUMERIC"


def normalize_sql(value: str | None) -> str | None:
    if value is None:
        return None
    # Preserve case because SQL string literals may be case-sensitive.
    return re.sub(r"\s+", " ", value.strip())


def extract_partial_where(index_sql: str | None) -> str | None:
    if not index_sql:
        return None
    match = re.search(r"\bwhere\b(.*)$", index_sql, flags=re.IGNORECASE | re.DOTALL)
    return normalize_sql(match.group(1)) if match else None


def check_clauses(create_sql: str | None) -> tuple[str, ...]:
    if not create_sql:
        return ()
    clauses = re.findall(
        r"CHECK\s*\((?:[^()]|\([^()]*\))*\)",
        create_sql,
        flags=re.IGNORECASE,
    )
    return tuple(sorted(normalize_sql(item) or "" for item in clauses))


def inspect_schema(connection: sqlite3.Connection) -> dict[str, Any]:
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    result: dict[str, Any] = {}

    for table in sorted(tables):
        quoted_table = '"' + table.replace('"', '""') + '"'
        create_row = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()

        columns = []
        for row in connection.execute(f"PRAGMA table_info({quoted_table})"):
            # SQLite treats INTEGER PRIMARY KEY as non-null even if PRAGMA
            # reports notnull=0.
            columns.append((
                row[1],
                sqlite_affinity(row[2]),
                bool(row[3] or row[5]),
                row[4],
                row[5],
            ))

        indexes = []
        for row in connection.execute(f"PRAGMA index_list({quoted_table})"):
            _, index_name, is_unique, origin, is_partial = row
            quoted_index = '"' + index_name.replace('"', '""') + '"'
            key_columns = tuple(
                (
                    item[2] if item[2] is not None else f"<expr:{item[1]}>",
                    bool(item[3]),
                    (item[4] or "BINARY").upper(),
                )
                for item in connection.execute(
                    f"PRAGMA index_xinfo({quoted_index})"
                )
                if item[5]  # key columns only; ignore rowid/auxiliary columns
            )
            index_sql_row = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' AND name=?",
                (index_name,),
            ).fetchone()
            index_sql = index_sql_row[0] if index_sql_row else None

            # Autoindex names contain generated sequence numbers. Their
            # semantics are represented by origin, uniqueness and key columns.
            semantic_name = index_name if origin == "c" else None
            indexes.append((
                semantic_name,
                bool(is_unique),
                origin,
                bool(is_partial),
                key_columns,
                extract_partial_where(index_sql),
            ))

        foreign_keys = tuple(sorted(
            tuple(row)
            for row in connection.execute(
                f"PRAGMA foreign_key_list({quoted_table})"
            )
        ))
        result[table] = {
            # Column order can differ after ALTER TABLE without changing
            # named-column ORM semantics, so compare by column name.
            "columns": tuple(sorted(columns, key=lambda item: item[0])),
            "indexes": tuple(sorted(indexes, key=repr)),
            "foreign_keys": foreign_keys,
            "checks": check_clauses(create_row[0] if create_row else None),
        }
    return result


def print_schema_comparison(
    label: str, actual: dict[str, Any], expected: dict[str, Any]
) -> int:
    print(f"\n===== {label}: MODEL CREATE_ALL İLE KARŞILAŞTIRMA =====")
    differences = 0

    for table in sorted(set(actual) | set(expected)):
        if table not in actual:
            print(f"FARK {table}: veritabanında tablo yok")
            differences += 1
            continue
        if table not in expected:
            print(f"FARK {table}: model metadata tablosunda yok")
            differences += 1
            continue

        for category in ("columns", "indexes", "foreign_keys", "checks"):
            if actual[table][category] != expected[table][category]:
                print(f"FARK {table}.{category}")
                print(f"  DB    : {actual[table][category]}")
                print(f"  MODEL : {expected[table][category]}")
                differences += 1

    if differences == 0:
        print(
            "EŞİT: tablo/sütun/indeks/yabancı anahtar/CHECK tanımları "
            "karşılaştırılan alanlarda aynı."
        )
    else:
        print(f"Toplam fark kategorisi: {differences}")
    return differences


def odds_model_details(odds_column: Any) -> None:
    print("\n===== MODEL: odds_snapshots.odds_type =====")
    print(f"type          : {odds_column.type}")
    print(f"nullable      : {odds_column.nullable}")
    print(f"default       : {odds_column.default.arg if odds_column.default else None}")
    print(
        "server_default: "
        f"{odds_column.server_default.arg if odds_column.server_default else None}"
    )
    checks = [
        str(constraint.sqltext)
        for constraint in odds_column.table.constraints
        if constraint.__class__.__name__ == "CheckConstraint"
        and "odds_type" in str(constraint.sqltext).lower()
    ]
    print(f"odds_type CHECK: {checks or 'YOK (modelde odds_type CHECK tanımı yok)'}")


def loader_odds_type_writes(loader_path: Path) -> None:
    print("\n===== data_loader.py: OddsSnapshot odds_type yazımı =====")
    if not loader_path.is_file():
        print(f"Loader dosyası bulunamadı: {loader_path}")
        return

    tree = ast.parse(loader_path.read_text(encoding="utf-8-sig"))
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "OddsSnapshot"
    ]
    if not calls:
        print("OddsSnapshot(...) çağrısı bulunamadı.")
        return

    explicit_values = []
    for node in calls:
        has_keyword = any(keyword.arg == "odds_type" for keyword in node.keywords)
        explicit_values.append(has_keyword)
        print(
            f"OddsSnapshot çağrısı satır {node.lineno}: "
            f"odds_type keyword mevcut = {has_keyword}"
        )

    if not any(explicit_values):
        print(
            "SONUÇ: loader odds_type değerini açıkça yazmıyor; "
            "ORM/server default uygulanır."
        )
    elif all(explicit_values):
        print("SONUÇ: tüm OddsSnapshot çağrıları odds_type değerini açıkça veriyor.")
    else:
        print("SONUÇ: bazı OddsSnapshot çağrıları odds_type değerini açıkça veriyor.")


def print_odds_type_distribution(
    connection: sqlite3.Connection, label: str
) -> None:
    print(f"\n===== {label} odds_type DAĞILIMI =====")
    columns = {
        row[1]
        for row in connection.execute("PRAGMA table_info(odds_snapshots)")
    }
    if "odds_type" not in columns:
        print("odds_type sütunu yok")
        return

    for value, count in connection.execute(
        "SELECT odds_type, COUNT(*) FROM odds_snapshots "
        "GROUP BY odds_type ORDER BY odds_type"
    ):
        print(f"{value!r}: {count}")


def main() -> int:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    # Set these before importing db_manager/config so its configured database
    # engine cannot point at the production database.
    with tempfile.TemporaryDirectory(prefix="futsm-schema-reference-") as temp_dir:
        os.environ["APP_ENV"] = "testing"
        os.environ["DATABASE_DIR"] = temp_dir
        os.environ["DB_NAME"] = "metadata_reference.db"

        from src.db_manager import Base, OddsSnapshot, engine as reference_engine  # noqa: E402

        try:
            Base.metadata.create_all(bind=reference_engine)
            reference_engine.dispose()

            reference_path = Path(temp_dir) / "metadata_reference.db"
            with open_readonly(reference_path) as connection:
                reference_schema = inspect_schema(connection)

            print("===== REFERANS MODEL ŞEMASI =====")
            print("Geçici referans DB oluşturuldu; işlem sonunda otomatik silinecek.")

            for path, label in (
                (PRODUCTION_DB, "PRODUCTION"),
                (SCRATCH_DB, "SCRATCH"),
                (REBUILD_DB, "REBUILD"),
            ):
                print(f"\n===== {label}: {path} =====")
                if not path.is_file():
                    print("DOSYA YOK")
                    continue

                with open_readonly(path) as connection:
                    actual = inspect_schema(connection)
                    print_schema_comparison(label, actual, reference_schema)

                    if label == "REBUILD":
                        print("\n===== REBUILD KAYIT SAYILARI =====")
                        for table in ("fixtures", "odds_snapshots", "fixture_stats"):
                            if table not in actual:
                                print(f"{table}: TABLO YOK")
                            else:
                                count = connection.execute(
                                    f'SELECT COUNT(*) FROM "{table}"'
                                ).fetchone()[0]
                                print(f"{table}: {count}")

                    if label in {"SCRATCH", "REBUILD"}:
                        print_odds_type_distribution(connection, label)

            odds_model_details(OddsSnapshot.__table__.c.odds_type)
            loader_odds_type_writes(ROOT / "src" / "data_loader.py")
            print("\nTanılama tamamlandı. Mevcut DB bağlantıları salt okunurdu.")
            return 0
        finally:
            reference_engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
