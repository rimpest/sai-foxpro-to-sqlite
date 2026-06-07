# Findings: reverse-engineering the SAi / alpha-erp FoxPro database

This is the knowledge that took the most effort to obtain, written down so **nobody has to
rediscover it**. If you only read one doc, read this one.

System: **SAi**, later renamed **alpha erp**, by the Mexican vendor **Castelec**. It is a
Visual FoxPro (VFP 9-era) application. A backup is a set of zip files.

---

## 1. The backup layout

A typical backup folder (`respaldo_sai/`) contains, with a date stamp like `_20250602`:

| Zip | Contents | Notes |
|---|---|---|
| `Datos_*.zip` | ~1,098 `.dbf` tables + ~190 `.fpt` memo files **+ `sai.dbc/.dct/.dcx`** | the actual data + the **real database container** |
| `Índices_*.zip` | ~820 `.cdx` compound index files | **separate** from the tables (must be reunited) |
| `Empresas_*.zip` | `EMPRESAS.dbc/.dct/.dcx/.dbf/.cdx` | company **registry** only — *not* the app schema |
| `ComprobantesCFDI_<year>_*.zip` | CFDI invoice `.xml` (+ `.pdf`) in `MM/DD/` folders | electronic invoices, one zip per year |
| `documentosGenerales_*cfdi*_*.zip` | supplier/related CFDI `.xml` | optional, large |

Notes that bit us:
- The index files live in a **different zip** than the tables. The `dbf`/`dbfread` libraries
  expect a table's `.cdx` (and `.fpt` memo) to sit **next to** the `.dbf`. You must extract
  `Datos` and `Índices` into the **same directory**.
- The `Índices` zip name carries an accented **Í** (`Índices_…`). Match it by glob
  (`*ndices*.zip`), not a hard-coded byte string.
- FoxPro is case-insensitive; Linux is not. Lowercase every extracted filename so
  `MOVS.DBF` / `MOVS.FPT` / `MOVS.CDX` share a stem.

---

## 2. THE big one: the database container has **no relationships**

The real VFP **database container is `sai.dbc` (≈27 MB), *inside* `Datos_*.zip`** — not the
`EMPRESAS.dbc` (which is just the list of companies). A `.dbc` is itself a DBF whose records
describe database objects. Fields:

```
OBJECTID, PARENTID, OBJECTTYPE, OBJECTNAME, PROPERTY, CODE, RIINFO, USER
```

Object-type tally in a real SAi container:

```
database: 5      table: 1093      field: 17883      index: 2445      view: 29
relation: 0      (and RIINFO empty, CODE empty)
```

**There are zero `relation` objects and no referential-integrity info.** The original
developers never declared foreign keys in VFP. *This is the entire reason relationships are
hard* — they exist only implicitly, in column-naming conventions and in the data.

What the DBC *is* good for:
- **Authoritative field lists** per table.
- **Index tags** (2,445 of them) — and the index tags sit on **exactly the join columns**
  (e.g. `COMPRAPC` is indexed on `cve_prov, no_pedc, cve_suc, cve_mon`). This is the single
  best structural hint for inferring foreign keys.
- The index `PROPERTY` memo's flag byte marks the **primary** tag: an 8-byte blob ending in
  `\x01` is the primary index (e.g. PRODUCTO's `cve_prod`), `\x00` otherwise.

### Reading `sai.dbc`
Its memo file is **`sai.dct`** (a DCT), not `sai.fpt`. Libraries that look for a `.fpt`
will refuse to open it ("memo fields exist without memo file"). Two fixes, either works:
- copy `sai.dct` → `sai.fpt`, **or**
- open with `dbfread` and `ignore_missing_memofile=True` (what we do).

The legacy `dbf` Python library **timed out (>120 s) just opening the DBC**; `dbfread`
streams it in seconds. (See `saimigrate/dbc.py`.)

---

## 3. Encoding is **cp1252**, not latin1

Every `.dbf` header self-reports its codepage (language-driver byte `0x03` → Windows ANSI
**cp1252**). An earlier tool hard-coded `latin1`, which is wrong in the `0x80–0x9F` range
(smart quotes, €, etc.). Always decode with **cp1252** (verified across all 1,098 tables).
Spanish accents (`Ñ`, `Ó`, …) then round-trip correctly.

---

## 4. Field types present

Across all tables only these FoxPro field types appear: **C** (char), **N** (numeric),
**D** (date), **L** (logical), **M** (memo), **I** (4-byte int), **T** (datetime), and a
single **G** (general/OLE). Mapping to SQLite (see `saimigrate/typemap.py`):

| FoxPro | SQLite | rule |
|---|---|---|
| C, M | TEXT | cp1252-decoded; trailing spaces & null bytes stripped |
| N | INTEGER if `decimals==0` else REAL | |
| I, L | INTEGER | logicals → 0/1 |
| D | TEXT | ISO `YYYY-MM-DD` |
| T | TEXT | ISO `YYYY-MM-DD HH:MM:SS` |
| G | BLOB | rare |

`dbfread` returns native typed Python values; we additionally normalize them
(`saimigrate/convert.py`).

---

## 5. Lossless load details

- **Read engine: `dbfread`** — lazy/streaming (one of the tables, `MOVS`, is ~156 MB / 170k+
  rows; never load it fully into memory), correct cp1252, exposes deleted records.
- **Soft-deleted rows are kept.** FoxPro marks deleted rows in place; they still hold real
  data. We load them too and flag them with a `_SAI_DELETED` column (0/1). Live row counts
  then reconcile **exactly** with the DBF header counts.
- **No foreign keys at load time.** Legacy data has orphans and sentinel values; enforcing
  FKs during load would reject real rows. Relationships are a *separate, non-destructive
  layer* added afterward (catalog table + views + indexes).
- **Resumable.** `_sai_tables.load_status` tracks `pending/loaded/error`; re-running `load`
  continues. The biggest tables (`MOVS`, `POLI_MOV`, `SRVCOTID`, …) are processed last.

---

## 6. Sentinels: the `0` trap

SAi uses `0` / empty string as "no value" in key columns (e.g. `FOLIO_SRV = 0` means
"no service order"). When checking key uniqueness or FK containment you must exclude these.
**Watch the type:** in SQLite an integer `0` is *not* equal to the string `'0'`
(`0 != '0'` is true), so a sentinel filter must exclude **both** `''`, `'0'` **and** numeric
`0`. Missing the numeric-`0` case makes genuinely-unique keys look duplicated.

Likewise, real SAi data has a *few* dirty duplicate keys (e.g. a folio typed twice). Treat a
parent key as a primary key if it is unique on ≥99.5% of its rows ("near-unique"), rather
than requiring perfect uniqueness.

---

## 7. CFDI (electronic invoices)

- Versions span **3.2 / 3.3 / 4.0** (XML namespaces `cfd/2`, `cfd/3`, `cfd/4`). Attribute
  casing differs (3.2 camelCase vs 3.3/4.0 PascalCase). Parse **namespace-agnostic by
  local-name** and **case-insensitive by attribute** to handle all three.
- `TipoDeComprobante`: **I** (ingreso), **E** (egreso), **P** (pago), **N** (nómina),
  **T** (traslado). P and N carry different complement structures.
- The fiscal UUID lives in `Complemento/TimbreFiscalDigital/@UUID`.
- Some XML files declare `ISO-8859-1`; let the XML declaration drive decoding, fall back to
  latin1, and parse with `recover=True`.
- Invoice tables hold the UUID in a 36-char column (`FACTUXML.UUID`, `PXMLDOC.UUID`,
  `PAGOXMLD.UUID`, `CFDIRELAC.UUID`, `CREDIXML.UUID`, …). Link by `UPPER(col) = uuid`.

---

## 8. Naming conventions (the FK cheat-sheet)

These conventions are how you read the schema by eye and how relationships were inferred:

- `CVE_*` = código/clave (key): `CVE_PROD`→PRODUCTO, `CVE_PROV`→PROVEDOR, `CVE_CTE`→CLIENTES.
- `NO_*` = document number: `NO_PEDC`→COMPRAPC (purchase order), `NO_REQ`→REQUI_C
  (requisition), `NO_COT`→COTIZAC (quote), `NO_PED`→PEDIDOC (sales order),
  `NO_FACC`→COMPRAFC (supplier invoice), `NO_NOTA`→CREDITOS.
- `FOLIO_SRV` → SRVORDC (service order). `NOM_ID` → SRVEQUIP (equipment).
- Line-item keys: `PARTIDA`, `FOL_PROD`, `CONS_SRV`, `PART_REM`.
- **Header/detail pairs**: `<NAME>C` is the header, `<NAME>D` the detail
  (`COMPRAPC`/`COMPRAPD`, `REQUI_C`/`REQUI_D`, `COTIZAC`/`COTIZAD`, `PEDIDOC`/`PEDIDOD`,
  `REMC`/`REMD`, `FACTURAC`/`FACTURAD`). The detail references the header by the header's key.

---

## 9. Table groups you will care about

- **Inventory/products:** `PRODUCTO`, `PRO_DESC`, `MOVS` (movements, the hub), `MOVSDETA`.
- **Purchasing:** `REQUI_C/D` (requisition) → `COMPRAPC/D` (PO) → `COMPRAFC/D` (supplier
  invoice) → `PAGOC` (payments). Suppliers: `PROVEDOR`.
- **Sales:** `COTIZAC/D` (quote) → `PEDIDOC/D` (order) → `REMC/D` (remission) →
  `FACTURAC/D` (invoice) → `CREDITOS/CREDITOD` (credit notes). Customers: `CLIENTES`.
- **Service:** `SRVORDC` (service order) with `SRVSURTD`, `SRVCOTI*`, `SRVPROCS`, `SRVEQUI*`,
  `SRVCATA` (status catalog).
- **CFDI mirror tables:** `FACTUXML`, `PXMLDOC`, `PAGOXMLC/D`, `CFDIRELAC`, `CREDIXML`.

---

## 10. Gotchas checklist

- [ ] Extract `Datos` **and** `Índices` into the **same** dir; lowercase filenames.
- [ ] The DBC is `sai.dbc` (in `Datos`), memo is `.dct` → provide `.fpt` or `ignore_missing_memofile`.
- [ ] Decode with **cp1252**.
- [ ] Keep **deleted** rows (`_SAI_DELETED`); don't enforce FKs at load.
- [ ] Exclude sentinels `''`, `'0'`, **and numeric `0`** in key/uniqueness checks.
- [ ] Allow ~0.5% dirty duplicates when deciding a parent is a primary key.
- [ ] Parse CFDI by local-name + case-insensitive attrs; handle 3.2/3.3/4.0 and types I/E/P/N/T.
