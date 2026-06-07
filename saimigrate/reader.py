"""dbfread-based DBF reader.

Chosen over the legacy ``dbf`` library because it streams lazily (handles the
100-156 MB tables without loading them into memory), auto-detects the cp1252
codepage, returns native typed Python values, exposes ``.deleted`` records, and
tolerates a missing/odd memo file.
"""
from __future__ import annotations

import logging
from collections import OrderedDict

from dbfread import DBF
from dbfread.field_parser import FieldParser

from .config import DEFAULT_VFP_ENCODING

log = logging.getLogger(__name__)


class SaiFieldParser(FieldParser):
    """FieldParser that never raises on a single bad field value."""

    def parse(self, field, data):
        try:
            return super().parse(field, data)
        except Exception:
            # Corrupt/unsupported value for this field — degrade to None rather
            # than aborting the whole row/table (lossless-best-effort).
            try:
                return data.decode(DEFAULT_VFP_ENCODING, errors="replace").strip() or None
            except Exception:
                return None


def open_table(path: str, encoding: str = DEFAULT_VFP_ENCODING) -> DBF:
    """Open a DBF lazily for streaming (live records only)."""
    return DBF(
        path,
        encoding=encoding,
        char_decode_errors="replace",
        ignore_missing_memofile=True,
        parserclass=SaiFieldParser,
        load=False,
        recfactory=OrderedDict,
    )


def open_deleted(path: str, encoding: str = DEFAULT_VFP_ENCODING):
    """Return the deleted-record view of a DBF (lossless backup of soft-deletes)."""
    return open_table(path, encoding).deleted


def get_fields(path: str, encoding: str = DEFAULT_VFP_ENCODING):
    """Return field metadata without iterating rows.

    Each element: dict(name, type, length, decimals).
    """
    d = DBF(path, encoding=encoding, ignore_missing_memofile=True, load=False)
    return [
        {
            "name": f.name,
            "type": f.type,
            "length": f.length,
            "decimals": getattr(f, "decimal_count", 0) or 0,
        }
        for f in d.fields
    ], d.encoding, len(d)  # fields, detected encoding, header record count
