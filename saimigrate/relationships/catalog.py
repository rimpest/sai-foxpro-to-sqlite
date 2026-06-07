"""The bundled, reusable relationship catalog.

The SAi / alpha-erp schema is identical across every company's installation, so the
relationships discovered once (data/sai_relationships.seed.json) apply to any install.
This module loads that catalog and installs it as the candidate set that
``validate.py`` will check against THIS company's actual data.
"""
from __future__ import annotations

import json
import logging

from .. import config

log = logging.getLogger(__name__)


def load_seed(path: str | None = None) -> list[dict]:
    path = path or config.SEED_RELATIONSHIPS_PATH
    return json.load(open(path, encoding="utf-8"))


def install_as_candidates(seed_path: str | None = None, out_path: str | None = None) -> int:
    """Copy the seed into the candidates file (the input to validation)."""
    config.ensure_dirs()
    out_path = out_path or config.CANDIDATES_PATH
    seed = load_seed(seed_path)
    cands = [{
        "child_table": r["child_table"], "child_columns": r["child_columns"],
        "parent_table": r["parent_table"], "parent_columns": r["parent_columns"],
        "basis": r.get("basis", "seed"),
        "legacy_documented": r.get("legacy_documented", False),
    } for r in seed]
    json.dump(cands, open(out_path, "w", encoding="utf-8"), indent=1)
    log.info("Installed %d seed relationships as candidates -> %s", len(cands), out_path)
    return len(cands)
