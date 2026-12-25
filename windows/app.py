"""Servicebok – starta med:  python app.py"""
from __future__ import annotations

import base64
import functools
import io
import json
import os
import re
import threading
import traceback
from datetime import datetime
from pathlib import Path

import webview

import car_photos
import ui_files
import vehicle_data
import vin as vinmod
from bmw_service import CarLink
from drive_sync import DriveSync
from logbook import CAR_STATUS, JOB_STATUS, PURCHASE_PRIORITY, PURCHASE_STATUS, SERVICE_TYPES, Logbook

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SERVICEBOK_DATA") or ROOT / "data")
CONFIG_PATH = ROOT / "config.json"
DEFAULT_CONFIG = {"ediabas_dir": r"C:\EDIABAS", "python32": "", "google_client_id": "",
                  "google_client_secret": "", "google_web_client_id": "",
                  "biluppgifter_api_key": ""}
API_LOCK = threading.RLock()   # pywebview anropar från flera trådar – en sak i taget mot databasen


def safe(fn, locked=True):
    """Fel skickas till gränssnittet som {"ok": False, "error": "..."} i stället för att krascha."""
    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            if locked:
                with API_LOCK:
                    return fn(*a, **kw)
            return fn(*a, **kw)
        except Exception as e:
            traceback.print_exc()
            return {"ok": False, "error": str(e)}
    return wrap


def safe_nolock(fn):
    return safe(fn, locked=False)


def _hist_key(h: dict) -> tuple:
    return (str(h.get("date", ""))[:10], int(h.get("km") or 0))


class Api:
    def __init__(self):
        self._lb = Logbook(DATA)
        self._cfg = {**DEFAULT_CONFIG, **(json.loads(CONFIG_PATH.read_text("utf-8")) if CONFIG_PATH.exists() else {})}
        self._link = CarLink(self._cfg)
        self._tk = vinmod.TypeKeys(DATA / "typkoder.json")
        self._window = None
        self._drive = self._make_drive()
        self._last_sync = None

    def _make_drive(self):
        return DriveSync(DATA, self._cfg.get("google_client_id"), self._cfg.get("google_client_secret"))

    # ---------------------------------------------------------------- start
    @safe
    def init(self):
        return {"platform": "desktop", "lists": vinmod.lists(), "service_types": SERVICE_TYPES,
                "statuses": CAR_STATUS, "config": self._cfg, "data_dir": str(DATA),
                "purchase_priority": PURCHASE_PRIORITY, "purchase_status": PURCHASE_STATUS, "job_status": JOB_STATUS}

    @safe
    def save_config(self, cfg):
        self._cfg.update({k: (cfg.get(k) or "").strip() for k in DEFAULT_CONFIG if k in cfg})
        CONFIG_PATH.write_text(json.dumps(self._cfg, indent=2), "utf-8")
        self._link.config = self._cfg
        self._drive = self._make_drive()
        return self._cfg

    # ---------------------------------------------------------- google drive
    @safe
    def drive_status(self):
        return {"configured": self._drive.configured, "connected": self._drive.connected,
                "last_sync": self._last_sync}

    @safe_nolock
    def drive_connect(self):
        self._drive.connect()
        return self.drive_sync()

    @safe
    def drive_disconnect(self):
        self._drive.disconnect()
        return {"ok": True}

    @safe
    def drive_sync(self):
        if not self._drive.connected:
            return {"ok": False, "error": "Inte inloggad på Google Drive"}
        stats = self._drive.sync(self._lb)
        self._last_sync = datetime.now().strftime("%Y-%m-%d %H:%M")
        return {"ok": True, "stats": stats, "last_sync": self._last_sync}

    @safe
    def import_backup(self):
        dlg = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        r = self._window.create_file_dialog(dlg, file_types=("Servicebok-backup (*.zip)",))
        if not r:
            return {"stats": None}
        return {"stats": self._lb.import_zip(r if isinstance(r, str) else r[0])}

    # ---------------------------------------------------------------- bilar
    @safe
    def list_cars(self):
        return self._lb.list_cars()

    @safe
    def save_car(self, car):
        saved = self._lb.save_car(car)
        d = vinmod.decode(saved.get("vin") or "")
        if d.get("valid") and saved.get("chassis"):
            self._tk.learn(d["type_key"], saved["chassis"], saved.get("model"))
        return saved

    @safe
    def set_specs(self, car_id, specs):
        return self._lb.set_specs(car_id, specs)

    @safe
    def delete_car(self, car_id):
        self._lb.delete_car(car_id)
        return {"ok": True}

    @safe
    def decode_vin(self, vin):
        return vinmod.decode(vin, self._tk)

    @safe
    def set_car_photo(self, car_id, filename, b64):
        return self._lb.set_car_photo(car_id, filename, base64.b64decode(b64) if b64 else None)

    @safe
    def find_car_photos(self, car_id):
        car = self._lb.get_car(car_id)
        desc = vinmod.CHASSIS.get(car.get("chassis") or "", ("",))[0]
        res = car_photos.find_for_car(car, desc)
        if not res:
            raise RuntimeError("Hittade inga bilder. Välj chassi eller fyll i modell under Bilinställningar.")
        return {"photos": res}

    @safe
    def choose_car_photo(self, car_id, photo):
        data = car_photos.download(photo["thumb"])
        credit = f"Foto: {photo['artist']}, {photo['license']} – Wikimedia Commons"
        return self._lb.set_car_photo(car_id, "commons.jpg", data, credit)

    # ------------------------------------------------------- registeruppgifter
    @safe
    def fetch_vehicle_data(self, car_id):
        car = self._lb.get_car(car_id)
        if not car.get("regnr"):
            raise RuntimeError("Fyll i registreringsnummer under Bil först.")
        info = vehicle_data.fetch(car["regnr"], self._cfg.get("biluppgifter_api_key"))
        if info.get("vin") and car.get("vin") and info["vin"][-7:] != car["vin"][-7:]:
            info["warning"] = f"VIN i registret ({info['vin']}) skiljer sig från bilens sparade VIN ({car['vin']})."
        return self._save_registry(car_id, info)

    def _save_registry(self, car_id, info):
        car = self._lb.set_vehicle_info(car_id, info)
        vinmod.learn_from_registry(self._tk, car.get("vin"), car.get("chassis"), info)
        return car

    @safe
    def set_vehicle_info(self, car_id, info):
        """Sparar inklistrade registeruppgifter (tolkade i gränssnittet)."""
        return self._save_registry(car_id, info)

    @safe
    def import_inspections(self, car_id):
        car = self._lb.get_car(car_id)
        have = {e["date"] for e in self._lb.list_entries(car_id) if "Besiktning" in e["types"]}
        n = 0
        for i in vehicle_data.inspection_entries(car.get("vehicle_info") or {}):
            if i["date"] in have:
                continue
            self._lb.save_entry({"car_id": car_id, "date": i["date"], "km": i.get("km"), "types": ["Besiktning"],
                                 "performed_by": i.get("station") or "Besiktning (från fordonsregistret)",
                                 "notes": i.get("text") or "",
                                 "car_status": "ej_aktuellt", "source": "register"})
            n += 1
        return {"imported": n}

    # ---------------------------------------------------------- inköpslista
    @safe
    def list_purchases(self, car_id=None, include_done=False):
        return {"items": self._lb.list_purchases(car_id, bool(include_done)), "suppliers": self._lb.suppliers()}

    @safe
    def save_purchase(self, p):
        return self._lb.save_purchase(p)

    @safe
    def set_purchase_status(self, pid, status):
        return self._lb.set_purchase_status(pid, status)

    @safe
    def delete_purchase(self, pid):
        self._lb.delete_purchase(pid)
        return {"ok": True}

    # ------------------------------------------------------- planerade jobb
    @safe
    def list_jobs(self, car_id=None, include_done=False):
        return self._lb.list_jobs(car_id, bool(include_done))

    @safe
    def save_job(self, j):
        return self._lb.save_job(j)

    @safe
    def complete_job(self, jid, entry_uid=None):
        return self._lb.complete_job(jid, entry_uid)

    @safe
    def delete_job(self, jid):
        self._lb.delete_job(jid)
        return {"ok": True}

    # ---------------------------------------------------------------- poster
    @safe
    def list_entries(self, car_id):
        return self._lb.list_entries(car_id)

    @safe
    def get_entry(self, entry_id):
        return self._lb.get_entry(entry_id)

    @safe
    def save_entry(self, entry):
        return self._lb.save_entry(entry)

    @safe
    def delete_entry(self, entry_id):
        self._lb.delete_entry(entry_id)
        return {"ok": True}

    @safe
    def add_attachment(self, entry_id, filename, b64):
        return self._lb.add_attachment(entry_id, filename, base64.b64decode(b64))

    @safe
    def delete_attachment(self, att_id):
        (DATA / "thumbs" / f"{att_id}.jpg").unlink(missing_ok=True)
        self._lb.delete_attachment(att_id)
        return {"ok": True}

    @safe
    def open_attachment(self, att_id):
        p = self._lb.attachment_path(att_id)
        if p and p.exists():
            os.startfile(p)
        return {"ok": True}

    @safe
    def attachment_url(self, att_id):
        p = self._lb.attachment_path(att_id)
        return self._lb.data_url(str(p.relative_to(DATA))) if p else None

    def thumb(self, att_id):
        """Liten JPEG-miniatyr (cachas i data/thumbs)."""
        try:
            cache = DATA / "thumbs" / f"{att_id}.jpg"
            if not cache.exists():
                from PIL import Image, ImageOps
                p = self._lb.attachment_path(att_id)
                if not p or not p.exists():
                    return None
                cache.parent.mkdir(exist_ok=True)
                with Image.open(p) as im:
                    im = ImageOps.exif_transpose(im).convert("RGB")
                    im.thumbnail((260, 260))
                    im.save(cache, "JPEG", quality=80)
            return "data:image/jpeg;base64," + base64.b64encode(cache.read_bytes()).decode()
        except Exception:
            return self.attachment_url(att_id)

    @safe
    def latest_snapshot(self, car_id):
        s = self._lb.list_snapshots(car_id, 1)
        return {**s[0]["data"], "taken_at": s[0]["taken_at"]} if s else None

    # ---------------------------------------------------------------- bilen
    @safe
    def car_status(self):
        return {"connected": self._link.connected, "mock": self._link.mock}

    @safe
    def car_connect(self, mock=False):
        return self._link.connect(mock=bool(mock))

    @safe
    def car_disconnect(self):
        self._link.close()
        return {"ok": True}

    def _profile(self, car):
        if not car.get("profile"):
            raise RuntimeError("Bilen har ingen bilkommunikation vald (Bilinställningar → Bilkommunikation). "
                               "Den här bilen kan bara använda loggboken.")
        return car["profile"]

    def _read_and_snapshot(self, car):
        if not self._link.connected:
            raise RuntimeError("Inte ansluten till bilen")
        data = self._link.read_all(self._profile(car))
        if not data.get("ok"):
            raise RuntimeError(data.get("error"))
        data["mock"] = self._link.mock
        self._lb.add_snapshot(car["id"], data)
        return data

    @safe
    def car_read(self, car_id):
        car = self._lb.get_car(car_id)
        data = self._read_and_snapshot(car)
        notes, upd = [], {}
        if data.get("vin"):
            if not car.get("vin"):
                upd["vin"] = data["vin"]
            elif car["vin"][-7:] != data["vin"][-7:]:
                notes.append(f"OBS: VIN i bilen ({data['vin']}) skiljer sig från det sparade ({car['vin']}). "
                             "Är rätt bil vald? Annars kan du använda bilens VIN med knappen nedan.")
            reg_vin = (car.get("vehicle_info") or {}).get("vin")
            if reg_vin and reg_vin[-7:] != data["vin"][-7:]:
                notes.append(f"OBS: VIN i bilen ({data['vin']}) skiljer sig från registrets ({reg_vin}). "
                             "Kontrollera att registeruppgifterna gäller rätt registreringsnummer.")
        fa = data.get("fa") or {}
        if fa.get("chassis") and not car.get("chassis"):
            upd["chassis"] = fa["chassis"]
        if fa.get("paint_code") and not car.get("paint_code"):
            p = vinmod.PAINTS.get(fa["paint_code"])
            upd.update({"paint_code": fa["paint_code"], "paint_name": p[0] if p else None})
            if p:
                upd["paint_hex"] = p[1]
        if upd:
            self._lb.save_car({**car, **upd})
            sv = {"vin": "VIN", "chassis": "chassi", "paint_code": "färg", "paint_name": None, "paint_hex": None}
            notes.append("Bilinformation uppdaterad från bilen: " + ", ".join(v for k in upd if (v := sv.get(k, k))))
        vin_ = data.get("vin") or car.get("vin")
        d = vinmod.decode(vin_ or "")
        if d.get("valid") and fa.get("chassis"):
            self._tk.learn(d["type_key"], fa["chassis"], car.get("model"))
        self._lb.update_mileage(car_id, data.get("mileage"))
        saved = self._lb.get_car(car_id)
        vin_check = {"car": data.get("vin"), "saved": saved.get("vin"),
                     "registry": (saved.get("vehicle_info") or {}).get("vin")}
        return {"data": data, "compare": self._lb.compare_with_car(car_id, data["history"]), "notes": notes,
                "vin_check": vin_check}

    @safe
    def set_car_vin(self, car_id, vin):
        car = self._lb.get_car(car_id)
        return self._lb.save_car({**car, "vin": vin})

    @safe
    def car_write_preview(self, car_id, entry_id):
        car = self._lb.get_car(car_id)
        return self._link.write_preview(self._profile(car), self._lb.get_entry(entry_id))

    @safe
    def car_write(self, car_id, entry_id):
        car = self._lb.get_car(car_id)
        entry = self._lb.get_entry(entry_id)
        self._read_and_snapshot(car)                      # backup innan skrivning
        r = self._link.write_entry(self._profile(car), entry)
        if not r.get("ok"):
            raise RuntimeError(r.get("error"))
        after = self._read_and_snapshot(car)              # kontroll efter skrivning
        verified = _hist_key(entry) in {_hist_key(h) for h in after["history"]}
        if verified:
            self._lb.set_entry_status(entry_id, "skriven")
        return {"ok": True, "verified": verified}

    @safe
    def import_from_car(self, car_id, hist):
        return self._lb.save_entry({"car_id": car_id, "date": hist["date"], "km": hist.get("km"),
                                    "types": hist.get("types") or [], "performed_by": "Från bilens historik",
                                    "car_status": "importerad", "source": "bil",
                                    "notes": "Importerad från bilens servicehistorik"})

    # ------------------------------------------------------------- utforska
    @safe
    def explore_sgbd(self, patterns):
        return self._link.list_sgbd(patterns)

    @safe
    def explore_jobs(self, sgbd):
        from ediabas_bridge import is_read_job
        r = self._link.job(sgbd, "_JOBS")
        if not r.get("ok"):
            raise RuntimeError(r.get("error"))
        names = sorted({s["JOBNAME"] for s in r["sets"][1:] if s.get("JOBNAME")})
        return {"jobs": [{"name": n, "read": is_read_job(n)} for n in names]}

    @safe
    def explore_run(self, sgbd, job, args=""):
        r = self._link.job(sgbd, job, args or "")
        if not r.get("ok"):
            raise RuntimeError(r.get("error"))
        lines = []
        for i, s in enumerate(r["sets"]):
            lines.append(f"--- set {i}{' (system)' if i == 0 else ''}")
            lines += [f"{k} = {v}" for k, v in s.items()]
        return {"text": "\n".join(lines)}

    @safe
    def save_research(self, title, text):
        d = ROOT / "research"
        d.mkdir(exist_ok=True)
        name = re.sub(r"[^\w.-]+", "_", title).strip("_") or "resultat"
        p = d / f"{datetime.now():%Y%m%d_%H%M%S}_{name}.txt"
        p.write_text(f"{title}\n\n{text}", "utf-8")
        return {"path": str(p)}

    # --------------------------------------------------------- backup/export
    def _save_dialog(self, filename, types):
        dlg = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        r = self._window.create_file_dialog(dlg, save_filename=filename, file_types=types)
        if not r:
            return None
        return r if isinstance(r, str) else r[0]

    @safe
    def backup_zip(self):
        p = self._save_dialog(f"servicebok_backup_{datetime.now():%Y%m%d_%H%M}.zip", ("Zip (*.zip)",))
        if not p:
            return {"path": None}
        return {"path": str(self._lb.backup_zip(p))}

    @safe
    def export_pdf(self, car_id):
        car = self._lb.get_car(car_id)
        name = re.sub(r"[^\w-]+", "_", car.get("name") or "bil")
        p = self._save_dialog(f"Servicebok_{name}_{datetime.now():%Y%m%d}.pdf", ("PDF (*.pdf)",))
        if not p:
            return {"path": None}
        self._lb.export_pdf(car_id, p)
        os.startfile(p)
        return {"path": p}

    @safe
    def open_data_dir(self):
        os.startfile(DATA)
        return {"ok": True}


def main():
    api = Api()
    window = webview.create_window("Servicebok", str(ui_files.prepare() / "index.html"), js_api=api,
                                   width=1280, height=840, min_size=(980, 640))
    api._window = window
    window.events.closed += lambda: api._link.close()
    webview.start(debug=bool(os.environ.get("SERVICEBOK_DEBUG")))


if __name__ == "__main__":
    main()
