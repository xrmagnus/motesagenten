# Startpunkt för PyInstaller och för att köra från källkod: python run.py
import os
import sys


def _console_fallback():
    """I fönsterläge (utan konsol) är sys.stdout/sys.stderr None i Windows.
    Bibliotek som uvicorn och tqdm kraschar då, så skriv till en loggfil i stället."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from motesagenten.paths import data_dir
    log = open(os.path.join(data_dir(), "motesagenten.log"), "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log


_console_fallback()

from motesagenten.main import main  # noqa: E402

if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        raise
