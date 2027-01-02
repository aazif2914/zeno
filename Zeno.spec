# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for ZENO.exe (Windows one-click desktop app).

Build:  pip install pyinstaller && pyinstaller Zeno.spec
Output: dist/Zeno/Zeno.exe  (windowed desktop app; double-click to open the
ZENO window. Terminal commands remain available via `python main.py ...`.)
The spec bundles the zeno package, the pywebview desktop shell, SAPI helper
scripts, assets and config examples. Edge TTS is bundled (its lazy import
in voice.py is otherwise missed, forcing the SAPI fallback); other
optional engines (piper/playwright/vosk) install on demand inside the
app's voice setup.
"""
from os import environ
from pathlib import Path
from importlib.util import find_spec
from runpy import run_path
from xml.etree import ElementTree
from PyInstaller.utils.hooks import collect_all, collect_submodules

if find_spec("pytesseract") is None:
    raise RuntimeError("Install requirements-companion.txt before building the Windows package (pytesseract is required).")
for module in ("kokoro_onnx", "onnxruntime", "espeakng_loader", "phonemizer"):
    if find_spec(module) is None:
        raise RuntimeError(f"Missing {module}. Install requirements-companion.txt before building.")
prepare = run_path(str(Path(SPECPATH) / "scripts/prepare_kokoro.py"))["prepare"]
kokoro_assets = prepare(Path(SPECPATH) / "build/kokoro")

_webview_datas, _webview_binaries, _webview_hidden = collect_all("webview")
# Edge TTS is imported lazily inside voice.py, so PyInstaller misses it
# without an explicit collect: the frozen exe then silently fell back to
# the slow/robotic SAPI voice (and flashed PowerShell) on every reply.
_edge_datas, _edge_binaries, _edge_hidden = collect_all("edge_tts")
def _safe_collect(pkg: str):
    try:
        return collect_all(pkg)
    except Exception:
        return [], [], []


_yt_api_datas, _yt_api_binaries, _yt_api_hidden = _safe_collect("youtube_transcript_api")
_pypdf_datas, _pypdf_binaries, _pypdf_hidden = _safe_collect("pypdf")
_espeak_datas, _espeak_binaries, _espeak_hidden = _safe_collect("espeakng_loader")

datas = [
    ("android/app/build/outputs/apk/debug/app-debug.apk", "android/app/build/outputs/apk/debug"),
    ("zeno/ui", "zeno/ui"),
    ("zeno/connect/portal.html", "zeno/connect"),
    ("assets/fonts", "assets/fonts"),
    ("assets/mark.svg", "assets"),
    ("assets/core.svg", "assets"),
    ("assets/hey_zeno.npz", "assets"),
    ("assets/logo.png", "assets"),
    ("assets/zeno.ico", "assets"),
    ("config/config.example.json", "config"),
    ("config/persona.md", "config"),
    ("config/voices.example.json", "config"),
    ("zeno/agent_playbooks", "zeno/agent_playbooks"),
    ("deploy/ZenO_Kaggle_2xT4_Flagship.ipynb", "deploy"),
    ("deploy/ZenO_Colab_GPU_Server.ipynb", "deploy"),
    ("deploy/ZenO_Colab_Media_Worker.ipynb", "deploy"),
    ("zeno/sapi_synth.ps1", "zeno"),
    ("zeno/sapi_worker.ps1", "zeno"),
    ("zeno/sapi_reco.ps1", "zeno"),
    ("zeno/uia_buttons.ps1", "zeno"),
    ("README.md", "."),
    ("docs/USAGE.md", "docs"),
    ("docs/connect-protocol.md", "docs"),
]
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
datas += collect_data_files('faster_whisper')
datas += collect_data_files('kokoro_onnx')
datas += [(str(p), "kokoro_models") for p in kokoro_assets]
datas.append(("docs/voice-licenses", "docs/voice-licenses"))
if model := environ.get("ZENO_BUNDLE_WAKE_MODEL"):
    model_path = Path(model)
    if not (model_path / "LICENSE").is_file() or not (model_path / "am/final.mdl").is_file():
        raise ValueError("The bundled Vosk model requires its files and Apache license.")
    datas.append((str(model_path), "vosk_model"))
datas += _webview_datas + _edge_datas + _yt_api_datas + _pypdf_datas + _espeak_datas
hidden = (collect_submodules("zeno")
          + ["pyautogui", "pygetwindow", "PIL.Image", "PIL.ImageDraw", "sounddevice", "miniaudio",
             "yt_dlp", "discord", "openpyxl", "reportlab", "docx", "pptx"]
          + _webview_hidden + _edge_hidden + _yt_api_hidden + _pypdf_hidden + _espeak_hidden)

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=(_webview_binaries + _edge_binaries + _yt_api_binaries + _pypdf_binaries
              + _espeak_binaries + collect_dynamic_libs("vosk")),
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib"],
    noarchive=False,
)
pyz = PYZ(a.pure)

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

installer_identity = ElementTree.parse(Path(SPECPATH) / "installer/ZenoSetup.manifest").find("{*}assemblyIdentity")
product_version = installer_identity.attrib["version"]
version_tuple = tuple(int(part) for part in product_version.split("."))
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_tuple, prodvers=version_tuple,
                      mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "Zeno desktop companion"),
            StringStruct("FileVersion", product_version),
            StringStruct("OriginalFilename", "Zeno.exe"),
            StringStruct("ProductName", "Zeno"),
            StringStruct("ProductVersion", product_version),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Zeno",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon="assets/zeno.ico",
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Zeno",
)
