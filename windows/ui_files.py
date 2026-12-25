"""Var gränssnittets filer finns.

I GitHub-repot ligger gränssnittet i rotmappen (GitHub Pages visar det därifrån) och
Python-koden i windows/. Finns ingen index.html i mappen ovanför används ui/ som förut.
"""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UI_FILES = ("index.html", "privacy.html", "style.css", "app.js", "webstore.js", "vin_data.js", "config.js",
            "paste_parser.js", "sw.js", "manifest.webmanifest")
UI_DIRS = ("icons", "vendor")


def source_dir() -> Path:
    """Mappen där gränssnittets filer redigeras och byggs."""
    return ROOT.parent if (ROOT.parent / "index.html").exists() else ROOT / "ui"


def prepare() -> Path:
    """Mappen som fönstret ska visa. Gränssnittet kopieras till ui/ vid varje start, så att
    pywebviews lokala webbserver aldrig delar ut config.json, data/ eller resten av repot."""
    src, dst = source_dir(), ROOT / "ui"
    if src != dst:
        dst.mkdir(exist_ok=True)
        for name in UI_FILES:
            shutil.copy2(src / name, dst / name)
        for name in UI_DIRS:
            shutil.copytree(src / name, dst / name, dirs_exist_ok=True)
    return dst
