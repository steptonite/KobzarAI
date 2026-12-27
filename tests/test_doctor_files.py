"""doctor.sh перевіряє й лагодить той самий перелік файлів панелі, що копіює setup.sh.
Запуск: ~/.local/kobzarai/.venv/bin/python tests/test_doctor_files.py"""
import re
from _common import *

setup = (REPO / "setup.sh").read_text(encoding="utf-8")
doctor = (REPO / "doctor.sh").read_text(encoding="utf-8")
cp = [l for l in setup.splitlines() if l.startswith('cp "$REPO/panel/panel.py"') and l.endswith('"$PANEL_DIR/"')]
chk("setup.sh: один рядок cp файлів панелі", len(cp) == 1, cp)
want = set(re.findall(r'"\$REPO/panel/([^"]+)"', cp[0])) if cp else set()
m = re.search(r'^PANEL_FILES="([^"]+)"', doctor, re.M)
have = set(m.group(1).split()) if m else set()
chk("doctor.sh: перелік = setup.sh", bool(want) and have == want, sorted(want ^ have))
chk("усі файли переліку є в panel/", all((REPO / "panel" / f).is_file() for f in have))
chk("перевірка і --fix ідуть по одному переліку", doctor.count("for f in $PANEL_FILES; do") == 2)
finish()
