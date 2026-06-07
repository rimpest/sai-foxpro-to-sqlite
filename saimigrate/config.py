"""Central configuration and path layout.

Source archives are discovered by GLOB so any backup date works (e.g.
``Datos_20240131.zip``). Point ``SAI_BACKUP_DIR`` at the folder that contains the
SAi/alpha-erp backup zips (default: ``./respaldo_sai``).
"""
from __future__ import annotations

import glob
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Where the SAi backup zips live. Override with env var SAI_BACKUP_DIR.
BACKUP_DIR = os.environ.get("SAI_BACKUP_DIR", os.path.join(REPO_ROOT, "respaldo_sai"))

WORK_DIR = os.path.join(REPO_ROOT, "work")
EXPORT_DIR = os.path.join(REPO_ROOT, "sai_export")     # the self-contained deliverable
REPORTS_DIR = os.path.join(REPO_ROOT, "reports")

WORK_DBF_DIR = os.path.join(WORK_DIR, "dbf")
EXPORT_XML_DIR = os.path.join(EXPORT_DIR, "xmls")

DB_PATH = os.path.join(EXPORT_DIR, "sai_backup.sqlite")
ENFORCED_DB_PATH = os.path.join(EXPORT_DIR, "sai_enforced.sqlite")
SCHEMA_SQL_PATH = os.path.join(EXPORT_DIR, "schema.generated.sql")
RELATIONSHIPS_SQL_PATH = os.path.join(EXPORT_DIR, "relationships.sql")
DATA_DICTIONARY_PATH = os.path.join(EXPORT_DIR, "data_dictionary.md")
MIGRATION_REPORT_PATH = os.path.join(EXPORT_DIR, "migration_report.md")
RUN_MANIFEST_PATH = os.path.join(EXPORT_DIR, "run.manifest.json")

DBC_META_PATH = os.path.join(REPORTS_DIR, "dbc.meta.json")
CANDIDATES_PATH = os.path.join(REPORTS_DIR, "candidates.json")
RELATIONSHIPS_MANIFEST_PATH = os.path.join(REPORTS_DIR, "relationships.manifest.json")

# Bundled, reusable relationship catalog (the SAi schema is identical across installs).
SEED_RELATIONSHIPS_PATH = os.path.join(REPO_ROOT, "data", "sai_relationships.seed.json")

# --- Archive discovery (glob; tolerant of the date stamp and the accented "Índices") ---
def _first_glob(*patterns) -> str | None:
    for pat in patterns:
        hits = sorted(glob.glob(os.path.join(BACKUP_DIR, pat)))
        if hits:
            return hits[0]
    return None


def datos_zip() -> str | None:
    return _first_glob("Datos_*.zip", "Datos*.zip", "DATOS*.zip")


def indices_zip() -> str | None:
    return _first_glob("Índices_*.zip", "Indices_*.zip", "*ndices*.zip")


def empresas_zip() -> str | None:
    return _first_glob("Empresas_*.zip", "EMPRESAS*.zip")


def cfdi_zips(archives: str = "comprobantes") -> list[str]:
    out: list[str] = []
    if archives in ("comprobantes", "all"):
        out += sorted(glob.glob(os.path.join(BACKUP_DIR, "ComprobantesCFDI_*.zip")))
    if archives in ("documentos", "all"):
        out += sorted(glob.glob(os.path.join(BACKUP_DIR, "documentosGenerales_*cfdi*.zip")))
        out += sorted(glob.glob(os.path.join(BACKUP_DIR, "documentosGenerales_*CFDI*.zip")))
    seen, uniq = set(), []
    for p in out:
        if p not in seen:
            seen.add(p); uniq.append(p)
    return uniq


# --- Migration tuning ---
DEFAULT_VFP_ENCODING = "cp1252"   # the SAi codepage (verified); NOT latin1
BATCH_SIZE = 1000
HUGE_TABLES = {"movs", "poli_mov", "srvcotid", "srvfacd", "srvequid"}


def ensure_dirs() -> None:
    for d in (WORK_DIR, EXPORT_DIR, REPORTS_DIR, WORK_DBF_DIR, EXPORT_XML_DIR):
        os.makedirs(d, exist_ok=True)
