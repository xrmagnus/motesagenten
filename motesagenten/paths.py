import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """%LOCALAPPDATA%\\MotesAgenten på Windows, ~/.motesagenten annars."""
    base = os.environ.get("LOCALAPPDATA")
    d = Path(base) / "MotesAgenten" if base else Path.home() / ".motesagenten"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource(rel: str) -> Path:
    """Filer som följer med programmet (fungerar även i PyInstaller-paketet)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    p = base / "motesagenten" / rel
    return p if p.exists() else Path(__file__).resolve().parent / rel
