"""Опитування Оллами з таймера рідке: `ollama ps` не частіше ніж раз на POLL_OPEN/POLL_IDLE с.
Без UI і без живої Оллами: функцію кешу беремо з коду панелі, `sh` і час підміняємо."""
from _common import *
import ast, re

src = (PANEL / "panel.py").read_text(encoding="utf-8")
tree = ast.parse(src)
ns = {}
for node in tree.body:
    if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("_PS_CACHE", "POLL_OPEN", "POLL_IDLE") for t in node.targets):
        exec(compile(ast.Module([node], []), "panel", "exec"), ns)
    if isinstance(node, ast.FunctionDef) and node.name == "ps_loaded":
        fn = node
calls, now = [0], [1000.0]
ns.update(OLLAMA="ollama", time=type("T", (), {"time": staticmethod(lambda: now[0])}),
          sh=lambda c: (calls.__setitem__(0, calls[0] + 1), "NAME ID SIZE\nqwen x 5 GB")[1])
exec(compile(ast.Module([fn], []), "panel", "exec"), ns)
ps = ns["ps_loaded"]

chk("пороги: вікно ≥30 с, трей ≥60 с", ns.get("POLL_OPEN", 0) >= 30 and ns.get("POLL_IDLE", 0) >= 60, (ns.get("POLL_OPEN"), ns.get("POLL_IDLE")))
for _ in range(120):            # 2 хв щосекундного таймера з відкритим вікном
    ps(ns.get("POLL_OPEN", 3)); now[0] += 1
chk("2 хв таймера при відкритому вікні → ≤4 виклики ollama ps", calls[0] <= 4, calls[0])
calls[0] = 0
for _ in range(120):
    ps(ns.get("POLL_IDLE", 3)); now[0] += 1
chk("2 хв лише трею → ≤2 виклики", calls[0] <= 2, calls[0])
calls[0] = 0; ps(); ps()
chk("дія без max_age бере свіже щоразу", calls[0] == 2, calls[0])

ages = re.findall(r"ps_loaded\((\d+)\)|_update_loaded\(max_age=(\d+)\)|age = (\d+) if timer", src)
chk("у коді нема таймерних шляхів з числом <30 с", not [a for t in ages for a in t if a and int(a) < 30], ages)
chk("сховане вікно не опитує", "if self.win is None or not self.is_open:" in src)
finish()
