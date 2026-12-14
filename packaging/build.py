"""Build the BodyProt desktop app and its installer for the OS this runs on.

    python packaging/build.py                 # frontend build + PyInstaller + installer
    python packaging/build.py --skip-frontend # reuse an existing frontend/dist
    python packaging/build.py --no-installer  # stop after PyInstaller (dist/BodyProt)

Run it with the Python that has backend/requirements.txt and packaging/requirements-build.txt
installed. PyInstaller does not cross-compile, so each installer is built on its own OS (the
GitHub Actions workflow .github/workflows/desktop.yml builds all three):

    Windows  Inno Setup 6 (iscc)         -> BodyProt-Setup-<v>-windows-x64.exe
    macOS    hdiutil (built in)          -> BodyProt-<v>-macos-<arch>.dmg
    Linux    appimagetool (if on PATH,   -> BodyProt-<v>-linux-x86_64.AppImage
             or APPIMAGETOOL=...)           and always BodyProt-<v>-linux-x86_64.tar.gz

Outputs go to --out (default: <repo>/dist_installers). Work files go to --work (default: <repo>/build).
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "packaging"
STAGE = PKG / "stage"
VERSION = "0.1.0"

# small demo files shipped with the app; PDFs are downloaded from inside the app
DEMO_FILES = ["manifest.json", "results.json", "comparison.json", "corpus_dois.txt", "BENCHMARK.md", "SELECTION.md"]


def run(cmd: list[str], **kw) -> None:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def build_frontend() -> None:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        sys.exit("npm not found: install Node 22+, or pass --skip-frontend with an existing frontend/dist")
    fe = ROOT / "frontend"
    if not (fe / "node_modules").is_dir():
        run([npm, "ci"], cwd=fe)
    run([npm, "run", "build"], cwd=fe)


def stage(version: str) -> None:
    if STAGE.exists():
        shutil.rmtree(STAGE)
    seed = STAGE / "demo_seed"
    seed.mkdir(parents=True)
    # one subfolder per demo (demo/<id>/manifest.json ...); an old flat demo/ is copied as is
    demo_root = ROOT / "demo"
    folders = [d for d in sorted(demo_root.iterdir()) if d.is_dir() and (d / "manifest.json").exists()]
    for folder in folders or [demo_root]:
        dest = seed / folder.name if folders else seed
        dest.mkdir(parents=True, exist_ok=True)
        for name in DEMO_FILES:
            src = folder / name
            if src.exists():
                shutil.copy2(src, dest / name)
    (seed / "VERSION").write_text(version, encoding="utf-8")

    # tiktoken downloads its encodings on first use: ship cl100k so token counts work offline
    cache = STAGE / "tiktoken_cache"
    cache.mkdir()
    os.environ["TIKTOKEN_CACHE_DIR"] = str(cache)
    import tiktoken

    tiktoken.get_encoding("cl100k_base")

    from PIL import Image

    # transparent, full-bleed desktop icon (scripts/make_icons.py)
    src = ROOT / "frontend" / "public" / "app-icon.png"
    img = Image.open(src).convert("RGBA")
    img.save(STAGE / "bodyprot.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    img.resize((512, 512), Image.LANCZOS).save(STAGE / "bodyprot.png")
    if sys.platform == "darwin":
        img.resize((1024, 1024), Image.LANCZOS).save(STAGE / "bodyprot.icns")


def pyinstaller(work: Path, version: str) -> Path:
    env = dict(os.environ, BODYPROT_VERSION=version)
    dist = work / "dist"
    run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", dist, "--workpath", work / "pyi",
         PKG / "bodyprot.spec"],
        cwd=ROOT,
        env=env,
    )
    return dist


def find_iscc() -> str | None:
    found = shutil.which("iscc") or shutil.which("ISCC")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if not base:
            continue
        for sub in ("Inno Setup 6", r"Programs\Inno Setup 6"):
            p = Path(base) / sub / "ISCC.exe"
            if p.exists():
                return str(p)
    return None


def installer_windows(dist: Path, out: Path, version: str) -> Path | None:
    iscc = find_iscc()
    if not iscc:
        print("Inno Setup (iscc) not found: install it from https://jrsoftware.org/isinfo.php "
              "(or `winget install JRSoftware.InnoSetup`), then rerun. Zipping the app folder instead.")
        return Path(shutil.make_archive(str(out / f"BodyProt-{version}-windows-x64"), "zip", dist, "BodyProt"))
    run([iscc, f"/DAppVersion={version}", f"/DSourceDir={dist / 'BodyProt'}", f"/DOutputDir={out}",
         f"/DIconFile={STAGE / 'bodyprot.ico'}", PKG / "windows" / "bodyprot.iss"])
    return out / f"BodyProt-Setup-{version}-windows-x64.exe"


def installer_macos(dist: Path, out: Path, version: str) -> Path:
    arch = "arm64" if platform.machine() == "arm64" else "x86_64"
    src = dist / "BodyProt.app"
    folder = dist / "dmg"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    run(["ditto", src, folder / "BodyProt.app"])
    (folder / "Applications").symlink_to("/Applications")
    dmg = out / f"BodyProt-{version}-macos-{arch}.dmg"
    dmg.unlink(missing_ok=True)
    run(["hdiutil", "create", "-volname", "BodyProt", "-srcfolder", folder, "-ov", "-format", "UDZO", dmg])
    return dmg


def installer_linux(dist: Path, out: Path, version: str) -> Path:
    tarball = Path(shutil.make_archive(str(out / f"BodyProt-{version}-linux-x86_64"), "gztar", dist, "BodyProt"))
    tool = os.environ.get("APPIMAGETOOL") or shutil.which("appimagetool")
    if not tool:
        print("appimagetool not found: built only", tarball)
        return tarball
    appdir = dist / "BodyProt.AppDir"
    if appdir.exists():
        shutil.rmtree(appdir)
    shutil.copytree(dist / "BodyProt", appdir / "usr" / "lib" / "bodyprot")
    shutil.copy2(PKG / "linux" / "AppRun", appdir / "AppRun")
    (appdir / "AppRun").chmod(0o755)
    shutil.copy2(PKG / "linux" / "bodyprot.desktop", appdir / "bodyprot.desktop")
    shutil.copy2(STAGE / "bodyprot.png", appdir / "bodyprot.png")
    image = out / f"BodyProt-{version}-linux-x86_64.AppImage"
    run([tool, "--no-appstream", appdir, image], env=dict(os.environ, ARCH="x86_64"))
    return image


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-frontend", action="store_true")
    ap.add_argument("--no-installer", action="store_true")
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--work", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=ROOT / "dist_installers")
    args = ap.parse_args()
    version = args.version.lstrip("v")

    if not args.skip_frontend:
        build_frontend()
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        sys.exit("frontend/dist is missing: build the frontend first")
    stage(version)
    dist = pyinstaller(args.work.resolve(), version)
    if args.no_installer:
        print("App folder:", dist)
        return
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        result = installer_windows(dist, out, version)
    elif sys.platform == "darwin":
        result = installer_macos(dist, out, version)
    else:
        result = installer_linux(dist, out, version)
    print("Built:", result)


if __name__ == "__main__":
    main()
