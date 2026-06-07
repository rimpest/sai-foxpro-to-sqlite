"""Lossless streaming load of every DBF into the generated SQLite schema.

  * Streams via dbfread (constant memory) — handles the 100-156 MB tables.
  * Loads LIVE and DELETED records (deleted flagged in _SAI_DELETED) — nothing dropped.
  * No foreign keys at load time (legacy data has orphans + sentinel zeros).
  * Per-table transactional + resumable via _sai_tables.load_status.
"""
from __future__ import annotations

import logging
import os
import sqlite3

from . import config
from .convert import sanitize_value
from .dbfheader import list_dbf_files, table_name_for
from .reader import open_table
from .schema_gen import DELETED_COL, _quote

log = logging.getLogger(__name__)


def _column_plan(conn: sqlite3.Connection, table: str):
    """Ordered list of (column_orig, column_final, sqlite_type) for a table."""
    rows = conn.execute(
        "SELECT column_orig, column_final, sqlite_type FROM _sai_columns "
        "WHERE table_name=? ORDER BY ordinal", (table,)
    ).fetchall()
    return rows


def _load_one(conn: sqlite3.Connection, path: str, table: str, encoding: str,
              batch_size: int) -> tuple[int, int]:
    plan = _column_plan(conn, table)
    if not plan:
        raise RuntimeError(f"no column metadata for {table}")
    origs = [p[0] for p in plan]
    finals = [p[1] for p in plan]
    types = [p[2] for p in plan]

    col_idents = ", ".join(_quote(f) for f in finals) + f", {_quote(DELETED_COL)}"
    placeholders = ", ".join(["?"] * (len(finals) + 1))
    sql = f"INSERT INTO {_quote(table)} ({col_idents}) VALUES ({placeholders})"

    cur = conn.cursor()
    cur.execute(f"DELETE FROM {_quote(table)}")  # idempotent reload

    def rows_from(record_iter, deleted_flag):
        for rec in record_iter:
            vals = [sanitize_value(rec.get(o), t, encoding) for o, t in zip(origs, types)]
            vals.append(deleted_flag)
            yield tuple(vals)

    live_n = deleted_n = 0
    batch = []

    def flush():
        if batch:
            cur.executemany(sql, batch)
            batch.clear()

    tbl = open_table(path, encoding)
    for row in rows_from(tbl, 0):
        batch.append(row)
        live_n += 1
        if len(batch) >= batch_size:
            flush(); conn.commit()
    for row in rows_from(tbl.deleted, 1):
        batch.append(row)
        deleted_n += 1
        if len(batch) >= batch_size:
            flush(); conn.commit()
    flush()
    conn.commit()
    return live_n, deleted_n


def migrate_all(db_path: str | None = None, dbf_dir: str | None = None,
                batch_size: int = config.BATCH_SIZE, only: list[str] | None = None,
                resume: bool = True) -> dict:
    db_path = db_path or config.DB_PATH
    dbf_dir = dbf_dir or config.WORK_DBF_DIR

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=OFF;")

    # Build worklist; huge tables last so a failure there doesn't block the rest.
    files = list_dbf_files(dbf_dir)
    if only:
        only_up = {o.upper() for o in only}
        files = [f for f in files if table_name_for(f) in only_up]
    files.sort(key=lambda p: (os.path.splitext(os.path.basename(p))[0].lower() in config.HUGE_TABLES,
                              os.path.basename(p).lower()))

    done = skipped = errored = 0
    total_rows = 0
    for path in files:
        table = table_name_for(path)
        status = conn.execute(
            "SELECT load_status FROM _sai_tables WHERE table_name=?", (table,)
        ).fetchone()
        if resume and status and status[0] == "loaded":
            skipped += 1
            continue
        try:
            enc = conn.execute("SELECT codepage FROM _sai_tables WHERE table_name=?",
                               (table,)).fetchone()
            enc = (enc[0] if enc and enc[0] else config.DEFAULT_VFP_ENCODING)
            live_n, del_n = _load_one(conn, path, table, enc, batch_size)
            conn.execute(
                "UPDATE _sai_tables SET load_status='loaded', loaded_count=?, deleted_count=? "
                "WHERE table_name=?", (live_n + del_n, del_n, table)
            )
            conn.commit()
            done += 1
            total_rows += live_n + del_n
            if done % 100 == 0:
                log.info("...%d tables loaded (%d rows so far)", done, total_rows)
        except Exception as e:
            log.error("Load failed for %s: %s", table, e)
            conn.execute("UPDATE _sai_tables SET load_status='error' WHERE table_name=?", (table,))
            conn.commit()
            errored += 1

    conn.close()
    summary = {"loaded": done, "skipped": skipped, "errored": errored, "rows": total_rows}
    log.info("Migration done: %s", summary)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="load only these tables")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--batch-size", type=int, default=config.BATCH_SIZE)
    a = ap.parse_args()
    print(migrate_all(only=a.only, resume=not a.no_resume, batch_size=a.batch_size))
