"""PDF-servicebok (fpdf2): försättsblad, tabell över alla poster och bilagda kvittobilder."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from fpdf import FPDF

FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


class _Pdf(FPDF):
    title_text = ""

    def footer(self):
        self.set_y(-12)
        self.set_font(self.base_font, size=8)
        self.set_text_color(130)
        self.cell(0, 8, f"{self.title_text}  ·  sida {self.page_no()}/{{nb}}", align="C")


def _setup_fonts(pdf: _Pdf) -> None:
    reg, bold = FONT_DIR / "segoeui.ttf", FONT_DIR / "segoeuib.ttf"
    if not reg.exists():
        reg, bold = FONT_DIR / "arial.ttf", FONT_DIR / "arialbd.ttf"
    if reg.exists() and bold.exists():
        pdf.add_font("Main", "", str(reg))
        pdf.add_font("Main", "B", str(bold))
        pdf.base_font = "Main"
    else:
        pdf.base_font = "Helvetica"


def _fmt_km(km) -> str:
    return f"{int(km):,}".replace(",", " ") + " km" if km not in (None, "") else "–"


REG_TITLES = {"besiktning": "Besiktning", "ägarbyte": "Ägarbyte", "påställd": "Påställd", "avställd": "Avställd",
              "annons": "Annons", "registrerad": "Registrerad", "förregistrerad": "Förregistrerad",
              "tillverkad": "Tillverkad", "avregistrerad": "Avregistrerad", "import": "Import", "skrotad": "Skrotad"}


def build_timeline(car: dict, entries: list[dict]) -> list[dict]:
    """Alla händelser i datumordning: egna serviceposter + händelser från fordonsregistret.
    En registerbesiktning hoppas över om samma besiktning redan finns som servicepost."""
    rows = []
    insp_dates = {e["date"] for e in entries if "Besiktning" in (e.get("types") or [])}
    for e in entries:
        types = e.get("types") or []
        is_insp = types == ["Besiktning"]
        desc = ", ".join(types) if not is_insp else (e.get("notes") or "Besiktning")
        if not is_insp and e.get("notes"):
            desc += f" – {e['notes']}"
        rows.append({"date": e["date"], "km": e.get("km"), "event": "Besiktning" if is_insp else "Service",
                     "desc": desc, "by": "" if (e.get("performed_by") or "").startswith("Besiktning (från") else (e.get("performed_by") or ""),
                     "cost": f"{e['cost']:.0f} kr" if e.get("cost") is not None else ""})
    for h in (car.get("vehicle_info") or {}).get("history") or []:
        title = h.get("title") or ""
        if title and not title.replace("å", "a").replace("ä", "a").replace("ö", "o").isalpha():
            continue                                  # skräp från äldre inklistring
        kind = h.get("kind") or ""
        if kind == "besiktning" and h["date"] in insp_dates:
            continue
        desc = h.get("text") or ""
        if h.get("result") and not desc.lower().startswith(h["result"]):
            desc = f"{h['result'].capitalize()} – {desc}"
        rows.append({"date": h["date"][:7] if h.get("approx_month") else h["date"], "km": h.get("meter"),
                     "event": REG_TITLES.get(kind, title or kind.capitalize()), "desc": desc,
                     "by": h.get("station") or "", "cost": "", "registry": True})
    rows.sort(key=lambda r: (r["date"], r["km"] or 0))
    return rows


def build_pdf(car: dict, entries: list[dict], data_dir: Path, target: Path) -> None:
    pdf = _Pdf(format="A4")
    _setup_fonts(pdf)
    f = pdf.base_font
    pdf.title_text = f"Servicebok – {car.get('name') or ''} {car.get('vin') or ''}".strip()
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(True, margin=16)
    pdf.add_page()

    pdf.set_font(f, "B", 22)
    pdf.cell(0, 12, "Servicebok", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(f, "", 12)
    rows = [
        ("Bil", car.get("name")), ("Modell", car.get("model")), ("Chassi", __import__("re").sub(r"(?<=\d)[TC]$", "", car.get("chassis") or "") or None),
        ("Registreringsnummer", car.get("regnr")), ("VIN", car.get("vin")), ("Årsmodell", car.get("year")),
        ("Nästa besiktning senast", car.get("next_inspection")),
        ("Färg", " ".join(x for x in (car.get("paint_code"), car.get("paint_name")) if x)),
        ("Mätarställning", _fmt_km(car.get("mileage"))),
        ("Antal serviceposter", len(entries)), ("Utskriven", date.today().isoformat()),
    ]
    for k, v in rows:
        if v in (None, ""):
            continue
        pdf.set_font(f, "B", 11)
        pdf.cell(45, 7, str(k))
        pdf.set_font(f, "", 11)
        pdf.cell(0, 7, str(v), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    # Alla händelser i datumordning (service + fordonsregistret)
    timeline = build_timeline(car, entries)
    pdf.set_font(f, "B", 14)
    pdf.cell(0, 9, "Alla händelser", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(f, "", 8)
    pdf.set_text_color(110)
    pdf.cell(0, 5, "Äldst först. * = från fordonsregistret (Biluppgifter/Transportstyrelsen).", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0)
    pdf.set_font(f, "", 8.5)
    with pdf.table(col_widths=(20, 20, 26, 74, 32, 18), text_align=("LEFT", "RIGHT", "LEFT", "LEFT", "LEFT", "RIGHT"),
                   line_height=5) as table:
        table.row(["Datum", "Km", "Händelse", "Beskrivning", "Utfört av / plats", "Kostnad"])
        for r in timeline:
            table.row([r["date"], _fmt_km(r["km"]) if r["km"] else "", r["event"] + (" *" if r.get("registry") else ""),
                       r["desc"], r["by"], r["cost"]])

    # Detaljer per servicepost (datumordning, äldst först)
    for e in sorted(entries, key=lambda e: (e["date"], e.get("km") or 0)):
        pdf.add_page()
        pdf.set_font(f, "B", 15)
        pdf.cell(0, 9, f"{e['date']}  ·  {_fmt_km(e['km'])}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(f, "", 11)
        for label, val in (("Åtgärder", ", ".join(e["types"])),
                           ("Utfört av", e.get("performed_by")),
                           ("Delar / artikelnr", e.get("parts")),
                           ("Kostnad", f"{e['cost']:.2f} kr" if e.get("cost") is not None else None),
                           ("Anteckningar", e.get("notes"))):
            if not val:
                continue
            pdf.set_font(f, "B", 11)
            pdf.cell(0, 6, label, new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(f, "", 11)
            pdf.multi_cell(0, 6, str(val), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        others = []
        for a in e["attachments"]:
            p = data_dir / a["stored"]
            if a["is_image"] and p.exists():
                if pdf.get_y() > 180:
                    pdf.add_page()
                try:
                    pdf.image(str(p), w=120, keep_aspect_ratio=True, h=110)
                    pdf.set_font(f, "", 8)
                    pdf.cell(0, 5, a["filename"], new_x="LMARGIN", new_y="NEXT")
                    pdf.ln(2)
                except Exception:
                    others.append(a["filename"])
            else:
                others.append(a["filename"])
        if others:
            pdf.set_font(f, "B", 11)
            pdf.cell(0, 6, "Övriga bilagor (finns i backupen)", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(f, "", 10)
            for name in others:
                pdf.cell(0, 5, "• " + name, new_x="LMARGIN", new_y="NEXT")

    pdf.output(str(target))
