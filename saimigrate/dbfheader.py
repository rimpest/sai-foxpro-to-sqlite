"""Discover DBF tables in the working directory and read their headers."""
from __future__ import annotations

import glob
import os

from . import config
from .reader import get_fields

# Container/system files that are NOT data tables.
_SKIP_STEMS = {"sai", "empresas"}  # their .dbc/.dct/.dcx; .dbf for empresas IS kept (see below)
_SKIP_DBC_LIKE = (".dbc", ".dct", ".dcx", ".fpt", ".cdx", ".dcx")


def list_dbf_files(dbf_dir: str | None = None) -> list[str]:
    """All .dbf data files (EMPRESAS.DBF is a real table and IS included)."""
    dbf_dir = dbf_dir or config.WORK_DBF_DIR
    return sorted(glob.glob(os.path.join(dbf_dir, "*.dbf")))


def table_name_for(path: str) -> str:
    """Original table name (uppercased stem) — preserves the kept-query contract."""
    return os.path.splitext(os.path.basename(path))[0].upper()


def read_header(path: str):
    """Return (fields, detected_encoding, header_record_count, fpt_present, cdx_present)."""
    fields, encoding, count = get_fields(path)
    stem = os.path.splitext(path)[0]
    fpt_present = os.path.exists(stem + ".fpt")
    cdx_present = os.path.exists(stem + ".cdx")
    return fields, encoding, count, fpt_present, cdx_present
