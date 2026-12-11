"""speech_pill.py — плаваюча пігулка озвучки Кобзаря (як пігулка диктовки Писаря).

Дві частини:
  1) ЧИСТА (тестується без GUI): pill_model(), Visibility, fmt_time().
  2) GUI (AppKit/WebKit): SpeechPill — неактивуюча прозора панель з WKWebView (speech_pill.html),
     внизу по центру екрана. Не забирає фокус; кнопки Пауза/Продовжити й Стоп клікабельні.

Фон вікна прозорий, заокруглення й тінь малює сама сторінка → жодних прямокутних кутів.
Усі дії ідуть у ті самі методи Panel (tray_popover.dispatch: pause → pause_speech, stop → stop_speech).
Кінець озвучки: пігулка лишається ще LINGER с зі станом «Готово», потім ховається;
натиснутий «Стоп» ховає її одразу. Рівня звуку бекенд не дає (NSSound) → хвиля декоративна й чесно
не вдає рівень; прогрес за текстом бекенд теж не дає → показуємо час від початку.
"""
import contextlib
import json
import os
import time

HTML_NAME = "speech_pill.html"
ACTIVE = ("synth", "playing", "paused")
LINGER = 1.5            # с «Готово» після природного кінця
TICK = 0.25             # с, період опитування стану (лише читання полів Panel)
W, H = 472, 92          # розмір панелі = капсула 440×60 + поле під тінь (4 кнопки: назад, пауза, швидкість, стоп)
BOTTOM_GAP = 84         # від низу видимої області; вище пігулки диктовки Писаря (34)


def html_path():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), HTML_NAME)
    return p if os.path.isfile(p) else None


# ═════════════ чиста частина ═════════════
def fmt_time(sec):
    try:
        s = max(0, int(float(sec)))
    except (TypeError, ValueError):
        return ""
    return "%d:%02d" % (s // 60, s % 60)


def pill_model(speech, pause_pending=False, voice="", elapsed=0.0, phase="active", rate=1.0):
    """Що каже пігулка. speech: 'idle'|'synth'|'playing'|'paused'; phase: 'active'|'linger'|'hidden'.
    Повертає dict для speech_pill.html. Без GUI й без звернень до системи."""
    if phase == "hidden" or (phase == "active" and speech not in ACTIVE):
        return {"show": False}
    voice = (voice or "").strip()
    sub_voice = ("голос %s" % voice) if voice else ""
    if phase == "linger":
        return {"show": True, "st": "done", "title": "Готово", "sub": sub_voice, "lead": "check",
                "time": fmt_time(elapsed), "btn": None, "stop": None, "back": None, "rate": None}
    stop = {"id": "stop", "label": "Стоп", "icon": "stop"}
    import playback as _pb
    rb = _pb.rate_button(rate)
    back = dict(_pb.BACK_BUTTON) if speech in ("playing", "paused") else None   # під час синтезу ще нема що відмотувати
    if speech == "synth":
        if pause_pending:
            st, title, sub, lead = "pause", "Готую голос…", "стартує на паузі", "dots"
            btn = {"id": "pause", "label": "Продовжити", "icon": "play"}
        else:
            st, title, sub, lead = "synth", "Готую голос…", "перший звук за кілька секунд", "dots"
            btn = {"id": "pause", "label": "Пауза", "icon": "pause"}
    elif speech == "paused":
        st, title, sub, lead = "pause", "На паузі", sub_voice, "wave-s"
        btn = {"id": "pause", "label": "Продовжити", "icon": "play"}
    else:
        st, title, sub, lead = "play", "Читаю", sub_voice, "wave"
        btn = {"id": "pause", "label": "Пауза", "icon": "pause"}
    return {"show": True, "st": st, "title": title, "sub": sub, "lead": lead,
            "time": fmt_time(elapsed) if speech != "synth" else "", "btn": btn, "stop": stop,
            "back": back, "rate": rb}


class Visibility:
    """active → (кінець) → linger LINGER с → hidden. dismiss() (Стоп) → hidden до наступного active.
    update(active, now) -> (phase, elapsed): elapsed — с від початку поточної озвучки
    (у linger заморожений на моменті кінця)."""

    def __init__(self, linger=LINGER):
        self.linger = linger
        self.phase = "hidden"
        self._t0 = None
        self._end = None
        self._dismissed = False

    def dismiss(self):
        self.phase, self._dismissed, self._t0, self._end = "hidden", True, None, None

    def update(self, active, now):
        if active:
            if self.phase != "active":
                self.phase, self._t0, self._end = "active", now, None
            self._dismissed = False
            return "active", now - self._t0
        if self.phase == "active":
            if self._dismissed:
                self.phase = "hidden"
            else:
                self.phase, self._end = "linger", now
        if self.phase == "linger" and now - self._end >= self.linger:
            self.phase, self._t0 = "hidden", None
        if self.phase == "linger":
            return "linger", self._end - self._t0
        return "hidden", 0.0


def js_call(model):
    return "window.kp&&window.kp.set(%s)" % json.dumps(model, ensure_ascii=False)


# ═════════════ GUI ═════════════
class SpeechPill:
    """Усі методи — на головному потоці. provider() -> dict {speech, pause_pending, voice}."""

    def __init__(self, panel, provider, ctx=None):
        self.panel, self.provider, self.ctx = panel, provider, ctx or {}
        self.vis = Visibility()
        self._win = self._view = self._bridge = self._timer = None
        self._last = None
        self._shown = False
        self.active = False

    def install(self):
        try:
            from AppKit import NSBackingStoreBuffered, NSColor, NSPanel
            from Foundation import NSMakeRect
            from WebKit import WKWebView, WKWebViewConfiguration
            path = html_path()
            if path is None:
                return False
            html = open(path, encoding="utf-8").read()
            self._bridge = _bridge_class().alloc().initWithOwner_(self)
            cfg = WKWebViewConfiguration.alloc().init()
            cfg.userContentController().addScriptMessageHandler_name_(self._bridge, "kobzar")
            view = _view_class().alloc().initWithFrame_configuration_(NSMakeRect(0, 0, W, H), cfg)
            with contextlib.suppress(Exception):
                view.setValue_forKey_(False, "drawsBackground")
            view.loadHTMLString_baseURL_(html, None)
            win = _panel_class().alloc().initWithContentRect_styleMask_backing_defer_(
                NSMakeRect(0, 0, W, H), (1 << 7), NSBackingStoreBuffered, False)   # NonactivatingPanel
            win.setOpaque_(False)
            win.setBackgroundColor_(NSColor.clearColor())
            win.setHasShadow_(False)                      # тінь малює сторінка по формі капсули
            win.setLevel_(25)                             # NSStatusWindowLevel
            win.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 8))   # усі Spaces, над повним екраном
            win.setHidesOnDeactivate_(False)
            win.setFloatingPanel_(True)
            win.setBecomesKeyOnlyIfNeeded_(True)
            win.setReleasedWhenClosed_(False)
            win.setContentView_(view)
        except Exception as ex:
            self.panel._log("PILL: віджет озвучки недоступний: %s" % ex)
            return False
        self._win, self._view = win, view
        self.active = True
        with contextlib.suppress(Exception):
            from Foundation import NSTimer
            self._timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                TICK, self._bridge, "tick:", None, True)
        return True

    def tick(self):
        try:
            inp = self.provider() or {}
        except Exception as ex:
            self.panel._log("PILL: стан: %s" % ex)
            return
        speech = inp.get("speech") or "idle"
        phase, elapsed = self.vis.update(speech in ACTIVE, time.monotonic())
        m = pill_model(speech, inp.get("pause_pending"), inp.get("voice"), elapsed, phase, inp.get("rate") or 1.0)
        if not m["show"]:
            if self._shown:
                self._shown = False
                self._last = None
                with contextlib.suppress(Exception):
                    self._win.orderOut_(None)
            return
        if not self._shown:
            self._place()
            with contextlib.suppress(Exception):
                self._win.orderFrontRegardless()          # без активації застосунку
            self._shown = True
        key = json.dumps(m, sort_keys=True, ensure_ascii=False)
        if key != self._last:
            self._last = key
            with contextlib.suppress(Exception):
                self._view.evaluateJavaScript_completionHandler_(js_call(m), None)

    def _place(self):
        with contextlib.suppress(Exception):
            from AppKit import NSScreen
            f = NSScreen.mainScreen().visibleFrame()
            x = f.origin.x + (f.size.width - W) / 2.0
            self._win.setFrameOrigin_((x, f.origin.y + BOTTOM_GAP))

    def on_message(self, body):
        a = body.get("a") if hasattr(body, "get") else None
        if a not in ("pause", "stop", "back", "rate"):
            return
        if a == "stop":
            self.vis.dismiss()
        try:
            from tray_popover import dispatch
            dispatch(a, self.panel, self.ctx)
        except Exception as ex:
            self.panel._log("PILL: дія %s: %s" % (a, ex))
        self.tick()


_CLS = {}


def _bridge_class():
    if "b" not in _CLS:
        from AppKit import NSObject

        class _KobzarPillBridge(NSObject):
            def initWithOwner_(self, owner):
                import objc
                self = objc.super(_KobzarPillBridge, self).init()
                if self is None:
                    return None
                self._owner = owner
                return self

            def tick_(self, timer):
                with contextlib.suppress(Exception):
                    self._owner.tick()

            def userContentController_didReceiveScriptMessage_(self, controller, message):
                with contextlib.suppress(Exception):
                    self._owner.on_message(dict(message.body()))

        _CLS["b"] = _KobzarPillBridge
    return _CLS["b"]


def _panel_class():
    if "p" not in _CLS:
        from AppKit import NSPanel

        class _KobzarPillPanel(NSPanel):
            def canBecomeKeyWindow(self):
                return False

            def canBecomeMainWindow(self):
                return False

        _CLS["p"] = _KobzarPillPanel
    return _CLS["p"]


def _view_class():
    if "v" not in _CLS:
        from WebKit import WKWebView

        class _KobzarPillView(WKWebView):
            def acceptsFirstMouse_(self, event):      # перший клік — одразу по кнопці
                return True

        _CLS["v"] = _KobzarPillView
    return _CLS["v"]
