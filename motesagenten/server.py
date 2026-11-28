"""Lokal webbserver som appfönstret pratar med. Lyssnar bara på den egna datorn (127.0.0.1)."""
import shutil
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from . import jobs, llm, models, store, voices
from .paths import resource
from . import desktop
from . import export as exporter
from .recorder import Gain, MicMonitor, Recorder, list_mics, read_wav

app = FastAPI()
_s0 = store.load_settings()
gain = Gain(_s0.get("micGainDb", 0.0), _s0.get("autoGain", True))  # delas av inspelning och nivåmätare
rec = Recorder(gain)
monitor = MicMonitor(gain)
rec_meta: dict = {}


def _summary(m: dict) -> dict:
    return {k: m.get(k) for k in ("id", "title", "createdAt", "durationMs", "status", "error", "protocolStatus")} | {"hasProtocol": bool(m.get("protocol"))}


@app.get("/", response_class=HTMLResponse)
def index():
    return resource("ui/index.html").read_text(encoding="utf-8")


@app.get("/api/state")
def state():
    return {
        "meetings": [_summary(m) for m in store.list_meetings()],
        "job": dict(jobs.current),
        "recording": {"active": rec.active, "paused": rec.paused, "elapsed": rec.elapsed(), "level": rec.level, "id": rec_meta.get("id"), "gainDb": round(gain.current_db, 1)},
        "models": models.status(),
        "settings": store.load_settings(),
        "voices": [{"name": v["name"], "samples": v["samples"], "updatedAt": v.get("updatedAt")} for v in store.load_voices()],
        "desktop": dict(desktop.status),
    }


@app.get("/api/mics")
def mics():
    return list_mics()


class Monitor(BaseModel):
    device: int | None = None


@app.post("/api/mics/monitor")
def monitor_start(body: Monitor):
    if not rec.active:  # under inspelning visas inspelningens egen nivå
        monitor.start(body.device)
    return mic_level()


@app.get("/api/mics/level")
def mic_level():
    if rec.active:
        return {"level": 0.0 if rec.paused else rec.level, "error": None, "active": True, "gainDb": round(gain.current_db, 1)}
    return monitor.poll() | {"gainDb": round(gain.current_db, 1)}


@app.delete("/api/mics/monitor")
def monitor_stop():
    monitor.stop()
    return {"ok": True}


# ---------- Inspelning ----------
class StartRec(BaseModel):
    expectedSpeakers: int | None = None


@app.post("/api/record/start")
def record_start(body: StartRec):
    mid = store.new_id()
    monitor.stop()
    try:
        rec.start(store.audio_path(mid), device=store.load_settings().get("micDevice"))
    except Exception as e:
        raise HTTPException(400, f"Mikrofonen kunde inte startas: {e}")
    n = body.expectedSpeakers
    rec_meta.clear()
    rec_meta.update(id=mid, expectedSpeakers=n if n and 1 < n < 20 else None)
    return {"id": mid}


@app.post("/api/record/pause")
def record_pause():
    rec.pause()
    return {"ok": True}


@app.post("/api/record/resume")
def record_resume():
    rec.resume()
    return {"ok": True}


def _new_meeting(mid: str, duration_s: float, expected=None, title=None) -> dict:
    now = time.localtime()
    m = {
        "id": mid, "title": title or time.strftime("Möte %d %b %H:%M", now), "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S", now),
        "durationMs": int(duration_s * 1000), "status": "recorded", "utterances": [], "speakerNames": {}, "chat": [],
        "protocol": None, "expectedSpeakers": expected,
    }
    store.save_meeting(m)
    if models.model_path("whisper-" + store.load_settings().get("whisper", "small")) and models.model_path("segmentation") and models.model_path("embedding"):
        jobs.enqueue(mid)
    return m


@app.post("/api/record/stop")
def record_stop():
    if not rec.active:
        raise HTTPException(400, "Ingen inspelning pågår.")
    dur = rec.stop()
    return _summary(_new_meeting(rec_meta["id"], dur, rec_meta.get("expectedSpeakers")))


@app.post("/api/import")
async def import_audio(file: UploadFile):
    """Läs in en befintlig ljudfil (wav, mp3, m4a …) i stället för att spela in."""
    mid = store.new_id()
    tmp = store.audio_path(mid).with_suffix(Path(file.filename or "x.wav").suffix or ".bin")
    with open(tmp, "wb") as f:
        shutil.copyfileobj(file.file, f)
    try:
        import wave
        import numpy as np
        from .recorder import decode_any

        audio = decode_any(tmp)
        with wave.open(str(store.audio_path(mid)), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    except Exception as e:
        raise HTTPException(400, f"Filen kunde inte läsas som ljud: {e}")
    finally:
        if tmp != store.audio_path(mid):
            tmp.unlink(missing_ok=True)
    title = Path(file.filename or "").stem or None
    return _summary(_new_meeting(mid, len(audio) / 16000, None, title))


# ---------- Möten ----------
@app.get("/api/meetings/{mid}")
def get_meeting(mid: str):
    m = store.get_meeting(mid)
    if not m:
        raise HTTPException(404, "Mötet finns inte.")
    return m


class PatchMeeting(BaseModel):
    title: str | None = None
    speakerNames: dict[str, str] | None = None


@app.patch("/api/meetings/{mid}")
def patch_meeting(mid: str, body: PatchMeeting):
    m = store.get_meeting(mid)
    if not m:
        raise HTTPException(404, "Mötet finns inte.")
    fields = {}
    if body.title is not None:
        fields["title"] = body.title[:200]
    if body.speakerNames is not None:
        old = m.get("speakerNames") or {}
        new = {k: v.strip()[:80] for k, v in body.speakerNames.items()}
        fields["speakerNames"] = new
        changed = [k for k, v in new.items() if v and v != old.get(k)]
        if changed:  # lär in rösterna för rättade namn i bakgrunden
            def learn():
                try:
                    audio = read_wav(store.audio_path(mid))
                    for k in changed:
                        voices.learn_from_correction(audio, m["utterances"], k, new[k])
                except Exception:
                    pass
            threading.Thread(target=learn, daemon=True).start()
    return store.patch_meeting(mid, **fields)


@app.delete("/api/meetings/{mid}")
def delete_meeting(mid: str):
    store.delete_meeting(mid)
    return {"ok": True}


@app.post("/api/meetings/{mid}/process")
def process(mid: str):
    store.patch_meeting(mid, status="recorded", error=None)
    jobs.enqueue(mid)
    return {"ok": True}


@app.post("/api/meetings/{mid}/protocol")
def protocol(mid: str):
    store.patch_meeting(mid, protocolStatus="queued", protocolError=None)
    jobs.enqueue(mid, "protocol")
    return {"ok": True}


@app.get("/api/meetings/{mid}/audio")
def audio(mid: str):
    p = store.audio_path(mid)
    if not p.exists():
        raise HTTPException(404, "Ljudet finns inte.")
    return FileResponse(p, media_type="audio/wav")


class ExportReq(BaseModel):
    what: str = "protocol"  # "protocol" eller "text"
    fmt: str = "txt"  # "docx", "pdf" eller "txt"
    open: bool = True


@app.post("/api/meetings/{mid}/export")
def export(mid: str, body: ExportReq | None = None):
    body = body or ExportReq()
    m = store.get_meeting(mid)
    if not m:
        raise HTTPException(404, "Mötet finns inte.")
    try:
        p = exporter.export(m, body.what, body.fmt)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    if body.open:
        exporter.open_file(p)
    return {"path": str(p)}


# ---------- Frågor ----------
class Ask(BaseModel):
    question: str
    meetingId: str | None = None
    history: list[dict] = []


@app.post("/api/ask")
def ask(body: Ask):
    qid = uuid.uuid4().hex
    jobs.answers[qid] = {"text": "", "done": False, "error": None}
    key = store.load_settings().get("llm", "gemma-3-4b")

    def run():
        try:
            if body.meetingId:
                m = store.get_meeting(body.meetingId)
                scope, history = [m], (m.get("chat") or [])
            else:
                scope, history = [m for m in store.list_meetings() if m.get("status") == "done"], body.history
            ans = llm.ask(key, scope, history, body.question, lambda t: jobs.answers[qid].update(text=t))
            jobs.answers[qid].update(text=ans, done=True)
            if body.meetingId:
                m = store.get_meeting(body.meetingId)
                store.patch_meeting(body.meetingId, chat=(m.get("chat") or []) + [
                    {"role": "user", "text": body.question}, {"role": "assistant", "text": ans}])
        except Exception as e:
            jobs.answers[qid].update(done=True, error=str(e))

    threading.Thread(target=run, daemon=True).start()
    return {"id": qid}


@app.get("/api/ask/{qid}")
def ask_poll(qid: str):
    a = jobs.answers.get(qid)
    if not a:
        raise HTTPException(404)
    return a


@app.post("/api/ask/stop")
def ask_stop():
    llm.stop()
    return {"ok": True}


@app.delete("/api/meetings/{mid}/chat")
def clear_chat(mid: str):
    store.patch_meeting(mid, chat=[])
    return {"ok": True}


# ---------- Modeller, inställningar, röster ----------
@app.post("/api/models/{key}/download")
def model_download(key: str):
    if key not in models.MODELS:
        raise HTTPException(404)
    models.download(key)
    return {"ok": True}


@app.delete("/api/models/{key}")
def model_delete(key: str):
    models.delete(key)
    return {"ok": True}


@app.post("/api/settings")
def settings(body: dict):
    s = store.load_settings()
    for k in ("whisper", "llm", "micDevice", "micGainDb", "autoGain"):
        if k in body:
            s[k] = body[k]
    if "micGainDb" in body or "autoGain" in body:  # gäller direkt, även mitt i en inspelning
        gain.configure(float(s.get("micGainDb") or 0.0), bool(s.get("autoGain", True)))
    return store.save_settings(s)


@app.delete("/api/voices/{name}")
def voice_delete(name: str):
    voices.forget_voice(name)
    return {"ok": True}
