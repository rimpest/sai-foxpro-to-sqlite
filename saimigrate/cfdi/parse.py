"""Version-aware CFDI XML parser (handles 3.2 / 3.3 / 4.0).

Robust to version differences by:
  * matching elements by local-name (ignoring the cfd/2|3|4 namespace prefix)
  * matching attributes case-insensitively (3.2 uses camelCase, 3.3/4.0 Pascal)
Returns a flat dict ready for normalization.
"""
from __future__ import annotations

from lxml import etree


def _local(tag) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def _attrs(elem) -> dict:
    return {k.rsplit("}", 1)[-1].lower(): (v or "").strip() for k, v in elem.attrib.items()}


def _children(elem, name):
    name = name.lower()
    return [c for c in elem if _local(c.tag) == name]


def _first(elem, name):
    c = _children(elem, name)
    return c[0] if c else None


def _descend(elem, *names):
    """Find first descendant following a chain of local-names."""
    cur = elem
    for n in names:
        cur = _first(cur, n)
        if cur is None:
            return None
    return cur


def parse_cfdi(xml_bytes: bytes) -> dict:
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
    root = etree.fromstring(xml_bytes, parser=parser)
    if root is None or _local(root.tag) != "comprobante":
        raise ValueError("not a CFDI Comprobante")

    a = _attrs(root)
    version = a.get("version") or a.get("cfdi:version") or ""

    out = {
        "version": version,
        "serie": a.get("serie"),
        "folio": a.get("folio"),
        "fecha": a.get("fecha"),
        "tipo_comprobante": a.get("tipodecomprobante") or a.get("tipocomprobante"),
        "subtotal": a.get("subtotal"),
        "descuento": a.get("descuento"),
        "total": a.get("total"),
        "moneda": a.get("moneda"),
        "tipo_cambio": a.get("tipocambio"),
        "forma_pago": a.get("formapago") or a.get("formadepago"),
        "metodo_pago": a.get("metodopago") or a.get("metododepago"),
        "lugar_expedicion": a.get("lugarexpedicion"),
        "no_certificado": a.get("nocertificado"),
        "sello": a.get("sello"),
        "emisor": {},
        "receptor": {},
        "conceptos": [],
        "impuestos": [],
        "timbre": {},
    }

    em = _first(root, "emisor")
    if em is not None:
        ea = _attrs(em)
        regimen = ea.get("regimenfiscal")
        if not regimen:  # 3.2 nests RegimenFiscal as a child element
            rf = _first(em, "regimenfiscal")
            if rf is not None:
                regimen = _attrs(rf).get("regimen")
        out["emisor"] = {"rfc": ea.get("rfc"), "nombre": ea.get("nombre"), "regimen_fiscal": regimen}

    rc = _first(root, "receptor")
    if rc is not None:
        ra = _attrs(rc)
        out["receptor"] = {
            "rfc": ra.get("rfc"), "nombre": ra.get("nombre"),
            "uso_cfdi": ra.get("usocfdi"),
            "domicilio_fiscal": ra.get("domiciliofiscalreceptor"),
            "regimen_fiscal": ra.get("regimenfiscalreceptor"),
        }

    conceptos = _first(root, "conceptos")
    if conceptos is not None:
        for idx, con in enumerate(_children(conceptos, "concepto")):
            ca = _attrs(con)
            out["conceptos"].append({
                "idx": idx,
                "clave_prod_serv": ca.get("claveprodserv"),
                "clave_unidad": ca.get("claveunidad"),
                "no_identificacion": ca.get("noidentificacion"),
                "cantidad": ca.get("cantidad"),
                "unidad": ca.get("unidad"),
                "descripcion": ca.get("descripcion"),
                "valor_unitario": ca.get("valorunitario"),
                "importe": ca.get("importe"),
                "descuento": ca.get("descuento"),
            })
            # concepto-level taxes
            _collect_impuestos(con, "concepto", idx, out["impuestos"])

    # comprobante-level taxes
    imp = _first(root, "impuestos")
    if imp is not None:
        _collect_impuestos(root, "comprobante", None, out["impuestos"])

    # Timbre Fiscal Digital (under Complemento)
    comp = _first(root, "complemento")
    tfd = None
    if comp is not None:
        tfd = _first(comp, "timbrefiscaldigital")
    if tfd is not None:
        ta = _attrs(tfd)
        out["timbre"] = {
            "uuid": (ta.get("uuid") or "").upper() or None,
            "fecha_timbrado": ta.get("fechatimbrado"),
            "rfc_prov_certif": ta.get("rfcprovcertif"),
            "sello_cfd": ta.get("sellocfd"),
            "sello_sat": ta.get("sellosat"),
            "no_certificado_sat": ta.get("nocertificadosat"),
        }
    return out


def _collect_impuestos(parent_elem, nivel, concepto_idx, sink):
    imp = _first(parent_elem, "impuestos")
    if imp is None:
        return
    for grp_name, tipo in (("traslados", "traslado"), ("retenciones", "retencion")):
        grp = _first(imp, grp_name)
        if grp is None:
            continue
        for node in _children(grp, tipo):
            na = _attrs(node)
            sink.append({
                "nivel": nivel, "concepto_idx": concepto_idx, "tipo": tipo,
                "impuesto": na.get("impuesto"), "tipo_factor": na.get("tipofactor"),
                "tasa_o_cuota": na.get("tasaocuota"), "base": na.get("base"),
                "importe": na.get("importe"),
            })
