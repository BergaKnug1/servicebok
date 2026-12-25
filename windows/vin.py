"""VIN-avkodning, chassilista och BMW-färgkoder.

BMW kodar inte chassit (F11, F31 ...) direkt i VIN. Position 4-7 är typnyckeln.
Den kan inte översättas pålitligt utan BMW:s tabeller, så programmet *lär sig*
typnycklar: när du väljer chassi för ett VIN sparas kopplingen i
data/typkoder.json, och när bilen är ansluten läses chassit ur fordonsordern (FA).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

WMI = {
    "WBA": "BMW AG", "WBS": "BMW M GmbH", "WBY": "BMW i", "WMW": "MINI",
    "4US": "BMW USA", "5UX": "BMW USA (X)", "5YM": "BMW M USA (X)", "WBX": "BMW (Magna)",
}

# Chassi -> beskrivning, karosstyp (för bilden) och plattformsprofil för bilkommunikation.
# profile: f-cas4 / f-fem = F-serien via ENET, None = endast loggbok.
CHASSIS = {
    "F01": ("7-serie sedan", "sedan", "f-cas4"),
    "F02": ("7-serie sedan lång", "sedan", "f-cas4"),
    "F06": ("6-serie Gran Coupé", "coupe", "f-cas4"),
    "F07": ("5-serie Gran Turismo", "touring", "f-cas4"),
    "F10": ("5-serie sedan", "sedan", "f-cas4"),
    "F11": ("5-serie Touring", "touring", "f-cas4"),
    "F12": ("6-serie cabriolet", "coupe", "f-cas4"),
    "F13": ("6-serie coupé", "coupe", "f-cas4"),
    "F25": ("X3", "suv", "f-cas4"),
    "F26": ("X4", "suv", "f-cas4"),
    "F20": ("1-serie 5-dörrar", "hatch", "f-fem"),
    "F21": ("1-serie 3-dörrar", "hatch", "f-fem"),
    "F22": ("2-serie coupé", "coupe", "f-fem"),
    "F23": ("2-serie cabriolet", "coupe", "f-fem"),
    "F30": ("3-serie sedan", "sedan", "f-fem"),
    "F31": ("3-serie Touring", "touring", "f-fem"),
    "F34": ("3-serie Gran Turismo", "touring", "f-fem"),
    "F32": ("4-serie coupé", "coupe", "f-fem"),
    "F33": ("4-serie cabriolet", "coupe", "f-fem"),
    "F36": ("4-serie Gran Coupé", "coupe", "f-fem"),
    "F80": ("M3 sedan", "sedan", "f-fem"),
    "F82": ("M4 coupé", "coupe", "f-fem"),
    "F15": ("X5", "suv", "f-fem"),
    "F16": ("X6", "suv", "f-fem"),
    # --- Äldre (E) och nyare (G) generationer: endast loggbok
    "E21": ("3-serie sedan", "sedan", None),
    "E30": ("3-serie sedan/coupé", "sedan", None),
    "E30T": ("3-serie Touring", "touring", None),
    "E30C": ("3-serie cabriolet", "coupe", None),
    "E36": ("3-serie sedan", "sedan", None),
    "E36/2": ("3-serie coupé", "coupe", None),
    "E36/2C": ("3-serie cabriolet", "coupe", None),
    "E36/3": ("3-serie Touring", "touring", None),
    "E36/5": ("3-serie Compact", "hatch", None),
    "E46": ("3-serie sedan", "sedan", None),
    "E46/2": ("3-serie coupé", "coupe", None),
    "E46/2C": ("3-serie cabriolet", "coupe", None),
    "E46/3": ("3-serie Touring", "touring", None),
    "E46/5": ("3-serie Compact", "hatch", None),
    "E90": ("3-serie sedan", "sedan", None),
    "E91": ("3-serie Touring", "touring", None),
    "E92": ("3-serie coupé", "coupe", None),
    "E93": ("3-serie cabriolet", "coupe", None),
    "G20": ("3-serie sedan", "sedan", None),
    "G21": ("3-serie Touring", "touring", None),
    "E12": ("5-serie sedan", "sedan", None),
    "E28": ("5-serie sedan", "sedan", None),
    "E34": ("5-serie sedan", "sedan", None),
    "E34T": ("5-serie Touring", "touring", None),
    "E39": ("5-serie sedan", "sedan", None),
    "E39T": ("5-serie Touring", "touring", None),
    "E60": ("5-serie sedan", "sedan", None),
    "E61": ("5-serie Touring", "touring", None),
    "G30": ("5-serie sedan", "sedan", None),
    "G31": ("5-serie Touring", "touring", None),
    "E23": ("7-serie sedan", "sedan", None),
    "E32": ("7-serie sedan", "sedan", None),
    "E38": ("7-serie sedan", "sedan", None),
    "E65": ("7-serie sedan", "sedan", None),
    "E66": ("7-serie sedan lång", "sedan", None),
    "G11": ("7-serie sedan", "sedan", None),
    "E24": ("6-serie coupé", "coupe", None),
    "E63": ("6-serie coupé", "coupe", None),
    "E64": ("6-serie cabriolet", "coupe", None),
    "E31": ("8-serie coupé", "coupe", None),
    "E81": ("1-serie 3-dörrar", "hatch", None),
    "E87": ("1-serie 5-dörrar", "hatch", None),
    "E82": ("1-serie coupé", "coupe", None),
    "E88": ("1-serie cabriolet", "coupe", None),
    "E84": ("X1", "suv", None),
    "E83": ("X3", "suv", None),
    "G01": ("X3", "suv", None),
    "E53": ("X5", "suv", None),
    "E70": ("X5", "suv", None),
    "G05": ("X5", "suv", None),
    "E71": ("X6", "suv", None),
    "Z1": ("Z1 roadster", "coupe", None),
    "E36/7": ("Z3 roadster", "coupe", None),
    "E85": ("Z4 roadster", "coupe", None),
    "E86": ("Z4 coupé", "coupe", None),
    "E89": ("Z4 roadster", "coupe", None),
    "E52": ("Z8 roadster", "coupe", None),
    "Annan": ("Annan bil", "sedan", None),
}

# Ungefärliga produktionsår per chassi (för förslag och för att skilja generationer åt)
YEARS = {
    "E21": (1975, 1983), "E30": (1982, 1994), "E30T": (1987, 1994), "E30C": (1985, 1993),
    "E36": (1990, 1998), "E36/2": (1992, 1999), "E36/2C": (1993, 1999), "E36/3": (1995, 1999), "E36/5": (1994, 2000),
    "E46": (1998, 2005), "E46/2": (1999, 2006), "E46/2C": (2000, 2006), "E46/3": (1999, 2005), "E46/5": (2001, 2004),
    "E90": (2005, 2012), "E91": (2005, 2012), "E92": (2006, 2013), "E93": (2007, 2013),
    "F30": (2012, 2019), "F31": (2012, 2019), "F34": (2013, 2020), "F80": (2014, 2018), "G20": (2019, None), "G21": (2019, None),
    "E12": (1972, 1981), "E28": (1981, 1988), "E34": (1988, 1996), "E34T": (1991, 1996), "E39": (1995, 2003),
    "E39T": (1997, 2004), "E60": (2003, 2010), "E61": (2004, 2010), "F10": (2010, 2017), "F11": (2010, 2017),
    "F07": (2009, 2017), "G30": (2017, 2023), "G31": (2017, 2024),
    "E23": (1977, 1986), "E32": (1986, 1994), "E38": (1994, 2001), "E65": (2001, 2008), "E66": (2001, 2008),
    "F01": (2008, 2015), "F02": (2008, 2015), "G11": (2015, 2022),
    "E24": (1976, 1989), "E63": (2003, 2010), "E64": (2004, 2010), "F06": (2012, 2018), "F12": (2011, 2018), "F13": (2011, 2018),
    "E31": (1989, 1999), "E81": (2007, 2011), "E87": (2004, 2011), "E82": (2007, 2013), "E88": (2008, 2013),
    "F20": (2011, 2019), "F21": (2012, 2019), "F22": (2014, 2021), "F23": (2015, 2021), "F32": (2013, 2020),
    "F33": (2014, 2020), "F36": (2014, 2020), "F82": (2014, 2020),
    "E84": (2009, 2015), "E83": (2003, 2010), "F25": (2010, 2017), "G01": (2017, None), "F26": (2014, 2018),
    "E53": (1999, 2006), "E70": (2006, 2013), "F15": (2013, 2018), "G05": (2018, None), "E71": (2008, 2014), "F16": (2014, 2019),
    "Z1": (1989, 1991), "E36/7": (1995, 2002), "E85": (2002, 2008), "E86": (2006, 2008), "E89": (2009, 2016), "E52": (2000, 2003),
}


SERIES_ORDER = ["1", "2", "3", "4", "5", "6", "7", "8", "X1", "X3", "X4", "X5", "X6", "Z1", "Z3", "Z4", "Z8", "M3", "M4"]


def series_of(code: str) -> str:
    """'3', '5', 'X5', 'Z4' … utifrån beskrivningen."""
    desc = CHASSIS.get(code, ("",))[0]
    m = __import__("re").match(r"(\d)-serie|^(X\d|Z\d|M\d)", desc)
    return (m.group(1) or m.group(2)) if m else ""

BODIES = {"sedan": "Sedan", "touring": "Touring/kombi", "hatch": "Halvkombi",
          "coupe": "Coupé/cab", "suv": "SUV"}

PROFILES = {"f-cas4": "F-serien (CAS4)", "f-fem": "F-serien (FEM)", None: "Endast loggbok"}

# Vanliga BMW-färgkoder med ungefärlig kulörton för bilden.
_CURATED_PAINTS = {   # vanliga koder med svenska/tyska namn (går före listan i paints.json)
    "300": ("Alpinweiss III", "#f4f4f2"),
    "A96": ("Mineralweiss metallic", "#e8e8e4"),
    "668": ("Schwarz II (Jet Black)", "#121212"),
    "475": ("Black Sapphire metallic", "#1b1d22"),
    "416": ("Carbonschwarz metallic", "#1c2230"),
    "A83": ("Glaciersilber metallic", "#b9bcc0"),
    "A72": ("Kaschmirsilber metallic", "#c2b8a3"),
    "B39": ("Mineralgrau metallic", "#5f6467"),
    "A52": ("Spacegrau metallic", "#55585c"),
    "A90": ("Sophistograu metallic", "#3f4246"),
    "A75": ("Melbourne Rot metallic", "#7c1520"),
    "A89": ("Imperialblau metallic", "#1f3a68"),
    "A76": ("Deep Sea Blue metallic", "#1e2a44"),
    "B45": ("Estorilblau II metallic", "#2d5aa0"),
    "C10": ("Mediterranblau metallic", "#25467a"),
}


def _load_paints() -> dict:
    """Alla BMW-färgkoder (ca 650 st, 1960-tal och framåt) från paints.json, plus de kurerade ovan.
    Källa för listan: bimmertips.com/bmw-oem-paint-code-list (kod, namn, färgprov)."""
    import re as _r
    path = Path(__file__).with_name("paints.json")
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    out = {}
    for code, (name, hexv) in data.items():
        name = _r.sub(r"\bMetalli\b", "Metallic", name).replace("Schwartz", "Schwarz")
        out[code] = (name, hexv or "#8a8f96")
    for code, (name, hexv) in _CURATED_PAINTS.items():
        out[code] = (name, (data.get(code) or [None, None])[1] or hexv)
    return out


PAINTS = _load_paints()

YEAR_CODES = "ABCDEFGHJKLMNPRSTVWXY123456789"  # 1980/2010 ... 2009/2039
TRANSLIT = {**{str(i): i for i in range(10)},
            **dict(zip("ABCDEFGH", range(1, 9))), **dict(zip("JKLMN", range(1, 6))),
            "P": 7, "R": 9, **dict(zip("STUVWXYZ", range(2, 10)))}
WEIGHTS = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2]


def _model_year(c: str) -> int | None:
    if c not in YEAR_CODES:
        return None
    base = 1980 + YEAR_CODES.index(c)
    this_year = date.today().year + 1
    while base + 30 <= this_year:
        base += 30
    return base


def check_digit_ok(vin: str) -> bool:
    try:
        total = sum(TRANSLIT[ch] * w for ch, w in zip(vin, WEIGHTS))
    except KeyError:
        return False
    r = total % 11
    return vin[8] == ("X" if r == 10 else str(r))


class TypeKeys:
    """Inlärda typnycklar (VIN pos 4-7) -> chassi/modell."""

    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def get(self, key: str) -> dict | None:
        return self.data.get(key)

    def learn(self, key: str, chassis: str | None = None, model: str | None = None, **extra) -> None:
        """Kommer ihåg vad en typnyckel betyder. Befintliga uppgifter kompletteras, nya värden vinner."""
        if not key:
            return
        new = {"chassis": chassis if chassis != "Annan" else None, "model": model, **extra}
        new = {k: v for k, v in new.items() if v not in (None, "")}
        if not new:
            return
        self.data[key] = {**self.data.get(key, {}), **new}
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")


def decode(vin: str, typekeys: TypeKeys | None = None) -> dict:
    vin = (vin or "").strip().upper().replace(" ", "")
    res: dict = {"vin": vin, "valid": False, "warnings": []}
    if len(vin) == 7:
        res["warnings"].append("Bara kort-VIN (7 tecken). Ange hela VIN för avkodning.")
        res["serial"] = vin
        return res
    if len(vin) != 17 or any(c in "IOQ" for c in vin):
        res["warnings"].append("Ett VIN har 17 tecken och saknar I, O och Q.")
        return res
    res["valid"] = True
    res["wmi"] = vin[:3]
    res["manufacturer"] = WMI.get(vin[:3], "Okänd tillverkare")
    res["type_key"] = vin[3:7]
    res["year"] = _model_year(vin[9])
    if vin[9] == "0":
        res["warnings"].append("Årsmodell kodas inte i europeiska BMW-VIN (pos 10 = 0) – ange den själv.")
    res["serial"] = vin[-7:]
    if not check_digit_ok(vin):
        res["warnings"].append("Kontrollsiffran (pos 9) stämmer inte. Kontrollera att VIN är rätt inskrivet.")
    if res["wmi"] not in WMI:
        res["warnings"].append("Inte ett känt BMW/MINI-VIN – loggboken fungerar ändå.")
    known = typekeys.get(res["type_key"]) if typekeys else None
    if known:
        res.update({k: v for k, v in known.items() if valid(k, v)})
        res["source"] = "inlärd typnyckel"
    if res.get("chassis") in CHASSIS:
        desc, body, profile = CHASSIS[res["chassis"]]
        res.update({"chassis_desc": desc, "profile": profile})
        res.setdefault("body", body)
    return res


LEARN_KEYS = ("fuel", "power_hp", "gearbox", "body")


def learn_from_registry(typekeys: "TypeKeys", vin: str | None, chassis: str | None, info: dict) -> None:
    """Lär typnyckeln (VIN pos 4-7) det registret säger om modellen, så att nästa avkodning blir rikare."""
    d = decode(vin or "")
    if not d.get("valid"):
        return
    extra = {k: info.get(k) for k in ("fuel", "gearbox", "drive") if valid(k, info.get(k))}
    extra.update(power_hp=info.get("power_hp"), body=body_from_text(info.get("body_type")))
    typekeys.learn(d["type_key"], chassis, info.get("model_name") or info.get("model"), **extra)


import re as _re

# Rimlighetskontroll av värden (samma som VALID i ui/paste_parser.js)
VALID = {
    "fuel": _re.compile(r"^(bensin|diesel|el|elektrisk|hybrid|laddhybrid|plug-in|etanol|e85|biogas|fordonsgas|gas|vätgas|cng|lng|biodiesel|hvo)(?![a-zåäö])", _re.I),
    "gearbox": _re.compile(r"^(automat|automatisk|manuell|manuel|steptronic|dsg|cvt|variomatic|sekventiell)", _re.I),
    "color": _re.compile(r"^(svart|vit|grå|silver|blå|röd|grön|brun|beige|gul|orange|lila|violett|guld|turkos|rosa|bronze|brons|mörk|ljus|metallic|pärl)", _re.I),
    "drive": _re.compile(r"^(4wd|awd|xdrive|fyrhjul|allhjul|bakhjul|framhjul|rwd|fwd|2wd)", _re.I),
}


def valid(field: str, value) -> bool:
    return value not in (None, "") and (field not in VALID or bool(VALID[field].match(str(value).strip())))


BODY_WORDS = [("touring", ("herrgårdsvagn", "kombi", "touring", "stationsvagn")), ("hatch", ("halvkombi", "hatchback")),
              ("coupe", ("kupé", "coupé", "coupe", "cabriolet", "cab")), ("suv", ("suv", "terräng", "crossover")),
              ("sedan", ("sedan",))]


def body_from_text(text: str | None) -> str | None:
    t = (text or "").lower()
    for body, words in BODY_WORDS:
        if any(w in t for w in words):
            return body
    return None


def car_updates_from_registry(car: dict, info: dict) -> dict:
    """Fält i "Min bil" som saknas men finns i registeruppgifterna. Befintliga värden skrivs aldrig över
    (undantag: modell som bara är chassits standardtext, t.ex. "5-serie Touring")."""
    upd = {}
    if not car.get("vin") and info.get("vin"):
        upd["vin"] = info["vin"]
    if not car.get("regnr") and info.get("regnr"):
        upd["regnr"] = info["regnr"]
    model = info.get("model_name") or info.get("model")
    default_model = CHASSIS.get(car.get("chassis") or "", ("",))[0]
    if model and (not car.get("model") or car.get("model") == default_model):
        upd["model"] = model
    year = info.get("model_year") or info.get("vehicle_year")
    if not car.get("year") and year:
        upd["year"] = int(year)
    color = info.get("color") if valid("color", info.get("color")) else None
    if car.get("paint_name") and not car.get("paint_code") and not valid("color", car["paint_name"]):
        car = {**car, "paint_name": None}
        upd["paint_name"] = color
    if not car.get("paint_code"):
        code = str(info.get("paint_code") or "").upper().lstrip("0") or None
        if code and code in PAINTS:
            upd.update(paint_code=code, paint_name=PAINTS[code][0], paint_hex=PAINTS[code][1])
        elif code:
            upd.update(paint_code=code, paint_name=car.get("paint_name") or color)
        elif not car.get("paint_name") and color:
            upd["paint_name"] = color
    body = body_from_text(info.get("body_type"))
    if body and not car.get("chassis") and car.get("body") in (None, "", "sedan"):
        upd["body"] = body
    return upd


def lists() -> dict:
    """Allt som gränssnittet behöver för rullistor."""
    return {
        "chassis": sorted(
            [{"code": k, "show": __import__("re").sub(r"(?<=\d)[TC]$", "", k), "desc": v[0], "body": v[1], "profile": v[2],
              "series": series_of(k), "years": list(YEARS.get(k, (None, None)))} for k, v in CHASSIS.items()],
            key=lambda c: (c["code"] == "Annan", SERIES_ORDER.index(c["series"]) if c["series"] in SERIES_ORDER else 99,
                           c["years"][0] or 0)),
        "bodies": BODIES,
        "profiles": [{"id": k, "name": v} for k, v in PROFILES.items()],
        "paints": [{"code": k, "name": v[0], "hex": v[1]} for k, v in PAINTS.items()],
    }
