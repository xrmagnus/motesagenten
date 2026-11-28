# PyInstaller: bygger mappen dist/MotesAgenten med MotesAgenten.exe
from PyInstaller.utils.hooks import collect_all

datas, binaries, hidden = [("motesagenten/ui", "motesagenten/ui")], [], []
for pkg in ["faster_whisper", "ctranslate2", "sherpa_onnx", "llama_cpp", "webview", "av", "onnxruntime", "tokenizers", "sounddevice", "_sounddevice_data", "uvicorn", "docx", "fpdf", "pystray"]:
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h

a = Analysis(["run.py"], datas=datas, binaries=binaries, hiddenimports=hidden + ["motesagenten.server", "motesagenten.desktop", "pystray._win32", "PIL.ImageDraw"], excludes=["tkinter", "matplotlib", "torch"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MotesAgenten", console=False, icon="installer/icon.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="MotesAgenten")
