"""
Modellerna som körs på datorn. De laddas ner en gång till datamappen.
Allt är öppna modeller utan kostnad.
"""
import tarfile
import threading
import urllib.request
from pathlib import Path

from .paths import sub

GH = "https://github.com/k2-fsa/sherpa-onnx/releases/download"

MODELS = {
    # Tal till text: Kungliga bibliotekets svenska Whisper i CTranslate2-format (faster-whisper)
    "whisper-small": {"name": "KB-Whisper small", "purpose": "Tal till text, snabb", "sizeMb": 500, "hf": "KBLab/kb-whisper-small"},
    "whisper-medium": {"name": "KB-Whisper medium", "purpose": "Tal till text, bättre men långsammare", "sizeMb": 1550, "hf": "KBLab/kb-whisper-medium"},
    # Vem pratar när
    "segmentation": {"name": "Pyannote-segmentering", "purpose": "Hittar var talarbyten sker", "sizeMb": 6,
                     "url": f"{GH}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2", "file": "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"},
    "embedding": {"name": "Röstavtryck (WeSpeaker ResNet34)", "purpose": "Känner igen röster", "sizeMb": 27,
                  "url": f"{GH}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34.onnx", "file": "wespeaker_en_voxceleb_resnet34.onnx"},
    # Protokoll och frågor
    "gemma-3-4b": {"name": "Gemma 3 4B", "purpose": "Protokoll och frågor (8 GB minne räcker)", "sizeMb": 2490,
                   "hf": "unsloth/gemma-3-4b-it-GGUF", "hfFile": "gemma-3-4b-it-Q4_K_M.gguf"},
    "gemma-3-12b": {"name": "Gemma 3 12B", "purpose": "Bättre protokoll (kräver 16 GB minne)", "sizeMb": 7300,
                    "hf": "unsloth/gemma-3-12b-it-GGUF", "hfFile": "gemma-3-12b-it-Q4_K_M.gguf"},
}

_state: dict[str, dict] = {}
_lock = threading.Lock()


def model_dir(key: str) -> Path:
    return sub("modeller") / key


def model_path(key: str) -> Path | None:
    """Sökväg till den laddade modellen, eller None om den saknas."""
    info, d = MODELS[key], model_dir(key)
    if "hf" in info and "hfFile" not in info:
        return d if (d / "model.bin").exists() else None
    if "hfFile" in info:
        p = d / info["hfFile"]
    else:
        p = d / info["file"]
    return p if p.exists() else None


def status() -> dict:
    with _lock:
        st = {k: dict(v) for k, v in _state.items()}
    return {k: {**info, "have": model_path(k) is not None, **st.get(k, {})} for k, info in MODELS.items()}


def _set(key: str, **kw):
    with _lock:
        _state[key] = {**_state.get(key, {}), **kw}


def _download_url(url: str, dest: Path, key: str):
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if total:
                _set(key, progress=done / total)
    tmp.replace(dest)


def _download(key: str):
    info, d = MODELS[key], model_dir(key)
    d.mkdir(parents=True, exist_ok=True)
    try:
        _set(key, active=True, progress=0.0, error=None)
        if "url" in info:
            name = info["url"].rsplit("/", 1)[1]
            dest = d / name
            _download_url(info["url"], dest, key)
            if name.endswith(".tar.bz2"):
                with tarfile.open(dest) as t:
                    t.extractall(d, filter="data")
                dest.unlink()
        else:
            from huggingface_hub import hf_hub_download, snapshot_download
            from tqdm.auto import tqdm as _tqdm

            outer_key = key

            class Progress(_tqdm):  # huggingface_hub rapporterar förlopp via tqdm
                def update(self, n=1):
                    r = super().update(n)
                    if self.total:
                        _set(outer_key, progress=min(0.99, self.n / self.total))
                    return r

            if "hfFile" in info:
                hf_hub_download(info["hf"], info["hfFile"], local_dir=d, tqdm_class=Progress)
            else:
                # Bara CTranslate2-filerna som faster-whisper behöver
                snapshot_download(info["hf"], local_dir=d, tqdm_class=Progress,
                                  allow_patterns=["model.bin", "config.json", "tokenizer.json", "vocabulary.*", "preprocessor_config.json"])
        if model_path(key) is None:
            raise RuntimeError("Filen kom inte fram som väntat.")
        _set(key, active=False, progress=1.0)
    except Exception as e:  # visas i Inställningar
        _set(key, active=False, progress=0.0, error=f"Nedladdningen misslyckades: {e}")


def download(key: str):
    if _state.get(key, {}).get("active"):
        return
    threading.Thread(target=_download, args=(key,), daemon=True).start()


def delete(key: str):
    import shutil
    shutil.rmtree(model_dir(key), ignore_errors=True)
    _set(key, progress=0.0, error=None)
