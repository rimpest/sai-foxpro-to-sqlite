"""Unified CLI for the SAi / alpha-erp FoxPro -> SQLite migration.

Typical run (point SAI_BACKUP_DIR at your backup, or put zips in ./respaldo_sai):

  python -m saimigrate.cli all          # extract -> schema -> load -> relationships -> cfdi -> report

Or step by step:
  python -m saimigrate.cli extract
  python -m saimigrate.cli schema
  python -m saimigrate.cli load
  python -m saimigrate.cli relationships   # apply the BUNDLED catalog, re-validated on your data
  python -m saimigrate.cli cfdi
  python -m saimigrate.cli report

There is NO relationship-inference step: the SAi schema is identical across installs,
so the discovered relationships ship in data/sai_relationships.seed.json and are simply
re-validated against your data. (See docs/RELATIONSHIPS.md for how they were derived.)
"""
from __future__ import annotations

import argparse
import logging

from . import config, dbc, manifest, migrate, schema_gen, zips
from .cfdi import link as cfdi_link
from .cfdi import normalize as cfdi_normalize
from .relationships import apply as rel_apply
from .relationships import catalog as rel_catalog
from .relationships import validate as rel_validate


def cmd_extract(a):
    print(zips.extract_dbf_archives(force=a.force))
    print(zips.extract_cfdi_xmls(archives=a.cfdi_archives, years=a.years, force=a.force))


def cmd_schema(a):
    print(schema_gen.build_schema())


def cmd_load(a):
    print(migrate.migrate_all(resume=not a.no_resume))


def cmd_dbc(a):
    print(dbc.build_dbc_meta())


def cmd_relationships(a):
    rel_catalog.install_as_candidates()
    rel_validate.validate()
    print(rel_apply.apply_relationships())


def cmd_cfdi(a):
    zips.extract_cfdi_xmls(archives=a.cfdi_archives, years=a.years, force=a.force)
    cfdi_normalize.normalize()
    print(cfdi_link.link())


def cmd_report(a):
    print(manifest.build_report())


def cmd_all(a):
    cmd_extract(a)
    schema_gen.build_schema()
    migrate.migrate_all(resume=not a.no_resume)
    cmd_relationships(a)
    cfdi_normalize.normalize()
    cfdi_link.link()
    cmd_report(a)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config.ensure_dirs()
    p = argparse.ArgumentParser(prog="saimigrate")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-resume", action="store_true")
    p.add_argument("--cfdi-archives", default="comprobantes", choices=["comprobantes", "documentos", "all"])
    p.add_argument("--years", nargs="*")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in [
        ("extract", cmd_extract), ("schema", cmd_schema), ("load", cmd_load),
        ("dbc", cmd_dbc), ("relationships", cmd_relationships), ("cfdi", cmd_cfdi),
        ("report", cmd_report), ("all", cmd_all),
    ]:
        sub.add_parser(name).set_defaults(func=fn)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
