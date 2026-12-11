"""Віджет озвучки: модель станів без GUI (speech_pill.pill_model / Visibility) + узгодженість з треєм.
Запуск: ~/.local/kobzarai/.venv/bin/python tests/test_speech_pill.py"""
import os, tempfile
os.environ["HOME"] = tempfile.mkdtemp(prefix="kobzar-home-")
from _common import *
import speech_pill as SP
import tray_popover as T

M = SP.pill_model
chk("idle → не показуємо", M("idle") == {"show": False})
m = M("synth", voice="Олексій")
chk("synth: «Готую голос…», крапки, Пауза+Стоп, без часу",
    m["st"] == "synth" and m["title"] == "Готую голос…" and m["lead"] == "dots" and m["btn"]["label"] == "Пауза"
    and m["stop"]["id"] == "stop" and m["time"] == "", m)
m = M("synth", pause_pending=True)
chk("synth + відкладена пауза: «Продовжити», стартує на паузі", m["btn"]["label"] == "Продовжити" and "паузі" in m["sub"] and m["btn"]["icon"] == "play", m)
m = M("playing", voice="Олексій", elapsed=75)
chk("playing: «Читаю», хвиля, голос, час 1:15, Пауза",
    m["title"] == "Читаю" and m["lead"] == "wave" and m["sub"] == "голос Олексій" and m["time"] == "1:15" and m["btn"]["icon"] == "pause", m)
m = M("paused", voice="Олексій", elapsed=5)
chk("paused: «На паузі», хвиля стоїть, «Продовжити» з play", m["title"] == "На паузі" and m["lead"] == "wave-s" and m["btn"] == {"id": "pause", "label": "Продовжити", "icon": "play"}, m)
chk("без голосу: підпис порожній, не «голос »", M("playing")["sub"] == "")
m = M("idle", phase="linger", elapsed=12.4)
chk("linger: «Готово», без кнопок, час зберігається", m["show"] and m["title"] == "Готово" and m["btn"] is None and m["stop"] is None and m["time"] == "0:12", m)
chk("hidden завжди ховає", M("playing", phase="hidden") == {"show": False})
chk("fmt_time", [SP.fmt_time(x) for x in (0, 59, 60, 3661, None, -5)] == ["0:00", "0:59", "1:00", "61:01", "", "0:00"])

# ── Visibility ──
V = SP.Visibility
v = V(linger=1.5)
chk("старт: hidden", v.update(False, 0.0) == ("hidden", 0.0))
chk("active: elapsed росте", v.update(True, 10.0) == ("active", 0.0) and v.update(True, 13.0) == ("active", 3.0))
ph = v.update(False, 14.0)
chk("кінець → linger, час заморожено на кінці", ph == ("linger", 4.0), ph)
chk("linger 1.4 с ще видно", v.update(False, 15.4)[0] == "linger")
chk("linger 1.5 с → hidden", v.update(False, 15.5) == ("hidden", 0.0))
chk("далі hidden", v.update(False, 30.0)[0] == "hidden")
v = V(); v.update(True, 0.0); v.update(True, 2.0); v.dismiss()
chk("Стоп (dismiss): одразу hidden, без linger", v.update(False, 2.1)[0] == "hidden" and v.phase == "hidden")
chk("після Стоп нова озвучка стартує з нуля", v.update(True, 5.0) == ("active", 0.0))
v = V(); v.update(True, 0.0); v.update(False, 1.0)      # linger
chk("нова озвучка під час linger → active з нуля", v.update(True, 1.2) == ("active", 0.0))
v = V(); v.update(True, 0.0); v.update(False, 1.0); v.dismiss()
chk("dismiss під час linger → hidden", v.update(False, 1.1)[0] == "hidden")

# ── узгодженість трею й віджета: однакові слова/значки/дії ──
inp = dict(up=True, tts=True, voice="Олексій")
for sp_in in ("synth", "playing", "paused"):
    s = T.build_state({**inp, "speech": sp_in}); w = M(sp_in, voice="Олексій", elapsed=3)
    chk("%s: трей і віджет — той самий заголовок" % sp_in, s["title"] == w["title"], (s["title"], w["title"]))
    chk("%s: та сама кнопка (підпис, значок, дія)" % sp_in,
        (s["primary"]["label"], s["primary"]["icon"], s["primary"]["id"]) == (w["btn"]["label"], w["btn"]["icon"], w["btn"]["id"]))
    chk("%s: Стоп однаковий" % sp_in, [b for b in s["secondary"] if b["id"] == "stop"][0]["label"] == "Стоп" and w["stop"] == {"id": "stop", "label": "Стоп", "icon": "stop"})
# кнопки віджета ведуть у ті самі методи Panel
class FP:
    def __init__(self): self.log = []
    def pause_speech(self, _): self.log.append("pause")
    def stop_speech(self, _): self.log.append("stop")
fp = FP(); T.dispatch("pause", fp); T.dispatch("stop", fp)
chk("pause/stop → pause_speech/stop_speech", fp.log == ["pause", "stop"])
chk("speech_pill.html на місці й без зовнішніх ресурсів", SP.html_path() and "http" not in open(SP.html_path(), encoding="utf-8").read().replace("</", ""))

# ── 05.12 коло 2: назад + швидкість у віджеті й треї ──
import playback as PB
w = M("playing", voice="Олексій", elapsed=5, rate=1.2)
chk("playing: 4 кнопки (назад, пауза, швидкість, стоп), швидкість «1,2×»",
    w["back"]["id"] == "back" and w["btn"]["id"] == "pause" and w["rate"]["text"] == "1,2×" and w["stop"]["id"] == "stop", w)
chk("paused: «назад» теж є", M("paused", rate=1.0)["back"]["id"] == "back")
chk("synth: «назад» нема (нічого відмотувати), швидкість є", M("synth")["back"] is None and M("synth")["rate"]["text"] == "1×")
chk("linger: без кнопок", M("idle", phase="linger")["rate"] is None and M("idle", phase="linger")["back"] is None)
tw = T.build_state(dict(up=True, tts=True, speech="playing", rate=1.5))
ids = [tw["primary"]["id"]] + [b["id"] for b in tw["secondary"]]
chk("трей: рівно 4 кнопки в озвученні (пауза, назад, стоп, швидкість)", sorted(ids) == ["back", "pause", "rate", "stop"], ids)
chk("трей: швидкість «1,5×»", [b for b in tw["secondary"] if b["id"] == "rate"][0]["text"] == "1,5×")
chk("трей synth: без «назад»", "back" not in [b["id"] for b in T.build_state(dict(up=True, tts=True, speech="synth"))["secondary"]])
chk("дії back/rate → rewind_speech/cycle_rate", T.ACTION_METHODS["back"] == "rewind_speech" and T.ACTION_METHODS["rate"] == "cycle_rate")
class _P:
    calls = []
    def rewind_speech(self, _): self.calls.append("back")
    def cycle_rate(self, _): self.calls.append("rate")
_p = _P(); T.dispatch("back", _p, {}); T.dispatch("rate", _p, {})
chk("dispatch викликає методи Panel", _p.calls == ["back", "rate"], _p.calls)
finish()
