"""Link CFDI comprobantes (by UUID) to the invoice DBF tables.

Finds every TEXT column wide enough to hold a UUID, detects which actually contain
UUID-shaped values, and joins them to ``cfdi_comprobante.uuid``. Results land in
``_sai_cfdi_link`` and are also recorded as relationships in ``_sai_relationships``.
"""
from __future__ import annotations

import logging
import sqlite3

from .. import config

log = logging.getLogger(__name__)

# 36-char UUID with dashes: 8-4-4-4-12
_UUID_LIKE = "________-____-____-____-____________"


def link(db_path: str | None = None) -> dict:
    db_path = db_path or config.DB_PATH
    conn = sqlite3.connect(db_path)
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='cfdi_comprobante'").fetchone():
        log.warning("cfdi_comprobante missing; run normalize first.")
        return {}

    conn.executescript(
        """
        DROP TABLE IF EXISTS _sai_cfdi_link;
        CREATE TABLE _sai_cfdi_link (
            uuid TEXT, dbf_table TEXT, dbf_column TEXT, dbf_rowid INTEGER, match_basis TEXT
        );
        """
    )

    # candidate UUID-bearing columns: TEXT, wide enough
    cands = conn.execute(
        "SELECT table_name, column_final FROM _sai_columns WHERE sqlite_type='TEXT' AND length>=36"
    ).fetchall()

    uuid_cols = []
    for table, col in cands:
        try:
            hit = conn.execute(
                f'SELECT 1 FROM "{table}" WHERE "{col}" LIKE ? LIMIT 1', (_UUID_LIKE,)
            ).fetchone()
        except sqlite3.Error:
            continue
        if hit:
            uuid_cols.append((table, col))

    log.info("Found %d UUID-bearing columns across invoice tables.", len(uuid_cols))

    total_links = 0
    per_table = {}
    for table, col in uuid_cols:
        try:
            n = conn.execute(
                f'INSERT INTO _sai_cfdi_link (uuid, dbf_table, dbf_column, dbf_rowid, match_basis) '
                f'SELECT UPPER(t."{col}"), ?, ?, t.rowid, \'uuid\' '
                f'FROM "{table}" t JOIN cfdi_comprobante c ON UPPER(t."{col}")=c.uuid '
                f'WHERE t."_SAI_DELETED"=0', (table, col)
            ).rowcount
        except sqlite3.Error as e:
            log.warning("link failed for %s.%s: %s", table, col, str(e)[:60])
            continue
        if n:
            per_table[f"{table}.{col}"] = n
            total_links += n
    conn.execute("CREATE INDEX IF NOT EXISTS ix_cfdi_link_uuid ON _sai_cfdi_link(uuid)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_cfdi_link_tbl ON _sai_cfdi_link(dbf_table)")

    # record as relationships (informational)
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='_sai_relationships'").fetchone():
        for key, n in per_table.items():
            t, c = key.split(".", 1)
            conn.execute(
                "INSERT INTO _sai_relationships (child_table,child_columns,parent_table,parent_columns,"
                "status,containment,total,orphans,parent_unique,basis) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (t, c, "cfdi_comprobante", "uuid", "confirmed", 1.0, n, 0, 1, "cfdi"))
    conn.commit()
    conn.close()
    summary = {"uuid_columns": len(uuid_cols), "links": total_links,
               "top": dict(sorted(per_table.items(), key=lambda kv: -kv[1])[:10])}
    log.info("CFDI linking: %s", summary)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import json
    print(json.dumps(link(), indent=2))
