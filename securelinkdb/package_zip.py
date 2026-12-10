"""Standalone Windows Desktop Packager for SecureLink AI Sentinel.

Stages a self-contained one-click folder (`build/SecureLink_Desktop/`) and ZIP
(`../SecureLink_Desktop_Windows_x64.zip`) containing:
- Flutter Windows Release runner (`securelinkdb.exe`, DLLs, `data/`)
- Python backend scripts + model weights (`securelink_final_model/`, `models/`)
- Portable Windows Embeddable Python 3.12 runtime in `.venv/Scripts/python.exe`
  with all server dependencies in `.venv/Lib/site-packages` (automatically
  discovered and launched by `lib/backend_launcher.dart`)

Sensitive local user state (`.env`, `incidents.db*`, `recordings/`,
`device_credentials.json`, `mobile_devices.json`) is NEVER bundled.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RELEASE_DIR = BASE_DIR / "build" / "windows" / "x64" / "runner" / "Release"
STAGE_DIR = BASE_DIR / "build" / "SecureLink_Desktop"
CACHE_DIR = BASE_DIR / "build" / ".pkg_cache"
DEFAULT_OUTPUT_ZIP = BASE_DIR.parent / "SecureLink_Desktop_Windows_x64.zip"

PYTHON_EMBED_URL = "https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"

BACKEND_FILES = [
    "server.py",
    "usb_manager.py",
    "device_registry.py",
    "offline_archive.py",
    "context_engine.py",
    "gemini_analyzer.py",
    "incident_store.py",
    "incident_media.py",
    "mobile_pairing.py",
    "tunnel_manager.py",
    "nsnet2.py",
    "ordinary_speech_preview.py",
    "usb_audio_diagnostics.py",
    "cloud_review.py",
    "tagalog_words.txt",
    "requirements.txt",
    "cloudflared.exe",
]

BACKEND_DIRS = [
    "securelink_final_model",
    "models",
]

RUNTIME_PIP_PACKAGES = [
    "fastapi>=0.100.0",
    "uvicorn[standard]>=0.23.0",
    "websockets>=11.0.3",
    "python-multipart>=0.0.9",
    "transformers>=4.30.0",
    "faster-whisper>=1.0.0",
    "numpy>=1.24.0,<2.0",
    "soundfile>=0.12.1",
    "pyserial>=3.5",
    "scipy>=1.10.0",
    "httpx>=0.24.0",
    "google-genai>=1.0.0",
    "python-dotenv>=1.0.0",
    "onnxruntime>=1.16.0",
    "noisereduce>=3.0.0",
]


def _download_cached(url: str, filename: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    target = CACHE_DIR / filename
    if target.is_file() and target.stat().st_size > 0:
        print(f"[PKG] Using cached {target.name}")
        return target
    print(f"[PKG] Downloading {url}...")
    urllib.request.urlretrieve(url, target)
    return target


def _copy_dir_clean(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def _setup_portable_python(stage_dir: Path, *, use_cuda: bool = False) -> Path:
    venv_dir = stage_dir / ".venv"
    scripts_dir = venv_dir / "Scripts"
    site_packages = venv_dir / "Lib" / "site-packages"
    if venv_dir.exists():
        shutil.rmtree(venv_dir)
    scripts_dir.mkdir(parents=True, exist_ok=True)
    site_packages.mkdir(parents=True, exist_ok=True)

    embed_zip = _download_cached(PYTHON_EMBED_URL, "python-3.12.8-embed-amd64.zip")
    with zipfile.ZipFile(embed_zip, "r") as zf:
        zf.extractall(scripts_dir)

    pth_file = scripts_dir / "python312._pth"
    pth_file.write_text(
        "python312.zip\n.\n..\\Lib\\site-packages\n..\\..\nimport site\n",
        encoding="utf-8",
    )

    py_exe = scripts_dir / "python.exe"
    get_pip = _download_cached(GET_PIP_URL, "get-pip.py")

    print("[PKG] Bootstrapping pip in portable Python runtime...")
    subprocess.run(
        [str(py_exe), str(get_pip), "--no-warn-script-location", "--target", str(site_packages)],
        check=True,
    )

    env = os.environ.copy()
    env["PYTHONPATH"] = str(site_packages)

    torch_index = (
        "https://download.pytorch.org/whl/cu124"
        if use_cuda
        else "https://download.pytorch.org/whl/cpu"
    )
    print(f"[PKG] Installing PyTorch ({'CUDA 12.4' if use_cuda else 'CPU'}) into portable runtime...")
    subprocess.run(
        [
            str(py_exe),
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--no-warn-script-location",
            "--target",
            str(site_packages),
            "--index-url",
            torch_index,
            "torch",
        ],
        env=env,
        check=True,
    )

    print("[PKG] Installing SecureLink server dependencies into portable runtime...")
    subprocess.run(
        [
            str(py_exe),
            "-m",
            "pip",
            "install",
            "--no-cache-dir",
            "--no-warn-script-location",
            "--target",
            str(site_packages),
            *RUNTIME_PIP_PACKAGES,
        ],
        env=env,
        check=True,
    )

    # Remove pip/setuptools cache artifacts to slim down bundle
    for bloat in ("pip", "setuptools", "wheel", "_distutils_hack"):
        for match in site_packages.glob(f"{bloat}*"):
            if match.is_dir():
                shutil.rmtree(match, ignore_errors=True)
    return py_exe


def _bundle_whisper_cache(stage_dir: Path, model_name: str) -> bool:
    hub = Path.home() / ".cache" / "huggingface" / "hub"
    repo_dir = hub / f"models--Systran--faster-whisper-{model_name}"
    snaps = repo_dir / "snapshots"
    if not snaps.exists():
        print(f"[WARN] Local Whisper cache not found for '{model_name}' at {repo_dir}; skipping.")
        return False
    for snap in snaps.iterdir():
        model_bin = snap / "model.bin"
        if model_bin.exists():
            dst = stage_dir / "whisper_model"
            print(f"[PKG] Copying local Whisper '{model_name}' snapshot to {dst} (dereferencing symlinks)...")
            _copy_dir_clean(snap, dst)
            return True
    print(f"[WARN] Whisper snapshot for '{model_name}' has no model.bin; skipping.")
    return False


def stage_standalone_bundle(
    *,
    build_flutter: bool = False,
    use_cuda: bool = False,
    whisper_model: str = "",
) -> Path:
    if build_flutter or not (RELEASE_DIR / "securelinkdb.exe").is_file():
        print("[PKG] Building Flutter Windows Release runner...")
        subprocess.run(["flutter", "build", "windows", "--release"], cwd=str(BASE_DIR), check=True)

    if not (RELEASE_DIR / "securelinkdb.exe").is_file():
        raise FileNotFoundError(f"Flutter Release runner missing at {RELEASE_DIR}")

    print(f"[PKG] Staging standalone bundle at {STAGE_DIR}...")
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    STAGE_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Flutter Windows Release runner
    _copy_dir_clean(RELEASE_DIR, STAGE_DIR)

    icon_p = BASE_DIR / "windows" / "runner" / "resources" / "app_icon.ico"
    if icon_p.is_file():
        shutil.copy2(icon_p, STAGE_DIR / "app_icon.ico")

    # 2. Python backend scripts & models
    for rel in BACKEND_FILES:
        src = BASE_DIR / rel
        if src.is_file():
            shutil.copy2(src, STAGE_DIR / rel)
        else:
            print(f"[WARN] Optional file missing, skipped: {rel}")

    for dname in BACKEND_DIRS:
        src_d = BASE_DIR / dname
        if src_d.is_dir():
            _copy_dir_clean(src_d, STAGE_DIR / dname)
        else:
            raise FileNotFoundError(f"Required model directory missing: {src_d}")

    # 3. Clean fresh runtime directories & non-sensitive defaults (no personal keys/DB/recordings)
    (STAGE_DIR / "recordings" / "audio").mkdir(parents=True, exist_ok=True)
    (STAGE_DIR / "recordings" / "snapshots").mkdir(parents=True, exist_ok=True)
    (STAGE_DIR / "checkpoints.json").write_text("[]\n", encoding="utf-8")
    (STAGE_DIR / "audio_stream_config.json").write_text(
        json.dumps({"max_stream_duration_sec": 0}, indent=2) + "\n",
        encoding="utf-8",
    )
    (STAGE_DIR / ".env.example").write_text(
        "# Copy to .env and add your Google Gemini API key if enabling Stage 2 cloud verification:\n"
        "GEMINI_API_KEY=\n"
        "ENABLE_NSNET2=false\n",
        encoding="utf-8",
    )

    # 4. Portable Python runtime
    py_exe = _setup_portable_python(STAGE_DIR, use_cuda=use_cuda)

    # 5. Optional bundled Whisper model for 100% offline first boot
    bundled_whisper = False
    if whisper_model:
        bundled_whisper = _bundle_whisper_cache(STAGE_DIR, whisper_model)

    # 6. Launcher + README
    (STAGE_DIR / "Launch_SecureLink.bat").write_text(
        "@echo off\r\n"
        "title SecureLink AI Sentinel Dashboard\r\n"
        "cd /d \"%~dp0\"\r\n"
        "start \"\" securelinkdb.exe\r\n",
        encoding="utf-8",
    )
    (STAGE_DIR / "README.txt").write_text(
        "=======================================================\r\n"
        "SECURELINK AI CAMPUS SENTINEL - STANDALONE DESKTOP\r\n"
        "=======================================================\r\n\r\n"
        "ONE-CLICK LAUNCH:\r\n"
        "1. Double-click 'securelinkdb.exe' (or 'Launch_SecureLink.bat').\r\n"
        "2. The dashboard automatically starts the bundled local AI backend\r\n"
        "   (.venv\\Scripts\\python.exe server.py) on port 8080.\r\n"
        "3. First launch downloads Whisper weights unless 'whisper_model\\' is bundled.\r\n"
        "4. Optional Stage 2 cloud tone verification: copy '.env.example' to '.env'\r\n"
        "   and set GEMINI_API_KEY.\r\n\r\n"
        f"Bundled Backend: Portable Python 3.12 ({'CUDA' if use_cuda else 'CPU'}) + TagalogBERT\r\n"
        f"Bundled Offline Whisper: {'YES (' + whisper_model + ')' if bundled_whisper else 'NO (auto-downloads on first run)'}\r\n",
        encoding="utf-8",
    )

    print("[PKG] Verifying bundled Python imports...")
    subprocess.run(
        [
            str(py_exe),
            "-c",
            "import torch, transformers, faster_whisper, fastapi, uvicorn, serial, scipy, onnxruntime, soundfile, httpx; "
            "import context_engine, usb_manager, gemini_analyzer; print('[PKG] Portable runtime import check OK')",
        ],
        cwd=str(STAGE_DIR),
        check=True,
    )
    return STAGE_DIR


def create_zip(stage_dir: Path, output_zip: Path) -> Path:
    if output_zip.exists():
        try:
            output_zip.unlink()
        except OSError:
            pass
    print(f"[PKG] Creating portable ZIP archive at {output_zip}...")
    with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for file_path in stage_dir.rglob("*"):
            if file_path.is_file():
                rel_p = file_path.relative_to(stage_dir)
                arcname = Path("SecureLink_Desktop") / rel_p
                zf.write(file_path, str(arcname))
    size_mb = output_zip.stat().st_size / (1024 * 1024)
    print(f"[PKG] Successfully created {output_zip} ({size_mb:.1f} MB)")
    return output_zip


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone SecureLink Desktop Windows bundle")
    parser.add_argument("--build-flutter", action="store_true", help="Run 'flutter build windows --release' first")
    parser.add_argument("--cuda", action="store_true", help="Bundle CUDA PyTorch instead of universal CPU PyTorch")
    parser.add_argument("--whisper-model", default="", help="Bundle local HF Whisper snapshot (e.g. 'large-v3')")
    parser.add_argument("--no-zip", action="store_true", help="Stage build/SecureLink_Desktop only without zipping")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_ZIP), help="Output ZIP file path")
    args = parser.parse_args()

    stage_dir = stage_standalone_bundle(
        build_flutter=args.build_flutter,
        use_cuda=args.cuda,
        whisper_model=args.whisper_model.strip(),
    )
    if not args.no_zip:
        create_zip(stage_dir, Path(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
