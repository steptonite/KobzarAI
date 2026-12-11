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

# 04.12: фоновий _probe_loop (не головний потік) освіжає ps_loaded(0) раз на 5 с — це не таймерний шлях трею
src_timer = re.sub(r"    def _probe_loop\(self\):.*?\n    def refresh\(self, _\):", "    def refresh(self, _):", src, flags=re.S)
ages = re.findall(r"ps_loaded\((\d+)\)|_update_loaded\(max_age=(\d+)\)|age = (\d+) if timer", src_timer)
chk("у коді нема таймерних шляхів з числом <30 с", not [a for t in ages for a in t if a and int(a) < 30], ages)
chk("сховане вікно не опитує", "if self.win is None or not self.is_open:" in src)
# 28.10: перевірка «чи жива Оллама» (/api/version) з таймера трея — не щосекунди
ns2 = {}
for node in tree.body:
    if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("_UP_CACHE", "POLL_UP") for t in node.targets):
        exec(compile(ast.Module([node], []), "panel", "exec"), ns2)
    if isinstance(node, ast.FunctionDef) and node.name == "ollama_up":
        fu = node
hits = [0]
class _U:
    @staticmethod
    def urlopen(*a, **k): hits[0] += 1
ns2.update(OLLAMA_HOST="h", time=ns["time"], urllib=type("M", (), {"request": _U}))
exec(compile(ast.Module([fu], []), "panel", "exec"), ns2)
up = ns2["ollama_up"]
for _ in range(120):
    up(ns2.get("POLL_UP", 0)); now[0] += 1
chk("2 хв трея → ≤12 запитів /api/version (було 120)", hits[0] <= 12, hits[0])
hits[0] = 0; up(); up()
chk("дія без max_age питає щоразу", hits[0] == 2, hits[0])
chk("трей кличе ollama_up з кешем", "up = ollama_up(POLL_UP)" in src)
chk("старт і зупинка скидають кеш", src.count("_UP_CACHE[0] = 0.0") >= 2)
finish()
