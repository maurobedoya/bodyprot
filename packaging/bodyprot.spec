# PyInstaller spec for the BodyProt desktop app. Run through packaging/build.py, which prepares
# packaging/stage/ (demo seed, tiktoken cache, icons) and builds frontend/dist first.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
STAGE = Path(SPECPATH) / "stage"
CONSOLE = os.environ.get("BODYPROT_CONSOLE", "0") == "1"

icon = None
if sys.platform == "win32":
    icon = str(STAGE / "bodyprot.ico")
elif sys.platform == "darwin":
    icon = str(STAGE / "bodyprot.icns")

hidden = (
    collect_submodules("app")
    + collect_submodules("uvicorn")
    + collect_submodules("tiktoken_ext")
    + ["tiktoken_ext.openai_public", "aiosqlite", "multipart", "python_multipart", "sklearn.feature_extraction.text"]
)
if sys.platform in ("win32", "darwin"):
    hidden += collect_submodules("webview")

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend_dist"),
    (str(STAGE / "demo_seed"), "demo_seed"),
    (str(STAGE / "tiktoken_cache"), "tiktoken_cache"),
]
datas += collect_data_files("certifi")

a = Analysis(
    [str(ROOT / "backend" / "bodyprot_app.py")],
    pathex=[str(ROOT / "backend")],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "pytest_asyncio", "tkinter", "matplotlib", "IPython", "notebook", "PyQt5", "PyQt6", "PySide2", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BodyProt",
    debug=False,
    strip=False,
    upx=False,
    console=CONSOLE,
    icon=icon,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="BodyProt")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="BodyProt.app",
        icon=icon,
        bundle_identifier="ai.bodyprot.app",
        info_plist={
            "CFBundleShortVersionString": os.environ.get("BODYPROT_VERSION", "0.1.0"),
            "CFBundleVersion": os.environ.get("BODYPROT_VERSION", "0.1.0"),
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
