"""Startar MötesAgenten: en lokal server och ett eget programfönster (Edge WebView2, finns i Windows 10 och 11)."""
import os
import socket
import sys
import threading
import time
import urllib.request


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    import uvicorn

    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")  # ingen statistik till Hugging Face vid nedladdning
    from . import jobs
    from .server import ACCESS_KEY, app

    port = _free_port()
    jobs.start()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None))
    threading.Thread(target=server.run, daemon=True).start()
    url = f"http://127.0.0.1:{port}/?k={ACCESS_KEY}"
    for _ in range(100):  # vänta tills servern svarar
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except Exception:
            time.sleep(0.1)

    if "--browser" in sys.argv:  # reservläge: öppna i webbläsaren i stället för eget fönster
        import webbrowser

        from . import desktop
        desktop.start()
        webbrowser.open(url)
        while True:
            time.sleep(3600)

    import webview

    window = webview.create_window("MötesAgenten", url, width=1100, height=820, min_size=(420, 600))

    def show_window():
        try:
            window.restore()
            window.show()
        except Exception:
            pass

    def set_title(text):
        try:
            window.set_title(text)
        except Exception:
            pass

    from . import desktop
    desktop.start(show_window, set_title)  # Ctrl+Ö, REC-ikonen vid klockan och fönstrets namn
    webview.start()
    _save_running_recording()
    server.should_exit = True


def _save_running_recording():
    """Om fönstret stängs mitt i en inspelning sparas mötet i stället för att gå förlorat."""
    try:
        from . import server as api

        if api.rec.active:
            api.record_stop()
    except Exception:
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
