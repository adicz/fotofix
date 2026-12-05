"""Okno programu: lokalny serwer + interfejs HTML w oknie pywebview (WebView2), a bez pywebview — w przeglądarce."""

from __future__ import annotations

import os
import sys
import threading
import webbrowser
from pathlib import Path

from .server import APP_DIR, App, make_server

ICON = Path(__file__).parent / "static" / "fotofix.ico"
# Wspólny identyfikator okna i skrótów (fotofix.shortcuts) — pasek zadań grupuje po nim okno ze skrótem
APP_ID = "fotofix.gui"


def _prune(app: App) -> None:
    n = app.thumbs.prune(int(os.environ.get("CACHE_DAYS") or 30), int(os.environ.get("CACHE_MB") or 1024) * 1024 ** 2)
    if n:
        print(f"Usunięto {n} starych miniatur z pamięci podręcznej.", flush=True)


def run(folder: str | None = None, browser: bool = False, port: int = 0, open_ui: bool = True) -> int:
    app = App()
    httpd = make_server(app, port or int(os.environ.get("PORT") or 8765))
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"FotoFix: {url}", flush=True)
    threading.Thread(target=_prune, args=(app,), daemon=True).start()
    if folder and os.path.isdir(folder):
        app.open_folder(os.path.abspath(folder), True)
    if browser or not open_ui:
        if open_ui:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            app.shutdown()
        return 0
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        import webview
    except ImportError:
        print("Brak pakietu pywebview — otwieram w przeglądarce.", file=sys.stderr)
        webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        app.shutdown()
        return 0
    _set_app_id()
    app.window = webview.create_window("FotoFix", url, width=1500, height=940, min_size=(1000, 640),
                                       background_color="#1e1f22")
    app.window.events.shown += lambda: _set_window_icon(app.window)
    # private_mode=False + własny katalog: ustawienia interfejsu (localStorage) zostają między uruchomieniami
    webview.start(private_mode=False, storage_path=os.path.join(APP_DIR, "webview"), icon=str(ICON))
    app.shutdown()
    httpd.shutdown()
    return 0


def _set_app_id() -> None:
    """Windows grupuje okna na pasku zadań wg AppUserModelID — bez tego okno uruchomione przez pythonw.exe
    dostaje ikonę Pythona, a przypięty skrót FotoFix i otwarte okno byłyby dwiema osobnymi ikonami."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass


def _set_window_icon(window) -> None:
    """Ikona okna i paska zadań (pywebview na Windows pomija parametr `icon`)."""
    if sys.platform != "win32" or not ICON.is_file():
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_uint)
        user32.SendMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)
        hwnd = window.native.Handle.ToInt64()
        # rozmiary wg ustawień ekranu (przy 150% skali pasek zadań bierze 48 px, nie 32)
        small = user32.GetSystemMetrics(49) or 16  # SM_CXSMICON
        big = user32.GetSystemMetrics(11) or 32    # SM_CXICON
        for which, size in ((0, small), (1, big)):  # ICON_SMALL, ICON_BIG
            h = user32.LoadImageW(None, str(ICON), 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            if h:
                user32.SendMessageW(hwnd, 0x0080, which, h)  # WM_SETICON
    except Exception as exc:
        print(f"Ikona okna: {exc}", file=sys.stderr)
