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


def save_meeting(m: dict) -> dict:
    with _lock:
        tmp = _meeting_path(m["id"]).with_suffix(".tmp")
        tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(_meeting_path(m["id"]))
    return m


def get_meeting(mid: str) -> dict | None:
    p = _meeting_path(mid)
    if not p.exists():
        return None
    with _lock:
        return json.loads(p.read_text(encoding="utf-8"))


def patch_meeting(mid: str, **fields) -> dict | None:
    with _lock:
        m = get_meeting(mid)
        if m is None:
            return None
        m.update(fields)
        return save_meeting(m)


def list_meetings() -> list[dict]:
    out = []
    for p in sub("moten").glob("*.json"):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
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
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_voices(v: list[dict]) -> None:
    with _lock:
        _voices_path().write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")


# ---------- Inställningar ----------
DEFAULT_SETTINGS = {"whisper": "small", "llm": "gemma-3-4b", "micDevice": None}


def load_settings() -> dict:
    p = data_dir() / "installningar.json"
    s = dict(DEFAULT_SETTINGS)
    if p.exists():
        try:
            s.update(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    return s


def save_settings(s: dict) -> dict:
    (data_dir() / "installningar.json").write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    return s
