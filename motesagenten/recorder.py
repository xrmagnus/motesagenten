"""Inspelning från datorns mikrofon till WAV (16 kHz, mono) — det format Whisper och röstmodellerna vill ha."""
import threading
import time
import wave
from pathlib import Path

import numpy as np

SR = 16000


def level_of(mono: np.ndarray) -> float:
    """Ljudnivå 0–1 på en logaritmisk skala (-60 dB … 0 dB), som en vanlig nivåmätare."""
    rms = float(np.sqrt(np.mean(np.square(mono, dtype=np.float64)))) if len(mono) else 0.0
    db = 20 * np.log10(max(rms, 1e-6))
    return float(min(1.0, max(0.0, (db + 60) / 60)))


class Recorder:
    def __init__(self):
        self._stream = None
        self._wav: wave.Wave_write | None = None
        self._lock = threading.Lock()
        self.path: Path | None = None
        self.started = 0.0
        self.paused_total = 0.0
        self._paused_at: float | None = None
        self.level = 0.0
        self.error: str | None = None

    @property
    def active(self) -> bool:
        return self._stream is not None

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    def elapsed(self) -> float:
        if not self.active:
            return 0.0
        now = self._paused_at or time.time()
        return now - self.started - self.paused_total

    def start(self, path: Path, device=None):
        import sounddevice as sd

        if self.active:
            raise RuntimeError("En inspelning pågår redan.")
        self.path, self.error, self.level = path, None, 0.0
        self._wav = wave.open(str(path), "wb")
        self._wav.setnchannels(1)
        self._wav.setsampwidth(2)
        self._wav.setframerate(SR)

        def cb(indata, frames, t, status):
            mono = indata[:, 0] if indata.ndim > 1 else indata
            self.level = level_of(mono)
            if self._paused_at is None:
                pcm = (np.clip(mono, -1, 1) * 32767).astype("<i2").tobytes()
                with self._lock:
                    if self._wav:
                        self._wav.writeframes(pcm)

        # Windows-mikrofoner kör ofta 48 kHz; PortAudio/WASAPI räknar om till 16 kHz åt oss
        self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", callback=cb, device=device, blocksize=1600)
        self._stream.start()
        self.started, self.paused_total, self._paused_at = time.time(), 0.0, None

    def pause(self):
        if self.active and self._paused_at is None:
            self._paused_at = time.time()

    def resume(self):
        if self._paused_at is not None:
            self.paused_total += time.time() - self._paused_at
            self._paused_at = None

    def stop(self) -> float:
        dur = self.elapsed()
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
        with self._lock:
            if self._wav:
                self._wav.close()
                self._wav = None
        self._paused_at = None
        return dur


class MicMonitor:
    """Lyssnar på en mikrofon utan att spela in, för nivåmätaren i Inställningar.
    Stängs av själv om ingen frågat efter nivån på några sekunder (t.ex. när man lämnat Inställningar)."""

    def __init__(self):
        self._stream = None
        self.device = None
        self.level = 0.0
        self.error: str | None = None
        self._last_poll = 0.0
        self._lock = threading.Lock()

    def start(self, device=None):
        try:
            import sounddevice as sd
        except Exception as e:
            self.error = f"Ljudet kunde inte startas: {e}"
            return

        with self._lock:
            if self._stream is not None and self.device == device:
                self._last_poll = time.time()
                return
            self._close()
            self.device, self.level, self.error = device, 0.0, None

            def cb(indata, frames, t, status):
                mono = indata[:, 0] if indata.ndim > 1 else indata
                self.level = level_of(mono)

            try:
                self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", callback=cb, device=device, blocksize=800)
                self._stream.start()
            except Exception as e:
                self._stream = None
                self.error = f"Kunde inte öppna mikrofonen: {e}"
            self._last_poll = time.time()
        threading.Thread(target=self._watchdog, daemon=True).start()

    def poll(self) -> dict:
        self._last_poll = time.time()
        return {"level": self.level if self._stream is not None else 0.0, "error": self.error, "active": self._stream is not None}

    def stop(self):
        with self._lock:
            self._close()

    def _close(self):
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self.level = 0.0

    def _watchdog(self):
        stream = self._stream
        while stream is not None and self._stream is stream:
            time.sleep(1)
            if time.time() - self._last_poll > 4:
                with self._lock:
                    if self._stream is stream:
                        self._close()
                return


def list_mics() -> list[dict]:
    out = []
    try:
        import sounddevice as sd

        default_in = sd.default.device[0]
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                out.append({"id": i, "name": d["name"], "default": i == default_in})
    except Exception:
        pass
    return out


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        data = w.readframes(w.getnframes())
        sr, ch = w.getframerate(), w.getnchannels()
    a = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != SR:  # enkel omsampling för inlästa filer
        idx = np.arange(0, len(a), sr / SR)
        a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
    return a


def decode_any(path: Path) -> np.ndarray:
    """Avkodar valfri ljud- eller videofil (mp3, m4a, mp4 …) till 16 kHz mono med PyAV."""
    import av

    out = []
    with av.open(str(path)) as c:
        res = av.AudioResampler(format="s16", layout="mono", rate=SR)
        for frame in c.decode(audio=0):
            for f in res.resample(frame):
                out.append(f.to_ndarray().reshape(-1))
        for f in res.resample(None):
            out.append(f.to_ndarray().reshape(-1))
    if not out:
        raise RuntimeError("Hittade inget ljud i filen.")
    return np.concatenate(out).astype(np.float32) / 32768
