"""playback.py — відтворення шматків озвучки: швидкість без зміни тону + перемотка назад.

ЧИСТА частина (тестується без GUI): RATES, next_rate, fmt_rate, clamp_rate, back_action, History.
GUI-частина: AVSnd — обгортка AVAudioPlayer (enableRate → тон зберігається, повторного синтезу нема)
з тим самим інтерфейсом, що в Panel використовував з NSSound (play/pause/resume/stop/isPlaying/
setVolume_/setPlaybackDeviceIdentifier_), + rate/currentTime. Дані шматка тримаємо в памʼяті
(WAV ≈ 48 КБ/с), тож зіграні шматки доступні для «назад», хоч temp-файл уже прибрано.
"""
import contextlib

RATES = (1.0, 1.1, 1.2, 1.5)
RESTART_AFTER = 2.0       # с: якщо шматок уже грає довше → «назад» = з початку цього шматка
HISTORY_MAX = 20          # скільки зіграних шматків тримаємо (≈ 20 речень, до ~20 МБ памʼяті)


def clamp_rate(x):
    """Найближча дозволена швидкість; сміття → 1.0."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return 1.0
    return min(RATES, key=lambda r: abs(r - x))


def next_rate(cur):
    """1 → 1,1 → 1,2 → 1,5 → 1 (цикл однією кнопкою)."""
    i = RATES.index(clamp_rate(cur))
    return RATES[(i + 1) % len(RATES)]


def fmt_rate(r):
    """1.0 → «1×», 1.1 → «1,1×» (кома, як у Льоші)."""
    r = clamp_rate(r)
    s = ("%g" % r).replace(".", ",")
    return s + "×"


def rate_button(rate):
    """Кнопка швидкості для віджета/трею: текст «1,2×», підказка про цикл."""
    return {"id": "rate", "label": "Швидкість %s — натисни, щоб змінити" % fmt_rate(rate), "text": fmt_rate(rate)}


BACK_BUTTON = {"id": "back", "label": "Назад", "icon": "back"}


def back_action(cur_time, has_prev, restart_after=RESTART_AFTER):
    """Що робить «назад»: 'restart' (з початку поточного шматка), 'prev' (попередній шматок), 'none'."""
    try:
        t = float(cur_time)
    except (TypeError, ValueError):
        t = 0.0
    if t > restart_after:
        return "restart"
    if has_prev:
        return "prev"
    return "restart" if t > 0.05 else "none"


class History:
    """Зіграні шматки (стек) + шматки, до яких «відмотали» (повторити наперед, перш ніж іти далі в чергу)."""

    def __init__(self, maxlen=HISTORY_MAX):
        self.maxlen = maxlen
        self.played = []      # від старішого до новішого
        self.ahead = []       # те, що треба зіграти після відмотаного (найближче — першим)

    def clear(self):
        self.played, self.ahead = [], []

    def has_prev(self):
        return bool(self.played)

    def finished(self, item):
        """Шматок догрався повністю."""
        self.played.append(item)
        if len(self.played) > self.maxlen:
            del self.played[0:len(self.played) - self.maxlen]

    def go_back(self, current):
        """Відмотати: поточний → у 'ahead' (зіграти знову після попереднього), повернути попередній (або None)."""
        if not self.played:
            return None
        prev = self.played.pop()
        self.ahead.insert(0, current)
        return prev

    def next_ahead(self):
        return self.ahead.pop(0) if self.ahead else None


# ═════════════ GUI ═════════════
class AVSnd:
    """Обгортка AVAudioPlayer. make(data) -> AVSnd | None (None → викликач візьме NSSound)."""

    def __init__(self, player):
        self._p = player

    @classmethod
    def make(cls, data, rate=1.0):
        try:
            from AVFoundation import AVAudioPlayer
            from Foundation import NSData
            nd = NSData.dataWithBytes_length_(bytes(data), len(data))
            p, err = AVAudioPlayer.alloc().initWithData_error_(nd, None)
            if p is None:
                return None
            p.setEnableRate_(True)
            p.prepareToPlay()
            o = cls(p)
            o.set_rate(rate)
            return o
        except Exception:
            return None

    # --- інтерфейс як у NSSound ---
    def play(self):
        return bool(self._p.play())

    def pause(self):
        self._p.pause()
        return True

    def resume(self):
        return bool(self._p.play())

    def stop(self):
        with contextlib.suppress(Exception):
            self._p.stop()

    def isPlaying(self):
        return bool(self._p.isPlaying())

    def setVolume_(self, v):
        self._p.setVolume_(float(v))

    def setPlaybackDeviceIdentifier_(self, uid):
        if uid:                       # None = системний за замовчуванням → не чіпаємо
            with contextlib.suppress(Exception):
                self._p.setCurrentDevice_(uid)

    # --- нове ---
    def set_rate(self, r):
        with contextlib.suppress(Exception):
            self._p.setRate_(float(clamp_rate(r)))

    def current_time(self):
        with contextlib.suppress(Exception):
            return float(self._p.currentTime())
        return 0.0

    def restart(self):
        with contextlib.suppress(Exception):
            self._p.setCurrentTime_(0.0)
