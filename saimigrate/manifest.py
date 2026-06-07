"""Final reconciliation report + run manifest, plus a data dictionary."""
from __future__ import annotations

import json
import logging
import os
import sqlite3

from . import config

log = logging.getLogger(__name__)


def _scalar(conn, sql, default=0):
    try:
        r = conn.execute(sql).fetchone()
        return r[0] if r and r[0] is not None else default
    except sqlite3.Error:
        return default


def build_report(db_path: str | None = None) -> dict:
    db_path = db_path or config.DB_PATH
    conn = sqlite3.connect(db_path)

    n_tables = _scalar(conn, "SELECT COUNT(*) FROM _sai_tables")
    loaded = _scalar(conn, "SELECT COUNT(*) FROM _sai_tables WHERE load_status='loaded'")
    errored = _scalar(conn, "SELECT COUNT(*) FROM _sai_tables WHERE load_status='error'")
    total_rows = _scalar(conn, "SELECT SUM(loaded_count) FROM _sai_tables")
    deleted_rows = _scalar(conn, "SELECT SUM(deleted_count) FROM _sai_tables")

    # row reconciliation: live loaded vs dbf header count
    recon = conn.execute(
        "SELECT table_name, dbf_record_count, loaded_count, deleted_count FROM _sai_tables "
        "WHERE load_status='loaded'").fetchall()
    mismatches = []
    for t, dbf_n, loaded_n, del_n in recon:
        live = (loaded_n or 0) - (del_n or 0)
        if live != (dbf_n or 0):
            mismatches.append((t, dbf_n, live, del_n))

    rel_counts = {}
    if _scalar(conn, "SELECT COUNT(*) FROM sqlite_master WHERE name='_sai_relationships'"):
        for status, c in conn.execute(
                "SELECT status, COUNT(*) FROM _sai_relationships GROUP BY status").fetchall():
            rel_counts[status] = c

    cfdi = {}
    if _scalar(conn, "SELECT COUNT(*) FROM sqlite_master WHERE name='cfdi_file'"):
        cfdi = {
            "files": _scalar(conn, "SELECT COUNT(*) FROM cfdi_file"),
            "parsed_ok": _scalar(conn, "SELECT COUNT(*) FROM cfdi_file WHERE parsed_ok=1"),
            "comprobantes": _scalar(conn, "SELECT COUNT(*) FROM cfdi_comprobante"),
            "by_version": dict(conn.execute(
                "SELECT version, COUNT(*) FROM cfdi_comprobante GROUP BY version").fetchall()),
        }
        if _scalar(conn, "SELECT COUNT(*) FROM sqlite_master WHERE name='_sai_cfdi_link'"):
            cfdi["linked"] = _scalar(conn, "SELECT COUNT(*) FROM _sai_cfdi_link")

    # seed coverage: how many bundled relationships hold on THIS company's data
    seed_cov = {}
    if _scalar(conn, "SELECT COUNT(*) FROM sqlite_master WHERE name='_sai_relationships'"):
        tot = _scalar(conn, "SELECT COUNT(*) FROM _sai_relationships")
        cp = _scalar(conn, "SELECT COUNT(*) FROM _sai_relationships WHERE status IN ('confirmed','probable')")
        ltot = _scalar(conn, "SELECT COUNT(*) FROM _sai_relationships WHERE legacy_documented=1")
        lcp = _scalar(conn, "SELECT COUNT(*) FROM _sai_relationships "
                            "WHERE legacy_documented=1 AND status IN ('confirmed','probable')")
        seed_cov = {
            "seed_total": tot, "confirmed_or_probable": cp,
            "pct": round(100 * cp / tot, 1) if tot else 0,
            "legacy_documented_total": ltot, "legacy_documented_recovered": lcp,
            "legacy_pct": round(100 * lcp / ltot, 1) if ltot else 0,
        }
    conn.close()

    manifest = {
        "tables_total": n_tables, "tables_loaded": loaded, "tables_errored": errored,
        "rows_total": total_rows, "rows_deleted": deleted_rows,
        "row_mismatches": len(mismatches),
        "relationships": rel_counts,
        "cfdi": cfdi,
        "seed_coverage": seed_cov,
    }
    with open(config.RUN_MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump({**manifest, "mismatch_detail": mismatches[:50]}, f, indent=2)

    _write_markdown(manifest, mismatches)
    write_data_dictionary(db_path)
    log.info("Report written -> %s", config.MIGRATION_REPORT_PATH)
    return manifest


def write_data_dictionary(db_path: str | None = None) -> str:
    """Per-table data dictionary: columns, PK, outgoing/incoming relationships."""
    db_path = db_path or config.DB_PATH
    conn = sqlite3.connect(db_path)
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '\\_sai\\_%' ESCAPE '\\' "
        "AND name NOT LIKE 'cfdi\\_%' ESCAPE '\\' ORDER BY name").fetchall()]

    meta = {t: {"rows": dbf_n, "loaded": loaded, "codepage": cp}
            for t, dbf_n, loaded, cp in conn.execute(
                "SELECT table_name, dbf_record_count, loaded_count, codepage FROM _sai_tables")}

    cols = {}
    for t, cf, ft, ln, dec, st in conn.execute(
            "SELECT table_name, column_final, foxpro_type, length, decimals, sqlite_type "
            "FROM _sai_columns ORDER BY table_name, ordinal"):
        cols.setdefault(t, []).append((cf, ft, ln, dec, st))

    out_rels, in_rels = {}, {}
    if _scalar(conn, "SELECT COUNT(*) FROM sqlite_master WHERE name='_sai_relationships'"):
        for ct, cc, pt, pc, status, cont in conn.execute(
                "SELECT child_table, child_columns, parent_table, parent_columns, status, containment "
                "FROM _sai_relationships WHERE status IN ('confirmed','probable')"):
            out_rels.setdefault(ct, []).append((cc, pt, pc, status, cont))
            in_rels.setdefault(pt, []).append((ct, cc, pc, status, cont))
    conn.close()

    lines = ["# SAi → SQLite — Data Dictionary", "",
             f"{len(tables)} tables. Types shown as SQLite affinity (FoxPro type).", ""]
    for t in tables:
        m = meta.get(t, {})
        lines.append(f"## {t}")
        lines.append(f"rows: {m.get('loaded', '?')} (DBF {m.get('rows', '?')}), codepage {m.get('codepage', '?')}")
        lines.append("")
        lines.append("| column | type | FoxPro |")
        lines.append("|---|---|---|")
        for cf, ft, ln, dec, st in cols.get(t, []):
            fox = f"{ft}({ln}" + (f",{dec}" if dec else "") + ")"
            lines.append(f"| {cf} | {st} | {fox} |")
        for cc, pt, pc, status, cont in out_rels.get(t, []):
            lines.append(f"- → **{pt}**({pc}) on ({cc}) [{status}, {cont}]")
        for ct, cc, pc, status, cont in in_rels.get(t, []):
            lines.append(f"- ← {ct}({cc}) [{status}]")
        lines.append("")
    with open(config.DATA_DICTIONARY_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    log.info("Data dictionary written -> %s", config.DATA_DICTIONARY_PATH)
    return config.DATA_DICTIONARY_PATH


def _write_markdown(m, mismatches):
    r = m.get("seed_coverage", {})
    lines = [
        "# SAi (alpha erp) FoxPro → SQLite — Migration Report", "",
        "## Coverage",
        f"- Tables created: **{m['tables_total']}**",
        f"- Tables loaded: **{m['tables_loaded']}**  |  errored: {m['tables_errored']}",
        f"- Rows loaded: **{m['rows_total']:,}** (of which {m['rows_deleted']:,} were FoxPro soft-deleted, kept in `_SAI_DELETED`)",
        f"- Row-count mismatches (live vs DBF header): **{m['row_mismatches']}**",
        "",
        "## Relationships",
    ]
    for k, v in (m.get("relationships") or {}).items():
        lines.append(f"- {k}: {v}")
    if r:
        lines += [
            "",
            "### Bundled-relationship coverage on this company's data",
            f"- Bundled relationships checked: **{r['seed_total']}**",
            f"- Holding here (confirmed + probable): **{r['confirmed_or_probable']}** (**{r['pct']}%**)",
            f"- Of the well-known/legacy-documented relationships: "
            f"**{r['legacy_documented_recovered']}/{r['legacy_documented_total']}** ({r['legacy_pct']}%)",
            "",
            "_Relationships are re-validated against your data; ones your company doesn't use are "
            "marked `rejected` (not an error)._",
        ]
    c = m.get("cfdi") or {}
    if c:
        lines += [
            "", "## CFDI (electronic invoices)",
            f"- XML files cataloged: **{c.get('files', 0)}** (parsed OK: {c.get('parsed_ok', 0)})",
            f"- Distinct comprobantes: **{c.get('comprobantes', 0)}**",
            f"- By version: {c.get('by_version', {})}",
        ]
        if "linked" in c:
            lines.append(f"- Linked to invoice tables: **{c['linked']}**")
    lines += [
        "", "## Self-contained bundle (`sai_export/`)",
        "- `sai_backup.sqlite` — the database (all tables, lossless, + relationship layer + CFDI)",
        "- `schema.generated.sql`, `relationships.sql` — generated DDL",
        "- `data_dictionary.md` — per-table columns, PKs and relationships",
        "- `xmls/` — every CFDI XML, referenced by `cfdi_file.rel_path` (relative paths)",
    ]
    if mismatches:
        lines += ["", "## Row mismatches (first 30)", "", "| table | dbf | live | deleted |", "|---|---|---|---|"]
        for t, dbf_n, live, del_n in mismatches[:30]:
            lines.append(f"| {t} | {dbf_n} | {live} | {del_n} |")
    with open(config.MIGRATION_REPORT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(json.dumps(build_report(), indent=2))
