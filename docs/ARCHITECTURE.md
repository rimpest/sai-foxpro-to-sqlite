# Architecture

## Pipeline

```
respaldo_sai/*.zip
   │  zips.py            extract + reunite .dbf/.fpt/.cdx (+ sai.dbc); CFDI xml -> sai_export/xmls
   ▼
work/dbf/                all tables, memos, indexes, container side by side
   │  dbfheader.py       read each DBF header (no row scan)
   │  typemap.py         FoxPro type -> SQLite affinity
   │  schema_gen.py      CREATE TABLE for every table + _sai_tables/_sai_columns + schema.generated.sql
   ▼
sai_export/sai_backup.sqlite  (empty tables)
   │  reader.py          dbfread streaming (cp1252, deleted rows)
   │  migrate.py         lossless batch load (+ _SAI_DELETED), resumable
   ▼
   │  dbc.py             parse sai.dbc -> index tags / PK hints (reference: reports/dbc.meta.json)
   │  relationships/     catalog.py (bundled seed) -> validate.py (against your data) -> apply.py (layer)
   │  cfdi/              parse.py -> normalize.py (cfdi_* tables) -> link.py (UUID links)
   │  manifest.py        migration_report.md + data_dictionary.md + run.manifest.json
   ▼
sai_export/   (the portable deliverable)
```

## Modules (`saimigrate/`)

| Module | Responsibility |
|---|---|
| `config.py` | Paths + **glob-based** archive discovery (any backup date). `SAI_BACKUP_DIR` env override. |
| `zips.py` | Extract & reunite DBF/FPT/CDX + DBC; extract CFDI XML into `sai_export/xmls/`. Idempotent. |
| `reader.py` | `dbfread` wrapper: cp1252, lazy streaming, deleted records, tolerant field parser. |
| `typemap.py` | FoxPro field type → SQLite affinity. |
| `convert.py` | `sanitize_column_name` / `sanitize_value` (ISO dates, 0/1 logicals, text cleanup). |
| `dbfheader.py` | Enumerate `.dbf` files; read headers without scanning rows. |
| `schema_gen.py` | Generate all tables programmatically + the `_sai_*` catalog + `schema.generated.sql`. |
| `migrate.py` | Lossless streaming load, batch insert, `_SAI_DELETED`, resumable via `load_status`. |
| `dbc.py` | Parse `sai.dbc` → per-table fields, index tags, PK guess (reference metadata). |
| `relationships/catalog.py` | Load the bundled relationship seed; install as candidates. |
| `relationships/validate.py` | Containment/uniqueness checks of candidates **against your data**. |
| `relationships/apply.py` | Build `_sai_relationships`, FK indexes, join views, `relationships.sql`; coverage. |
| `cfdi/parse.py` | Version-aware (3.2/3.3/4.0) CFDI XML → dict. |
| `cfdi/normalize.py` | Load CFDIs into `cfdi_*` tables (dedupe by sha256). |
| `cfdi/link.py` | Link invoice-table UUIDs → `cfdi_comprobante`. |
| `manifest.py` | Reconciliation report, data dictionary, run manifest. |
| `cli.py` | `extract / schema / load / relationships / cfdi / report / all`. |

## Data model added to the SQLite DB

**Catalog / provenance**
- `_sai_tables(table_name, dbf_file, codepage, dbf_record_count, deleted_count, fpt_present, cdx_present, load_status, loaded_count)`
- `_sai_columns(table_name, ordinal, column_orig, column_final, foxpro_type, length, decimals, sqlite_type)`
- `_sai_relationships(child_table, child_columns, parent_table, parent_columns, status, containment, total, orphans, parent_unique, basis, legacy_documented)`
- `_sai_cfdi_link(uuid, dbf_table, dbf_column, dbf_rowid, match_basis)`

**CFDI**
- `cfdi_file`, `cfdi_comprobante` (UUID PK), `cfdi_emisor`, `cfdi_receptor`,
  `cfdi_concepto`, `cfdi_impuesto`, `cfdi_timbre`.

**Data tables** keep their original UPPERCASE SAi names; identifiers are double-quoted in DDL
so reserved words are safe. Every data table gains a `_SAI_DELETED` column.

**Confirmed relationships** also get an index on the child FK columns and a
`v_<child>_<parent>` join view.

## Design principles

- **Lossless first.** Load everything (including deleted rows); never let a constraint drop a row.
- **Relationships are a separate layer.** They never block the load; they're recorded, indexed
  and viewed, and can be re-validated any time.
- **Deterministic & resumable.** Same input → same output; re-runs continue.
- **Portable output.** Everything needed lives under `sai_export/`; CFDI paths are relative.
