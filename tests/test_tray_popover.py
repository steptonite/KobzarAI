"""Трей v3 (поповер): збирання стану без GUI. build_state/icon_name/dispatch з tray_popover.py,
Panel._tray_inputs на фейковому self, відповідність кнопок наявним методам Panel.
Запуск: ~/.local/kobzarai/.venv/bin/python tests/test_tray_popover.py"""
import os, sys, tempfile, time, json
from unittest import mock

os.environ["HOME"] = tempfile.mkdtemp(prefix="kobzar-home-")
from _common import *
import panel as P
import tray_popover as T

PS = ["NAME ID SIZE PROCESSOR UNTIL", "gemma3:4b abc 3.3 GB 100% GPU 4 minutes", "bge-m3:latest def 1.2 GB 100% GPU 4 minutes"]
OK = dict(up=True, tts=True, voice="Олексій", free=34, swap="1200", temp=62, loaded=PS[1:], kbd={"speak_sel": "⌃⌥"})
S = lambda **kw: T.build_state({**OK, **kw})

# ── стани ──
chk("готовий", S()["st"] == "ready" and S()["title"] == "Готовий")
chk("готовий: головна дія з гарячою клавішею", S()["primary"]["id"] == "speak_sel" and S()["primary"]["kbd"] == "⌃⌥")
s = S(up=False, oll_stopped=True)
chk("Ollama вимкнена вручну", s["st"] == "off" and s["primary"]["id"] == "oll" and s["oll"]["on"] is False and "вручну" in s["oll"]["sub"], s["oll"])
chk("вимкнена: озвучення доступне, коли голос працює", s["secondary"][0]["id"] == "speak_sel" and not s["secondary"][0].get("disabled"))
chk("вимкнена: голос не працює → озвучення вимкнено", S(up=False, oll_stopped=True, tts=False)["secondary"][0]["disabled"])
s = S(up=False, blocker="Не стартує: папка моделей недоступна")
chk("Ollama не відповідає + причина", s["st"] == "down" and "папка моделей" in s["sub"] and s["oll"]["subc"] == "bad")
s = S(up=False, oll_starting=True, tts=False, tts_starting=True)
chk("запускається: три етапи", s["st"] == "starting" and [x["txt"] for x in s["steps"]] == ["Ollama", "Голос", "Модель"], s["steps"])
chk("запускається: Ollama і голос у роботі", [x["st"] for x in s["steps"]][:2] == ["cur", "cur"])
chk("запуск Ollama, поки її вимкнено вручну → не «запускається»", S(up=False, oll_starting=True, oll_stopped=True)["st"] == "off")
s = S(tts_starting=True, tts=False)
chk("голос розігрівається: перемикач зайнятий", s["st"] == "starting" and s["tts"]["busy"] and s["steps"][0]["st"] == "ok")
chk("голос не відповідає", S(tts=False, tts_err=True)["st"] == "err" and S(tts=False, tts_err=True)["primary"]["id"] == "tts")
chk("голос вивантажено по простою — не помилка", S(tts=False, tts_unloaded=True)["st"] == "ready")
chk("модель вантажиться", S(loaded=[], loading=True)["st"] == "loading")
chk("запит іде, а чат-модель уже в RAM → готовий", S(loading=True)["st"] == "ready")
for sp, title, pid, lbl in (("synth", "Готую голос…", "pause", "Пауза"), ("playing", "Читаю", "pause", "Пауза"), ("paused", "На паузі", "pause", "Продовжити")):
    s = S(speech=sp)
    chk("озвучення " + sp, s["st"] == "speak" and s["title"] == title and s["primary"]["label"] == lbl and "stop" in [b["id"] for b in s["secondary"]], s["title"])
chk("пауза відкладена під час синтезу → «Продовжити»", S(speech="synth", pause_pending=True)["primary"]["label"] == "Продовжити")
chk("озвучення має пріоритет над запуском", S(speech="playing", up=False, oll_starting=True)["st"] == "speak")

# ── навантаження: пороги ──
L = S(free=24, swap="3500", temp=80)["load"]
chk("RAM <25 → warn", L["free"]["lvl"] == "warn", L)
chk("своп >3 ГБ → warn, формат ГБ", L["swap"]["lvl"] == "warn" and L["swap"]["v"] == "3,4 ГБ", L["swap"])
chk("темп ≥80 → warn", L["temp"]["lvl"] == "warn")
L = S(free=14, swap="900", temp=91)["load"]
chk("RAM <15 → bad; своп у МБ; темп ≥90 → bad", L["free"]["lvl"] == "bad" and L["swap"]["v"] == "900 МБ" and L["temp"]["lvl"] == "bad", L)
L = S(free="?", swap="?", temp=None)["load"]
chk("нема даних → тире без падіння", L["free"]["v"] == L["swap"]["v"] == L["temp"]["v"] == "—", L)
with mock.patch.object(T, "read_load", return_value=2.0):
    chk("норма — без кольору", all(v["lvl"] == "" for v in S()["load"].values()))
for _v, _lv, _txt in ((2.0, "", "2,0"), (8.8, "warn", "8,8"), (17.4, "bad", "17")):
    with mock.patch.object(T, "read_load", return_value=_v), mock.patch.object(T.os, "cpu_count", return_value=8):
        _t = S()["load"]["load"]
    chk("навантаження %s → %r" % (_v, _lv), _t["lvl"] == _lv and _t["v"] == _txt and _t["hint"], _t)
# ── пороги й тексти від числа ядер ──
for _n, _cases in ((8, ((7.9, "ok"), (8.0, "warn"), (15.9, "warn"), (16.0, "bad"))),
                   (10, ((8.8, "ok"), (10.0, "warn"), (17.4, "warn"), (20.0, "bad"))),
                   (None, ((7.9, "ok"), (8.0, "warn"), (16.0, "bad")))):
    with mock.patch.object(T.os, "cpu_count", return_value=_n):
        _got = [T.load_level(v) for v, _ in _cases]
        _txt = [T.load_human(v) for v, _ in _cases]
    chk("%s ядер: пороги" % _n, _got == [l for _, l in _cases], _got)
    chk("%s ядер: у тексті справжнє число" % _n, all(str(_n or 8) in t.split("—", 1)[1] for t in _txt), _txt)
with mock.patch.object(T.os, "cpu_count", return_value=8):
    chk("8 ядер: тексти як були", [T.load_human(v).split("— ", 1)[1] for v in (2, 9, 17)] == [
        "спокійно: ядер (8) вистачає", "щільно: усі 8 ядер зайняті, може пригальмовувати",
        "Мак захлинається: задач удвічі більше, ніж ядер (8)"])
s = S(free=10)
chk("пам'ять тисне → примітка з «Вивантажити модель»", any(n.get("action", {}).get("id") == "unload" for n in s["notes"]), s["notes"])
chk("пам'ять тисне, моделі нема → без кнопки", not any("action" in n for n in S(free=10, loaded=[])["notes"]))
s = S(cooling={"t": 94, "ra": 84, "who": "ембед"})
chk("перегрів: примітка, температура з паузи, значок cool", s["notes"][0]["text"].startswith("Перегрів") and s["load"]["temp"]["v"] == "94°C" and s["icon"] == ("on", "blue", "snow"), s["notes"])

# ── ⋯ меню та сервіси ──
s = S(login=True, therm=False)
chk("меню: у RAM (ембед з приміткою), перемикачі", s["menu"]["ram"] == [["gemma3:4b", "3,3 ГБ"], ["bge-m3 · для пошуку", "1,2 ГБ"]], s["menu"])
chk("меню: ембед позначено", S(loaded=PS[2:])["menu"]["ram"][0][0].endswith("для пошуку"))
chk("меню: login/therm", s["menu"]["login"] is True and s["menu"]["therm"] is False)
chk("Ollama-підрядок: модель · розмір (ембед не береться як чат)", S(loaded=PS[2:])["oll"]["sub"] == "модель не в RAM" and "gemma3:4b · 3,3 ГБ" == S()["oll"]["sub"], S()["oll"]["sub"])

# ── значки ──
ic = lambda **kw: S(**kw)["icon"]
chk("значок = (форма, колір, вміст)", isinstance(ic(), tuple) and len(ic()) == 3 and ic()[0] in T.ICON_SHAPES and ic()[1] in T.ICON_COLORS and ic()[2] in T.ICON_CONTENTS, ic())
chk("ФОРМА = Ollama: працює → on, вимкнена → off, запускається → start",
    [ic()[0], ic(up=False, oll_stopped=True)[0], ic(up=False)[0], ic(up=False, oll_starting=True, tts=False)[0]] == ["on", "off", "off", "start"])
chk("КОЛІР = голос: увімкнено → orange, вимкнено → gray", ic()[1] == "orange" and ic(tts=False)[1] == "gray" and ic(up=False, oll_stopped=True)[1] == "orange")
chk("готовий: чип залитий, помаранчевий, порожній", ic() == ("on", "orange", ""), ic())
chk("озвучка всередині корпусу: читає/пауза/готує", [ic(speech="playing")[2], ic(speech="paused")[2], ic(speech="synth")[2]] == ["wave", "pause", "dots"])
chk("активність озвучки завжди помаранчева, форма лишається Ollama", ic(speech="playing", up=False, oll_stopped=True) == ("off", "orange", "wave"))
chk("чат генерує → рядки (не крапки голосу)", ic(chat_gen=True)[2] == "lines" and ic(chat_gen=True)[2] != ic(speech="synth")[2])
chk("озвучка важливіша за чат", ic(speech="playing", chat_gen=True)[2] == "wave")
chk("помилка голосу → червоний, Ollama впала → червоний", ic(tts=False, tts_err=True)[1] == "red" and ic(up=False)[1:] == ("red", "bang"))
chk("охолодження → блакитний + сніжинка", ic(cooling={"t": 90, "ra": 82}) == ("on", "blue", "snow"))
chk("JSON серіалізується", json.loads(T.js_call(S())[len("window.kz&&window.kz.set("):-1])["st"] == "ready")

# ── кнопки → наявні методи Panel ──
missing = [m for m in T.ACTION_METHODS.values() if not callable(getattr(P.Panel, m, None))]
chk("усі дії трея — наявні методи Panel", not missing, missing)
chk("відповідність меню: перемикачі = ті самі toggle_*", T.ACTION_METHODS["oll"] == "toggle_ollama" and T.ACTION_METHODS["tts"] == "toggle_tts"
    and T.ACTION_METHODS["unload"] == "unload_models" and T.ACTION_METHODS["quit"] == "quit_all")
pan = mock.MagicMock()
for a, m in T.ACTION_METHODS.items():
    T.dispatch(a, pan)
    chk("dispatch %s → Panel.%s" % (a, m), getattr(pan, m).call_count == 1)
cfg = {"autostart_login": False}
ctx = {"load_cfg": lambda: dict(cfg), "save_cfg": lambda d: cfg.update(d), "set_login_item": lambda on: on}
T.dispatch("login", pan, ctx); chk("login вмикає autostart_login", cfg["autostart_login"] is True)
T.dispatch("login", pan, ctx); chk("login вимикає", cfg["autostart_login"] is False)
ctx["set_login_item"] = lambda on: False
T.dispatch("login", pan, ctx); chk("login: реєстрація не вдалась → лишається False", cfg["autostart_login"] is False)
T.dispatch("therm", pan, ctx); chk("therm: типово ввімкнено → вимкнули", cfg["thermal_on"] is False)
T.dispatch("therm", pan, ctx); chk("therm: знову ввімкнули", cfg["thermal_on"] is True)
chk("невідома дія → False", T.dispatch("xyz", pan, ctx) is False)

# ── Panel._tray_inputs на фейковому self ──
def fk(**kw):
    s = mock.MagicMock()
    base = dict(_probe=(time.time(), True, True, "30", "1000"), _tts_starting=False, _tts_unloaded=False, _tts_miss=0,
                _oll_stopped=False, _oll_restart_at=0.0, _state="idle", _pause_pending=False, voice="filatov",
                _cooling=None, _settings=None)
    base.update(kw)
    for k, v in base.items(): setattr(s, k, v)
    return s
P._PS_CACHE[:] = [time.time(), PS[1:]]
d = P.Panel._tray_inputs(fk(), temp=False)
chk("_tray_inputs: з кешу проби", d["up"] and d["tts"] and d["free"] == "30" and d["swap"] == "1000" and len(d["loaded"]) == 2, d)
chk("_tray_inputs → build_state: готовий", T.build_state(d)["st"] == "ready")
d = P.Panel._tray_inputs(fk(_probe=(time.time(), False, True, "30", "1000"), _oll_stopped=True), temp=False)
chk("_tray_inputs: Ollama вимкнена вручну, моделей нема", d["loaded"] == [] and T.build_state(d)["st"] == "off")
d = P.Panel._tray_inputs(fk(_probe=(time.time(), False, True, "30", "1000"), _oll_restart_at=time.time() - 5), temp=False)
chk("_tray_inputs: щойно стартували Ollama → «запускається»", T.build_state(d)["st"] == "starting")
d = P.Panel._tray_inputs(fk(_probe=(time.time() - 60, True, True, "?", "?")), temp=False)
chk("_tray_inputs: застаріла проба не береться за правду", d["free"] == "?")
g = mock.MagicMock(); g.is_set.return_value = False
d = P.Panel._tray_inputs(fk(_settings=mock.MagicMock(gen_cancel=g)), temp=False)
P._PS_CACHE[:] = [time.time(), []]
d2 = P.Panel._tray_inputs(fk(_settings=mock.MagicMock(gen_cancel=g)), temp=False)
chk("_tray_inputs: запит іде без моделі в RAM → loading", T.build_state(d2)["st"] == "loading")
with mock.patch.object(T, "read_temp", return_value=71.4):
    chk("_tray_inputs: температура з read_temp", P.Panel._tray_inputs(fk(), temp=True)["temp"] == 71.4)

# ── температура: один виклик на 4 с, без нових клієнтів ──
calls = []
fake_th = mock.MagicMock(); fake_th.read_max = lambda: (calls.append(1), 66.0)[1]
with mock.patch.dict(sys.modules, {"thermal": fake_th}):
    T._TEMP[:] = [0.0, None]
    r = [T.read_temp(100.0), T.read_temp(101.0), T.read_temp(103.9), T.read_temp(104.5)]
chk("read_temp: кеш 4 с (4 виклики → 2 читання)", len(calls) == 2 and r[0] == 66.0, (len(calls), r))

# ── прапорець ──
chk("TRAY_POPOVER за замовчуванням True", P.TRAY_POPOVER is True)
r = subprocess.run([sys.executable, "-c", "import os,sys;os.environ['HOME']=sys.argv[1];sys.path.insert(0,sys.argv[2]);import panel;print(panel.TRAY_POPOVER)",
                    tempfile.mkdtemp(), str(PANEL)], env={**os.environ, "KOBZAR_TRAY_POPOVER": "0"}, capture_output=True, text=True)
chk("KOBZAR_TRAY_POPOVER=0 → False (старе меню)", r.stdout.strip().endswith("False"), (r.stdout + r.stderr)[-200:])
chk("є tray.html і він імпортує міст kobzar", (T.html_path() is not None) and "messageHandlers.kobzar" in open(T.html_path(), encoding="utf-8").read())
finish()
