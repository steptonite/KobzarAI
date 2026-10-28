"""Таймер трея і життєвий цикл TTS без UI: справжні методи Panel викликаються на фейковому self,
мережа, процеси й сповіщення підмінені. HOME — тимчасовий, тож живі конфіг, логи й запити не чіпаються.
Справжні процеси тут лише свої: тестовий сервер і клієнт на випадковому порту.
Запуск: ~/.local/kobzarai/.venv/bin/python tests/test_tray_tts.py"""
import os, sys, json, time, tempfile, subprocess, collections
from unittest import mock

os.environ["HOME"] = tempfile.mkdtemp(prefix="kobzar-home-")   # до імпорту panel: шляхи модуля — у пісочниці
from _common import *
import panel as P


def fake(**kw):
    s = mock.MagicMock()
    base = dict(_oll_was_up=True, _oll_miss=0, _oll_stopped=False, _oll_restart_at=0.0,
                _tts_starting=False, _tts_start_at=0.0, _tts_unloaded=False, _tts_was_up=True,
                _tts_miss=0, _tts_restart_at=0.0, _tts_last_use=time.time(), _state="idle",
                _tts_active=0, _snd=None, _pause_pending=False, _settings=mock.MagicMock())
    base.update(kw)
    for k, v in base.items():
        setattr(s, k, v)
    s.menu = collections.defaultdict(mock.MagicMock)
    for name in ("_tts_idle_has_model",):     # справжні помічники Panel, не заглушки
        if hasattr(P.Panel, name):
            setattr(s, name, getattr(P.Panel, name).__get__(s))
    return s


class Resp:
    def __init__(self, body): self.body = body
    def read(self): return self.body
    def __enter__(self): return self
    def __exit__(self, *a): return False


def run_refresh(s, tts=True, up=True, cfg=None, loaded=(), health=None):
    """Один тік Panel.refresh. Повертає (сповіщення, адреси, куди стукали)."""
    hits = []

    def urlopen(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        hits.append(url)
        if url.endswith("/health"):
            return Resp(json.dumps(health or {"status": "ok"}).encode())
        return Resp(b"{}")
    tmp = tempfile.mkdtemp(prefix="kobzar-ipc-")
    with mock.patch.multiple(P, ollama_up=lambda *a, **k: up, mem=lambda: (50, "0"), tts_up=lambda: tts,
                             load_cfg=lambda: dict(cfg or {}), ps_loaded=lambda *a: list(loaded),
                             ollama_blocker=lambda: None, set_menu_title=lambda *a, **k: None,
                             TTS_REQ=os.path.join(tmp, "req.json"), TTS_BEAT=os.path.join(tmp, "beat")), \
         mock.patch.object(P.urllib.request, "urlopen", urlopen), \
         mock.patch.object(P.rumps, "notification") as note:
        P.Panel.refresh(s, None)
    return note, hits


# 1. Тік трея доходить до кінця: вікно налаштувань отримує оновлення, меню вивантаження живе
s = fake()
try:
    run_refresh(s, loaded=["gemma3:1b  abc  1.0 GB  100% GPU  4 minutes"])
    err = None
except Exception as e:
    err = e
chk("refresh не падає", err is None, repr(err))
chk("refresh оновлює вікно налаштувань", s._settings.refresh.called, s._settings.refresh.call_args)
cb = [c.args[0] for c in s.menu["unload_models"].set_callback.call_args_list]
chk("«Вивантажити моделі» активне, коли модель у RAM", cb[-1:] == [s.unload_models], cb)
s = fake()
try:
    run_refresh(s, loaded=[])
except Exception:
    pass
cb = [c.args[0] for c in s.menu["unload_models"].set_callback.call_args_list]
chk("«Вивантажити моделі» вимкнене, коли RAM порожня", cb[-1:] == [None], cb)

# 2. Простій: модель уже вивантажена → ні /unload, ні сповіщення (раніше — щоразу по колу)
idle = {"tts_idle_min": min(m for m in P.TTS_IDLE_MIN if m > 0)}
old = time.time() - 3 * 3600
s = fake(_tts_last_use=old)
try:
    note, hits = run_refresh(s, cfg=idle, health={"status": "ok", "loaded": None})
except Exception as e:
    note, hits = mock.MagicMock(), ["ERR %r" % e]
chk("простій без моделі: /unload не шлемо", not any(h.endswith("/unload") for h in hits), hits)
chk("простій без моделі: без сповіщення", not note.called, note.call_args_list)
try:
    note, hits = run_refresh(s, cfg=idle, health={"status": "ok", "loaded": None})
except Exception as e:
    hits = ["ERR %r" % e]
chk("простій без моделі: наступний тік не смикає сервер", hits == [], hits)
s = fake(_tts_last_use=old)
try:
    note, hits = run_refresh(s, cfg=idle, health={"status": "ok", "loaded": "styletts2"})
except Exception as e:
    note, hits = mock.MagicMock(), ["ERR %r" % e]
chk("простій з моделлю: /unload один раз", sum(h.endswith("/unload") for h in hits) == 1, hits)
chk("простій з моделлю: одне сповіщення", note.call_count == 1, note.call_count)

# 3. Старт TTS: другий клік під час розігріву не плодить другий сервер; завислий старт відпускається
tdir = tempfile.mkdtemp(prefix="kobzar-tts-")
open(os.path.join(tdir, "start-tts.sh"), "w").write("exit 0\n")
s = fake()
with mock.patch.object(P, "TTS_DIR", tdir), mock.patch.object(P, "tts_up", lambda: False), \
     mock.patch.object(P.subprocess, "Popen") as popen:
    P.Panel._start_tts_server(s)
    P.Panel._start_tts_server(s)
chk("розігрів: лише один запуск сервера", popen.call_count == 1, popen.call_count)
s._tts_start_at = time.time() - 3600
try:
    run_refresh(s, tts=False)
except Exception:
    pass
chk("старт, що не піднявся, не висить вічно «запускається»", s._tts_starting is False, s._tts_starting)

# 4. Зупинка TTS бʼє лише сервер, що слухає порт, а не його клієнтів
SRV = ("import socket,time,sys\ns=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
       "s.bind(('127.0.0.1',0));s.listen(5);print(s.getsockname()[1],flush=True)\nc,_=s.accept();time.sleep(120)\n")
CLI = "import socket,time,sys\nc=socket.create_connection(('127.0.0.1',int(sys.argv[1])));time.sleep(120)\n"


def kill_cmds(call):
    """Рядки команд, які метод шле в sh / Popen, — лише ті, що стосуються порту TTS
    (pkill Ollama і решту НЕ виконуємо: тест не має чіпати живі сервіси)."""
    out = []
    with mock.patch.object(P, "sh", side_effect=lambda c, *a, **k: out.append(c) or ""), \
         mock.patch.object(P.subprocess, "Popen", side_effect=lambda a, *x, **k: out.append(a[-1] if isinstance(a, list) else a)), \
         mock.patch.object(P, "tts_up", lambda: True), mock.patch.object(P, "ps_loaded", lambda *a: []), \
         mock.patch.object(P.rumps, "notification"), mock.patch.object(P.rumps, "quit_application"):
        call()
    return [l for c in out for l in str(c).splitlines() if "lsof" in l]


for name, call in (("toggle_tts", lambda: P.Panel.toggle_tts(fake(), None)),
                   ("quit_all", lambda: P.Panel.quit_all(fake(), None))):
    srv = subprocess.Popen([sys.executable, "-c", SRV], stdout=subprocess.PIPE, text=True)
    port = int(srv.stdout.readline())
    cli = subprocess.Popen([sys.executable, "-c", CLI, str(port)])
    time.sleep(0.5)
    with mock.patch.object(P, "TTS_PORT", port):
        cmds = kill_cmds(call)
    for c in cmds:
        subprocess.run(["/bin/bash", "-c", c], capture_output=True, timeout=20)
    time.sleep(0.5)
    chk("%s: сервер на порту зупинено" % name, bool(cmds) and srv.poll() is not None, cmds)
    chk("%s: клієнта порту не вбито" % name, cli.poll() is None, cmds)
    for p in (srv, cli):
        if p.poll() is None:
            p.kill()

src = open(PANEL / "panel.py", encoding="utf-8").read() + open(REPO / "tts-server" / "start-tts.sh").read()
bare = [l.strip() for l in src.splitlines() if "lsof -ti" in l and "-sTCP:LISTEN" not in l and not l.strip().startswith("#")]
chk("усі lsof по порту TTS — лише слухач", not bare, bare)

# 5. Вихід не блокує головний потік, навіть коли зупинка Ollama висить
slow = lambda c, *a, **k: time.sleep(2) or ""
with mock.patch.object(P, "sh", side_effect=slow), mock.patch.object(P.subprocess, "Popen") as popen, \
     mock.patch.object(P, "ps_loaded", lambda *a: ["gemma3:1b x 1 GB", "bge-m3 y 1 GB"]), \
     mock.patch.object(P.rumps, "quit_application") as quit_app:
    t0 = time.time()
    P.Panel.quit_all(fake(), None)
    dt = time.time() - t0
chk("вихід за <1 с, навіть коли ollama stop висить", dt < 1.0, "%.1f с" % dt)
chk("вихід закриває застосунок", quit_app.called)
chk("вихід лишає зупинку Ollama і TTS фоновому процесу",
    any("ollama serve" in " ".join(map(str, c.args[0])) for c in popen.call_args_list), popen.call_args_list)

finish()
