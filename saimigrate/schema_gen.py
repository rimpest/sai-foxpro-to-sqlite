"""Generate the SQLite schema for ALL tables directly from DBF headers.

No hand-written schema: every .dbf header is introspected and turned into a
CREATE TABLE. Original FoxPro metadata is preserved in the ``_sai_columns`` and
``_sai_tables`` catalog tables so nothing is lost. A human-readable
``schema.generated.sql`` artifact is also emitted.
"""
from __future__ import annotations

import logging
import os
import sqlite3

from . import config
from .convert import sanitize_column_name
from .dbfheader import list_dbf_files, read_header, table_name_for
from .typemap import sqlite_affinity

log = logging.getLogger(__name__)

# Column injected to preserve FoxPro soft-deleted rows losslessly.
DELETED_COL = "_SAI_DELETED"


def _quote(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _final_column_names(fields: list[dict]) -> list[tuple[dict, str]]:
    """Map each field to a unique, safe, UPPER-case SQLite column name."""
    used: set[str] = set()
    out: list[tuple[dict, str]] = []
    for i, f in enumerate(fields):
        name = sanitize_column_name(f["name"] or "")
        name = name.upper().strip()
        if not name:
            name = f"COL_{i}"
        if name[0].isdigit():
            name = "F_" + name
        base = name
        n = 2
        while name in used or name == DELETED_COL:
            name = f"{base}_{n}"
            n += 1
        used.add(name)
        out.append((f, name))
    return out


def _create_meta_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS _sai_tables (
            table_name TEXT PRIMARY KEY,
            dbf_file TEXT,
            codepage TEXT,
            dbf_record_count INTEGER,
            deleted_count INTEGER,
            fpt_present INTEGER,
            cdx_present INTEGER,
            load_status TEXT DEFAULT 'pending',
            loaded_count INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS _sai_columns (
            table_name TEXT,
            ordinal INTEGER,
            column_orig TEXT,
            column_final TEXT,
            foxpro_type TEXT,
            length INTEGER,
            decimals INTEGER,
            sqlite_type TEXT,
            PRIMARY KEY (table_name, column_final)
        );
        """
    )


def build_schema(db_path: str | None = None, dbf_dir: str | None = None,
                 sql_artifact_path: str | None = None) -> dict:
    """Create all tables (+ meta) in a fresh DB and write schema.generated.sql."""
    config.ensure_dirs()
    db_path = db_path or config.DB_PATH
    dbf_dir = dbf_dir or config.WORK_DBF_DIR
    sql_artifact_path = sql_artifact_path or config.SCHEMA_SQL_PATH

    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    _create_meta_tables(conn)

    dbf_files = list_dbf_files(dbf_dir)
    log.info("Generating schema for %d tables...", len(dbf_files))

    ddl_lines: list[str] = []
    n_tables = 0
    n_errors = 0
    col_meta_rows: list[tuple] = []
    tbl_meta_rows: list[tuple] = []

    for path in dbf_files:
        table = table_name_for(path)
        try:
            fields, encoding, rec_count, fpt_present, cdx_present = read_header(path)
        except Exception as e:
            log.error("Header read failed for %s: %s", table, e)
            n_errors += 1
            continue

        mapping = _final_column_names(fields)
        col_defs = []
        for ordinal, (f, final) in enumerate(mapping):
            aff = sqlite_affinity(f["type"], f["decimals"])
            col_defs.append(f"  {_quote(final)} {aff}")
            col_meta_rows.append(
                (table, ordinal, f["name"], final, f["type"], f["length"], f["decimals"], aff)
            )
        # lossless soft-delete marker
        col_defs.append(f"  {_quote(DELETED_COL)} INTEGER DEFAULT 0")

        ddl = f"CREATE TABLE {_quote(table)} (\n" + ",\n".join(col_defs) + "\n);"
        ddl_lines.append(ddl)
        try:
            conn.execute(ddl)
            n_tables += 1
        except sqlite3.Error as e:
            log.error("CREATE TABLE failed for %s: %s", table, e)
            n_errors += 1
            continue

        tbl_meta_rows.append(
            (table, os.path.basename(path), encoding, rec_count, 0,
             int(fpt_present), int(cdx_present), "pending", 0)
        )

    conn.executemany(
        "INSERT INTO _sai_columns VALUES (?,?,?,?,?,?,?,?)", col_meta_rows
    )
    conn.executemany(
        "INSERT INTO _sai_tables (table_name, dbf_file, codepage, dbf_record_count, "
        "deleted_count, fpt_present, cdx_present, load_status, loaded_count) "
        "VALUES (?,?,?,?,?,?,?,?,?)", tbl_meta_rows
    )
    conn.commit()
    conn.close()

    with open(sql_artifact_path, "w", encoding="utf-8") as f:
        f.write("-- Auto-generated from DBF headers by saimigrate.schema_gen\n")
        f.write(f"-- {n_tables} tables\n\n")
        f.write("\n\n".join(ddl_lines))
        f.write("\n")

    summary = {"tables_created": n_tables, "errors": n_errors,
               "dbf_files": len(dbf_files), "columns": len(col_meta_rows)}
    log.info("Schema built: %s", summary)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(build_schema())
