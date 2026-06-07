# CFDI (electronic invoices)

SAi stores Mexican CFDI invoices as XML files (with PDFs) under `ComprobantesCFDI_<year>_*.zip`
and `documentosGenerales_*cfdi*_*.zip`, in `MM/DD/` folders. This tool parses them into a
normalized, queryable schema and links them back to the invoice tables.

## What the tool does

1. **Extract** (`zips.py`) — only `.xml` (skips `.pdf`) into `sai_export/xmls/<archive>/MM/DD/…`,
   preserving structure. These become the permanent, DB-referenced copies.
2. **Parse** (`cfdi/parse.py`) — version-aware, **namespace-agnostic** (matches by local-name)
   and **case-insensitive** on attributes, so CFDI **3.2 / 3.3 / 4.0** all work despite their
   different namespaces (`cfd/2|3|4`) and attribute casing.
3. **Normalize** (`cfdi/normalize.py`) — load into `cfdi_*` tables, de-duplicated by file
   sha256; parse failures are recorded (`parsed_ok=0`), never fatal.
4. **Link** (`cfdi/link.py`) — find every 36-char UUID-shaped column in the data tables and
   join `UPPER(col) = cfdi_comprobante.uuid` into `_sai_cfdi_link`.

By default only `ComprobantesCFDI_*` are processed. Add the (large) supplier sets with
`--cfdi-archives all`.

## Normalized schema

| Table | Key | Holds |
|---|---|---|
| `cfdi_file` | `file_id` | `rel_path` (relative to `sai_export/`), `sha256`, `uuid`, `version`, `parsed_ok` |
| `cfdi_comprobante` | `uuid` | version, serie, folio, fecha, tipo_comprobante, subtotal, total, moneda, tipo_cambio, forma/metodo_pago, lugar_expedicion, sello, no_certificado |
| `cfdi_emisor` | `uuid` | rfc, nombre, regimen_fiscal |
| `cfdi_receptor` | `uuid` | rfc, nombre, uso_cfdi, domicilio_fiscal, regimen_fiscal |
| `cfdi_concepto` | `concepto_id` | uuid, clave_prod_serv, clave_unidad, no_identificacion, cantidad, unidad, descripcion, valor_unitario, importe, descuento |
| `cfdi_impuesto` | `impuesto_id` | uuid, nivel (concepto/comprobante), tipo (traslado/retencion), impuesto, tipo_factor, tasa_o_cuota, base, importe |
| `cfdi_timbre` | `uuid` | fecha_timbrado, rfc_prov_certif, sello_cfd, sello_sat, no_certificado_sat |
| `_sai_cfdi_link` | — | uuid, dbf_table, dbf_column, dbf_rowid, match_basis |

`tipo_comprobante`: **I** ingreso, **E** egreso, **P** pago, **N** nómina, **T** traslado.
`reference_status` etc. are not stored here — this is straight invoice data.

## Notes / gotchas

- `rel_path` is stored **relative to `sai_export/`** (e.g. `xmls/ComprobantesCFDI_2024_…/01/02/…XML`)
  so the whole bundle stays portable — zip `sai_export/` and every reference still resolves.
- Some legacy XMLs declare `ISO-8859-1`; the parser lets the XML declaration drive decoding and
  uses `recover=True`, so malformed/edge files still parse.
- The UUID is taken from `Complemento/TimbreFiscalDigital/@UUID` (upper-cased).
- Unstamped files (no timbre) get a synthetic id `NOUUID:<sha>` so nothing is lost.

## Example queries

```sql
-- invoice totals by year/version
SELECT version, substr(fecha,1,4) AS yr, COUNT(*), ROUND(SUM(total),2)
FROM cfdi_comprobante GROUP BY version, yr ORDER BY yr;

-- a supplier invoice (FACTUXML) joined to its CFDI + line items
SELECT f.NO_FACC, c.total, k.descripcion, k.importe
FROM FACTUXML f
JOIN cfdi_comprobante c ON UPPER(f.UUID)=c.uuid
JOIN cfdi_concepto k    ON k.uuid=c.uuid;

-- open the original XML on disk
SELECT rel_path FROM cfdi_file WHERE uuid='....';   -- path is relative to sai_export/
```
