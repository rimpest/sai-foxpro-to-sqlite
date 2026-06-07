# Relationships: how they were discovered, and how the catalog works

## TL;DR

The SAi database declares **no foreign keys** (see [`FINDINGS.md`](FINDINGS.md) §2). We
discovered the relationships **once**, validated them against real data, and bundled the
result in [`../data/sai_relationships.seed.json`](../data/sai_relationships.seed.json)
(**1,708 relationships**). Because the SAi schema is the same for every company, this catalog
applies to your install too. The tool **re-validates** each one against *your* data — you get
the relationships you actually use, with no expensive re-inference.

## The catalog file

`data/sai_relationships.seed.json` — each entry:

```json
{
  "child_table": "COMPRAPD",
  "child_columns": ["NO_PEDC"],
  "parent_table": "COMPRAPC",
  "parent_columns": ["NO_PEDC"],
  "basis": "naming_pk",
  "legacy_documented": true,
  "reference_status": "confirmed"
}
```

- `basis` — how it was originally found: `schema_seed` (documented in the old hand-written
  schema), `naming_pk` / `header_detail_pk` (a child column matches a parent's primary/unique
  key), `claude_name_mismatch` / `claude_*` (proposed by an LLM pass for differently-named
  joins like `COMPRAFD.PARORDCOM → COMPRAPD.PARTIDA`).
- `legacy_documented` — was this relationship in the original developers' documented schema
  (46 of them).
- `reference_status` — confirmed/probable **on the reference dataset**. Informational only;
  your install is judged on your own data.

## What the tool does with it (`relationships` step)

1. `catalog.install_as_candidates()` — load the seed as the candidate list.
2. `validate.validate()` — for each candidate, against **your** `sai_backup.sqlite`:
   - **containment** = fraction of distinct (non-sentinel, live) child key values that exist
     in the parent's key set;
   - **parent near-uniqueness** = is the parent key effectively a primary key (≤0.5% dup rows);
   - sentinels (`NULL`, `''`, `'0'`, numeric `0`) and `_SAI_DELETED=1` rows are excluded.
   - Classify: **confirmed** (containment ≥0.99 + near-unique parent), **probable** (≥0.80),
     else **rejected**.
3. `apply.apply_relationships()` — write `_sai_relationships`, create an index on each
   confirmed/probable child FK, a `v_<child>_<parent>` join view per confirmed relation, and
   `sai_export/relationships.sql`. Report coverage.

A relationship your company never uses (e.g. invoices issued with no prior sales order) will
simply land in `rejected` with `total=0` — **that's correct, not a failure**.

## How the catalog was originally produced (for maintainers)

This repo does **not** include the inference code (it's the expensive part and you don't need
it). For the record, the catalog was built by:

1. **Profiling** every table: columns, row counts, candidate primary keys (unique, non-null,
   non-sentinel), DBC index tags, and a global `field-name → [tables]` index.
2. **Deterministic candidate generation**: for each parent unique/near-unique key, any other
   table containing those same-named columns is a candidate child (covers the bulk — joins on
   identically named keys like `CVE_PROD`, `NO_PEDC`, `(NO_PEDC,PARTIDA)`).
3. **An LLM pass (Claude, headless Sonnet)** over batches of tables to propose
   **name-mismatched / semantic** joins the deterministic pass can't see.
4. **Data validation** (the same containment/uniqueness checks above) of *every* candidate,
   keeping only confirmed/probable.

On the reference dataset this recovered **88.5%** of the originally-documented relationships
(the rest genuinely had no supporting data) and produced ~1,700 validated relationships total.

If you want to regenerate or extend the catalog for a schema variant, re-implement steps 1–4
against your DB and dump confirmed+probable rows from `_sai_relationships` (minus the `cfdi`
basis) back into `data/sai_relationships.seed.json`.

## Extending the catalog by hand

Just add entries to `data/sai_relationships.seed.json` (same shape). They'll be validated
against data on the next `relationships` run, so a wrong guess is harmless — it shows up as
`rejected`.
