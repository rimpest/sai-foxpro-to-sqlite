"""Parse the Visual FoxPro database container (sai.dbc).

Verified facts about this container (decoded hands-on):
  * Fields: OBJECTID, PARENTID, OBJECTTYPE, OBJECTNAME, PROPERTY, CODE, RIINFO, USER
  * Object graph: a 'table' object owns 'field' and 'index' objects via PARENTID.
  * There are ZERO 'relation' objects and empty RIINFO -> the ERP never declared
    referential integrity. So the DBC yields no FKs, but its **index tags** sit on
    exactly the join columns and the index PROPERTY flag byte marks the PRIMARY tag
    (last byte == 1). These are the strongest available FK/PK signals.
"""
from __future__ import annotations

import json
import logging
import os

from dbfread import DBF

from . import config

log = logging.getLogger(__name__)


def _s(v) -> str:
    return (v or "").strip() if isinstance(v, str) else ("" if v is None else str(v).strip())


def parse_dbc(dbc_path: str | None = None) -> dict:
    """Return {TABLE_NAME: {fields:[...], index_tags:[...], primary_key_guess:[...]}}."""
    dbc_path = dbc_path or os.path.join(config.WORK_DBF_DIR, "sai.dbc")
    db = DBF(dbc_path, ignore_missing_memofile=True, char_decode_errors="replace", load=False)

    objects = []  # (objectid, parentid, objtype, name, property_bytes)
    for r in db:
        objects.append((
            r.get("OBJECTID"), r.get("PARENTID"),
            _s(r.get("OBJECTTYPE")).lower(), _s(r.get("OBJECTNAME")),
            r.get("PROPERTY"),
        ))

    tables_by_id = {oid: name for (oid, _pid, ot, name, _p) in objects if ot == "table"}
    meta: dict[str, dict] = {
        name.upper(): {"fields": [], "index_tags": [], "primary_key_guess": []}
        for name in tables_by_id.values()
    }

    for (oid, pid, ot, name, prop) in objects:
        parent = tables_by_id.get(pid)
        if parent is None:
            continue
        tkey = parent.upper()
        if ot == "field":
            meta[tkey]["fields"].append(name.upper())
        elif ot == "index":
            tag = name.upper()
            meta[tkey]["index_tags"].append(tag)
            # Primary-tag heuristic: index PROPERTY flag byte (last byte == 1).
            is_primary = False
            try:
                b = prop if isinstance(prop, (bytes, bytearray)) else (
                    prop.encode("latin1") if isinstance(prop, str) else None)
                if b and len(b) >= 8 and b[7] == 1:
                    is_primary = True
            except Exception:
                pass
            if is_primary:
                # Useful only when the tag name matches a real field (simple key).
                if tag in meta[tkey]["fields"] or tag not in meta[tkey]["primary_key_guess"]:
                    meta[tkey]["primary_key_guess"].append(tag)

    # de-dup index tags / pk guesses
    for t in meta.values():
        t["index_tags"] = sorted(set(t["index_tags"]))
        # keep only pk guesses that correspond to an actual field name
        t["primary_key_guess"] = [c for c in dict.fromkeys(t["primary_key_guess"]) if c in t["fields"]]
    return meta


def build_dbc_meta(dbc_path: str | None = None, out_path: str | None = None) -> dict:
    config.ensure_dirs()
    out_path = out_path or config.DBC_META_PATH
    meta = parse_dbc(dbc_path)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    n_tags = sum(len(t["index_tags"]) for t in meta.values())
    n_pk = sum(1 for t in meta.values() if t["primary_key_guess"])
    log.info("DBC meta: %d tables, %d index tags, %d tables with PK guess -> %s",
             len(meta), n_tags, n_pk, out_path)
    return {"tables": len(meta), "index_tags": n_tags, "tables_with_pk": n_pk}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(build_dbc_meta())
