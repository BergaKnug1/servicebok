"""Lokal servicebok: SQLite + bilagor + ögonblicksbilder + backup/export + synk.

Datorns loggbok är huvudkällan. Bilens servicehistorik ses som en kopia
som kan skrivas över (t.ex. vid verkstadsbesök) och återställas härifrån.

Synk (Google Drive / backupfil): varje rad har uid, updated (UTC, ISO med ms och Z)
och deleted. Vid sammanslagning vinner den senast ändrade versionen av en rad.
Samma format och regler används i mobilappen (ui/webstore.js).
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cars (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    vin         TEXT,
    chassis     TEXT,
    model       TEXT,
    body        TEXT DEFAULT 'sedan',
    year        INTEGER,
    paint_code  TEXT,
    paint_name  TEXT,
    paint_hex   TEXT DEFAULT '#3a4a5c',
    profile     TEXT,
    photo       TEXT,
    mileage     INTEGER,
    created     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id       INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
    date         TEXT NOT NULL,
    km           INTEGER,
    types        TEXT NOT NULL DEFAULT '[]',
    performed_by TEXT,
    parts        TEXT,
    cost         REAL,
    notes        TEXT,
    car_status   TEXT NOT NULL DEFAULT 'ej_skriven',
    source       TEXT NOT NULL DEFAULT 'egen',
    created      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attachments (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id  INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    filename  TEXT NOT NULL,
    stored    TEXT NOT NULL,
    mime      TEXT,
    added     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id    INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
    taken_at  TEXT NOT NULL,
    data      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS purchases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT,
    car_id       INTEGER REFERENCES cars(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    part_no      TEXT,
    qty          REAL,
    supplier     TEXT,
    price        REAL,
    url          TEXT,
    priority     TEXT NOT NULL DEFAULT 'nasta_service',
    service_type TEXT,
    status       TEXT NOT NULL DEFAULT 'att_kopa',
    notes        TEXT,
    status_date  TEXT,
    created      TEXT NOT NULL,
    updated      TEXT,
    deleted      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jobs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT,
    car_id       INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
    title        TEXT NOT NULL,
    types        TEXT NOT NULL DEFAULT '[]',
    due_date     TEXT,
    due_km       INTEGER,
    notes        TEXT,
    status       TEXT NOT NULL DEFAULT 'planerad',
    done_date    TEXT,
    done_entry   TEXT,
    created      TEXT NOT NULL,
    updated      TEXT,
    deleted      INTEGER NOT NULL DEFAULT 0
);
"""

JOB_STATUS = {"planerad": "Planerad", "klar": "Klar"}

# Inköpslista: prioritet och status
PURCHASE_PRIORITY = {"akut": "Akut", "nasta_service": "Till nästa service", "kan_vanta": "Kan vänta"}
PURCHASE_STATUS = {"att_kopa": "Att köpa", "bestallt": "Beställd", "kopt": "Köpt"}

MIGRATIONS = {
    "cars": {"photo_credit": "TEXT", "photo_uid": "TEXT", "uid": "TEXT", "updated": "TEXT",
             "deleted": "INTEGER NOT NULL DEFAULT 0", "regnr": "TEXT", "next_inspection": "TEXT",
             "vehicle_info": "TEXT", "specs": "TEXT"},
    "entries": {"uid": "TEXT", "updated": "TEXT", "deleted": "INTEGER NOT NULL DEFAULT 0"},
    "attachments": {"uid": "TEXT", "updated": "TEXT", "deleted": "INTEGER NOT NULL DEFAULT 0"},
    "snapshots": {"uid": "TEXT"},
    "purchases": {"job_uid": "TEXT"},
}

# Servicetyper (motsvarar ungefär BMW:s CBS-kategorier + vanliga extra jobb)
SERVICE_TYPES = [
    "Motorolja", "Mikrofilter", "Luftfilter", "Bränslefilter", "Tändstift",
    "Bromsvätska", "Bromsar fram", "Bromsar bak", "Fordonskontroll",
    "Besiktning", "Avgaskontroll", "Växellådsolja", "Kylvätska", "Däck",
    "Batteri", "Övrigt",
]

CAR_STATUS = {"ej_skriven": "Ej skriven till bilen", "skriven": "Skriven till bilen",
              "importerad": "Importerad från bilen", "ej_aktuellt": "Ska ej skrivas"}

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}

SYNC_CAR = ("name", "vin", "chassis", "model", "body", "year", "paint_code", "paint_name",
            "paint_hex", "profile", "mileage", "photo_uid", "photo_credit", "created", "regnr",
            "next_inspection", "vehicle_info", "specs")
SYNC_PURCHASE = ("name", "part_no", "qty", "supplier", "price", "url", "priority", "service_type", "status",
                 "notes", "status_date", "created", "job_uid")
SYNC_JOB = ("title", "types", "due_date", "due_km", "notes", "status", "done_date", "done_entry", "created")
SYNC_ENTRY = ("date", "km", "types", "performed_by", "parts", "cost", "notes", "car_status",
              "source", "created")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def utcnow() -> str:
    """Synktidsstämpel – samma format som JS Date.toISOString()."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_uid() -> str:
    return str(uuid.uuid4())


def _safe_name(name: str) -> str:
    name = os.path.basename(name)
    name = re.sub(r"[^\w.\- ()åäöÅÄÖ]", "_", name).strip() or "fil"
    return name[:120]


def ext_of(name: str) -> str:
    e = Path(name or "").suffix.lower()
    return e if re.fullmatch(r"\.[a-z0-9]{1,6}", e) else ""


class Logbook:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.att_dir = self.data_dir / "bilagor"
        self.car_dir = self.data_dir / "bilar"
        for d in (self.data_dir, self.att_dir, self.car_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "servicebok.db"
        self.db = sqlite3.connect(self.db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        for table, cols in MIGRATIONS.items():
            have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols.items():
                if col not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            for r in self.db.execute(f"SELECT id FROM {table} WHERE uid IS NULL").fetchall():
                self.db.execute(f"UPDATE {table} SET uid=? WHERE id=?", (new_uid(), r["id"]))
            if "updated" in cols:
                self.db.execute(f"UPDATE {table} SET updated=? WHERE updated IS NULL", (utcnow(),))
        for r in self.db.execute("SELECT id FROM cars WHERE photo IS NOT NULL AND photo_uid IS NULL").fetchall():
            self.db.execute("UPDATE cars SET photo_uid=? WHERE id=?", (new_uid(), r["id"]))
        self.db.commit()

    # ------------------------------------------------------------- bilar
    CAR_FIELDS = ("name", "vin", "chassis", "model", "body", "year", "paint_code",
                  "paint_name", "paint_hex", "profile", "mileage", "regnr", "next_inspection")

    def list_cars(self) -> list[dict]:
        rows = self.db.execute("SELECT * FROM cars WHERE deleted=0 ORDER BY id").fetchall()
        return [self._car(r) for r in rows]

    def get_car(self, car_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM cars WHERE id=?", (car_id,)).fetchone()
        return self._car(r) if r else None

    def _car(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["vehicle_info"] = json.loads(d["vehicle_info"]) if d.get("vehicle_info") else None
        d["specs"] = json.loads(d["specs"]) if d.get("specs") else []
        d["photo_url"] = self.data_url(d["photo"]) if d.get("photo") else None
        last = self.db.execute(
            "SELECT MAX(km) AS km FROM entries WHERE car_id=? AND deleted=0", (d["id"],)).fetchone()
        d["max_logged_km"] = last["km"] if last else None
        return d

    def save_car(self, car: dict) -> dict:
        vals = {k: car.get(k) for k in self.CAR_FIELDS}
        if vals.get("vin"):
            vals["vin"] = vals["vin"].strip().upper()
        if vals.get("regnr"):
            vals["regnr"] = re.sub(r"[\s-]", "", vals["regnr"]).upper()
        if not vals.get("name"):
            vals["name"] = vals.get("model") or "Min bil"
        vals["updated"] = utcnow()
        if car.get("id"):
            sets = ", ".join(f"{k}=?" for k in vals)
            self.db.execute(f"UPDATE cars SET {sets} WHERE id=?", (*vals.values(), car["id"]))
            car_id = car["id"]
        else:
            vals.update(uid=new_uid(), created=_now())
            cols = ", ".join(vals)
            qs = ", ".join("?" for _ in vals)
            car_id = self.db.execute(f"INSERT INTO cars ({cols}) VALUES ({qs})",
                                     tuple(vals.values())).lastrowid
        self.db.commit()
        return self.get_car(car_id)

    def delete_car(self, car_id: int) -> None:
        for e in self.list_entries(car_id):
            self.delete_entry(e["id"])
        shutil.rmtree(self.car_dir / str(car_id), ignore_errors=True)
        self.db.execute("UPDATE purchases SET deleted=1, updated=? WHERE car_id=? AND deleted=0", (utcnow(), car_id))
        self.db.execute("UPDATE jobs SET deleted=1, updated=? WHERE car_id=? AND deleted=0", (utcnow(), car_id))
        self.db.execute("UPDATE cars SET deleted=1, photo=NULL, updated=? WHERE id=?", (utcnow(), car_id))
        self.db.commit()

    def set_car_photo(self, car_id: int, filename: str, data: bytes | None,
                      credit: str | None = None, photo_uid: str | None = None,
                      touch: bool = True) -> dict:
        folder = self.car_dir / str(car_id)
        shutil.rmtree(folder, ignore_errors=True)
        photo = None
        if data:
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / ("foto" + (ext_of(filename) or ".jpg"))
            target.write_bytes(data)
            photo = str(target.relative_to(self.data_dir))
        uid = (photo_uid or new_uid()) if photo else None
        if touch:
            self.db.execute("UPDATE cars SET photo=?, photo_credit=?, photo_uid=?, updated=? WHERE id=?",
                            (photo, credit if photo else None, uid, utcnow(), car_id))
        else:
            self.db.execute("UPDATE cars SET photo=? WHERE id=?", (photo, car_id))
        self.db.commit()
        return self.get_car(car_id)

    def set_specs(self, car_id: int, specs: list) -> dict:
        """Bilens specifikationer: lista med {"k": rubrik, "v": värde} (oljemängd, filter-artikelnummer …)."""
        clean = [{"k": str(s.get("k") or "").strip()[:60], "v": str(s.get("v") or "").strip()[:300]}
                 for s in (specs or []) if str(s.get("v") or "").strip() and str(s.get("k") or "").strip()]
        self.db.execute("UPDATE cars SET specs=?, updated=? WHERE id=?",
                        (json.dumps(clean, ensure_ascii=False), utcnow(), car_id))
        self.db.commit()
        return self.get_car(car_id)

    def set_vehicle_info(self, car_id: int, info: dict) -> dict:
        """Sparar registeruppgifter (t.ex. från Biluppgifter) och nästa besiktning."""
        from vin import car_updates_from_registry
        car = self.get_car(car_id)
        filled = car_updates_from_registry(car, info)
        upd = {"vehicle_info": json.dumps(info, ensure_ascii=False), "updated": utcnow(), **filled}
        if info.get("inspection_valid_until"):
            upd["next_inspection"] = info["inspection_valid_until"][:10]
        sets = ", ".join(f"{k}=?" for k in upd)
        self.db.execute(f"UPDATE cars SET {sets} WHERE id=?", (*upd.values(), car_id))
        self.db.commit()
        if info.get("meter"):
            self.update_mileage(car_id, int(info["meter"]))
        out = self.get_car(car_id)
        out["filled"] = sorted(k for k in filled if k not in ("paint_hex",))
        return out

    def update_mileage(self, car_id: int, km: int | None) -> None:
        if km:
            r = self.db.execute("SELECT mileage FROM cars WHERE id=?", (car_id,)).fetchone()
            if r and int(km) > (r["mileage"] or 0):
                self.db.execute("UPDATE cars SET mileage=?, updated=? WHERE id=?",
                                (int(km), utcnow(), car_id))
                self.db.commit()

    # ----------------------------------------------------------- poster
    ENTRY_FIELDS = ("date", "km", "types", "performed_by", "parts", "cost", "notes",
                    "car_status", "source")

    def list_entries(self, car_id: int) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM entries WHERE car_id=? AND deleted=0 ORDER BY date DESC, km DESC, id DESC",
            (car_id,)).fetchall()
        return [self._entry(r) for r in rows]

    def get_entry(self, entry_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM entries WHERE id=?", (entry_id,)).fetchone()
        return self._entry(r) if r else None

    def _entry(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["types"] = json.loads(d["types"] or "[]")
        d["attachments"] = [self._att(a) for a in self.db.execute(
            "SELECT * FROM attachments WHERE entry_id=? AND deleted=0 ORDER BY id", (d["id"],))]
        return d

    def _att(self, a: sqlite3.Row) -> dict:
        d = dict(a)
        d["is_image"] = Path(d["stored"] or d["filename"]).suffix.lower() in IMAGE_EXT
        d["missing"] = not (self.data_dir / d["stored"]).is_file()
        return d

    def save_entry(self, entry: dict) -> dict:
        vals = {k: entry.get(k) for k in self.ENTRY_FIELDS}
        if not vals.get("date"):
            raise ValueError("Datum saknas")
        vals["types"] = json.dumps(vals.get("types") or [], ensure_ascii=False)
        vals["km"] = int(vals["km"]) if vals.get("km") not in (None, "") else None
        vals["cost"] = float(vals["cost"]) if vals.get("cost") not in (None, "") else None
        vals["car_status"] = vals.get("car_status") or "ej_skriven"
        vals["source"] = vals.get("source") or "egen"
        vals["updated"] = utcnow()
        if entry.get("id"):
            sets = ", ".join(f"{k}=?" for k in vals)
            self.db.execute(f"UPDATE entries SET {sets} WHERE id=?",
                            (*vals.values(), entry["id"]))
            entry_id = entry["id"]
            car_id = self.get_entry(entry_id)["car_id"]
        else:
            car_id = int(entry["car_id"])
            vals.update(car_id=car_id, uid=new_uid(), created=_now())
            cols = ", ".join(vals)
            qs = ", ".join("?" for _ in vals)
            entry_id = self.db.execute(f"INSERT INTO entries ({cols}) VALUES ({qs})",
                                       tuple(vals.values())).lastrowid
        self.db.commit()
        self.update_mileage(car_id, vals["km"])
        return self.get_entry(entry_id)

    def set_entry_status(self, entry_id: int, status: str) -> None:
        self.db.execute("UPDATE entries SET car_status=?, updated=? WHERE id=?",
                        (status, utcnow(), entry_id))
        self.db.commit()

    def delete_entry(self, entry_id: int) -> None:
        shutil.rmtree(self.att_dir / str(entry_id), ignore_errors=True)
        now = utcnow()
        self.db.execute("UPDATE attachments SET deleted=1, updated=? WHERE entry_id=? AND deleted=0",
                        (now, entry_id))
        self.db.execute("UPDATE entries SET deleted=1, updated=? WHERE id=?", (now, entry_id))
        self.db.commit()

    # ---------------------------------------------------------- bilagor
    def _att_target(self, entry_id: int, filename: str) -> Path:
        folder = self.att_dir / str(entry_id)
        folder.mkdir(parents=True, exist_ok=True)
        name = _safe_name(filename)
        target = folder / name
        i = 1
        while target.exists():
            target = folder / f"{Path(name).stem}_{i}{Path(name).suffix}"
            i += 1
        return target

    def add_attachment(self, entry_id: int, filename: str, data: bytes) -> dict:
        target = self._att_target(entry_id, filename)
        target.write_bytes(data)
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        cur = self.db.execute(
            "INSERT INTO attachments (entry_id, filename, stored, mime, added, uid, updated) "
            "VALUES (?,?,?,?,?,?,?)",
            (entry_id, filename, str(target.relative_to(self.data_dir)), mime, _now(),
             new_uid(), utcnow()))
        self.db.commit()
        return self._att(self.db.execute(
            "SELECT * FROM attachments WHERE id=?", (cur.lastrowid,)).fetchone())

    def add_attachment_file(self, entry_id: int, path: str) -> dict:
        return self.add_attachment(entry_id, os.path.basename(path), Path(path).read_bytes())

    def delete_attachment(self, att_id: int) -> None:
        a = self.db.execute("SELECT * FROM attachments WHERE id=?", (att_id,)).fetchone()
        if a:
            (self.data_dir / a["stored"]).unlink(missing_ok=True)
            self.db.execute("UPDATE attachments SET deleted=1, updated=? WHERE id=?", (utcnow(), att_id))
            self.db.commit()

    def attachment_path(self, att_id: int) -> Path | None:
        a = self.db.execute("SELECT stored FROM attachments WHERE id=?", (att_id,)).fetchone()
        return (self.data_dir / a["stored"]) if a else None

    def data_url(self, stored: str) -> str | None:
        p = self.data_dir / stored
        if not p.is_file():
            return None
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()

    # ------------------------------------------------ ögonblicksbilder
    def add_snapshot(self, car_id: int, data: dict) -> int:
        cur = self.db.execute("INSERT INTO snapshots (car_id, taken_at, data, uid) VALUES (?,?,?,?)",
                              (car_id, _now(), json.dumps(data, ensure_ascii=False), new_uid()))
        self.db.commit()
        snap_dir = self.data_dir / "snapshots"
        snap_dir.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        (snap_dir / f"bil{car_id}_{stamp}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return cur.lastrowid

    def list_snapshots(self, car_id: int, limit: int = 20) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM snapshots WHERE car_id=? ORDER BY taken_at DESC, id DESC LIMIT ?",
            (car_id, limit)).fetchall()
        return [{**dict(r), "data": json.loads(r["data"])} for r in rows]

    @staticmethod
    def _hist_key(h: dict) -> tuple:
        return (str(h.get("date", ""))[:10], int(h.get("km") or 0))

    def compare_with_car(self, car_id: int, car_history: list[dict]) -> dict:
        """Jämför loggbokens poster med bilens historik (nyckel: datum + km)."""
        car_keys = {self._hist_key(h): h for h in car_history}
        log = [e for e in self.list_entries(car_id) if e["car_status"] != "ej_aktuellt"]
        log_keys = {self._hist_key(e): e for e in log}
        missing_in_car = [e for k, e in log_keys.items() if k not in car_keys]
        only_in_car = [h for k, h in car_keys.items() if k not in log_keys]
        prev = self.list_snapshots(car_id, 2)
        disappeared = []
        if len(prev) >= 2:
            old = {self._hist_key(h): h for h in prev[1]["data"].get("history", [])}
            disappeared = [h for k, h in old.items() if k not in car_keys]
        return {"missing_in_car": missing_in_car, "only_in_car": only_in_car,
                "disappeared_since_last": disappeared}

    # ======================================================= INKÖPSLISTA
    PURCHASE_FIELDS = ("name", "part_no", "qty", "supplier", "price", "url", "priority", "service_type", "status", "notes",
                       "job_uid")

    def _purchase(self, r: sqlite3.Row) -> dict:
        return dict(r)

    def list_purchases(self, car_id: int | None = None, include_done: bool = False) -> list[dict]:
        """car_id=None -> alla bilar. Ordning: status, prioritet, butik, namn."""
        q = "SELECT * FROM purchases WHERE deleted=0"
        args: list = []
        if car_id is not None:
            q += " AND (car_id=? OR car_id IS NULL)"
            args.append(car_id)
        if not include_done:
            q += " AND status != 'kopt'"
        q += (" ORDER BY CASE status WHEN 'att_kopa' THEN 0 WHEN 'bestallt' THEN 1 ELSE 2 END,"
              " CASE priority WHEN 'akut' THEN 0 WHEN 'nasta_service' THEN 1 ELSE 2 END,"
              " LOWER(COALESCE(supplier,'')), LOWER(name)")
        return [self._purchase(r) for r in self.db.execute(q, args)]

    def get_purchase(self, pid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM purchases WHERE id=?", (pid,)).fetchone()
        return self._purchase(r) if r else None

    def save_purchase(self, p: dict) -> dict:
        vals = {k: p.get(k) for k in self.PURCHASE_FIELDS}
        if not (vals.get("name") or "").strip():
            raise ValueError("Skriv vad som ska köpas")
        vals["name"] = vals["name"].strip()
        for k in ("qty", "price"):
            vals[k] = float(str(vals[k]).replace(",", ".")) if vals.get(k) not in (None, "") else None
        vals["priority"] = vals.get("priority") if vals.get("priority") in PURCHASE_PRIORITY else "nasta_service"
        vals["status"] = vals.get("status") if vals.get("status") in PURCHASE_STATUS else "att_kopa"
        vals["supplier"] = (vals.get("supplier") or "").strip() or None
        vals["car_id"] = int(p["car_id"]) if p.get("car_id") not in (None, "", "null") else None
        vals["updated"] = utcnow()
        if p.get("id"):
            old = self.get_purchase(p["id"])
            if old and old["status"] != vals["status"]:
                vals["status_date"] = date.today().isoformat()
            sets = ", ".join(f"{k}=?" for k in vals)
            self.db.execute(f"UPDATE purchases SET {sets} WHERE id=?", (*vals.values(), p["id"]))
            pid = p["id"]
        else:
            vals.update(uid=new_uid(), created=_now(), status_date=date.today().isoformat())
            pid = self.db.execute(f"INSERT INTO purchases ({', '.join(vals)}) VALUES ({', '.join('?' for _ in vals)})",
                                  tuple(vals.values())).lastrowid
        self.db.commit()
        return self.get_purchase(pid)

    def set_purchase_status(self, pid: int, status: str) -> dict:
        if status not in PURCHASE_STATUS:
            raise ValueError("Okänd status")
        self.db.execute("UPDATE purchases SET status=?, status_date=?, updated=? WHERE id=?",
                        (status, date.today().isoformat(), utcnow(), pid))
        self.db.commit()
        return self.get_purchase(pid)

    def delete_purchase(self, pid: int) -> None:
        self.db.execute("UPDATE purchases SET deleted=1, updated=? WHERE id=?", (utcnow(), pid))
        self.db.commit()

    # ---------------------------------------------------- planerade jobb
    def _job(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["types"] = json.loads(d["types"] or "[]")
        d["parts"] = [dict(p) for p in self.db.execute(
            "SELECT * FROM purchases WHERE job_uid=? AND deleted=0 ORDER BY LOWER(name)", (d["uid"],))]
        return d

    def list_jobs(self, car_id: int | None = None, include_done: bool = False) -> list[dict]:
        q, args = "SELECT * FROM jobs WHERE deleted=0", []
        if car_id is not None:
            q += " AND car_id=?"
            args.append(car_id)
        if not include_done:
            q += " AND status != 'klar'"
        q += " ORDER BY status='klar', COALESCE(due_date, '9999'), COALESCE(due_km, 99999999), id"
        return [self._job(r) for r in self.db.execute(q, args)]

    def get_job(self, jid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        return self._job(r) if r else None

    def save_job(self, j: dict) -> dict:
        title = (j.get("title") or "").strip() or ", ".join(j.get("types") or [])
        if not title:
            raise ValueError("Skriv vad som ska göras")
        vals = {"title": title, "types": json.dumps(j.get("types") or [], ensure_ascii=False),
                "due_date": j.get("due_date") or None,
                "due_km": int(str(j["due_km"]).replace(" ", "")) if j.get("due_km") not in (None, "") else None,
                "notes": (j.get("notes") or "").strip() or None,
                "status": j.get("status") if j.get("status") in JOB_STATUS else "planerad", "updated": utcnow()}
        if j.get("id"):
            sets = ", ".join(f"{k}=?" for k in vals)
            self.db.execute(f"UPDATE jobs SET {sets} WHERE id=?", (*vals.values(), j["id"]))
            jid = j["id"]
        else:
            vals.update(uid=new_uid(), car_id=int(j["car_id"]), created=_now())
            jid = self.db.execute(f"INSERT INTO jobs ({', '.join(vals)}) VALUES ({', '.join('?' for _ in vals)})",
                                  tuple(vals.values())).lastrowid
        self.db.commit()
        return self.get_job(jid)

    def complete_job(self, jid: int, entry_uid: str | None) -> dict:
        self.db.execute("UPDATE jobs SET status='klar', done_date=?, done_entry=?, updated=? WHERE id=?",
                        (date.today().isoformat(), entry_uid, utcnow(), jid))
        self.db.commit()
        return self.get_job(jid)

    def delete_job(self, jid: int) -> None:
        j = self.get_job(jid)
        now = utcnow()
        if j:   # delarna ligger kvar i inköpslistan, men utan koppling
            self.db.execute("UPDATE purchases SET job_uid=NULL, updated=? WHERE job_uid=?", (now, j["uid"]))
        self.db.execute("UPDATE jobs SET deleted=1, updated=? WHERE id=?", (now, jid))
        self.db.commit()

    def suppliers(self) -> list[str]:
        return [r[0] for r in self.db.execute(
            "SELECT supplier FROM purchases WHERE deleted=0 AND supplier IS NOT NULL "
            "GROUP BY LOWER(supplier) ORDER BY COUNT(*) DESC, supplier")]

    # =========================================================== SYNK
    def export_state(self) -> dict:
        """Hela loggboken i synkformatet (servicebok.json). Inga filer, bara metadata."""
        car_uid = {r["id"]: r["uid"] for r in self.db.execute("SELECT id, uid FROM cars")}
        entry_uid = {r["id"]: r["uid"] for r in self.db.execute("SELECT id, uid FROM entries")}
        cars = []
        for r in self.db.execute("SELECT * FROM cars"):
            c = {"uid": r["uid"], "updated": r["updated"], "deleted": bool(r["deleted"]),
                 **{k: r[k] for k in SYNC_CAR}}
            c["vehicle_info"] = json.loads(c["vehicle_info"]) if c.get("vehicle_info") else None
            c["specs"] = json.loads(c["specs"]) if c.get("specs") else []
            cars.append(c)
        entries = []
        for r in self.db.execute("SELECT * FROM entries"):
            d = {"uid": r["uid"], "updated": r["updated"], "deleted": bool(r["deleted"]),
                 "car_uid": car_uid.get(r["car_id"]), **{k: r[k] for k in SYNC_ENTRY}}
            d["types"] = json.loads(d["types"] or "[]")
            entries.append(d)
        atts = [{"uid": r["uid"], "updated": r["updated"], "deleted": bool(r["deleted"]),
                 "entry_uid": entry_uid.get(r["entry_id"]), "filename": r["filename"],
                 "mime": r["mime"], "ext": ext_of(r["stored"]) or ext_of(r["filename"]),
                 "added": r["added"]} for r in self.db.execute("SELECT * FROM attachments")]
        snaps = [{"uid": r["uid"], "car_uid": car_uid.get(r["car_id"]), "taken_at": r["taken_at"],
                  "data": json.loads(r["data"])} for r in self.db.execute("SELECT * FROM snapshots")]
        purchases = [{"uid": r["uid"], "updated": r["updated"], "deleted": bool(r["deleted"]),
                      "car_uid": car_uid.get(r["car_id"]) if r["car_id"] else None, **{k: r[k] for k in SYNC_PURCHASE}}
                     for r in self.db.execute("SELECT * FROM purchases")]
        jobs = []
        for r in self.db.execute("SELECT * FROM jobs"):
            d = {"uid": r["uid"], "updated": r["updated"], "deleted": bool(r["deleted"]),
                 "car_uid": car_uid.get(r["car_id"]), **{k: r[k] for k in SYNC_JOB}}
            d["types"] = json.loads(d["types"] or "[]")
            jobs.append(d)
        return {"format": "servicebok", "version": 1, "cars": cars, "entries": entries,
                "attachments": atts, "snapshots": snaps, "purchases": purchases, "jobs": jobs}

    def file_path_for_uid(self, uid: str) -> Path | None:
        """Lokal fil för en bilaga eller ett bilfoto (uid som i synkformatet)."""
        r = self.db.execute("SELECT stored FROM attachments WHERE uid=? AND deleted=0", (uid,)).fetchone()
        if r:
            p = self.data_dir / r["stored"]
            return p if p.is_file() else None
        r = self.db.execute("SELECT photo FROM cars WHERE photo_uid=? AND deleted=0", (uid,)).fetchone()
        if r and r["photo"]:
            p = self.data_dir / r["photo"]
            return p if p.is_file() else None
        return None

    def file_uids(self) -> dict[str, str]:
        """uid -> filändelse för alla filer som borde finnas (bilagor + bilfoton)."""
        out = {r["uid"]: (ext_of(r["stored"]) or ext_of(r["filename"]))
               for r in self.db.execute("SELECT uid, stored, filename FROM attachments WHERE deleted=0")}
        for r in self.db.execute("SELECT photo_uid, photo FROM cars WHERE deleted=0 AND photo_uid IS NOT NULL"):
            out[r["photo_uid"]] = ext_of(r["photo"] or "") or ".jpg"
        return out

    def merge_state(self, state: dict, fetch_file) -> dict:
        """Slår ihop ett synktillstånd. fetch_file(uid, ext) -> bytes | None.

        Senast ändrade raden vinner. Returnerar statistik.
        """
        if state.get("format") != "servicebok":
            raise ValueError("Okänt filformat – inte en servicebok-fil")
        stats = {"cars": 0, "entries": 0, "attachments": 0, "snapshots": 0, "purchases": 0, "jobs": 0,
                 "files": 0, "missing_files": 0}

        def local(table, uid):
            return self.db.execute(f"SELECT * FROM {table} WHERE uid=?", (uid,)).fetchone()

        # --- bilar
        for c in state.get("cars", []):
            l = local("cars", c["uid"])
            if l and (l["updated"] or "") >= (c.get("updated") or ""):
                continue
            vals = {k: c.get(k) for k in SYNC_CAR}
            vals["vehicle_info"] = json.dumps(vals["vehicle_info"], ensure_ascii=False) if vals.get("vehicle_info") else None
            vals["specs"] = json.dumps(vals["specs"], ensure_ascii=False) if vals.get("specs") else None
            vals.update(updated=c.get("updated"), deleted=int(bool(c.get("deleted"))))
            vals["created"] = vals.get("created") or _now()
            vals["name"] = vals.get("name") or "Bil"
            if l:
                sets = ", ".join(f"{k}=?" for k in vals)
                self.db.execute(f"UPDATE cars SET {sets} WHERE id=?", (*vals.values(), l["id"]))
                car_id = l["id"]
            else:
                vals["uid"] = c["uid"]
                car_id = self.db.execute(f"INSERT INTO cars ({', '.join(vals)}) VALUES "
                                         f"({', '.join('?' for _ in vals)})", tuple(vals.values())).lastrowid
            stats["cars"] += 1
            if c.get("deleted") or not c.get("photo_uid"):
                shutil.rmtree(self.car_dir / str(car_id), ignore_errors=True)
                self.db.execute("UPDATE cars SET photo=NULL WHERE id=?", (car_id,))
            elif not l or l["photo_uid"] != c["photo_uid"] or not l["photo"]:
                self.db.execute("UPDATE cars SET photo=NULL WHERE id=?", (car_id,))
        self.db.commit()

        # --- poster
        car_ids = {r["uid"]: r["id"] for r in self.db.execute("SELECT id, uid FROM cars")}
        for e in state.get("entries", []):
            car_id = car_ids.get(e.get("car_uid"))
            if car_id is None:
                continue
            l = local("entries", e["uid"])
            if l and (l["updated"] or "") >= (e.get("updated") or ""):
                continue
            vals = {k: e.get(k) for k in SYNC_ENTRY}
            vals["types"] = json.dumps(vals.get("types") or [], ensure_ascii=False)
            vals.update(car_id=car_id, updated=e.get("updated"), deleted=int(bool(e.get("deleted"))))
            vals["created"] = vals.get("created") or _now()
            vals["car_status"] = vals.get("car_status") or "ej_skriven"
            vals["source"] = vals.get("source") or "egen"
            if l:
                sets = ", ".join(f"{k}=?" for k in vals)
                self.db.execute(f"UPDATE entries SET {sets} WHERE id=?", (*vals.values(), l["id"]))
            else:
                vals["uid"] = e["uid"]
                self.db.execute(f"INSERT INTO entries ({', '.join(vals)}) VALUES "
                                f"({', '.join('?' for _ in vals)})", tuple(vals.values()))
            stats["entries"] += 1
        self.db.commit()

        # --- bilagor (metadata)
        entry_ids = {r["uid"]: r["id"] for r in self.db.execute("SELECT id, uid FROM entries")}
        for a in state.get("attachments", []):
            entry_id = entry_ids.get(a.get("entry_uid"))
            if entry_id is None:
                continue
            l = local("attachments", a["uid"])
            if l and (l["updated"] or "") >= (a.get("updated") or ""):
                continue
            if l:
                if a.get("deleted"):
                    (self.data_dir / l["stored"]).unlink(missing_ok=True)
                self.db.execute("UPDATE attachments SET filename=?, mime=?, updated=?, deleted=? WHERE id=?",
                                (a.get("filename") or l["filename"], a.get("mime"), a.get("updated"),
                                 int(bool(a.get("deleted"))), l["id"]))
            else:
                fname = a.get("filename") or ("fil" + (a.get("ext") or ""))
                stored = str(self._att_target(entry_id, fname).relative_to(self.data_dir))
                self.db.execute(
                    "INSERT INTO attachments (entry_id, filename, stored, mime, added, uid, updated, deleted) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (entry_id, fname, stored, a.get("mime"), a.get("added") or _now(), a["uid"],
                     a.get("updated"), int(bool(a.get("deleted")))))
            stats["attachments"] += 1
        self.db.commit()

        # --- ögonblicksbilder (oföränderliga – lägg bara till nya)
        car_ids = {r["uid"]: r["id"] for r in self.db.execute("SELECT id, uid FROM cars")}
        have = {r["uid"] for r in self.db.execute("SELECT uid FROM snapshots")}
        for s in state.get("snapshots", []):
            if s["uid"] in have or car_ids.get(s.get("car_uid")) is None:
                continue
            self.db.execute("INSERT INTO snapshots (car_id, taken_at, data, uid) VALUES (?,?,?,?)",
                            (car_ids[s["car_uid"]], s.get("taken_at") or _now(),
                             json.dumps(s.get("data") or {}, ensure_ascii=False), s["uid"]))
            stats["snapshots"] += 1
        self.db.commit()

        # --- inköpslista (car_uid saknas = gäller alla bilar)
        car_ids = {r["uid"]: r["id"] for r in self.db.execute("SELECT id, uid FROM cars")}
        for p in state.get("purchases", []):
            car_id = car_ids.get(p.get("car_uid")) if p.get("car_uid") else None
            if p.get("car_uid") and car_id is None:
                continue
            l = local("purchases", p["uid"])
            if l and (l["updated"] or "") >= (p.get("updated") or ""):
                continue
            vals = {k: p.get(k) for k in SYNC_PURCHASE}
            vals.update(car_id=car_id, updated=p.get("updated"), deleted=int(bool(p.get("deleted"))))
            vals["name"] = vals.get("name") or "?"
            vals["created"] = vals.get("created") or _now()
            vals["priority"] = vals.get("priority") or "nasta_service"
            vals["status"] = vals.get("status") or "att_kopa"
            if l:
                sets = ", ".join(f"{k}=?" for k in vals)
                self.db.execute(f"UPDATE purchases SET {sets} WHERE id=?", (*vals.values(), l["id"]))
            else:
                vals["uid"] = p["uid"]
                self.db.execute(f"INSERT INTO purchases ({', '.join(vals)}) VALUES ({', '.join('?' for _ in vals)})",
                                tuple(vals.values()))
            stats["purchases"] += 1
        self.db.commit()

        # --- planerade jobb
        for j in state.get("jobs", []):
            car_id = car_ids.get(j.get("car_uid"))
            if car_id is None:
                continue
            l = local("jobs", j["uid"])
            if l and (l["updated"] or "") >= (j.get("updated") or ""):
                continue
            vals = {k: j.get(k) for k in SYNC_JOB}
            vals["types"] = json.dumps(vals.get("types") or [], ensure_ascii=False)
            vals.update(car_id=car_id, updated=j.get("updated"), deleted=int(bool(j.get("deleted"))))
            vals["title"] = vals.get("title") or "Jobb"
            vals["created"] = vals.get("created") or _now()
            vals["status"] = vals.get("status") or "planerad"
            if l:
                sets = ", ".join(f"{k}=?" for k in vals)
                self.db.execute(f"UPDATE jobs SET {sets} WHERE id=?", (*vals.values(), l["id"]))
            else:
                vals["uid"] = j["uid"]
                self.db.execute(f"INSERT INTO jobs ({', '.join(vals)}) VALUES ({', '.join('?' for _ in vals)})",
                                tuple(vals.values()))
            stats["jobs"] += 1
        self.db.commit()

        stats.update(self.fetch_missing_files(fetch_file))
        return stats

    def fetch_missing_files(self, fetch_file) -> dict:
        """Hämtar filer som saknas lokalt (bilagor och bilfoton)."""
        got = missing = 0
        for r in self.db.execute("SELECT * FROM attachments WHERE deleted=0").fetchall():
            p = self.data_dir / r["stored"]
            if p.is_file():
                continue
            data = fetch_file(r["uid"], ext_of(r["stored"]) or ext_of(r["filename"]))
            if data is None:
                missing += 1
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            got += 1
        for r in self.db.execute("SELECT * FROM cars WHERE deleted=0 AND photo_uid IS NOT NULL AND photo IS NULL").fetchall():
            data = fetch_file(r["photo_uid"], ".jpg")
            if data is None:
                missing += 1
                continue
            self.set_car_photo(r["id"], "foto.jpg", data, touch=False)
            got += 1
        return {"files": got, "missing_files": missing}

    @staticmethod
    def state_signature(state: dict | None) -> dict:
        """Det som avgör om två tillstånd är lika: uid -> updated per tabell."""
        if not state:
            return {}
        sig = {t: {r["uid"]: r.get("updated") for r in state.get(t, [])}
               for t in ("cars", "entries", "attachments", "purchases", "jobs")}
        sig["snapshots"] = sorted(r["uid"] for r in state.get("snapshots", []))
        return sig

    # ---------------------------------------------------- backup / export
    def backup_zip(self, target: str | Path) -> dict:
        """Zip med servicebok.db (för datorn), servicebok.json + filer/<uid> (för synk/mobil)
        och de vanliga mapparna bilagor/, bilar/, snapshots/.
        missing = antal kvitton/bilder som inte finns på datorn och därför inte kom med."""
        target = Path(target)
        missing = 0
        self.db.commit()
        tmp_db = self.data_dir / "_backup_tmp.db"
        bck = sqlite3.connect(tmp_db)
        self.db.backup(bck)
        bck.close()
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp_db, "servicebok.db")
            z.writestr("servicebok.json", json.dumps(self.export_state(), ensure_ascii=False))
            for uid, ext in self.file_uids().items():
                p = self.file_path_for_uid(uid)
                if p:
                    z.write(p, f"filer/{uid}{ext}")
                else:
                    missing += 1
            for p in self.data_dir.rglob("*"):
                if (p.is_file() and p.suffix != ".db" and p.name != tmp_db.name
                        and p.resolve() != target.resolve() and p.parent.name != "thumbs"
                        and p.name != "google_token.json"):
                    z.write(p, p.relative_to(self.data_dir))
        tmp_db.unlink(missing_ok=True)
        return {"path": str(target), "missing": missing}

    def import_zip(self, path: str | Path) -> dict:
        """Slår ihop en backup (från datorn eller mobilen) med loggboken. Skriver inte över."""
        with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
            names = set(z.namelist())
            if "servicebok.json" in names:
                state = json.loads(z.read("servicebok.json").decode("utf-8"))
                files = {Path(n).stem: n for n in names if n.startswith("filer/") and not n.endswith("/")}

                def fetch(uid, ext):
                    n = files.get(uid)
                    return z.read(n) if n else None
                return self.merge_state(state, fetch)
            if "servicebok.db" in names:   # äldre backup utan json
                z.extractall(tmp)
                other = Logbook(tmp)
                try:
                    def fetch(uid, ext):
                        p = other.file_path_for_uid(uid)
                        return p.read_bytes() if p else None
                    return self.merge_state(other.export_state(), fetch)
                finally:
                    other.db.close()
        raise ValueError("Filen innehåller ingen servicebok")

    def export_pdf(self, car_id: int, target: str | Path) -> Path:
        from pdf_export import build_pdf
        car = self.get_car(car_id)
        entries = sorted(self.list_entries(car_id), key=lambda e: (e["date"], e["km"] or 0))
        build_pdf(car, entries, self.data_dir, Path(target))
        return Path(target)
