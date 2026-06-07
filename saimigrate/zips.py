"""Extraction of the FoxPro backup zips into a working layout.

  * Reunites the split archives: ``Datos`` (.dbf/.fpt + sai.dbc/.dct/.dcx) and
    ``Índices`` (.cdx) are extracted into the SAME ``work/dbf/`` dir.
  * Provides ``sai.fpt`` as a copy of ``sai.dct`` so the DBC container opens.
  * Extracts ONLY CFDI .xml files (skips .pdf) into ``sai_export/xmls/`` preserving
    the year/month/day layout — these are the permanent, DB-referenced copies.

Idempotent: a per-zip marker records name+size; re-extraction is skipped unless force.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import zipfile

from . import config

log = logging.getLogger(__name__)

_MARKER = os.path.join(config.WORK_DIR, ".extracted.json")
_DBF_SIBLINGS = (".dbf", ".fpt", ".cdx", ".dbc", ".dct", ".dcx")


def _load_markers() -> dict:
    if os.path.exists(_MARKER):
        try:
            return json.load(open(_MARKER, encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_markers(m: dict) -> None:
    os.makedirs(config.WORK_DIR, exist_ok=True)
    json.dump(m, open(_MARKER, "w", encoding="utf-8"), indent=2)


def _zip_key(path: str) -> str:
    return f"{os.path.basename(path)}:{os.stat(path).st_size}"


def _extract_flat(zip_path: str, dest: str, exts: tuple[str, ...]) -> int:
    os.makedirs(dest, exist_ok=True)
    n = 0
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if os.path.splitext(info.filename)[1].lower() not in exts:
                continue
            target = os.path.join(dest, os.path.basename(info.filename).lower())
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
    return n


def extract_dbf_archives(force: bool = False) -> dict:
    config.ensure_dirs()
    markers = _load_markers()
    stats = {}
    for label, zpath, exts in (
        ("datos", config.datos_zip(), _DBF_SIBLINGS),
        ("indices", config.indices_zip(), (".cdx",)),
        ("empresas", config.empresas_zip(), _DBF_SIBLINGS),
    ):
        if not zpath or not os.path.exists(zpath):
            log.warning("[%s] archive not found in %s", label, config.BACKUP_DIR)
            stats[label] = "missing"
            continue
        key = _zip_key(zpath)
        if not force and markers.get(label) == key:
            stats[label] = "skipped"; continue
        log.info("[%s] extracting %s ...", label, os.path.basename(zpath))
        stats[label] = _extract_flat(zpath, config.WORK_DBF_DIR, exts)
        markers[label] = key

    dct = os.path.join(config.WORK_DBF_DIR, "sai.dct")
    fpt = os.path.join(config.WORK_DBF_DIR, "sai.fpt")
    if os.path.exists(dct) and not os.path.exists(fpt):
        shutil.copyfile(dct, fpt)
        log.info("Created sai.fpt (copy of sai.dct) so the DBC memo is readable.")
    _save_markers(markers)
    return stats


def extract_cfdi_xmls(archives: str = "comprobantes", years: list[str] | None = None,
                      force: bool = False) -> dict:
    config.ensure_dirs()
    markers = _load_markers()
    stats: dict[str, int | str] = {}
    for zpath in config.cfdi_zips(archives):
        base = os.path.basename(zpath)
        if years and not any(y in base for y in years):
            continue
        key = _zip_key(zpath)
        mkey = f"cfdi:{base}"
        if not force and markers.get(mkey) == key:
            stats[base] = "skipped"; continue
        out_root = os.path.join(config.EXPORT_XML_DIR, os.path.splitext(base)[0])
        n = 0
        try:
            with zipfile.ZipFile(zpath) as zf:
                for info in zf.infolist():
                    if info.is_dir() or os.path.splitext(info.filename)[1].lower() != ".xml":
                        continue
                    target = os.path.join(out_root, info.filename)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
                    n += 1
        except zipfile.BadZipFile:
            stats[base] = "bad_zip"; continue
        log.info("[cfdi] %s -> %d xml", base, n)
        markers[mkey] = key
        stats[base] = n
    _save_markers(markers)
    return stats


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", choices=["dbf", "cfdi", "all"], default="all")
    ap.add_argument("--cfdi-archives", choices=["comprobantes", "documentos", "all"], default="comprobantes")
    ap.add_argument("--years", nargs="*")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.what in ("dbf", "all"):
        print("DBF:", extract_dbf_archives(force=a.force))
    if a.what in ("cfdi", "all"):
        print("CFDI:", extract_cfdi_xmls(archives=a.cfdi_archives, years=a.years, force=a.force))
