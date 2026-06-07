"""Load CFDI XMLs from sai_export/xmls into normalized cfdi_* tables.

Idempotent (dedupes by file sha256 and by UUID). File paths are stored relative
to sai_export/ so the bundle is portable. Parse failures are recorded, never fatal.
"""
from __future__ import annotations

import glob
import hashlib
import logging
import os
import sqlite3

from .. import config
from .parse import parse_cfdi

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS cfdi_file (
    file_id INTEGER PRIMARY KEY, rel_path TEXT, sha256 TEXT UNIQUE,
    uuid TEXT, version TEXT, parsed_ok INTEGER
);
CREATE TABLE IF NOT EXISTS cfdi_comprobante (
    uuid TEXT PRIMARY KEY, file_id INTEGER, version TEXT, serie TEXT, folio TEXT,
    fecha TEXT, tipo_comprobante TEXT, subtotal REAL, descuento REAL, total REAL,
    moneda TEXT, tipo_cambio REAL, forma_pago TEXT, metodo_pago TEXT,
    lugar_expedicion TEXT, no_certificado TEXT, sello TEXT
);
CREATE TABLE IF NOT EXISTS cfdi_emisor (uuid TEXT PRIMARY KEY, rfc TEXT, nombre TEXT, regimen_fiscal TEXT);
CREATE TABLE IF NOT EXISTS cfdi_receptor (
    uuid TEXT PRIMARY KEY, rfc TEXT, nombre TEXT, uso_cfdi TEXT,
    domicilio_fiscal TEXT, regimen_fiscal TEXT
);
CREATE TABLE IF NOT EXISTS cfdi_concepto (
    concepto_id INTEGER PRIMARY KEY, uuid TEXT, idx INTEGER, clave_prod_serv TEXT,
    clave_unidad TEXT, no_identificacion TEXT, cantidad REAL, unidad TEXT,
    descripcion TEXT, valor_unitario REAL, importe REAL, descuento REAL
);
CREATE TABLE IF NOT EXISTS cfdi_impuesto (
    impuesto_id INTEGER PRIMARY KEY, uuid TEXT, nivel TEXT, concepto_idx INTEGER,
    tipo TEXT, impuesto TEXT, tipo_factor TEXT, tasa_o_cuota TEXT, base REAL, importe REAL
);
CREATE TABLE IF NOT EXISTS cfdi_timbre (
    uuid TEXT PRIMARY KEY, fecha_timbrado TEXT, rfc_prov_certif TEXT,
    sello_cfd TEXT, sello_sat TEXT, no_certificado_sat TEXT
);
CREATE INDEX IF NOT EXISTS ix_cfdi_comp_folio ON cfdi_comprobante(serie, folio);
CREATE INDEX IF NOT EXISTS ix_cfdi_recep_rfc ON cfdi_receptor(rfc);
CREATE INDEX IF NOT EXISTS ix_cfdi_emis_rfc ON cfdi_emisor(rfc);
"""


def _f(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def normalize(db_path: str | None = None, xml_dir: str | None = None,
              limit: int | None = None) -> dict:
    db_path = db_path or config.DB_PATH
    xml_dir = xml_dir or config.EXPORT_XML_DIR
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()

    have = {r[0] for r in conn.execute("SELECT sha256 FROM cfdi_file").fetchall()}
    have_uuid = {r[0] for r in conn.execute("SELECT uuid FROM cfdi_comprobante").fetchall()}

    files = glob.glob(os.path.join(xml_dir, "**", "*.xml"), recursive=True)
    files += glob.glob(os.path.join(xml_dir, "**", "*.XML"), recursive=True)
    files = sorted(set(files))
    if limit:
        files = files[:limit]
    log.info("Normalizing %d CFDI files...", len(files))

    cur = conn.cursor()
    n_ok = n_fail = n_dup = n_new = 0
    for i, path in enumerate(files):
        raw = open(path, "rb").read()
        sha = hashlib.sha256(raw).hexdigest()
        if sha in have:
            n_dup += 1
            continue
        have.add(sha)
        rel = os.path.relpath(path, config.EXPORT_DIR)
        try:
            d = parse_cfdi(raw)
            uuid = (d["timbre"].get("uuid") or f"NOUUID:{sha[:16]}")
            cur.execute("INSERT INTO cfdi_file (rel_path, sha256, uuid, version, parsed_ok) VALUES (?,?,?,?,1)",
                        (rel, sha, uuid, d["version"]))
            file_id = cur.lastrowid
            n_ok += 1
            if uuid in have_uuid:
                n_dup += 1
                continue
            have_uuid.add(uuid)
            n_new += 1
            cur.execute(
                "INSERT OR IGNORE INTO cfdi_comprobante VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (uuid, file_id, d["version"], d["serie"], d["folio"], d["fecha"],
                 d["tipo_comprobante"], _f(d["subtotal"]), _f(d["descuento"]), _f(d["total"]),
                 d["moneda"], _f(d["tipo_cambio"]), d["forma_pago"], d["metodo_pago"],
                 d["lugar_expedicion"], d["no_certificado"], d["sello"]))
            em, rc = d["emisor"], d["receptor"]
            cur.execute("INSERT OR IGNORE INTO cfdi_emisor VALUES (?,?,?,?)",
                        (uuid, em.get("rfc"), em.get("nombre"), em.get("regimen_fiscal")))
            cur.execute("INSERT OR IGNORE INTO cfdi_receptor VALUES (?,?,?,?,?,?)",
                        (uuid, rc.get("rfc"), rc.get("nombre"), rc.get("uso_cfdi"),
                         rc.get("domicilio_fiscal"), rc.get("regimen_fiscal")))
            for c in d["conceptos"]:
                cur.execute(
                    "INSERT INTO cfdi_concepto (uuid,idx,clave_prod_serv,clave_unidad,no_identificacion,"
                    "cantidad,unidad,descripcion,valor_unitario,importe,descuento) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (uuid, c["idx"], c["clave_prod_serv"], c["clave_unidad"], c["no_identificacion"],
                     _f(c["cantidad"]), c["unidad"], c["descripcion"], _f(c["valor_unitario"]),
                     _f(c["importe"]), _f(c["descuento"])))
            for im in d["impuestos"]:
                cur.execute(
                    "INSERT INTO cfdi_impuesto (uuid,nivel,concepto_idx,tipo,impuesto,tipo_factor,"
                    "tasa_o_cuota,base,importe) VALUES (?,?,?,?,?,?,?,?,?)",
                    (uuid, im["nivel"], im["concepto_idx"], im["tipo"], im["impuesto"],
                     im["tipo_factor"], im["tasa_o_cuota"], _f(im["base"]), _f(im["importe"])))
            t = d["timbre"]
            if t:
                cur.execute("INSERT OR IGNORE INTO cfdi_timbre VALUES (?,?,?,?,?,?)",
                            (uuid, t.get("fecha_timbrado"), t.get("rfc_prov_certif"),
                             t.get("sello_cfd"), t.get("sello_sat"), t.get("no_certificado_sat")))
        except Exception as e:
            n_fail += 1
            try:
                cur.execute("INSERT OR IGNORE INTO cfdi_file (rel_path, sha256, uuid, version, parsed_ok) "
                            "VALUES (?,?,?,?,0)", (rel, sha, None, None))
            except sqlite3.Error:
                pass
            if n_fail <= 5:
                log.warning("parse failed %s: %s", os.path.basename(path), str(e)[:80])
        if (i + 1) % 2000 == 0:
            conn.commit()
            log.info("...%d/%d (ok=%d new=%d fail=%d dup=%d)", i + 1, len(files), n_ok, n_new, n_fail, n_dup)
    conn.commit()
    conn.close()
    summary = {"files": len(files), "parsed_ok": n_ok, "comprobantes": n_new,
               "failed": n_fail, "duplicates": n_dup}
    log.info("CFDI normalize done: %s", summary)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    print(normalize(limit=a.limit))
