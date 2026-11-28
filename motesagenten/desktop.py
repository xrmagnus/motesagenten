"""Windows-funktioner utanför appfönstret:
- snabbtangenten Ctrl+Ö som startar och stoppar inspelningen, även när appen är minimerad
- en REC-ikon i systemfältet vid klockan medan inspelningen pågår
Fönstret lämnas som det är, så en minimerad app förblir minimerad."""
import sys
import threading
import time
import traceback

HOTKEY_TEXT = "Ctrl+Ö"
status = {"hotkey": None, "hotkeyError": None}  # visas i Inställningar


def _beep(start: bool):
    """Kort ljud så att man hör att inspelningen startade eller stoppades utan att titta."""
    if sys.platform != "win32":
        return
    try:
        import winsound

        if start:
            winsound.Beep(880, 140)
        else:
            winsound.Beep(660, 110)
            winsound.Beep(440, 160)
    except Exception:
        pass


def toggle_recording():
    from . import server

    try:
        if server.rec.active:
            server.record_stop()
            _beep(False)
        else:
            server.record_start(server.StartRec())
            _beep(True)
    except Exception:
        traceback.print_exc()


# ---------- Snabbtangent ----------
def _ctrl_o_umlaut_vk() -> int:
    """Tangentkoden för Ö på den aktuella tangentbordslayouten (på svenska tangentbord VK_OEM_3)."""
    import ctypes

    r = ctypes.windll.user32.VkKeyScanW(ord("ö"))
    return r & 0xFF if r != -1 and (r & 0xFF) != 0xFF else 0xC0


def _hotkey_loop():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    MOD_CONTROL, MOD_NOREPEAT, WM_HOTKEY, HOTKEY_ID = 0x0002, 0x4000, 0x0312, 1
    if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_NOREPEAT, _ctrl_o_umlaut_vk()):
        status.update(hotkey=False, hotkeyError="Ctrl+Ö används redan av ett annat program.")
        return
    status.update(hotkey=True, hotkeyError=None)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
            threading.Thread(target=toggle_recording, daemon=True).start()


# ---------- Ikon i systemfältet ----------
def _rec_image(size: int = 64):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size // 10
    d.ellipse((pad, pad, size - pad, size - pad), fill=(210, 40, 35, 255), outline=(255, 255, 255, 255), width=max(2, size // 16))
    c, r = size // 2, size // 6
    d.ellipse((c - r, c - r, c + r, c + r), fill=(255, 255, 255, 255))
    return img


class _Tray:
    def __init__(self, show_window=None):
        self.icon = None
        self.show_window = show_window

    def _menu(self):
        import pystray

        from . import server

        def pause(icon, item):
            server.record_resume() if server.rec.paused else server.record_pause()

        items = [
            pystray.MenuItem(f"Stoppa inspelningen ({HOTKEY_TEXT})", lambda icon, item: toggle_recording(), default=self.show_window is None),
            pystray.MenuItem(lambda item: "Fortsätt" if server.rec.paused else "Pausa", pause),
        ]
        if self.show_window:
            items.append(pystray.MenuItem("Visa MötesAgenten", lambda icon, item: self.show_window(), default=True))
        return pystray.Menu(*items)

    def show(self):
        import pystray

        if self.icon:
            return
        self.icon = pystray.Icon("MotesAgenten", _rec_image(), f"MötesAgenten spelar in – {HOTKEY_TEXT} stoppar", self._menu())
        threading.Thread(target=self.icon.run, daemon=True).start()

    def hide(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None

    def set_title(self, text: str):
        if self.icon and self.icon.title != text:
            self.icon.title = text


def _tray_loop(show_window):
    from . import server

    tray = _Tray(show_window)
    while True:
        try:
            if server.rec.active:
                tray.show()
                el = int(server.rec.elapsed())
                state = "pausad" if server.rec.paused else "spelar in"
                tray.set_title(f"MötesAgenten {state} {el // 60:02d}:{el % 60:02d} – {HOTKEY_TEXT} stoppar")
            else:
                tray.hide()
        except Exception:
            traceback.print_exc()
        time.sleep(0.5)


def start(show_window=None):
    """Startar snabbtangent och systemfältsikon (bara i Windows)."""
    if sys.platform != "win32":
        return
    threading.Thread(target=_hotkey_loop, daemon=True).start()
    threading.Thread(target=_tray_loop, args=(show_window,), daemon=True).start()
