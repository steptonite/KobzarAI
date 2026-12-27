"""tray_popover.py — трей KobzarAI v3: NSPopover з WKWebView (tray.html) замість rumps-меню.

Дві частини:
  1) ЧИСТА (без GUI, тестується): build_state(inp) -> dict для tray.html, icon_name(state),
     dispatch(action, panel, ctx) — відповідність «кнопка → наявна функція panel.py».
  2) GUI (лише коли TRAY_POPOVER=True і є AppKit/WebKit): TrayPopover — статус-айтем, поповер,
     міст JS↔Python, моно-значок смуги меню (template NSImage). Стан у JS раз на 2 с, ЛИШЕ поки
     поповер відкритий; закрито → таймер зупинено.

Поведінку не міняємо: усі дії викликають ті самі методи Panel, що й старе меню.
Температура: thermal.read_max() — той самий одиничний HID-клієнт процесу (thermal._read_impl
створюється один раз; див. issue_mac_freeze_on_kobzar_quit_2026_09_26), нових клієнтів тут нема;
рідше за раз на 4 с не читаємо; термо-пауза дає t готовою з файлу pause_state().
"""
import playback as _pb
import contextlib
import json
import os
import time

WIDTH = 340
DEFAULT_H = 380
MIN_H = 160
MAX_H = 640
HTML_NAME = "tray.html"
START_WINDOW = 45.0     # с після команди старту Ollama, поки показуємо «Запускається»

# ── пороги кольорів (з макета v3) ──
FREE_WARN, FREE_BAD = 25, 15
SWAP_WARN_MB = 3000
TEMP_WARN, TEMP_BAD = 80, 90
# 11.12.2026 навантаження = load average за 1 хв (те, що пише uptime). Пороги від числа ядер N цього Мака:
# до N спокійно, N–2N щільно, ≥2N захлинається.


def _cores():
    return os.cpu_count() or 8


def _cores_word(n):
    if n % 10 == 1 and n % 100 != 11:
        return "ядро"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return "ядра"
    return "ядер"


def read_load():
    try:
        return os.getloadavg()[0]
    except Exception:
        return None


def load_level(v):
    n = _cores()
    return "" if v is None else ("bad" if v >= 2 * n else "warn" if v >= n else "ok")


def _load_tile(v):
    lv = load_level(v)
    return {"v": "—" if v is None else ("%d" % round(v) if v >= 10 else ("%.1f" % v).replace(".", ",")),
            "lvl": "" if lv == "ok" else lv, "hint": load_human(v)}


def load_human(v):
    """Один людський рядок: що значить цифра."""
    if v is None:
        return "Навантаження невідоме"
    n = ("%.1f" % v).replace(".", ",")
    lv = load_level(v)
    c = _cores()
    w = _cores_word(c)
    if lv == "bad":
        return "Навантаження %s — Мак захлинається: задач удвічі більше, ніж ядер (%d)" % (n, c)
    if lv == "warn":
        return "Навантаження %s — щільно: усі %d %s зайняті, може пригальмовувати" % (n, c, w)
    return "Навантаження %s — спокійно: ядер (%d) вистачає" % (n, c)


def html_path():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), HTML_NAME)
    return p if os.path.isfile(p) else None


# ═════════════ чиста частина ═════════════
def _num(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def fmt_swap(swap_mb):
    v = _num(swap_mb)
    if v is None:
        return "—"
    if v >= 1024:
        return ("%.1f ГБ" % (v / 1024)).replace(".", ",")
    return "%d МБ" % round(v)


def _load_block(free, swap, temp):
    fr = _num(free)
    sw = _num(swap)
    tp = _num(temp)
    free_lvl = "" if fr is None else ("bad" if fr < FREE_BAD else "warn" if fr < FREE_WARN else "")
    swap_lvl = "" if sw is None else ("warn" if sw > SWAP_WARN_MB else "")
    temp_lvl = "" if tp is None else ("bad" if tp >= TEMP_BAD else "warn" if tp >= TEMP_WARN else "")
    return {
        "free": {"v": "—" if fr is None else "%d%%" % round(fr), "lvl": free_lvl},
        "swap": {"v": fmt_swap(swap), "lvl": swap_lvl},
        "temp": {"v": "—" if tp is None else "%d°C" % round(tp), "lvl": temp_lvl},
        "load": _load_tile(read_load()),
    }


def _model_rows(loaded):
    """[(імʼя, розмір, ембед?)] з рядків `ollama ps`."""
    import re
    out = []
    for l in loaded or []:
        parts = (l or "").split()
        if not parts:
            continue
        m = re.search(r"(\d+(?:[.,]\d+)?)\s?([GM])B", l)
        size = ""
        if m:
            size = m.group(1).replace(".", ",") + (" ГБ" if m.group(2) == "G" else " МБ")
        nm = parts[0].replace(":latest", "")
        emb = any(k in nm.lower() for k in ("embed", "bge", "nomic", "gte", "e5-", "mxbai", "snowflake-arctic"))
        out.append((nm, size, emb))
    return out


def build_state(inp):
    """inp — словник «сирих» фактів із Panel._tray_inputs(); повертає стан для tray.html.
    Без GUI й без звернень до системи. Ключі inp (усі необовʼязкові, дефолти безпечні):
      up, tts, tts_starting, tts_unloaded, tts_err, oll_stopped, oll_starting, loading,
      speech ('idle'|'synth'|'playing'|'paused'), pause_pending, voice, free, swap, temp,
      loaded (рядки ollama ps), cooling (dict|None), blocker (str|None), login, therm,
      kbd (dict speak_sel/tts_pause), tts_loaded_note, chat_gen (чат генерує відповідь)
    """
    g = inp.get
    up, tts = bool(g("up")), bool(g("tts"))
    speech = g("speech") or "idle"
    rows = _model_rows(g("loaded"))
    chat = [r for r in rows if not r[2]]
    model = chat[0] if chat else None
    voice = g("voice") or ""
    kbd = g("kbd") or {}
    tts_starting = bool(g("tts_starting"))
    oll_starting = bool(g("oll_starting")) and not up and not g("oll_stopped")

    # ── стан ──
    if speech in ("synth", "playing", "paused"):
        st = "speak"
    elif oll_starting or tts_starting:
        st = "starting"
    elif not up and g("oll_stopped"):
        st = "off"
    elif not up:
        st = "down"
    elif g("tts_err"):
        st = "err"
    elif g("loading") and not chat:
        st = "loading"
    else:
        st = "ready"

    s = {"st": st, "sp": None, "secondary": [], "notes": [], "steps": [], "lead": "dot", "dot": ""}
    speak_sel = {"id": "speak_sel", "label": "Озвучити виділене", "kbd": kbd.get("speak_sel", "")}
    speak_clip = {"id": "speak_clip", "label": "Озвучити буфер"}
    chat_b = {"id": "chat", "label": "Чат"}

    if st == "speak":
        sp = "synth" if speech == "synth" else "pause" if speech == "paused" else "play"
        if speech == "synth" and g("pause_pending"):
            sp = "pause"
        s["sp"] = sp
        s["title"], s["sub"] = {
            "synth": ("Готую голос…", "перший звук за кілька секунд"),
            "pause": ("На паузі", ("голос %s" % voice).strip()),
            "play": ("Читаю", ("голос %s" % voice).strip()),
        }[sp]
        s["lead"] = "wave" if sp == "play" else "wave-s" if sp == "pause" else "dot"
        s["dot"] = "a"
        s["primary"] = {"id": "pause", "label": "Продовжити" if sp == "pause" else "Пауза",
                        "icon": "play" if sp == "pause" else "pause", "kbd": kbd.get("tts_pause", "")}
        s["secondary"] = [{"id": "stop", "label": "Стоп", "icon": "stop", "compact": True}]
        if sp != "synth":                   # назад має сенс, лише коли вже щось грало (ліміт — 4 кнопки)
            s["secondary"].insert(0, dict(_pb.BACK_BUTTON, compact=True))
        rb = _pb.rate_button(g("rate") or 1.0)
        rb["compact"] = True
        s["secondary"].append(rb)
    elif st == "starting":
        s["dot"] = "w"
        s["title"], s["sub"] = "Запускається…", "зазвичай до 40 с"
        s["primary"] = {"id": "settings", "label": "Відкрити Кобзар"}
        steps = [("Ollama", "ok" if up else "cur" if oll_starting else "wait"),
                 ("Голос", "ok" if tts else "cur" if tts_starting else "wait"),
                 ("Модель", "ok" if chat else "wait")]
        if up and (tts or not tts_starting) and not chat:
            steps[2] = ("Модель", "cur")
        s["steps"] = [{"txt": t, "st": x} for t, x in steps]
    elif st == "down":
        s["dot"] = "r"
        s["title"], s["sub"] = "Ollama не відповідає", g("blocker") or "Сервер не відповідає на порту 11434"
        s["primary"] = {"id": "oll", "label": "Перезапустити Ollama"}
    elif st == "off":
        s["dot"] = "g"
        s["title"], s["sub"] = "Ollama вимкнена", "вручну · голос працює" if tts else "вручну"
        s["primary"] = {"id": "oll", "label": "Увімкнути Ollama"}
        s["secondary"] = [dict(speak_sel, disabled=not tts)]
    elif st == "err":
        s["dot"] = "r"
        s["title"], s["sub"] = "Голос не відповідає", "Чат працює, озвучення — ні"
        s["primary"] = {"id": "tts", "label": "Запустити голос"}
        s["secondary"] = [chat_b]
    elif st == "loading":
        s["dot"] = "a"
        s["title"], s["sub"] = "Модель вантажиться", "запит іде, моделі в RAM ще нема"
        s["primary"] = dict(speak_sel)
        s["secondary"] = [speak_clip, chat_b]
    else:
        s["title"] = "Готовий" if (tts and chat) else "Чекає"
        if not (tts and chat): s["dot"] = "g"
        if tts and chat:
            s["sub"] = "можна озвучувати й питати"
        elif tts:
            s["sub"] = "голос готовий · модель чату завантажиться з першим питанням"
        elif chat:
            s["sub"] = "чат готовий · голос вимкнено, озвучка спершу його запустить"
        else:
            s["sub"] = "голос вимкнено · модель не в RAM · запуститься на першу дію"
        s["primary"] = dict(speak_sel)
        s["secondary"] = [speak_clip, chat_b]
        if not tts:   # 05.12: голос вимкнено → кнопка не мовчить, а каже, що буде
            s["primary"]["kbd"] = "голос стартує до 40 с"

    # ── сервіси ──
    if up:
        osub = ("%s · %s" % (model[0], model[1]) if model and model[1] else model[0]) if model \
            else "модель не в RAM"
        if st == "loading":
            osub = "модель вантажиться"
        s["oll"] = {"name": "Ollama", "on": True, "sub": osub, "subc": "warn" if st == "loading" else ""}
    elif st == "starting" and oll_starting:
        s["oll"] = {"name": "Ollama", "on": True, "sub": "запускається…", "subc": "warn", "busy": False}
    elif g("oll_stopped"):
        s["oll"] = {"name": "Ollama", "on": False, "sub": "вимкнена вручну · RAM вільна", "subc": ""}
    else:
        s["oll"] = {"name": "Ollama", "on": False, "sub": "не відповідає", "subc": "bad"}
    if tts_starting:
        s["tts"] = {"name": "Голос", "on": True, "sub": "розігрів, до 40 с", "subc": "warn", "busy": True}
    elif tts:
        s["tts"] = {"name": "Голос", "on": True, "sub": ("%s · працює" % voice if voice else "працює"), "subc": ""}
    elif g("tts_err"):
        s["tts"] = {"name": "Голос", "on": False, "sub": "не відповідає", "subc": "bad"}
    else:
        s["tts"] = {"name": "Голос", "on": False,
                    "sub": "вивантажено · підхопиться на запит" if g("tts_unloaded") else "вимкнено", "subc": ""}

    # ── навантаження й примітки ──
    cooling = g("cooling")
    temp = (cooling or {}).get("t") if cooling else g("temp")
    s["load"] = _load_block(g("free"), g("swap"), temp)
    if cooling:
        s["notes"].append({"text": "Перегрів: %s на паузі до %d°C" % (
            cooling.get("who", "ембед"), round(_num(cooling.get("ra"), 0) or 0))})
    fr, sw = _num(g("free")), _num(g("swap"))
    if (fr is not None and fr < FREE_BAD) or (sw is not None and sw > SWAP_WARN_MB):
        n = {"text": "Пам'ять тисне"}
        if rows:
            n["action"] = {"id": "unload", "label": "Вивантажити модель"}
        s["notes"].append(n)

    s["menu"] = {
        "ram": [["%s%s" % (n, " · для пошуку" if e else ""), sz] for n, sz, e in rows],
        "login": bool(g("login")), "therm": bool(g("therm")),
        "loadbar": bool(g("loadbar")), "temp": (s.get("load") or {}).get("temp", {}).get("v") if (s.get("load") or {}).get("temp", {}).get("v") not in (None, "—") else "",
    }
    s["os"] = "on" if up else "start" if oll_starting else "off"
    s["chat_gen"] = bool(g("chat_gen")) and up
    s["icon"] = icon_name(s, cooling=bool(cooling))
    return s


ICON_SHAPES = ("on", "start", "off")            # ФОРМА = Ollama: залитий чип / пунктирний / контур
ICON_COLORS = ("orange", "gray", "red", "blue")  # КОЛІР = голос: увімкнено / вимкнено / помилка / охолодження
ICON_CONTENTS = ("", "wave", "pause", "dots", "lines", "snow", "bang")   # ВМІСТ корпусу = активність


def icon_name(s, cooling=False):
    """Значок смуги меню = (форма, колір, вміст), як було в старому меню (cpu.fill/cpu + колір голосу).
    форма: on — Ollama працює (корпус залитий) · start — запускається (пунктир) · off — вимкнена/не відповідає (контур).
    колір: orange — голос увімкнено (template-сірий gray — вимкнено) · red — помилка голосу · blue — охолодження.
    вміст усередині корпусу: wave — читає · pause — пауза · dots — голос готує · lines — чат генерує ·
    snow — охолодження · bang — помилка. Активність озвучки завжди помаранчева."""
    shape = s.get("os") or "off"
    st = s.get("st")
    voice_on = bool((s.get("tts") or {}).get("on"))
    if st == "speak":
        return (shape, "orange", {"pause": "pause", "synth": "dots"}.get(s.get("sp"), "wave"))
    if cooling:
        return (shape, "blue", "snow")
    if s.get("chat_gen"):
        return (shape, "orange" if voice_on else "gray", "lines")
    if st in ("err", "down"):
        return (shape, "red", "bang")
    return (shape, "orange" if voice_on else "gray", "")


# дія → імʼя методу Panel (той самий, що в старому меню rumps)
ACTION_METHODS = {
    "oll": "toggle_ollama",          # перемикач Ollama і «Увімкнути/Перезапустити»
    "tts": "toggle_tts",             # перемикач Голос і «Запустити голос»
    "speak_sel": "speak_selection",
    "speak_clip": "speak_clipboard",
    "chat": "open_chat",
    "pause": "pause_speech",
    "stop": "stop_speech",
    "back": "rewind_speech",         # «назад»: з початку речення / попереднє речення
    "rate": "cycle_rate",            # швидкість 1× → 1,1× → 1,2× → 1,5×
    "unload": "unload_models",
    "settings": "open_settings",
    "quit": "quit_all",
}
# дії, що читають виділення з іншої апки: поповер спершу закриваємо
CLOSE_FIRST = {"speak_sel", "speak_clip", "chat", "settings", "quit"}


def dispatch(action, panel, ctx=None):
    """Кнопка → наявна функція Panel. Перемикачі login/therm — ті самі дії, що в Налаштуваннях
    (set_login_item + ключі config.json autostart_login / thermal_on). True = оброблено."""
    if action in ACTION_METHODS:
        getattr(panel, ACTION_METHODS[action])(None)
        return True
    ctx = ctx or {}
    if action == "login":
        cfg = ctx["load_cfg"]()
        on = not bool(cfg.get("autostart_login"))
        ok = ctx["set_login_item"](on)
        cfg = ctx["load_cfg"]()
        cfg["autostart_login"] = bool(on and ok)
        ctx["save_cfg"](cfg)
        return True
    if action == "loadbar":
        cfg = ctx["load_cfg"]()
        cfg["tray_load"] = not bool(cfg.get("tray_load", True))
        ctx["save_cfg"](cfg)
        with contextlib.suppress(Exception):
            panel._load_at = 0.0; panel._load_now = None; panel._set_load_title()
        return True
    if action == "therm":
        cfg = ctx["load_cfg"]()
        cfg["thermal_on"] = not bool(cfg.get("thermal_on", True))
        ctx["save_cfg"](cfg)
        return True
    return False


def js_call(state):
    return "window.kz&&window.kz.set(%s)" % json.dumps(state, ensure_ascii=False)


# ═════════════ температура з одиничного клієнта ═════════════
_TEMP = [0.0, None]


def read_temp(now=None):
    now = time.time() if now is None else now
    if now - _TEMP[0] < 4.0:
        return _TEMP[1]
    _TEMP[0] = now
    try:
        import thermal as _th
        _TEMP[1] = _th.read_max()
    except Exception:
        _TEMP[1] = None
    return _TEMP[1]


# ═════════════ GUI ═════════════
class TrayPopover:
    """Усі методи — на головному потоці."""

    def __init__(self, panel, provider, ctx):
        self.panel, self.provider, self.ctx = panel, provider, ctx
        self._popover = self._view = self._item = self._bridge = None
        self._timer = None
        self._icon_now = None
        self._icons = {}
        self.active = False

    def install(self, status_item):
        """Усе, що може впасти — до того, як торкнемось статус-айтема; впало → меню лишається."""
        try:
            from AppKit import NSMakeRect, NSPopover, NSViewController
            from WebKit import WKWebView, WKWebViewConfiguration
            path = html_path()
            if path is None:
                return False
            html = open(path, encoding="utf-8").read()
            self._bridge = _bridge_class().alloc().initWithOwner_(self)
            cfg = WKWebViewConfiguration.alloc().init()
            cfg.userContentController().addScriptMessageHandler_name_(self._bridge, "kobzar")
            view = WKWebView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, WIDTH, DEFAULT_H), cfg)
            with contextlib.suppress(Exception):
                view.setValue_forKey_(False, "drawsBackground")
            view.loadHTMLString_baseURL_(html, None)
            vc = NSViewController.alloc().init()
            vc.setView_(view)
            pop = NSPopover.alloc().init()
            pop.setContentSize_((WIDTH, DEFAULT_H))
            pop.setBehavior_(1)             # transient: клік повз закриває
            pop.setDelegate_(self._bridge)
            pop.setContentViewController_(vc)
            button = status_item.button()
            if button is None:
                return False
        except Exception as ex:
            self.panel._log("TRAY: поповер недоступний, лишаю меню: %s" % ex)
            return False
        self._view, self._popover, self._item = view, pop, status_item
        status_item.setMenu_(None)
        button.setTarget_(self._bridge)
        button.setAction_("togglePopover:")
        self.active = True
        self.set_icon(("off", "gray", ""))
        return True

    # — значок смуги меню (template) —
    def set_icon(self, name):
        if name == self._icon_now:
            return
        img = self._icons.get(name) or self._icons.setdefault(name, make_icon(name))
        if img is None:
            return
        with contextlib.suppress(Exception):
            self._item.button().setImage_(img)
            self._icon_now = name

    # — показ —
    def toggle(self):
        pop = self._popover
        if pop is None:
            return
        if pop.isShown():
            pop.performClose_(None)
            return
        with contextlib.suppress(Exception):
            self._view.evaluateJavaScript_completionHandler_("window.kz&&window.kz.reset()", None)
        btn = self._item.button()
        pop.showRelativeToRect_ofView_preferredEdge_(btn.bounds(), btn, 1)
        self.push()
        with contextlib.suppress(Exception):
            from AppKit import NSApp
            NSApp.activateIgnoringOtherApps_(True)

    def shown(self):
        """Поповер відкрито → таймер 2 с."""
        self._stop_timer()
        self.push()
        with contextlib.suppress(Exception):
            from Foundation import NSTimer
            self._timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                2.0, self._bridge, "tick:", None, True)

    def closed(self):
        self._stop_timer()

    def _stop_timer(self):
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._timer.invalidate()
            self._timer = None

    def is_shown(self):
        return bool(self._popover is not None and self._popover.isShown())

    def close(self):
        if self.is_shown():
            self._popover.performClose_(None)

    def push(self):
        """Знімок у сторінку (+ значок). Лише при відкритому поповері або з refresh() для значка."""
        try:
            st = self.provider()
        except Exception as ex:
            self.panel._log("TRAY: стан: %s" % ex)
            return None
        ic = st.get("icon", ("off", "gray", ""))
        self.set_icon(tuple(ic))
        if self._view is not None and self.is_shown():
            with contextlib.suppress(Exception):
                self._view.evaluateJavaScript_completionHandler_(js_call(st), None)
        return st

    def fit(self, h):
        with contextlib.suppress(Exception):
            from AppKit import NSScreen
            cap = min(MAX_H, int(NSScreen.mainScreen().visibleFrame().size.height) - 40)
            self._popover.setContentSize_((WIDTH, max(MIN_H, min(int(float(h)), cap))))

    def on_message(self, body):
        a = body.get("a") if hasattr(body, "get") else None
        if not a:
            return
        if a == "h":
            self.fit(body.get("v") or DEFAULT_H)
            return
        if a in CLOSE_FIRST:
            self.close()
            from Foundation import NSTimer  # дати фокусу повернутись у попередню апку
            self._pending = a
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                0.25, self._bridge, "runPending:", None, False)
            return
        self._run(a)
        for d in (0.4,):
            from Foundation import NSTimer
            NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                d, self._bridge, "tick:", None, False)

    def run_pending(self):
        a, self._pending = getattr(self, "_pending", None), None
        if a:
            self._run(a)

    def _run(self, a):
        try:
            if not dispatch(a, self.panel, self.ctx):
                self.panel._log("TRAY: невідома дія %r" % a)
        except Exception as ex:
            self.panel._log("TRAY: дія %s: %s" % (a, ex))


_BRIDGE = None


def _bridge_class():
    global _BRIDGE
    if _BRIDGE is None:
        _BRIDGE = _define_bridge()
    return _BRIDGE


def _define_bridge():
    from AppKit import NSObject

    class _KobzarTrayBridge(NSObject):
        def initWithOwner_(self, owner):
            import objc
            self = objc.super(_KobzarTrayBridge, self).init()
            if self is None:
                return None
            self._owner = owner
            return self

        def togglePopover_(self, sender):
            with contextlib.suppress(Exception):
                self._owner.toggle()

        def tick_(self, timer):
            with contextlib.suppress(Exception):
                self._owner.push()

        def runPending_(self, timer):
            with contextlib.suppress(Exception):
                self._owner.run_pending()

        def popoverDidShow_(self, note):
            self._owner.shown()

        def popoverDidClose_(self, note):
            self._owner.closed()

        def userContentController_didReceiveScriptMessage_(self, controller, message):
            with contextlib.suppress(Exception):
                self._owner.on_message(dict(message.body()))

    return _KobzarTrayBridge


# ═════════════ значок смуги меню ═════════════
def _draw_icon(spec):
    """Чип 18×18 pt: ФОРМА = Ollama, КОЛІР = голос (його ставить make_icon), ВМІСТ корпусу = активність.
    Вирізи в заливному корпусі — режимом Clear; у контурних станах вміст малюється штрихом."""
    from AppKit import NSBezierPath, NSGraphicsContext, NSMakeRect
    shape, _color, content = spec
    CLEAR, OVER = 0, 2
    ctx = NSGraphicsContext.currentContext()
    filled = shape == "on"

    def stroke(pts, w, dash=None):
        p = NSBezierPath.bezierPath()
        for (x1, y1, x2, y2) in pts:
            p.moveToPoint_((x1, 18 - y1)); p.lineToPoint_((x2, 18 - y2))
        p.setLineWidth_(w); p.setLineCapStyle_(1)
        if dash: p.setLineDash_count_phase_(dash, 2, 0)
        p.stroke()

    pins = [(7, 1.8, 7, 3.5), (11, 1.8, 11, 3.5), (7, 14.5, 7, 16.2), (11, 14.5, 11, 16.2),
            (1.8, 7, 3.5, 7), (1.8, 11, 3.5, 11), (14.5, 7, 16.2, 7), (14.5, 11, 16.2, 11)]
    r = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(4, 4, 10, 10), 2.4, 2.4)
    if shape == "on":
        stroke(pins, 1.1); r.fill()
    elif shape == "start":
        stroke(pins, 1.1, [0.9, 1.0]); r.setLineWidth_(1.4); r.setLineDash_count_phase_([2.2, 1.8], 2, 0); r.stroke()
    else:
        stroke(pins, 1.1); r.setLineWidth_(1.4); r.stroke()

    def put(pts, w):               # вміст: виріз (залитий корпус) або штрих (контур)
        if filled:
            ctx.setCompositingOperation_(CLEAR); stroke(pts, w); ctx.setCompositingOperation_(OVER)
        else:
            stroke(pts, w * 0.85)

    if content == "wave":
        put([(6.8, 8.2, 6.8, 9.8), (9, 6.6, 9, 11.4), (11.2, 7.6, 11.2, 10.4)], 1.6)
    elif content == "pause":
        put([(7.7, 7.2, 7.7, 10.8), (10.3, 7.2, 10.3, 10.8)], 1.5)
    elif content == "dots":
        for cx in (6.8, 9, 11.2):
            put([(cx, 9, cx, 9)], 1.7)
    elif content == "lines":       # чат генерує: рядки тексту
        put([(6.6, 7.2, 11.4, 7.2), (6.6, 9, 11.4, 9), (6.6, 10.8, 9.6, 10.8)], 1.1)
    elif content == "snow":
        put([(9, 6.2, 9, 11.8), (6.6, 7.6, 11.4, 10.4), (11.4, 7.6, 6.6, 10.4)], 1.2)
    elif content == "bang":
        put([(9, 6.6, 9, 9.6), (9, 11.4, 9, 11.5)], 1.5)


def make_icon(spec):
    """Значок 18×18 pt. spec = (форма, колір, вміст). gray → template (моно під меню-бар);
    orange/red/blue → звичайне кольорове зображення (системні кольори)."""
    try:
        from AppKit import NSImage, NSColor
    except Exception:
        return None
    color = spec[1]
    c = {"orange": NSColor.systemOrangeColor, "red": NSColor.systemRedColor,
         "blue": NSColor.systemBlueColor}.get(color)
    img = NSImage.alloc().initWithSize_((18, 18))
    img.lockFocus()
    try:
        (c() if c else NSColor.blackColor()).set()
        _draw_icon(spec)
    finally:
        img.unlockFocus()
    img.setTemplate_(c is None)
    return img
