"""Panel._play_sound / rewind_speech / cycle_rate на фейкових шматках (без звуку, без запуску Кобзаря).
Запуск: ~/.local/kobzarai/.venv/bin/python tests/test_playback_panel.py"""
import os, tempfile, threading, time, types
os.environ["HOME"] = tempfile.mkdtemp(prefix="kobzar-home-")
from _common import *
import playback as PB
import panel as P
os.makedirs(os.path.dirname(P.CONFIG), exist_ok=True)     # HOME підмінено → чужого конфігу не чіпаємо
Panel = P.Panel if hasattr(P, "Panel") else [v for v in vars(P).values() if isinstance(v, type) and hasattr(v, "_play_sound")][0]


class Snd:
    """Фейковий шматок: «грає» dur секунд за годинником."""
    def __init__(self, name, dur=0.4):
        self.name, self.dur, self.t0, self.paused_at, self.rate, self.starts = name, dur, None, None, 1.0, 0
    def play(self): self.t0 = time.time(); self.paused_at = None; self.starts += 1; return True
    def pause(self): self.paused_at = time.time() - self.t0; return True
    def resume(self): self.t0 = time.time() - (self.paused_at or 0); self.paused_at = None; return True
    def stop(self): self.t0 = None
    def restart(self): self.t0 = time.time() if self.t0 else None
    def isPlaying(self): return self.t0 is not None and self.paused_at is None and time.time() - self.t0 < self.dur
    def current_time(self): return 0.0 if self.t0 is None else (self.paused_at if self.paused_at is not None else time.time() - self.t0)
    def set_rate(self, r): self.rate = r


def mk():
    o = types.SimpleNamespace(_speak_gen=1, _snd=None, _state="synth", _pause_pending=False, _back_req=False,
                              _hist=PB.History(), play_rate=1.0, _tts_active=1)
    o._play_one = types.MethodType(Panel._play_one, o)
    o.play_sound = types.MethodType(Panel._play_sound, o)
    o.rewind = types.MethodType(Panel.rewind_speech, o)
    return o

# 1) звичайне відтворення A,B → обидва в історії, стан не завис
o = mk(); a, b = Snd("A", .2), Snd("B", .2)
ok = o.play_sound(a, 1) and o.play_sound(b, 1)
chk("без «назад»: A, B зіграні, історія [A,B]", ok and o._hist.played == [a, b] and a.starts == 1 and b.starts == 1)

# 2) на початку B «назад» → A, потім B знову
o = mk(); a, b = Snd("A", .2), Snd("B", 3)
o.play_sound(a, 1); a.dur = 0.5
res = []
th = threading.Thread(target=lambda: res.append(o.play_sound(b, 1))); th.start()
time.sleep(0.4); o.rewind(None)           # B грає ~0.4 с (<2 с) → попередній
time.sleep(0.25)
chk("«назад» на початку B → заграв A знову", a.starts == 2 and o._snd is a, (a.starts, o._snd and o._snd.name))
time.sleep(0.8)              # A догравається → має піти B знову (2-й старт)
chk("після A знову B (не пропущено)", b.starts == 2, b.starts)
o._speak_gen = 2; th.join(5)
chk("стоп (gen) завершує без зависання", not th.is_alive() and res == [False], res)

# 3) «назад» після 2 с → restart того ж шматка, без зміни історії
o = mk(); a, b = Snd("A", .1), Snd("B", 5); o.play_sound(a, 1)
th = threading.Thread(target=lambda: o.play_sound(b, 1)); th.start(); time.sleep(0.3)
b.current_time = lambda: 3.0
r = []; b.restart = lambda: r.append(1)
o.rewind(None); time.sleep(0.3)
chk(">2 с: restart поточного, попередній не чіпаємо", r == [1] and o._snd is b and a.starts == 1)
o._speak_gen = 9; th.join(5)

# 4) відмотали на паузі → лишаємось на паузі
o = mk(); a, b = Snd("A", .1), Snd("B", 5); o.play_sound(a, 1)
th = threading.Thread(target=lambda: o.play_sound(b, 1)); th.start(); time.sleep(0.3)
o._state = "paused"; b.pause(); o.rewind(None); time.sleep(0.5)
chk("назад на паузі → попередній стартує на паузі", o._state == "paused" and o._snd is a and not a.isPlaying(), (o._state, o._snd and o._snd.name))
o._speak_gen = 9; th.join(5)

# 5) швидкість: застосовується при старті шматка й циклом через cycle_rate (зберігає в конфіг)
o = mk(); o.play_rate = 1.2; a = Snd("A", .1); o.play_sound(a, 1)
chk("швидкість із налаштувань застосована на старті шматка", a.rate == 1.2)
o.cycle = types.MethodType(Panel.cycle_rate, o); o._snd = a
o.cycle(None)
chk("cycle_rate: 1,2 → 1,5 на поточному шматку й у полі", a.rate == 1.5 and o.play_rate == 1.5)
chk("швидкість збережена в config.json", P.load_cfg().get("play_rate") == 1.5, P.load_cfg())
finish()
