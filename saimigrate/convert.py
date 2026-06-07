"""Value/identifier normalizers.

``sanitize_column_name`` and ``sanitize_value`` are lifted from the legacy
``foxpro_to_sqlite.py`` (the two genuinely hardened functions), de-coupled from
the old ``dbf`` package since the new reader uses ``dbfread`` which yields native
Python types (int/float/Decimal/date/datetime/bool/str/bytes/None).

Conventions preserved from the legacy tool:
  * dates/datetimes -> ISO-8601 TEXT ("YYYY-MM-DD" / "YYYY-MM-DD HH:MM:SS")
  * logicals -> INTEGER 0/1
  * Decimal/float -> REAL or INTEGER per the target affinity
  * text -> trimmed, null-bytes stripped, decoded with the configured codepage
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal

from .config import DEFAULT_VFP_ENCODING

# Common Spanish-character replacements for ASCII-safe column identifiers.
_ACCENT_REPLACEMENTS = {
    "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",
    "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U",
    "ñ": "n", "Ñ": "N",
    "ü": "u", "Ü": "U",
}


def sanitize_column_name(column_name):
    """Convert a column name with special characters to a safe ASCII version."""
    if not column_name:
        return column_name
    for special, ascii_ver in _ACCENT_REPLACEMENTS.items():
        column_name = column_name.replace(special, ascii_ver)
    # Strip any remaining non-ASCII characters.
    column_name = "".join(c for c in column_name if ord(c) < 128)
    return column_name


def sanitize_value(value, sqlite_type, encoding: str = DEFAULT_VFP_ENCODING):
    """Clean/convert a value read from a DBF record for SQLite insertion.

    Handles None, logicals, dates/datetimes, numbers and text/encoding.
    Returns ``None`` on any unexpected error so an INSERT never breaks.
    """
    if value is None:
        return None

    sqlite_type_upper = sqlite_type.upper() if sqlite_type else ""

    try:
        # 1. Logical / boolean -> INTEGER (0/1)
        if isinstance(value, bool):
            return 1 if value else 0
        # Single-char T/F/Y/N (older DBFs) -> 0/1
        if isinstance(value, str) and len(value.strip()) == 1:
            v = value.strip().upper()
            if v in ("T", "Y", "1"):
                return 1
            if v in ("F", "N", "0"):
                # Only coerce to 0/1 when the target is INTEGER; otherwise it is
                # a legitimate one-char text value (e.g. a status flag "0").
                if sqlite_type_upper.startswith("INTEGER"):
                    return 0
        if sqlite_type_upper.startswith("INTEGER") and isinstance(value, str):
            v = value.strip().upper()
            if v in ("T", "Y", "1"):
                return 1
            if v in ("F", "N", "0"):
                return 0

        # 2. Dates / datetimes -> ISO TEXT
        if isinstance(value, datetime):
            if value.hour == 0 and value.minute == 0 and value.second == 0 and value.microsecond == 0:
                return value.strftime("%Y-%m-%d")
            return value.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(value, date):
            return value.strftime("%Y-%m-%d")

        # 3. Numeric -> REAL or INTEGER
        if isinstance(value, Decimal):
            return int(value) if sqlite_type_upper.startswith("INTEGER") else float(value)
        if isinstance(value, (int, float)):
            if sqlite_type_upper.startswith("INTEGER") and isinstance(value, float) and value.is_integer():
                return int(value)
            if sqlite_type_upper.startswith("REAL") and not isinstance(value, float):
                return float(value)
            if sqlite_type_upper.startswith("INTEGER") and not isinstance(value, int):
                if isinstance(value, float) and value.is_integer():
                    return int(value)
                try:
                    return int(value)
                except (ValueError, TypeError):
                    logging.warning("Could not convert %r to INTEGER for %s; using None.", value, sqlite_type)
                    return None
            return value

        # 4. Text (character / memo) -> TEXT
        if isinstance(value, bytes):
            text_value = value.decode(encoding, errors="replace")
        elif isinstance(value, str):
            text_value = value
        elif hasattr(value, "value"):  # memo-like wrapper
            text_value = value.value
        else:
            logging.warning("Unhandled type %s for value %r; returning str().", type(value), value)
            return str(value)

        cleaned = text_value.replace("\x00", "").strip() if text_value else ""
        return cleaned

    except Exception as e:  # never break an INSERT
        logging.error("Error sanitizing %r (type %s) for SQLite type %s: %s", value, type(value), sqlite_type, e)
        return None
