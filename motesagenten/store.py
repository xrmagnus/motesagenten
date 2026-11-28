"""Möten och sparade röster som JSON-filer i datamappen."""
import json
import threading
import time
import uuid
from pathlib import Path

from .paths import data_dir, sub

_lock = threading.RLock()


def _meeting_path(mid: str) -> Path:
    return sub("moten") / f"{mid}.json"


def new_id() -> str:
    return "m" + time.strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:4]


def audio_path(mid: str) -> Path:
    return sub("ljud") / f"{mid}.wav"


def _write_atomic(path: Path, text: str) -> None:
    """Skriv till en tillfällig fil och byt sedan namn. I Windows kan bytet nekas en kort stund
    (WinError 5/32) om filen läses samtidigt, eller om antivirus eller sökindexering har den öppen.
    Försök då igen en stund i stället för att ge upp."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    delay = 0.05
    for attempt in range(12):  # sammanlagt upp till ca 10 sekunder
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 2.0)


def _read_json(path: Path):
    """Läs JSON, med omförsök om filen är tillfälligt låst i Windows."""
    for attempt in range(6):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.1 * (attempt + 1))


def save_meeting(m: dict) -> dict:
    with _lock:
        _write_atomic(_meeting_path(m["id"]), json.dumps(m, ensure_ascii=False, indent=1))
    return m


def get_meeting(mid: str) -> dict | None:
    p = _meeting_path(mid)
    with _lock:
        if not p.exists():
            return None
        return _read_json(p)


def patch_meeting(mid: str, **fields) -> dict | None:
    with _lock:
        m = get_meeting(mid)
        if m is None:
            return None
        m.update(fields)
        return save_meeting(m)


def list_meetings() -> list[dict]:
    out = []
    with _lock:  # läs aldrig samtidigt som en fil sparas (låser filen i Windows)
        for p in sub("moten").glob("*.json"):
            try:
                out.append(_read_json(p))
            except Exception:
                pass
    return sorted(out, key=lambda m: m.get("createdAt", ""), reverse=True)


def delete_meeting(mid: str) -> None:
    with _lock:
        for p in (_meeting_path(mid), audio_path(mid)):
            p.unlink(missing_ok=True)


# ---------- Sparade röster ----------
def _voices_path() -> Path:
    return data_dir() / "roster.json"


def load_voices() -> list[dict]:
    p = _voices_path()
    with _lock:
        if not p.exists():
            return []
        try:
            return _read_json(p)
        except Exception:
            return []


def save_voices(v: list[dict]) -> None:
    with _lock:
        _write_atomic(_voices_path(), json.dumps(v, ensure_ascii=False))


# ---------- Inställningar ----------
DEFAULT_SETTINGS = {"whisper": "small", "llm": "gemma-3-4b", "micDevice": None, "micGainDb": 0.0, "autoGain": True}


def load_settings() -> dict:
    p = data_dir() / "installningar.json"
    s = dict(DEFAULT_SETTINGS)
    with _lock:
        if p.exists():
            try:
                s.update(_read_json(p))
            except Exception:
                pass
    return s


def save_settings(s: dict) -> dict:
    with _lock:
        _write_atomic(data_dir() / "installningar.json", json.dumps(s, ensure_ascii=False))
    return s
