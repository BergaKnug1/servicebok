"""Bygger filerna som mobil-/webbversionen behöver från Python-koden.

Kör efter ändringar i vin.py, logbook.py (servicetyper) eller Google-inställningarna:
    python tools/build_web.py

Skapar (i gränssnittets mapp, se ui_files.py):
  vin_data.js  – chassin, färgkoder, tillverkare, servicetyper
  config.js    – Google webbklient-ID (från config.json, google_web_client_id; saknas det rörs filen inte)
  icons/*.png  – appikoner (om Pillow finns)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ui_files  # noqa: E402
import vin  # noqa: E402
from logbook import CAR_STATUS, JOB_STATUS, PURCHASE_PRIORITY, PURCHASE_STATUS, SERVICE_TYPES  # noqa: E402

UI = ui_files.source_dir()

data = {
    "lists": vin.lists(),
    "wmi": vin.WMI,
    "chassis": {k: list(v) for k, v in vin.CHASSIS.items()},
    "paints": {k: list(v) for k, v in vin.PAINTS.items()},
    "service_types": SERVICE_TYPES,
    "statuses": CAR_STATUS,
    "purchase_priority": PURCHASE_PRIORITY,
    "purchase_status": PURCHASE_STATUS,
    "job_status": JOB_STATUS,
}
(UI / "vin_data.js").write_text(
    "// Genererad av tools/build_web.py – ändra i vin.py/logbook.py i stället.\n"
    f"window.VIN_DATA = {json.dumps(data, ensure_ascii=False)};\n", encoding="utf-8")

cfg_path = ROOT / "config.json"
cfg = json.loads(cfg_path.read_text("utf-8")) if cfg_path.exists() else {}
if cfg.get("google_web_client_id") or not (UI / "config.js").exists():
    (UI / "config.js").write_text(
        "// Genererad av tools/build_web.py. Webbklient-ID för Google Drive (är inte hemligt).\n"
        f"window.SERVICEBOK_CONFIG = {json.dumps({'googleWebClientId': cfg.get('google_web_client_id', '')})};\n",
        encoding="utf-8")
else:
    print("google_web_client_id saknas i config.json – config.js lämnas oförändrad")

try:
    from PIL import Image, ImageDraw, ImageFont
    icons = UI / "icons"
    icons.mkdir(exist_ok=True)
    for size in (192, 512, 180):
        im = Image.new("RGB", (size, size), "#0f1722")
        d = ImageDraw.Draw(im)
        pad = size * 0.14
        d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=size * 0.12, fill="#1c69d4")
        try:
            font = ImageFont.truetype("segoeuib.ttf", int(size * 0.34))
        except OSError:
            font = ImageFont.load_default()
        d.text((size / 2, size / 2), "SB", fill="white", font=font, anchor="mm")
        im.save(icons / ("apple-touch-icon.png" if size == 180 else f"icon-{size}.png"))
except ImportError:
    print("Pillow saknas – ikoner skapades inte")

print(f"Klart: {UI}")
