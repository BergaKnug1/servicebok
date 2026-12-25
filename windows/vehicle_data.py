"""Registeruppgifter via registreringsnummer – Biluppgifter.se API (kräver API-nyckel).

Dokumentation: https://apidocs.biluppgifter.se/  (API-nyckel: info@biluppgifter.se, betaltjänst)
Endast fordonspaketen hämtas (basic, inspection, status, history) – aldrig ägarens
namn/adress (paketen owner/historicalOwners begärs inte).

Samma tolkning finns i ui/webstore.js (normalizeVehicle).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime

API = "https://api.biluppgifter.se/api/v1/vehicle/regno/{regnr}?include=basic,inspection,status,history"
STATUS = {1: "Avställd", 2: "I trafik", 3: "Avregistrerad", 4: "Aldrig i trafik"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def clean_regnr(regnr: str) -> str:
    return re.sub(r"[\s-]", "", regnr or "").upper()


def valid_regnr(regnr: str) -> bool:
    """Svenska skyltar: ABC123 eller ABC12A (även personliga skyltar 2–7 tecken godtas)."""
    r = clean_regnr(regnr)
    return bool(re.fullmatch(r"[A-ZÅÄÖ]{3}\d{2}[A-Z0-9]", r) or re.fullmatch(r"[A-ZÅÄÖ0-9 ]{2,7}", r))


def _d(v):
    return v[:10] if isinstance(v, str) and DATE_RE.match(v) else None


def _first(d: dict, *keys):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return None


def _history(h) -> list[dict]:
    """Tolkar historikpaketet flexibelt (formatet är inte dokumenterat i detalj)."""
    out = []

    def walk(node, kind=None):
        if isinstance(node, dict) and "data" in node and len(node) <= 2:
            return walk(node["data"], kind)
        if isinstance(node, list):
            for item in node:
                walk(item, kind)
            return
        if not isinstance(node, dict):
            return
        date = _d(_first(node, "date", "inspection_date", "event_date", "changed_at", "created_at", "registered_at") or "")
        if not date:
            date = next((_d(v) for v in node.values() if _d(v)), None)
        if date:
            text = _first(node, "description", "text", "type_text", "event", "type", "result", "status")
            if isinstance(text, int) and kind and "status" in kind:
                text = STATUS.get(text, text)
            out.append({"date": date, "kind": kind or "", "text": str(text) if text is not None else "",
                        "meter": _first(node, "meter", "mileage", "odometer")})
        for k, v in node.items():
            if isinstance(v, (list, dict)):
                walk(v, k)

    walk(h)
    seen, uniq = set(), []
    for e in sorted(out, key=lambda e: e["date"], reverse=True):
        key = (e["date"], e["kind"], e["text"])
        if key not in seen:
            seen.add(key)
            uniq.append(e)
    return uniq


def normalize(resp: dict) -> dict:
    d = resp.get("data") or {}
    pick = lambda name: ((d.get(name) or {}).get("data")) or {}
    basic, insp, st = pick("basic"), pick("inspection"), pick("status")
    rng = insp.get("next_inspection_range") or [None, None]
    hist = _history(d.get("history"))
    return {
        "source": "Biluppgifter.se", "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "regnr": (d.get("attributes") or {}).get("regno"), "vin": (d.get("attributes") or {}).get("vin"),
        "make": basic.get("make"), "model": basic.get("model"), "color": basic.get("color"),
        "vehicle_year": basic.get("vehicle_year"), "model_year": basic.get("model_year"),
        "status": STATUS.get(st.get("status"), st.get("status")),
        "latest_inspection": _d(insp.get("latest_inspection") or ""),
        "inspection_valid_until": _d(insp.get("inspection_valid_until") or ""),
        "next_inspection_from": _d(rng[0] or "") if len(rng) > 0 else None,
        "next_inspection_to": _d(rng[1] or "") if len(rng) > 1 else None,
        "meter": insp.get("meter"),
        "number_of_owners": st.get("number_of_owners"),
        "latest_owner_change": _d(st.get("latest_owner_change") or ""),
        "first_registered": _d(st.get("first_registered") or ""),
        "first_on_swedish_roads": _d(st.get("first_on_swedish_roads") or ""),
        "imported": st.get("imported"), "leasing": st.get("leasing"),
        "tax": st.get("tax"), "tax_month": st.get("tax_month"),
        "history": hist,
    }


def fetch(regnr: str, api_key: str) -> dict:
    regnr = clean_regnr(regnr)
    if not api_key:
        raise RuntimeError("API-nyckel till Biluppgifter saknas (Bil → Fordonsdata).")
    if not valid_regnr(regnr):
        raise RuntimeError(f"'{regnr}' ser inte ut som ett svenskt registreringsnummer.")
    req = urllib.request.Request(API.format(regnr=regnr), headers={
        "Authorization": f"Bearer {api_key.strip()}", "Accept": "application/json",
        "Content-Type": "application/json", "User-Agent": "Servicebok/1.0 (privat servicebok)"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return normalize(json.loads(r.read().decode("utf-8")))
    except urllib.error.HTTPError as e:
        msg = {401: "API-nyckeln godtogs inte.", 403: "API-nyckeln saknar behörighet.",
               404: f"Hittade inget fordon med registreringsnummer {regnr}.",
               429: "För många sökningar – kvoten är slut för perioden."}.get(e.code)
        raise RuntimeError(msg or f"Biluppgifter svarade {e.code}: {e.read()[:200].decode('utf-8', 'replace')}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Kunde inte nå Biluppgifter: {e.reason}")


def inspection_entries(info: dict) -> list[dict]:
    """Besiktningar ur registret som serviceposter (för import till serviceboken)."""
    out = []
    for h in info.get("history") or []:
        blob = f"{h.get('kind', '')} {h.get('text', '')}".lower()
        if not ("besikt" in blob or "inspection" in blob) or "typgodkänn" in blob or h.get("inspection_type") == "typgodkännande":
            continue
        out.append({"date": h["date"], "km": h.get("meter"), "text": h.get("text"), "station": h.get("station"),
                    "result": h.get("result")})
    if info.get("latest_inspection") and not any(e["date"] == info["latest_inspection"] for e in out):
        out.append({"date": info["latest_inspection"], "km": info.get("meter"), "text": "Senaste besiktning"})
    return out
