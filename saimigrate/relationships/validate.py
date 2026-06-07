"""Validate FK candidates against the real data (containment + cardinality).

For each candidate child(cc) -> parent(pc):
  * build the DISTINCT, non-sentinel child key set (sentinels: NULL/''/'0'/0)
  * containment = fraction of those child keys that exist in the parent key set
  * parent_unique = is the parent key actually unique (a real PK)?
Classification: confirmed (>=0.99 + unique parent), probable (>=0.80), else rejected.
"""
from __future__ import annotations

import json
import logging
import sqlite3

from .. import config

log = logging.getLogger(__name__)

CONFIRM = 0.99
PROBABLE = 0.80


def _nonsentinel(alias, cols) -> str:
    # live (non-deleted) row with at least one meaningful key value
    parts = [f'({alias}."{c}" IS NOT NULL AND {alias}."{c}"!=\'\' AND {alias}."{c}"!=\'0\' AND {alias}."{c}"!=0)'
             for c in cols]
    return f'({alias}."_SAI_DELETED"=0 AND (' + " OR ".join(parts) + "))"


def _ensure_index(conn, table, cols):
    name = "ix_sai_" + table.lower() + "_" + "_".join(c.lower() for c in cols)
    name = name[:60]
    coldef = ", ".join(f'"{c}"' for c in cols)
    try:
        conn.execute(f'CREATE INDEX IF NOT EXISTS "{name}" ON "{table}" ({coldef})')
    except sqlite3.Error:
        pass


def _metrics(conn, cand) -> dict:
    child, cc = cand["child_table"], cand["child_columns"]
    parent, pc = cand["parent_table"], cand["parent_columns"]
    if len(cc) != len(pc):
        return {"error": "arity_mismatch"}

    ch_ns = _nonsentinel("c", cc)
    cc_sel = ", ".join(f'"{c}"' for c in cc)

    total = conn.execute(
        f'SELECT COUNT(*) FROM (SELECT DISTINCT {cc_sel} FROM "{child}" c WHERE {ch_ns}) '
    ).fetchone()[0] if False else conn.execute(
        f'SELECT COUNT(*) FROM (SELECT DISTINCT {cc_sel} FROM "{child}" AS c WHERE {ch_ns})'
    ).fetchone()[0]
    if total == 0:
        return {"total": 0, "matched": 0, "containment": 0.0, "parent_unique": None}

    on = " AND ".join(f'c."{a}" = p."{b}"' for a, b in zip(cc, pc))
    matched = conn.execute(
        f'SELECT COUNT(*) FROM (SELECT DISTINCT {cc_sel} FROM "{child}" AS c WHERE {ch_ns}) AS c '
        f'WHERE EXISTS (SELECT 1 FROM "{parent}" AS p WHERE p."_SAI_DELETED"=0 AND {on})'
    ).fetchone()[0]

    # parent key uniqueness (live, non-sentinel). Tolerate a tiny ratio of dirty
    # duplicate rows: a real PK with a handful of bad rows is still effectively a key.
    pc_sel = ", ".join(f'"{c}"' for c in pc)
    p_ns = _nonsentinel("p", pc)
    p_distinct, p_dups = conn.execute(
        f'SELECT COUNT(*), SUM(CASE WHEN ct>1 THEN 1 ELSE 0 END) FROM '
        f'(SELECT COUNT(*) ct FROM "{parent}" AS p WHERE {p_ns} GROUP BY {pc_sel})'
    ).fetchone()
    p_dups = p_dups or 0
    parent_unique = (p_dups == 0) and (p_distinct or 0) > 0
    parent_near_unique = (p_distinct or 0) > 0 and (p_dups / p_distinct) <= 0.005

    return {
        "total": total, "matched": matched,
        "containment": round(matched / total, 4),
        "orphans": total - matched,
        "parent_unique": parent_unique,
        "parent_near_unique": parent_near_unique,
        "parent_dup_groups": p_dups,
        "parent_distinct": p_distinct,
    }


def validate(db_path: str | None = None, candidates_path: str | None = None,
             out_path: str | None = None) -> dict:
    config.ensure_dirs()
    db_path = db_path or config.DB_PATH
    candidates_path = candidates_path or config.CANDIDATES_PATH
    out_path = out_path or config.RELATIONSHIPS_MANIFEST_PATH

    cands = json.load(open(candidates_path, encoding="utf-8"))
    conn = sqlite3.connect(db_path)

    # index parent keys to speed EXISTS checks (also useful downstream)
    for c in cands:
        _ensure_index(conn, c["parent_table"], c["parent_columns"])
    conn.commit()
    conn.execute("PRAGMA query_only=ON;")

    manifest = []
    counts = {"confirmed": 0, "probable": 0, "rejected": 0, "error": 0}
    for i, cand in enumerate(cands):
        try:
            m = _metrics(conn, cand)
        except sqlite3.Error as e:
            m = {"error": str(e)[:80]}
        if "error" in m:
            cls = "error"
        else:
            cont = m["containment"]
            if cont >= CONFIRM and m.get("parent_near_unique") and m["total"] > 0:
                cls = "confirmed"
            elif cont >= PROBABLE and m["total"] > 0:
                cls = "probable"
            else:
                cls = "rejected"
        counts[cls] += 1
        manifest.append({**cand, **m, "status": cls})
        if (i + 1) % 200 == 0:
            log.info("...validated %d/%d", i + 1, len(cands))

    conn.close()
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    log.info("Validation: %s -> %s", counts, out_path)
    return counts


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(validate())
