"""Riktiga bilfoton från Wikimedia Commons (fritt licensierade, med fotograf och licens)."""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "Servicebok/1.0 (personal car logbook)"}


def _get(url: str, timeout: int = 20) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def _strip_html(s: str | None) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


def search(query: str, limit: int = 12) -> list[dict]:
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": "6",
              "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": str(limit),
              "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": "1200"}
    data = json.loads(_get(API + "?" + urllib.parse.urlencode(params)))
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        if not ii.get("thumburl"):
            continue
        out.append({
            "title": p["title"].removeprefix("File:"),
            "thumb": ii["thumburl"],
            "page": ii.get("descriptionurl"),
            "artist": _strip_html(meta.get("Artist", {}).get("value")) or "Okänd fotograf",
            "license": meta.get("LicenseShortName", {}).get("value") or "",
        })
    return out


def find_for_car(car: dict, chassis_desc: str | None) -> list[dict]:
    """Söker först på chassi + karosstyp (t.ex. 'BMW F11 Touring'), sedan bredare."""
    chassis = (car.get("chassis") or "").strip()
    queries = []
    if chassis and chassis != "Annan":
        if "Touring" in (chassis_desc or ""):
            queries.append(f"BMW {chassis} Touring")
        queries.append(f"BMW {chassis}")
    if car.get("model"):
        queries.append(f"BMW {car['model']}" if "bmw" not in car["model"].lower() else car["model"])
    seen, results = set(), []
    for q in queries:
        for r in search(q):
            if r["title"] not in seen:
                seen.add(r["title"])
                results.append(r)
        if len(results) >= 12:
            break
    return results[:16]


def download(url: str) -> bytes:
    return _get(url, timeout=40)
