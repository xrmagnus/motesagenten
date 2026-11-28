"""Protokoll och frågor med en språkmodell som körs på datorn (llama.cpp)."""
import json
import os
import re
import threading
import time

from .models import model_path

N_CTX = 16384
CHUNK_CHARS = 24000  # ungefär 7 000 token svensk text

_llm = None
_llm_key = None
_lock = threading.Lock()
_stop = threading.Event()

SYS = "Du är en noggrann svensk mötessekreterare. Skriv korrekt och enkel svenska. Hitta aldrig på något som inte står i underlaget."


def _get(key: str):
    global _llm, _llm_key
    if _llm is None or _llm_key != key:
        from llama_cpp import Llama

        p = model_path(key)
        if p is None:
            raise RuntimeError("Språkmodellen är inte nedladdad. Öppna Inställningar.")
        _llm = Llama(model_path=str(p), n_ctx=N_CTX, n_threads=max(2, (os.cpu_count() or 4) - 1), verbose=False)
        _llm_key = key
    return _llm


def get_model(key: str):
    with _lock:
        return _get(key)


def stop():
    _stop.set()


def chat(key: str, messages: list[dict], max_tokens: int, on_text=None) -> str:
    with _lock:  # en fråga i taget
        _stop.clear()
        llm = _get(key)
        acc = ""
        for part in llm.create_chat_completion(messages=messages, max_tokens=max_tokens, temperature=0.3, stream=True):
            delta = part["choices"][0].get("delta", {}).get("content") or ""
            acc += delta
            if on_text and delta:
                on_text(acc)
            if _stop.is_set():
                break
        return acc.strip()


def fmt_time(ms: float) -> str:
    s = int(ms // 1000)
    h, m, x = s // 3600, s // 60 % 60, s % 60
    return (f"{h}:{m:02d}" if h else f"{m:02d}") + f":{x:02d}"


def label(m: dict, letter: str) -> str:
    return (m.get("speakerNames") or {}).get(letter, "").strip() or f"Talare {letter}"


def transcript_text(m: dict) -> str:
    return "\n".join(f"[{fmt_time(u['start'])}] {label(m, u['speaker'])}: {u['text']}" for u in m.get("utterances", []))


def chunks(text: str, size: int = CHUNK_CHARS) -> list[str]:
    out, cur = [], ""
    for line in text.split("\n"):
        if cur and len(cur) + len(line) > size:
            out.append(cur)
            cur = ""
        cur += line + "\n"
    if cur:
        out.append(cur)
    return out


def _json(text: str) -> dict:
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise RuntimeError("Språkmodellen gav inget läsbart svar. Försök igen.")
    raw = text[a: b + 1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return json.loads(re.sub(r",\s*([}\]])", r"\1", raw))  # små modeller lämnar ibland ett kommatecken för mycket


def make_protocol(key: str, m: dict, on_step, on_progress=None) -> dict:
    """on_progress(0–1) uppskattar hur långt arbetet kommit. Varje del räknas lika, och inom en del
    räknas den text modellen skrivit hittills mot en ungefärlig längd."""
    on_progress = on_progress or (lambda p: None)
    get_model(key)  # laddas först, så att den tiden inte räknas som skrivande
    parts = chunks(transcript_text(m))
    notes = parts[0] if parts else ""
    total = len(parts) + 1 if len(parts) > 1 else 1

    def part_progress(i: int, expected_chars: int):
        return lambda acc: on_progress(min(0.99, (i + min(0.95, len(acc) / expected_chars)) / total))

    if len(parts) > 1:
        ns = []
        for i, p in enumerate(parts):
            on_step(f"Läser del {i + 1} av {len(parts)}")
            on_progress(i / total)
            ns.append(chat(key, [{"role": "system", "content": SYS}, {"role": "user", "content":
                f"Här är del {i + 1} av ett mötestranskript. Skriv korta stödanteckningar: vad som diskuterades och av vem, beslut, och vem som ska göra vad och när. Behåll tidsmarkeringar [mm:ss].\n\n{p}"}], 900,
                part_progress(i, 1800)))
        notes = "\n".join(f"--- Del {i + 1} ---\n{n}" for i, n in enumerate(ns))
    on_step("Skriver protokollet")
    on_progress((total - 1) / total)
    people = ", ".join(label(m, l) for l in sorted((m.get("speakerNames") or {}).keys()))
    out = chat(key, [{"role": "system", "content": SYS}, {"role": "user", "content": f"""Skriv ett mötesprotokoll utifrån underlaget. Mötet hette "{m['title']}" och var {fmt_time(m.get('durationMs', 0))} långt.
Deltagare: {people}.

Svara bara med JSON i exakt denna form:
{{"titel": "kort rubrik", "deltagare": ["..."], "sammanfattning": "3-5 meningar", "punkter": [{{"rubrik": "...", "text": "1-3 meningar", "tid": "mm:ss"}}], "beslut": ["..."], "atgarder": [{{"vad": "...", "vem": "namn eller Ej angivet", "nar": "datum eller Ej angivet"}}], "oppna_fragor": ["..."], "nasta_mote": ""}}

Underlag:
{notes}"""}], 2000, part_progress(total - 1, 2500))
    on_progress(1.0)
    p = _json(out)
    p["skapad"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return p


def protocol_text(m: dict) -> str:
    p = m.get("protocol") or {}
    L = [f"PROTOKOLL – {p.get('titel') or m['title']}", f"Längd: {fmt_time(m.get('durationMs', 0))}"]
    if p.get("deltagare"):
        L.append("Närvarande: " + ", ".join(p["deltagare"]))
    L += ["", "SAMMANFATTNING", p.get("sammanfattning", "")]
    for i, x in enumerate(p.get("punkter") or []):
        L += ["", f"§ {i + 1} {x.get('rubrik', '')}", x.get("text", "")]
    for title, key in (("BESLUT", "beslut"), ("ÖPPNA FRÅGOR", "oppna_fragor")):
        if p.get(key):
            L += ["", title] + [f"• {b}" for b in p[key]]
    if p.get("atgarder"):
        L += ["", "ÅTGÄRDER"] + [f"• {a.get('vad')} – {a.get('vem') or 'Ej angivet'} – {a.get('nar') or 'Ej angivet'}" for a in p["atgarder"]]
    if p.get("nasta_mote"):
        L += ["", f"Nästa möte: {p['nasta_mote']}"]
    return "\n".join(L)


def _relevant(meetings: list[dict], question: str, budget: int = 36000) -> str:
    words = re.findall(r"[a-zåäöé0-9]{3,}", question.lower())
    pieces = []
    for m in meetings:
        head = f'Möte "{m["title"]}" ({m.get("createdAt", "")[:10]})'
        for c in chunks(transcript_text(m), 3000):
            low = c.lower()
            pieces.append((sum(w in low for w in words), len(pieces), f"{head}:\n{c}"))
        if m.get("protocol"):
            pieces.append((0.5, len(pieces), f"{head}, protokoll:\n{protocol_text(m)}"))
    picked, used = [], 0
    for score, order, text in sorted(pieces, key=lambda p: -p[0]):
        if used + len(text) <= budget:
            picked.append((order, text))
            used += len(text)
    return "\n\n".join(t for _, t in sorted(picked))


def ask(key: str, meetings: list[dict], history: list[dict], question: str, on_text=None) -> str:
    system = f"""{SYS} Du svarar på frågor om vad som sades på möten. Svara kort. Säg vem som sa det och ange tidsmarkeringen i formen [mm:ss] precis som i underlaget, så att man kan klicka på den och lyssna. Gäller svaret ett visst möte bland flera, skriv mötets namn före tidsmarkeringen. Om svaret inte finns i underlaget, säg det.

Underlag:
{_relevant(meetings, question)}"""
    msgs = [{"role": "system", "content": system}]
    msgs += [{"role": h["role"], "content": h["text"]} for h in history[-6:]]
    msgs.append({"role": "user", "content": question})
    return chat(key, msgs, 700, on_text)
