"""FoxPro field-type -> SQLite affinity mapping.

Kept consistent with ``convert.sanitize_value``: dates/datetimes are stored as
ISO-8601 TEXT, logicals as INTEGER 0/1, numerics as INTEGER (no decimals) or REAL.
"""
from __future__ import annotations


def sqlite_affinity(foxpro_type: str, decimals: int = 0) -> str:
    t = (foxpro_type or "").upper()
    if t in ("C", "M", "V"):          # char, memo, varchar
        return "TEXT"
    if t == "N":                      # numeric: integer vs decimal
        return "INTEGER" if (decimals or 0) == 0 else "REAL"
    if t in ("F", "B", "Y", "O"):     # float, double, currency
        return "REAL"
    if t == "I":                      # 4-byte integer
        return "INTEGER"
    if t == "L":                      # logical -> 0/1
        return "INTEGER"
    if t in ("D", "T", "@"):          # date / datetime -> ISO TEXT
        return "TEXT"
    if t in ("G", "P", "Q", "W", "0"):  # general/OLE, picture, varbinary, blob
        return "BLOB"
    return "TEXT"
