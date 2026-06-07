"""Apply the (re-validated) relationships as a non-destructive layer.

Reads the validation manifest (each bundled relationship checked against THIS
company's data) and builds:
  * the _sai_relationships catalog table (every relationship + verdict)
  * indexes on FK columns + join views for confirmed relations
  * sai_export/relationships.sql (documented FK DDL + applied indexes)
Then reports seed coverage: how many bundled relationships are confirmed/probable here.
"""
from __future__ import annotations

import json
import logging
import sqlite3

from .. import config

log = logging.getLogger(__name__)


def _view_name(child, parent) -> str:
    return f"v_{child}_{parent}".lower()[:60]


def apply_relationships(db_path: str | None = None, manifest_path: str | None = None) -> dict:
    db_path = db_path or config.DB_PATH
    manifest_path = manifest_path or config.RELATIONSHIPS_MANIFEST_PATH
    manifest = json.load(open(manifest_path, encoding="utf-8"))

    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        DROP TABLE IF EXISTS _sai_relationships;
        CREATE TABLE _sai_relationships (
            id INTEGER PRIMARY KEY,
            child_table TEXT, child_columns TEXT,
            parent_table TEXT, parent_columns TEXT,
            status TEXT, containment REAL, total INTEGER, orphans INTEGER,
            parent_unique INTEGER, basis TEXT, legacy_documented INTEGER
        );
        """
    )
    conn.executemany(
        "INSERT INTO _sai_relationships (child_table,child_columns,parent_table,parent_columns,"
        "status,containment,total,orphans,parent_unique,basis,legacy_documented) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(r["child_table"], ",".join(r["child_columns"]), r["parent_table"], ",".join(r["parent_columns"]),
          r["status"], r.get("containment"), r.get("total"), r.get("orphans"),
          1 if r.get("parent_unique") else 0, r.get("basis"), 1 if r.get("legacy_documented") else 0)
         for r in manifest]
    )
    conn.commit()

    sql_lines = ["-- SAi relationships re-validated against this company's data.",
                 "-- SQLite cannot ALTER TABLE ADD FOREIGN KEY; these are documented + indexed.", ""]
    views = 0
    seen_idx = set()
    for r in manifest:
        if r["status"] not in ("confirmed", "probable"):
            continue
        child, cc = r["child_table"], r["child_columns"]
        parent, pc = r["parent_table"], r["parent_columns"]
        idx = ("ix_fk_" + child.lower() + "_" + "_".join(c.lower() for c in cc))[:60]
        if idx not in seen_idx:
            seen_idx.add(idx)
            coldef = ", ".join(f'"{c}"' for c in cc)
            try:
                conn.execute(f'CREATE INDEX IF NOT EXISTS "{idx}" ON "{child}" ({coldef})')
            except sqlite3.Error:
                pass
            sql_lines.append(f'CREATE INDEX IF NOT EXISTS "{idx}" ON "{child}" ({coldef});')
        sql_lines.append(
            f'-- FK [{r["status"]} {r.get("containment")}]: {child}({", ".join(cc)}) '
            f'REFERENCES {parent}({", ".join(pc)});')
        if r["status"] == "confirmed":
            vn = _view_name(child, parent)
            joinon = " AND ".join(f'c."{a}"=p."{b}"' for a, b in zip(cc, pc))
            try:
                conn.execute(f'DROP VIEW IF EXISTS "{vn}"')
                conn.execute(f'CREATE VIEW "{vn}" AS SELECT c.*, p.rowid AS _parent_rowid '
                             f'FROM "{child}" c LEFT JOIN "{parent}" p ON {joinon}')
                views += 1
            except sqlite3.Error:
                pass
    conn.commit()

    # seed coverage on this install
    total = len(manifest)
    conf = sum(1 for r in manifest if r["status"] == "confirmed")
    prob = sum(1 for r in manifest if r["status"] == "probable")
    legacy_cp = sum(1 for r in manifest if r.get("legacy_documented") and r["status"] in ("confirmed", "probable"))
    legacy_total = sum(1 for r in manifest if r.get("legacy_documented"))
    conn.close()

    with open(config.RELATIONSHIPS_SQL_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(sql_lines) + "\n")

    summary = {
        "seed_total": total, "confirmed": conf, "probable": prob,
        "confirmed_or_probable_pct": round(100 * (conf + prob) / total, 1) if total else 0,
        "legacy_documented_total": legacy_total,
        "legacy_documented_recovered": legacy_cp,
        "legacy_pct": round(100 * legacy_cp / legacy_total, 1) if legacy_total else 0,
        "views": views,
    }
    log.info("Applied relationships: %s", summary)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(json.dumps(apply_relationships(), indent=2))
