"""Tal till text med KB-Whisper via faster-whisper (CTranslate2, går bra på vanlig processor)."""
import numpy as np

from .models import model_path

_model = None
_model_key = None


def _get(key: str):
    global _model, _model_key
    if _model is None or _model_key != key:
        from faster_whisper import WhisperModel

        p = model_path(key)
        if p is None:
            raise RuntimeError("Talmodellen är inte nedladdad. Öppna Inställningar.")
        _model = WhisperModel(str(p), device="cpu", compute_type="int8")
        _model_key = key
    return _model


def transcribe(audio: np.ndarray, key: str, on_progress) -> list[dict]:
    model = _get(key)
    total = max(1.0, len(audio) / 16000)
    segments, _info = model.transcribe(
        audio,
        language="sv",
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,  # minskar risken att samma mening upprepas
        initial_prompt="Mötesanteckningar. Jag heter Anna. Jag heter Erik. Beslut, åtgärder, budget.",
    )
    out = []
    for s in segments:  # genereras medan modellen arbetar
        text = s.text.strip()
        if text:
            out.append({"start": float(s.start), "end": float(s.end), "text": text})
        on_progress(min(0.99, s.end / total))
    return out
