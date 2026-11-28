"""Bakgrundsarbete: bearbetning av möten och protokoll, en sak i taget."""
import queue
import threading
import traceback

from . import llm, store, voices
from .recorder import read_wav
from . import transcribe as stt
from .transcribe import transcribe

_q: "queue.Queue[tuple[str, str]]" = queue.Queue()
current: dict = {}  # {"id", "kind", "step", "progress" (0–1, eller None = okänd tid), "stepNo", "steps"}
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
    key = "whisper-" + s.get("whisper", "small")
    store.patch_meeting(mid, status="transcribing", error=None)
    _set(id=mid, kind="process", step="Läser in ljudet", progress=None, stepNo=1, steps=3)
    audio = read_wav(store.audio_path(mid))
    _set(step="Startar talmodellen", progress=None, stepNo=2)
    stt._get(key)
    _set(step="Skriver ut texten", progress=0.0)
    segs = transcribe(audio, key, lambda p: _set(progress=p))
    if not segs:
        raise RuntimeError("Hittade inget tal i inspelningen.")
    store.patch_meeting(mid, status="voices")
    _set(step="Känner igen rösterna", progress=0.0, stepNo=3)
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
    _set(id=mid, kind="protocol", step="Startar språkmodellen", progress=None, stepNo=1, steps=2)
    p = llm.make_protocol(s.get("llm", "gemma-3-4b"), m, lambda step: _set(step=step),
                          lambda p: _set(progress=p, stepNo=2))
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
