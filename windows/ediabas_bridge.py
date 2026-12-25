"""EDIABAS-brygga: körs i 32-bitars Python (api32.dll är 32-bitars).

Protokoll: en JSON-rad in på stdin, en JSON-rad ut på stdout.
  {"cmd": "ping"}
  {"cmd": "init"}
  {"cmd": "list_sgbd", "patterns": ["cas4*", "d_kombi*"]}
  {"cmd": "job", "sgbd": "d_kombi", "job": "IDENT", "args": "", "allow_write": false}
  {"cmd": "end"}

Säkerhet: bara läsjobb körs om inte "allow_write": true skickas. Appen skickar
det enbart för skrivjobb som är konfigurerade i en verifierad profil, efter att
användaren har bekräftat.

Start: python32.exe ediabas_bridge.py --ediabas C:\\EDIABAS   (eller --mock för demoläge)
Test:  python32.exe ediabas_bridge.py --ediabas C:\\EDIABAS --test
"""
from __future__ import annotations

import argparse
import ctypes
import fnmatch
import json
import os
import struct
import sys
import time

APIBUSY, APIREADY, APIBREAK, APIERROR = 0, 1, 2, 3
MAXTEXT = 1024 * 4

READ_PREFIXES = ("_", "IDENT", "STATUS_", "INFO", "AIF_LESEN", "FS_LESEN", "IS_LESEN",
                 "C_FG_LESEN", "C_FA_LESEN", "FA_LESEN", "SVK_LESEN", "HS_LESEN")


def is_read_job(job: str) -> bool:
    j = job.upper()
    return j.startswith(READ_PREFIXES) or (j.endswith("_LESEN") and not j.startswith("STEUERN"))


class Ediabas:
    def __init__(self, root: str):
        self.root = root
        bin_dir = os.path.join(root, "Bin")
        self.ecu_dir = os.path.join(root, "Ecu")
        if struct.calcsize("P") * 8 != 32:
            raise RuntimeError("Bryggan måste köras med 32-bitars Python (api32.dll är 32-bitars).")
        dll = os.path.join(bin_dir, "api32.dll")
        if not os.path.exists(dll):
            raise RuntimeError(f"Hittar inte {dll}")
        os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
        os.add_dll_directory(bin_dir)
        api = ctypes.WinDLL(dll)
        W = ctypes.c_ushort
        api.apiInit.restype = ctypes.c_int
        api.apiJob.argtypes = [ctypes.c_char_p] * 4
        api.apiState.restype = ctypes.c_int
        api.apiResultSets.argtypes = [ctypes.POINTER(W)]
        api.apiResultNumber.argtypes = [ctypes.POINTER(W), W]
        api.apiResultName.argtypes = [ctypes.c_char_p, W, W]
        api.apiResultText.argtypes = [ctypes.c_char_p, ctypes.c_char_p, W, ctypes.c_char_p]
        api.apiErrorText.restype = ctypes.c_char_p
        api.apiErrorCode.restype = ctypes.c_int
        self.api, self.W = api, W
        self.ready = False

    def init(self) -> dict:
        if not self.ready:
            if not self.api.apiInit():
                raise RuntimeError("apiInit misslyckades: " + self._err())
            self.ready = True
        return {"ok": True}

    def _err(self) -> str:
        try:
            t = self.api.apiErrorText()
            return (t or b"").decode("latin-1") or f"fel {self.api.apiErrorCode()}"
        except Exception:
            return f"fel {self.api.apiErrorCode()}"

    def list_sgbd(self, patterns: list[str]) -> list[str]:
        if not os.path.isdir(self.ecu_dir):
            return []
        names = sorted(f for f in os.listdir(self.ecu_dir) if f.lower().endswith((".prg", ".grp")))
        out = [n for n in names if any(fnmatch.fnmatch(n.lower(), p.lower()) for p in patterns)]
        return out[:400]

    def job(self, sgbd: str, job: str, args: str = "", timeout: float = 30) -> list[dict]:
        self.init()
        enc = lambda s: (s or "").encode("latin-1")
        self.api.apiJob(enc(sgbd), enc(job), enc(args), b"")
        t0 = time.time()
        while True:
            st = self.api.apiState()
            if st != APIBUSY:
                break
            if time.time() - t0 > timeout:
                self.api.apiBreak()
                raise RuntimeError("Timeout")
            time.sleep(0.02)
        if st == APIERROR:
            raise RuntimeError(self._err())
        sets = self.W()
        self.api.apiResultSets(ctypes.byref(sets))
        result = []
        for s in range(0, sets.value + 1):
            n = self.W()
            if not self.api.apiResultNumber(ctypes.byref(n), s):
                continue
            row = {}
            for i in range(1, n.value + 1):
                name = ctypes.create_string_buffer(64)
                if not self.api.apiResultName(name, i, s):
                    continue
                buf = ctypes.create_string_buffer(MAXTEXT)
                key = name.value
                if self.api.apiResultText(buf, key, s, b""):
                    row[key.decode("latin-1")] = buf.value.decode("latin-1")
                else:
                    row[key.decode("latin-1")] = None
            result.append(row)
        return result  # set 0 = systemresultat, set 1.. = jobbresultat


class Mock:
    """Demoläge: låtsas vara en F11 så att gränssnittet kan provas utan bil."""
    VIN = "WBAMX31080C123456"

    def __init__(self):
        self.history = [
            {"DATUM": "14.03.2022", "KM": "142310", "TYP": "Motoröl; Mikrofilter"},
            {"DATUM": "02.05.2023", "KM": "158900", "TYP": "Motoröl; Bremsflüssigkeit"},
        ]

    def init(self):
        return {"ok": True, "mock": True}

    def list_sgbd(self, patterns):
        demo = ["cas4_2.prg", "d_cas.grp", "d_kombi.grp", "kombi02.prg", "fem_20.prg"]
        return [n for n in demo if any(fnmatch.fnmatch(n, p.lower()) for p in patterns)]

    def job(self, sgbd, job, args="", timeout=30):
        sysset = {"VARIANTE": sgbd.upper(), "JOB_STATUS": "OKAY"}
        j = job.upper()
        if j == "_JOBS":
            return [sysset] + [{"JOBNAME": n} for n in (
                "IDENT", "STATUS_KILOMETERSTAND", "C_FG_LESEN", "C_FA_LESEN",
                "STATUS_CBS_INFO", "STATUS_SERVICEHISTORIE", "STEUERN_SERVICEHISTORIE",
                "FS_LESEN", "FS_LOESCHEN")]
        if j == "IDENT":
            return [sysset, {"ID_SGBD_INDEX": "1", "JOB_STATUS": "OKAY"}]
        if j == "C_FG_LESEN":
            return [sysset, {"FG_NR": self.VIN, "JOB_STATUS": "OKAY"}]
        if j == "C_FA_LESEN":
            return [sysset, {"FAHRZEUGAUFTRAG": "F011#0313%0475&LCSW$1CA$2VB$302$4UR", "JOB_STATUS": "OKAY"}]
        if j == "STATUS_KILOMETERSTAND":
            return [sysset, {"STAT_KILOMETERSTAND_WERT": "187412", "JOB_STATUS": "OKAY"}]
        if j == "STATUS_CBS_INFO":
            return [sysset] + [
                {"CBS_TYP": "Motoröl", "CBS_VERFUEGBARKEIT_PROZENT": "35", "CBS_RESTSTRECKE_KM": "8100", "CBS_DATUM": "11.2027"},
                {"CBS_TYP": "Bremsflüssigkeit", "CBS_VERFUEGBARKEIT_PROZENT": "60", "CBS_RESTSTRECKE_KM": "", "CBS_DATUM": "05.2027"},
                {"CBS_TYP": "Bremsbelag vorn", "CBS_VERFUEGBARKEIT_PROZENT": "15", "CBS_RESTSTRECKE_KM": "4000", "CBS_DATUM": ""},
                {"CBS_TYP": "Bremsbelag hinten", "CBS_VERFUEGBARKEIT_PROZENT": "70", "CBS_RESTSTRECKE_KM": "31000", "CBS_DATUM": ""},
                {"CBS_TYP": "Mikrofilter", "CBS_VERFUEGBARKEIT_PROZENT": "5", "CBS_RESTSTRECKE_KM": "", "CBS_DATUM": "01.2027"},
                {"CBS_TYP": "Fahrzeug-Check", "CBS_VERFUEGBARKEIT_PROZENT": "80", "CBS_RESTSTRECKE_KM": "", "CBS_DATUM": "08.2028"},
            ]
        if j == "STATUS_SERVICEHISTORIE":
            return [sysset] + [dict(h, JOB_STATUS="OKAY") for h in self.history]
        if j == "STEUERN_SERVICEHISTORIE":
            parts = args.split(";")
            self.history.append({"DATUM": parts[0], "KM": parts[1] if len(parts) > 1 else "",
                                 "TYP": parts[2] if len(parts) > 2 else ""})
            return [sysset, {"JOB_STATUS": "OKAY"}]
        if j == "_RESULTS":
            return [sysset, {"RESULT": "JOB_STATUS", "RESULTTYPE": "string"}]
        return [sysset, {"JOB_STATUS": "ERROR_UNKNOWN_JOB (demo)"}]


def handle(ed, req: dict) -> dict:
    cmd = req.get("cmd")
    if cmd == "ping":
        return {"ok": True, "bits": struct.calcsize("P") * 8, "mock": isinstance(ed, Mock)}
    if cmd == "init":
        return ed.init()
    if cmd == "list_sgbd":
        return {"ok": True, "files": ed.list_sgbd(req.get("patterns") or ["*"])}
    if cmd == "job":
        job = req["job"]
        if not is_read_job(job) and not req.get("allow_write"):
            return {"ok": False, "error": f"'{job}' ser ut att vara ett skriv-/styrjobb och blockeras. "
                                          "Endast läsjobb är tillåtna här."}
        return {"ok": True, "sets": ed.job(req["sgbd"], job, req.get("args", ""))}
    if cmd == "end":
        return {"ok": True, "bye": True}
    return {"ok": False, "error": f"okänt kommando {cmd}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ediabas", default=r"C:\EDIABAS")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    try:
        ed = Mock() if a.mock else Ediabas(a.ediabas)
    except Exception as e:
        print(json.dumps({"ok": False, "fatal": True, "error": str(e)}), flush=True)
        return
    if a.test:
        print(handle(ed, {"cmd": "ping"}))
        print(handle(ed, {"cmd": "init"}))
        for sgbd in ("d_kombi", "d_cas"):
            try:
                print(sgbd, handle(ed, {"cmd": "job", "sgbd": sgbd, "job": "IDENT"}))
            except Exception as e:
                print(sgbd, "FEL:", e)
        return
    print(json.dumps({"ok": True, "ready": True, "mock": isinstance(ed, Mock)}), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(ed, json.loads(line))
        except Exception as e:
            resp = {"ok": False, "error": str(e)}
        print(json.dumps(resp, ensure_ascii=False), flush=True)
        if resp.get("bye"):
            break
    if isinstance(ed, Ediabas) and ed.ready:
        ed.api.apiEnd()


if __name__ == "__main__":
    main()
