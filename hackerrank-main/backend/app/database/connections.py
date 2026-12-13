"""SQLite schema introspection and safe parameterized query utilities."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TableSchema:
    name: str
    table_type: str
    columns: list[dict[str, Any]]
    foreign_keys: list[dict[str, Any]]
    row_count: int

    @property
    def column_names(self) -> list[str]:
        return [col["name"] for col in self.columns]


@dataclass
class DatabaseSchema:
    db_name: str
    db_path: Path
    tables: dict[str, TableSchema] = field(default_factory=dict)

    def tables_with_column(self, *candidate_cols: str) -> list[tuple[str, str]]:
        """Return [(table_name, matched_col)] for tables containing any candidate column."""
        lower_candidates = [c.lower() for c in candidate_cols]
        matches: list[tuple[str, str]] = []
        for tbl_name, tbl in self.tables.items():
            col_map = {c.lower(): c for c in tbl.column_names}
            for cand in lower_candidates:
                if cand in col_map:
                    matches.append((tbl_name, col_map[cand]))
                    break
        return matches


def _quote_ident(identifier: str) -> str:
    """Safely quote a verified SQLite identifier."""
    escaped = identifier.replace('"', '""')
    return f'"{escaped}"'


class SQLiteInspector:
    """Read-only SQLite inspector with full multi-table schema discovery."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = dataset_dir
        self._schemas: dict[str, DatabaseSchema] = {}

    def discover_databases(self) -> dict[str, DatabaseSchema]:
        """Discover all .sqlite / .db files and introspect every table and column."""
        self._schemas.clear()
        if not self.dataset_dir.exists():
            return self._schemas

        db_files = sorted(
            list(self.dataset_dir.glob("*.sqlite"))
            + list(self.dataset_dir.glob("*.sqlite3"))
            + list(self.dataset_dir.glob("*.db"))
        )
        for db_path in db_files:
            schema = self.introspect_database(db_path)
            self._schemas[db_path.name] = schema
        return self._schemas

    def introspect_database(self, db_path: Path) -> DatabaseSchema:
        schema = DatabaseSchema(db_name=db_path.name, db_path=db_path)
        if not db_path.exists():
            return schema

        with self._connect_ro(db_path) as conn:
            cursor = conn.execute(
                """
                SELECT name, type
                FROM sqlite_master
                WHERE type IN ('table', 'view')
                  AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            )
            objects = cursor.fetchall()
            for obj in objects:
                tbl_name = str(obj["name"])
                tbl_type = str(obj["type"])
                quoted_tbl = _quote_ident(tbl_name)

                col_rows = conn.execute(f"PRAGMA table_info({quoted_tbl})").fetchall()
                columns = [
                    {
                        "cid": int(r["cid"]),
                        "name": str(r["name"]),
                        "type": str(r["type"] or ""),
                        "notnull": bool(r["notnull"]),
                        "default": r["dflt_value"],
                        "pk": int(r["pk"]),
                    }
                    for r in col_rows
                ]

                fk_rows = []
                if tbl_type == "table":
                    fk_raw = conn.execute(
                        f"PRAGMA foreign_key_list({quoted_tbl})"
                    ).fetchall()
                    fk_rows = [dict(r) for r in fk_raw]

                count_row = conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM {quoted_tbl}"
                ).fetchone()
                row_count = int(count_row["cnt"]) if count_row else 0

                schema.tables[tbl_name] = TableSchema(
                    name=tbl_name,
                    table_type=tbl_type,
                    columns=columns,
                    foreign_keys=fk_rows,
                    row_count=row_count,
                )
        return schema

    @staticmethod
    def _connect_ro(db_path: Path) -> sqlite3.Connection:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def get_schema(self, db_name: str) -> DatabaseSchema | None:
        if not self._schemas:
            self.discover_databases()
        if db_name in self._schemas:
            return self._schemas[db_name]
        # Allow matching stem without extension
        for key, val in self._schemas.items():
            if Path(key).stem == Path(db_name).stem:
                return val
        return None

    def list_schemas_summary(self) -> dict[str, Any]:
        if not self._schemas:
            self.discover_databases()
        summary: dict[str, Any] = {}
        for db_name, schema in self._schemas.items():
            summary[db_name] = {
                "path": str(schema.db_path),
                "table_count": len(schema.tables),
                "tables": {
                    tname: {
                        "type": tbl.table_type,
                        "row_count": tbl.row_count,
                        "columns": tbl.columns,
                        "foreign_keys": tbl.foreign_keys,
                    }
                    for tname, tbl in schema.tables.items()
                },
            }
        return summary

    def query_where_in(
        self,
        db_name: str,
        table_name: str,
        column_name: str,
        values: list[Any],
    ) -> list[dict[str, Any]]:
        """Execute a parameterized SELECT * WHERE col IN (...) query with provenance."""
        schema = self.get_schema(db_name)
        if not schema or table_name not in schema.tables:
            return []
        tbl = schema.tables[table_name]
        if column_name not in tbl.column_names:
            return []
        clean_vals = [v for v in values if v is not None and str(v) != ""]
        if not clean_vals:
            return []

        quoted_tbl = _quote_ident(table_name)
        quoted_col = _quote_ident(column_name)

        results: list[dict[str, Any]] = []
        # Chunk to stay well below SQLite's 999 parameter limit
        chunk_size = 400
        with self._connect_ro(schema.db_path) as conn:
            for i in range(0, len(clean_vals), chunk_size):
                chunk = clean_vals[i : i + chunk_size]
                placeholders = ", ".join("?" for _ in chunk)
                if tbl.table_type == "table":
                    sql = (
                        f"SELECT rowid AS __rowid__, * FROM {quoted_tbl} "
                        f"WHERE CAST({quoted_col} AS TEXT) IN ({placeholders})"
                    )
                else:
                    sql = (
                        f"SELECT * FROM {quoted_tbl} "
                        f"WHERE CAST({quoted_col} AS TEXT) IN ({placeholders})"
                    )
                params = [str(v) for v in chunk]
                rows = conn.execute(sql, params).fetchall()
                for row in rows:
                    item = dict(row)
                    rowid = item.pop("__rowid__", None)
                    item["_source_db"] = schema.db_name
                    item["_source_table"] = table_name
                    item["_source_rowid"] = rowid
                    results.append(item)
        return results

    def query_all(
        self, db_name: str, table_name: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Read rows from a validated table with optional parameterized LIMIT."""
        schema = self.get_schema(db_name)
        if not schema or table_name not in schema.tables:
            return []
        tbl = schema.tables[table_name]
        quoted_tbl = _quote_ident(table_name)
        prefix = "SELECT rowid AS __rowid__, *" if tbl.table_type == "table" else "SELECT *"

        with self._connect_ro(schema.db_path) as conn:
            if limit is not None:
                rows = conn.execute(
                    f"{prefix} FROM {quoted_tbl} LIMIT ?", (int(limit),)
                ).fetchall()
            else:
                rows = conn.execute(f"{prefix} FROM {quoted_tbl}").fetchall()

        output: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            rowid = item.pop("__rowid__", None)
            item["_source_db"] = schema.db_name
            item["_source_table"] = table_name
            item["_source_rowid"] = rowid
            output.append(item)
        return output
