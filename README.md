# SAI / alpha-erp → SQLite

Migrate the legacy **SAI** (later **alpha erp**, by the Mexican vendor **Castelec**)
Visual FoxPro database into one clean, self-contained **SQLite** bundle — losslessly,
with **relationships already discovered for you** and **CFDI invoices parsed and linked**.

> If you run SAI / alpha erp and have a backup folder full of `Datos_*.zip`,
> `Índices_*.zip`, `Empresas_*.zip` and `ComprobantesCFDI_*.zip`, this tool turns it
> into a queryable SQLite database in a few commands. **No prior FoxPro knowledge needed.**

## Why this exists

The SAI FoxPro database **was never given foreign keys** — its container (`sai.dbc`)
declares *zero* relationships. So every previous attempt to make sense of it meant
re-discovering, by hand, how 1,000+ tables relate. This project did that discovery once,
**validated it against real data**, and ships the result. Because the SAI schema is
identical across every company's install, **those relationships work for your data too** —
you don't pay to re-derive them.

This was done with a SAI Database from 2025

See [`docs/FINDINGS.md`](docs/FINDINGS.md) for everything we learned (and why), so you
never have to reverse-engineer this format again.

## What you get (`sai_export/`)

A portable folder — zip it and move it anywhere; all CFDI references stay valid.

```
sai_export/
  sai_backup.sqlite      # every table (lossless) + relationship layer + cfdi_* tables
  schema.generated.sql   # generated DDL for all tables
  relationships.sql      # the relationships that hold on YOUR data (documented + indexed)
  data_dictionary.md     # per-table columns, types, PKs and relationships
  migration_report.md    # coverage, row reconciliation, relationship & CFDI stats
  run.manifest.json
  xmls/                  # every CFDI XML (year/month/day); cfdi_file.rel_path points here
```

## Quick start

Requires Python ≥3.10 and [`uv`](https://docs.astral.sh/uv/) (or plain `pip`).

```bash
git clone <this-repo> && cd sai-foxpro-to-sqlite
uv venv && uv pip install -e .

# Point at your backup folder (the one with Datos_*.zip etc.):
export SAI_BACKUP_DIR=/path/to/your/respaldo_sai     # or drop the zips in ./respaldo_sai

# One command does everything:
uv run python -m saimigrate.cli all

# ...or step by step:
uv run python -m saimigrate.cli extract        # unzip Datos/Índices/Empresas + CFDI xml
uv run python -m saimigrate.cli schema         # create all tables from the DBF headers
uv run python -m saimigrate.cli load           # lossless streaming load of every table
uv run python -m saimigrate.cli relationships  # apply the bundled catalog, re-validated on your data
uv run python -m saimigrate.cli cfdi           # parse + normalize + link the CFDI invoices
uv run python -m saimigrate.cli report         # write migration_report.md + data_dictionary.md
```

Every stage is **idempotent and resumable** — re-running `load` continues where it left off;
CFDI files are de-duplicated by content hash.

Expect roughly: extraction ~1 min, schema ~10 s, load a few minutes (depends on size),
relationships a couple minutes, CFDI depends on invoice count.

## Querying the result

```sql
-- tables keep their original SAI names (PRODUCTO, COMPRAPC, SRVORDC, ...)
SELECT * FROM PRODUCTO LIMIT 10;

-- which relationships hold on your data?
SELECT child_table, child_columns, parent_table, parent_columns, status, containment
FROM _sai_relationships WHERE status='confirmed';

-- original FoxPro types for any column are preserved:
SELECT * FROM _sai_columns WHERE table_name='PRODUCTO';

-- an invoice and its CFDI:
SELECT f.NO_FACC, c.uuid, c.total, e.rfc AS emisor
FROM FACTUXML f
JOIN cfdi_comprobante c ON UPPER(f.UUID)=c.uuid
JOIN cfdi_emisor e ON e.uuid=c.uuid;
```

## How it works (one paragraph)

`dbfread` streams each `.dbf` (correct **cp1252** encoding, soft-deleted rows kept in
`_SAI_DELETED`). The schema is generated from the DBF headers — no hand-written schema.
Relationships ship in [`data/sai_relationships.seed.json`](data/sai_relationships.seed.json)
and are **re-validated against your data** by containment checks: a relationship your
company actually uses becomes `confirmed`/`probable`; one you don't shows up as `rejected`
(not an error). CFDI XMLs (v3.2/3.3/4.0; types Ingreso/Egreso/Pago/Nómina/Traslado) are
parsed into `cfdi_*` tables and linked to invoice rows by UUID.

There is intentionally **no relationship-inference step** in this repo — that work is done
and bundled. The method is documented in [`docs/RELATIONSHIPS.md`](docs/RELATIONSHIPS.md)
if you ever want to extend it.

## Documentation

- [`docs/FINDINGS.md`](docs/FINDINGS.md) — the hard-won facts about the SAI FoxPro format.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — pipeline stages, modules, data model.
- [`docs/RELATIONSHIPS.md`](docs/RELATIONSHIPS.md) — how relationships were discovered & how the catalog works.
- [`docs/CFDI.md`](docs/CFDI.md) — CFDI parsing, the normalized schema, and linking.

## What's *not* here

Company data. The repo ships only code + the schema-level relationship catalog
(table/column names). Your `respaldo_sai/`, the generated `sai_export/`, `work/` and
`reports/` are git-ignored.

## Did this help you? Please reach out 🙏

If you used this code — even just to poke at your own SAI / alpha erp data — **I'd genuinely
love to hear from you.** Not for money, not for credit. I had a genuinely rough time getting
my data out of this ERP and dealing with the vendor, and I built this so the next person
wouldn't have to suffer the same way.

So if you found this: drop me a line at **rafael@marro.mx**. Tell me whether your migration
went smoothly or whether you hit the same walls I did, what company/context you're coming
from, anything at all. Mostly I just want to know **I wasn't alone with this**, that other
companies are getting their data free and moving forward too. A one-line email would honestly
make my week.

## License

MIT.
