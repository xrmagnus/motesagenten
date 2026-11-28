"""
Vem sa vad?
1. sherpa-onnx (pyannote + WeSpeaker) delar upp ljudet efter röst.
2. Varje textbit från Whisper får den talare som pratade mest under biten.
3. Talarna får namn från presentationsrundan ("Jag heter Anna") och från röster som sparats på tidigare möten.
4. Namngivna röster sparas, så appen känner igen dem nästa gång.
"""
import re
import time

import numpy as np

from .models import model_path
from .store import load_voices, save_voices

SR = 16000
KNOWN_VOICE = 0.55  # likhet som krävs för att känna igen en sparad röst

INTRO = re.compile(
    r"(?:[Jj]ag heter|[Mm]itt namn är|[Jj]ag är)\s+([A-ZÅÄÖÉ][a-zåäöéü]+(?:\s+[A-ZÅÄÖÉ][a-zåäöéü]+)?)"
    r"|([A-ZÅÄÖÉ][a-zåäöéü]+)\s+(?:heter jag|här)\b"
)
NOT_NAMES = {"Och", "Det", "Jag", "Vi", "Här", "Ja", "Nej", "Bra", "Okej", "Hej", "Så"}


def intro_name(text: str) -> str | None:
    m = INTRO.search(text)
    name = ((m.group(1) or m.group(2)) if m else "") or ""
    name = name.strip()
    if not name or name.split()[0] in NOT_NAMES:
        return None
    return name


_extractor = None


def _embedder():
    global _extractor
    if _extractor is None:
        import sherpa_onnx

        p = model_path("embedding")
        if p is None:
            raise RuntimeError("Röstmodellen är inte nedladdad. Öppna Inställningar.")
        _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(p), num_threads=4))
    return _extractor


def embed(audio: np.ndarray) -> np.ndarray | None:
    if len(audio) < SR * 0.6:
        return None
    ex = _embedder()
    st = ex.create_stream()
    st.accept_waveform(SR, audio)
    st.input_finished()
    v = np.array(ex.compute(st), dtype=np.float32)
    return v / (np.linalg.norm(v) or 1)


def _norm(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) or 1)


def diarize_audio(audio: np.ndarray, num_speakers: int | None, on_progress) -> list[tuple[float, float, int]]:
    import sherpa_onnx

    seg, emb = model_path("segmentation"), model_path("embedding")
    if seg is None or emb is None:
        raise RuntimeError("Röstmodellerna är inte nedladdade. Öppna Inställningar.")
    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(seg)), num_threads=4),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(emb), num_threads=4),
        clustering=sherpa_onnx.FastClusteringConfig(num_clusters=num_speakers or -1, threshold=0.5),
        min_duration_on=0.3, min_duration_off=0.5,
    )
    sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)

    def cb(done, total):
        on_progress(done / max(1, total))
        return 0

    result = sd.process(audio, callback=cb).sort_by_start_time()
    return [(r.start, r.end, r.speaker) for r in result]


def assign(segments: list[dict], turns: list[tuple[float, float, int]]) -> list[int]:
    """Talare för varje Whisper-bit = den som pratar mest under biten (eller närmast i tid)."""
    out = []
    for s in segments:
        best, best_ov = -1, 0.0
        for a, b, spk in turns:
            ov = min(b, s["end"]) - max(a, s["start"])
            if ov > best_ov:
                best, best_ov = spk, ov
        if best < 0 and turns:
            mid = (s["start"] + s["end"]) / 2
            best = min(turns, key=lambda t: abs((t[0] + t[1]) / 2 - mid))[2]
        out.append(max(best, 0))
    return out


def speaker_vectors(audio: np.ndarray, turns, max_per_speaker=12) -> dict[int, np.ndarray]:
    """Medelröstavtryck per talare, från deras längsta inlägg."""
    by: dict[int, list] = {}
    for a, b, spk in sorted(turns, key=lambda t: t[0] - t[1]):  # längst först
        if len(by.setdefault(spk, [])) >= max_per_speaker:
            continue
        v = embed(audio[int(a * SR): int(min(b, a + 10) * SR)])
        if v is not None:
            by[spk].append(v)
    return {k: _norm(np.mean(v, axis=0)) for k, v in by.items() if v}


def learn_voice(name: str, vec: np.ndarray, weight: float = 1.0):
    name = name.strip()
    if not name:
        return
    voices = load_voices()
    for v in voices:
        if v["name"].lower() == name.lower():
            n = min(v["samples"], 20)
            v["vec"] = _norm((np.array(v["vec"]) * n + vec * weight) / (n + weight)).tolist()
            v["samples"] += weight
            v["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            break
    else:
        voices.append({"name": name, "vec": _norm(vec).tolist(), "samples": weight, "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S")})
    save_voices(voices)


def forget_voice(name: str):
    save_voices([v for v in load_voices() if v["name"] != name])


def identify(audio: np.ndarray, segments: list[dict], num_speakers: int | None, on_progress):
    """Returnerar (yttranden, namn per talarbokstav)."""
    turns = diarize_audio(audio, num_speakers, lambda p: on_progress(p * 0.8))
    if not turns:
        turns = [(0.0, len(audio) / SR, 0)]
    # Talarna numreras i den ordning de först pratar: A, B, C …
    order = []
    for _, _, spk in turns:
        if spk not in order:
            order.append(spk)
    letter = {spk: chr(65 + i) for i, spk in enumerate(order)}
    seg_spk = assign(segments, turns)

    names: dict[str, str] = {letter[s]: "" for s in order}
    used: set[str] = set()
    # 1. Presentationsrundan (första tio minuterna)
    votes: dict[str, dict[str, int]] = {}
    for s, spk in zip(segments, seg_spk):
        if s["start"] > 600:
            break
        n = intro_name(s["text"])
        if n:
            votes.setdefault(letter[spk], {}).setdefault(n, 0)
            votes[letter[spk]][n] += 1
    for l, v in votes.items():
        n = max(v.items(), key=lambda kv: kv[1])[0]
        if n.lower() not in used:
            names[l] = n
            used.add(n.lower())

    # 2. Sparade röster
    on_progress(0.85)
    vecs = speaker_vectors(audio, turns)
    saved = load_voices()
    for spk, v in vecs.items():
        l = letter[spk]
        if names[l]:
            continue
        best, bs = None, -1.0
        for p in saved:
            if p["name"].lower() in used:
                continue
            sim = float(np.dot(v, _norm(p["vec"])))
            if sim > bs:
                best, bs = p["name"], sim
        if best and bs >= KNOWN_VOICE:
            names[l] = best
            used.add(best.lower())

    # 3. Lär in rösterna för namnen vi har
    for spk, v in vecs.items():
        if names[letter[spk]]:
            learn_voice(names[letter[spk]], v)

    # 4. Slå ihop efterföljande bitar från samma talare
    utts: list[dict] = []
    for s, spk in zip(segments, seg_spk):
        l = letter[spk]
        if utts and utts[-1]["speaker"] == l and s["start"] * 1000 - utts[-1]["end"] < 2000:
            utts[-1]["text"] += " " + s["text"]
            utts[-1]["end"] = s["end"] * 1000
        else:
            utts.append({"speaker": l, "text": s["text"], "start": s["start"] * 1000, "end": s["end"] * 1000})
    on_progress(1.0)
    return utts, names


def learn_from_correction(audio: np.ndarray, utterances: list[dict], letter: str, name: str):
    vs = []
    for u in [u for u in utterances if u["speaker"] == letter][:12]:
        v = embed(audio[int(u["start"] / 1000 * SR): int(min(u["end"], u["start"] + 10000) / 1000 * SR)])
        if v is not None:
            vs.append(v)
    if vs:
        learn_voice(name, _norm(np.mean(vs, axis=0)), 2.0)
