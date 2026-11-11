#!/usr/bin/env python3
"""
Downloads and extracts the standalone Piper TTS pre-compiled binary for the
current platform into `<project_root>/piper/`.

Supported platforms
-------------------
  - Linux  arm64 / aarch64  →  piper_linux_aarch64.tar.gz   (Raspberry Pi 5)
  - Linux  amd64 / x86_64   →  piper_linux_x86_64.tar.gz
  - Windows amd64            →  piper_windows_amd64.zip

The script is intentionally dependency-free (stdlib only) so it runs inside or
outside the virtual environment before any pip packages are installed.
"""

import os
import platform
import sys
import tarfile
import urllib.request
import zipfile

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PIPER_VERSION = "2023.11.14-2"
GITHUB_BASE = f"https://github.com/rhasspy/piper/releases/download/{PIPER_VERSION}"

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PIPER_DIR = os.path.join(APP_DIR, "piper")


def _resolve_platform():
    """
    Returns (asset_name, binary_name, is_zip) for the running platform.

    Raises SystemExit with a helpful message when the platform is unsupported.
    """
    system = platform.system().lower()
    machine = platform.machine().lower()

    if system == "windows":
        if machine in ("amd64", "x86_64"):
            return "piper_windows_amd64.zip", "piper.exe", True
        _unsupported(system, machine)

    if system == "linux":
        if machine in ("aarch64", "arm64"):
            # Raspberry Pi 5 and other 64-bit ARM boards
            return "piper_linux_aarch64.tar.gz", "piper", False
        if machine in ("x86_64", "amd64"):
            return "piper_linux_x86_64.tar.gz", "piper", False
        _unsupported(system, machine)

    if system == "darwin":
        # macOS – not a deployment target, but useful for local development
        if machine in ("arm64", "aarch64"):
            return "piper_macos_aarch64.tar.gz", "piper", False
        if machine in ("x86_64", "amd64"):
            return "piper_macos_x86_64.tar.gz", "piper", False
        _unsupported(system, machine)

    _unsupported(system, machine)


def _unsupported(system, machine):
    print(
        f"[!] Unsupported platform: {system}/{machine}.\n"
        "    Download the Piper binary manually from:\n"
        f"    https://github.com/rhasspy/piper/releases/tag/{PIPER_VERSION}"
    )
    sys.exit(1)


# ---------------------------------------------------------------------------
# Download helper
# ---------------------------------------------------------------------------

def _download(url, dest_path):
    """Downloads *url* to *dest_path* with a simple progress bar."""
    print(f"[*] Downloading: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req) as resp, open(dest_path, "wb") as out:
        content_len = resp.getheader("Content-Length")
        total = int(content_len) if content_len else None
        downloaded = 0
        block = 64 * 1024
        while True:
            buf = resp.read(block)
            if not buf:
                break
            out.write(buf)
            downloaded += len(buf)
            if total:
                pct = downloaded / total * 100
                sys.stdout.write(
                    f"\r    [{pct:5.1f}%]  {downloaded // 1024:,} KB / {total // 1024:,} KB"
                )
                sys.stdout.flush()
    print(f"\n[OK] Download complete ({downloaded // 1024:,} KB).")


# ---------------------------------------------------------------------------
# Extraction helpers
# ---------------------------------------------------------------------------

def _extract_zip(archive_path, dest_dir):
    """Extracts a ZIP archive into *dest_dir*."""
    print(f"[*] Extracting ZIP into {dest_dir} ...")
    with zipfile.ZipFile(archive_path, "r") as zf:
        zf.extractall(APP_DIR)  # zip contains a top-level `piper/` folder
    print("[OK] Extraction complete.")


def _extract_tar(archive_path, dest_dir):
    """
    Extracts a .tar.gz archive into *dest_dir*.

    The Piper Linux release wraps everything inside a `piper/` top-level
    directory inside the tarball, so we extract to APP_DIR and let the
    resulting `piper/` folder become PIPER_DIR.
    """
    print(f"[*] Extracting tar.gz into {dest_dir} ...")
    os.makedirs(dest_dir, exist_ok=True)
    with tarfile.open(archive_path, "r:gz") as tf:
        tf.extractall(APP_DIR)
    print("[OK] Extraction complete.")


# ---------------------------------------------------------------------------
# Post-install verification & permissions
# ---------------------------------------------------------------------------

def _verify_and_fix(binary_name):
    """
    Confirms the binary is present and, on POSIX systems, ensures it is
    executable.  Returns the absolute path to the binary on success.
    """
    binary_path = os.path.join(PIPER_DIR, binary_name)

    if not os.path.isfile(binary_path):
        # Some older releases nested the binary one level deeper.
        for root, _dirs, files in os.walk(PIPER_DIR):
            if binary_name in files:
                binary_path = os.path.join(root, binary_name)
                break
        else:
            print(
                f"[!] Warning: '{binary_name}' not found under {PIPER_DIR}.\n"
                "    The archive layout may have changed. Check the folder manually."
            )
            return None

    if os.name != "nt":
        # Ensure the binary is executable (tar extracts with the original
        # permissions, but a safe chmod never hurts).
        current_mode = os.stat(binary_path).st_mode
        executable_bits = 0o111
        if not (current_mode & executable_bits):
            os.chmod(binary_path, current_mode | executable_bits)
            print(f"[OK] chmod +x applied to {binary_path}")

    return binary_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    asset_name, binary_name, is_zip = _resolve_platform()

    system = platform.system()
    machine = platform.machine()
    print(f"[*] Platform detected: {system} / {machine}")
    print(f"[*] Piper asset      : {asset_name}")
    print(f"[*] Piper version    : {PIPER_VERSION}")

    archive_url  = f"{GITHUB_BASE}/{asset_name}"
    archive_path = os.path.join(APP_DIR, asset_name)

    # --- Download ---
    _download(archive_url, archive_path)

    # --- Extract ---
    os.makedirs(PIPER_DIR, exist_ok=True)
    if is_zip:
        _extract_zip(archive_path, PIPER_DIR)
    else:
        _extract_tar(archive_path, PIPER_DIR)

    # --- Cleanup archive ---
    try:
        os.remove(archive_path)
        print(f"[OK] Removed temporary archive: {archive_path}")
    except OSError as exc:
        print(f"[!] Could not remove archive: {exc}")

    # --- Verify ---
    binary_path = _verify_and_fix(binary_name)
    if binary_path:
        print(f"\n[OK] Piper binary installed successfully:\n    {binary_path}")
        if os.name != "nt":
            print(
                f"\n    Quick test:\n"
                f"      echo 'Hello world' | {binary_path} "
                f"--model <voice.onnx> --output_file /tmp/test.wav"
            )
    else:
        print("\n[!] Installation may be incomplete — check the piper/ directory.")

    print(
        "\n[i] Voice models (.onnx + .onnx.json) are required for Piper to work.\n"
        "    Download voices from:\n"
        "    https://huggingface.co/rhasspy/piper-voices/tree/main\n"
        "    or run:  python download_voices.py"
    )


if __name__ == "__main__":
    main()
