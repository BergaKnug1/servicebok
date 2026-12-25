"""Bilkommunikation via EDIABAS-bryggan, styrd av plattformsprofiler (profiles/*.json)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Ungefärlig översättning av tyska CBS-/servicetexter till svenska
DE_SV = {
    "motoröl": "Motorolja", "motoroel": "Motorolja", "mikrofilter": "Mikrofilter",
    "bremsflüssigkeit": "Bromsvätska", "bremsfluessigkeit": "Bromsvätska",
    "bremsbelag vorn": "Bromsar fram", "bremsbelag vorne": "Bromsar fram",
    "bremsbelag hinten": "Bromsar bak", "fahrzeug-check": "Fordonskontroll",
    "fahrzeugcheck": "Fordonskontroll", "zündkerzen": "Tändstift", "luftfilter": "Luftfilter",
    "kraftstofffilter": "Bränslefilter", "hu": "Besiktning", "au": "Avgaskontroll",
}

DEMO_WRITE = {"sgbd": "cas4_2", "job": "STEUERN_SERVICEHISTORIE", "args": "{date_dmy};{km};{types}"}


def translate(text: str) -> str:
    return DE_SV.get((text or "").strip().lower(), text)


def parse_fa(fa: str) -> dict:
    """Fordonsorder, t.ex. 'F011#0313%0475&LCSW$1CA$2VB' -> chassi, prod.datum, färg, tillval."""
    out: dict = {"raw": fa}
    m = re.match(r"([A-Z])0?(\d{2,3})", fa or "")
    if m:
        out["chassis"] = f"{m.group(1)}{int(m.group(2)):02d}"
    m = re.search(r"#(\d{2})(\d{2})", fa or "")
    if m:
        out["production"] = f"20{m.group(2)}-{m.group(1)}"
    m = re.search(r"%0?([0-9A-Z]{3})", fa or "")
    if m:
        out["paint_code"] = m.group(1)
    m = re.search(r"&([0-9A-Z]{4})", fa or "")
    if m:
        out["upholstery"] = m.group(1)
    out["options"] = re.findall(r"\$([0-9A-Z]{3})", fa or "")
    return out


def _pick(row: dict, names: list[str]):
    for n in names:
        if row.get(n) not in (None, ""):
            return row[n]
    return None


class CarLink:
    def __init__(self, config: dict):
        self.config = config
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.mock = False
        self.last_error = None

    # ---------------------------------------------------------------- brygga
    def connect(self, mock: bool = False) -> dict:
        self.close()
        script = str(ROOT / "ediabas_bridge.py")
        if mock:
            cmd = [sys.executable, script, "--mock"]
        else:
            py32 = self.config.get("python32")
            if not py32 or not Path(py32).exists():
                return {"ok": False, "error": "32-bitars Python saknas. Ange sökvägen i Inställningar "
                                              "(config.json → python32)."}
            cmd = [py32, script, "--ediabas", self.config.get("ediabas_dir", r"C:\EDIABAS")]
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                     creationflags=flags, cwd=str(ROOT))
        hello = json.loads(self.proc.stdout.readline() or '{"ok":false,"error":"Bryggan startade inte"}')
        if not hello.get("ok"):
            err = self.proc.stderr.read() if self.proc.poll() is not None else ""
            self.close()
            return {"ok": False, "error": hello.get("error", "") + (" " + err if err else "")}
        self.mock = bool(hello.get("mock"))
        if not self.mock:
            r = self._call({"cmd": "init"})
            if not r.get("ok"):
                self.close()
                return r
        return {"ok": True, "mock": self.mock}

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self._call({"cmd": "end"})
            except Exception:
                pass
            self.proc.kill()
        self.proc = None

    @property
    def connected(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _call(self, req: dict) -> dict:
        if not self.connected:
            return {"ok": False, "error": "Inte ansluten"}
        with self.lock:
            self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
        return json.loads(line) if line else {"ok": False, "error": "Bryggan svarar inte"}

    def job(self, sgbd: str, job: str, args: str = "", allow_write: bool = False) -> dict:
        return self._call({"cmd": "job", "sgbd": sgbd, "job": job, "args": args,
                           "allow_write": allow_write})

    def list_sgbd(self, patterns: list[str]) -> dict:
        return self._call({"cmd": "list_sgbd", "patterns": patterns})

    # ------------------------------------------------------------ profiler
    @staticmethod
    def load_profile(name: str | None) -> dict | None:
        if not name:
            return None
        p = ROOT / "profiles" / f"{name}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def _try(self, spec: dict) -> tuple[list[dict] | None, str]:
        """Prova alla kombinationer av SGBD/jobb i specen, returnera första lyckade."""
        errors = []
        for sgbd in spec.get("sgbd", []):
            for job in spec.get("job", []):
                r = self.job(sgbd, job, spec.get("args", ""))
                if not r.get("ok"):
                    errors.append(f"{sgbd}/{job}: {r.get('error')}")
                    continue
                sets = r["sets"][1:]
                status = " ".join(str(s.get("JOB_STATUS", "")) for s in sets)
                if sets and "ERROR" not in status.upper():
                    return sets, f"{sgbd}/{job}"
                errors.append(f"{sgbd}/{job}: {status or 'tomt svar'}")
        return None, "; ".join(errors[-3:])

    def read_all(self, profile_name: str) -> dict:
        prof = self.load_profile(profile_name)
        if not prof:
            return {"ok": False, "error": f"Profil '{profile_name}' saknas"}
        rd = prof["read"]
        out: dict = {"ok": True, "profile": profile_name, "verified": prof.get("verified", False),
                     "read_at": date.today().isoformat(), "sources": {}, "errors": {}}

        def single(key):
            sets, src = self._try(rd[key])
            if sets:
                out["sources"][key] = src
                for s in sets:
                    v = _pick(s, rd[key]["field"])
                    if v:
                        return v
            out["errors"][key] = src
            return None

        out["vin"] = single("vin")
        km = single("mileage")
        out["mileage"] = int(re.sub(r"\D", "", km)) if km and re.sub(r"\D", "", km) else None
        fa = single("fa")
        out["fa"] = parse_fa(fa) if fa else None

        sets, src = self._try(rd["cbs"])
        f = rd["cbs"]["fields"]
        out["cbs"] = []
        if sets:
            out["sources"]["cbs"] = src
            for s in sets:
                t = _pick(s, f["type"])
                if t:
                    pct = _pick(s, f["percent"])
                    out["cbs"].append({"type": translate(t), "percent": int(float(pct)) if pct else None,
                                       "km": _pick(s, f["km"]), "date": _pick(s, f["date"])})
        else:
            out["errors"]["cbs"] = src

        sets, src = self._try(rd["history"])
        f = rd["history"]["fields"]
        out["history"] = []
        if sets:
            out["sources"]["history"] = src
            for s in sets:
                d = _pick(s, f["date"])
                if d:
                    out["history"].append({
                        "date": _iso_date(d), "km": int(re.sub(r"\D", "", _pick(s, f["km"]) or "0") or 0),
                        "types": [translate(x) for x in re.split(r"[;,/]\s*", _pick(s, f["type"]) or "") if x],
                        "raw": s})
        else:
            out["errors"]["history"] = src
        return out

    def write_spec(self, profile_name: str) -> dict | None:
        if self.mock:
            return DEMO_WRITE
        prof = self.load_profile(profile_name) or {}
        if not prof.get("verified"):
            return None
        return (prof.get("write") or {}).get("history_add")

    def write_preview(self, profile_name: str, entry: dict) -> dict:
        spec = self.write_spec(profile_name)
        if not spec:
            return {"ok": False, "error": "Skrivning är inte aktiverad för den här profilen ännu. "
                                          "Hitta rätt skrivjobb under Utforska, lägg in det i profilen "
                                          "och sätt verified=true."}
        y, m, d = entry["date"][:10].split("-")
        args = spec["args"].format(date_dmy=f"{d}.{m}.{y}", date_iso=entry["date"][:10],
                                   km=entry.get("km") or 0, types=",".join(entry.get("types") or []))
        return {"ok": True, "sgbd": spec["sgbd"], "job": spec["job"], "args": args, "mock": self.mock}

    def write_entry(self, profile_name: str, entry: dict) -> dict:
        pv = self.write_preview(profile_name, entry)
        if not pv.get("ok"):
            return pv
        r = self.job(pv["sgbd"], pv["job"], pv["args"], allow_write=True)
        if not r.get("ok"):
            return r
        status = " ".join(str(s.get("JOB_STATUS", "")) for s in r["sets"][1:])
        if "OKAY" not in status.upper():
            return {"ok": False, "error": f"Styrenheten svarade: {status}"}
        return {"ok": True, "status": status}


def _iso_date(s: str) -> str:
    s = s.strip()
    m = re.match(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", s)
    if m:
        d, mo, y = m.groups()
        y = ("20" + y) if len(y) == 2 else y
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    return s[:10]
