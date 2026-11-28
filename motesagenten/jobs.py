"""Bakgrundsarbete: bearbetning av möten och protokoll, en sak i taget."""
import queue
import threading
import traceback

from . import llm, store, voices
from .recorder import read_wav
from .transcribe import transcribe

_q: "queue.Queue[tuple[str, str]]" = queue.Queue()
current: dict = {}  # {"id", "kind", "step", "progress"}
answers: dict[str, dict] = {}  # pågående svar på frågor, per fråge-id


def enqueue(mid: str, kind: str = "process"):
    _q.put((mid, kind))


def _set(**kw):
    current.update(kw)


def _process(mid: str):
    m = store.get_meeting(mid)
    if not m:
        return
    s = store.load_settings()
    store.patch_meeting(mid, status="transcribing", error=None)
    _set(id=mid, kind="process", step="Läser in ljudet", progress=0.0)
    audio = read_wav(store.audio_path(mid))
    _set(step="Skriver ut texten", progress=0.0)
    segs = transcribe(audio, "whisper-" + s.get("whisper", "small"), lambda p: _set(progress=p))
    if not segs:
        raise RuntimeError("Hittade inget tal i inspelningen.")
    store.patch_meeting(mid, status="voices")
    _set(step="Känner igen rösterna", progress=0.0)
    utts, names = voices.identify(audio, segs, m.get("expectedSpeakers"), lambda p: _set(progress=p))
    cur = store.get_meeting(mid) or m
    for k, v in (cur.get("speakerNames") or {}).items():
        if v:
            names[k] = v
    store.patch_meeting(mid, utterances=utts, speakerNames=names, status="done")


def _protocol(mid: str):
    m = store.get_meeting(mid)
    if not m:
        return
    s = store.load_settings()
    store.patch_meeting(mid, protocolStatus="working", protocolError=None)
    _set(id=mid, kind="protocol", step="Startar språkmodellen", progress=0.0)
    p = llm.make_protocol(s.get("llm", "gemma-3-4b"), m, lambda step: _set(step=step))
    store.patch_meeting(mid, protocol=p, protocolStatus="done")


def _worker():
    while True:
        mid, kind = _q.get()
        try:
            (_protocol if kind == "protocol" else _process)(mid)
        except Exception as e:
            traceback.print_exc()
            if kind == "protocol":
                store.patch_meeting(mid, protocolStatus="error", protocolError=str(e))
            else:
                store.patch_meeting(mid, status="error", error=str(e))
        finally:
            current.clear()


def start():
    threading.Thread(target=_worker, daemon=True).start()
    # Möten som avbröts när programmet stängdes körs om
    for m in store.list_meetings():
        if m.get("status") in ("transcribing", "voices"):
            enqueue(m["id"])
        if m.get("protocolStatus") == "working":
            store.patch_meeting(m["id"], protocolStatus=None)
