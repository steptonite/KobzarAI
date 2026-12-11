"""Швидкість і «назад»: чиста логіка playback.py (без звуку й GUI).
Запуск: ~/.local/kobzarai/.venv/bin/python tests/test_playback.py"""
import os, tempfile
os.environ["HOME"] = tempfile.mkdtemp(prefix="kobzar-home-")
from _common import *
import playback as PB

chk("цикл швидкості 1→1,1→1,2→1,5→1", [PB.next_rate(x) for x in (1.0, 1.1, 1.2, 1.5)] == [1.1, 1.2, 1.5, 1.0])
chk("сміття в конфігу → 1×", [PB.clamp_rate(x) for x in (None, "abc", 0, 9)] == [1.0, 1.0, 1.0, 1.5])
chk("старе/нестандартне 1.13 → найближче 1,1", PB.clamp_rate(1.13) == 1.1)
chk("підписи з комою", [PB.fmt_rate(x) for x in (1.0, 1.1, 1.2, 1.5)] == ["1×", "1,1×", "1,2×", "1,5×"])
chk("back_action: >2 с у шматку → restart", PB.back_action(5.0, True) == "restart" and PB.back_action(5.0, False) == "restart")
chk("back_action: на початку є попередній → prev", PB.back_action(0.4, True) == "prev")
chk("back_action: на початку першого шматка → none; трохи зіграв → restart", PB.back_action(0.0, False) == "none" and PB.back_action(1.0, False) == "restart")
chk("back_action: сміття", PB.back_action(None, False) == "none")

h = PB.History()
chk("порожня історія: нема попереднього, go_back → None", not h.has_prev() and h.go_back("C") is None)
h.finished("A"); h.finished("B")
chk("після двох зіграних є попередній", h.has_prev())
# грає C; «назад» → B, потім C знову, потім далі D
prev = h.go_back("C")
chk("назад з C → B", prev == "B" and h.ahead == ["C"], (prev, h.ahead))
h.finished("B")                              # B догрався
chk("після B знову C (не пропускаємо)", h.next_ahead() == "C" and h.next_ahead() is None)
# подвійне «назад»: C → B → A; повтор: A, B, C
h2 = PB.History(); [h2.finished(x) for x in "AB"]
p1 = h2.go_back("C"); p2 = h2.go_back(p1)
chk("двічі назад → A; наперед B, C по порядку", p2 == "A" and h2.ahead == ["B", "C"], (p2, h2.ahead))
chk("go_back на початку не губить ahead", h2.go_back("A") is None and h2.ahead == ["B", "C"])
h3 = PB.History(maxlen=3); [h3.finished(i) for i in range(10)]
chk("історія обмежена (памʼять)", h3.played == [7, 8, 9])
h3.clear(); chk("clear", h3.played == [] and h3.ahead == [])

# Імітація _play_sound на фейкових шматках: послідовність відтворення
def simulate(chunks, back_at):
    """back_at: множина (індекс_кроку) на яких приходить «назад». Повертає список відтворених."""
    hist, out, queue, step = PB.History(), [], list(chunks), 0
    cur = queue.pop(0)
    while cur is not None:
        out.append(cur); step += 1
        if step in back_at and hist.has_prev():
            nxt = hist.go_back(cur)
            cur = nxt; continue
        hist.finished(cur)
        cur = hist.next_ahead() or (queue.pop(0) if queue else None)
    return out
chk("без «назад» — усі по порядку", simulate("ABCD", set()) == list("ABCD"))
seq = simulate("ABCD", {3})
chk("A B C ←B C D (кожне після відмотки зіграно знову)", seq == ["A", "B", "C", "B", "C", "D"], seq)
chk("«назад» на першому шматку ігнорується", simulate("ABC", {1}) == list("ABC"))
finish()
