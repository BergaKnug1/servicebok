"""Bygger Windows-programmet till en egen mapp åt Verkstad (se verkstad.json i rotmappen).

Verkstad sätter VERKSTAD_OUT till den nya versionens mapp. Där hamnar Python-filerna direkt i
mappen och gränssnittet i ui/. Så låg filerna även i de äldre versionerna, och därför följer
config.json med mellan versionerna och det går att byta tillbaka i Verkstad.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
WINDOWS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WINDOWS))

import ui_files  # noqa: E402

SKIP = ("tools/", ".")


def main():
    out = Path(os.environ["VERKSTAD_OUT"])
    # Bara filer som git känner till: aldrig data, config.json eller cache
    names = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "-co", "--exclude-standard"],
                           cwd=WINDOWS, check=True, capture_output=True).stdout.decode("utf-8").split("\0")
    for name in filter(None, names):
        if name.startswith(SKIP) or not (WINDOWS / name).is_file():
            continue
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WINDOWS / name, out / name)
    src, ui = ui_files.source_dir(), out / "ui"
    ui.mkdir(exist_ok=True)
    for name in ui_files.UI_FILES:
        shutil.copy2(src / name, ui / name)
    for name in ui_files.UI_DIRS:
        shutil.copytree(src / name, ui / name, dirs_exist_ok=True)
    print("Byggt i", out)


if __name__ == "__main__":
    main()
