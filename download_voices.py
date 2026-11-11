#!/usr/bin/env python3
"""
Utility script to download official Piper neural voice models (.onnx and .onnx.json)
from Hugging Face into TRUMPA's local `voices/` directory.
"""

import os
import sys
import urllib.request

VOICES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voices')

MODELS = {
    'en_US-amy-medium': {
        'name': 'Jenny / Amy -- US Female (Piper Studio HD Neural Voice)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx.json',
    },
    'en_US-ryan-high': {
        'name': 'Guy / Ryan -- US Male (Piper Broadcast High Quality)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/en_US-ryan-high.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/en_US-ryan-high.onnx.json',
    },
    'en_US-lessac-medium': {
        'name': 'Aria / Lessac -- US Female (Piper Narrator Studio)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json',
    },
    'en_GB-alan-medium': {
        'name': 'Ryan / Alan -- UK Male (Piper BBC Radio Style)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium/en_GB-alan-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium/en_GB-alan-medium.onnx.json',
    },
    'en_GB-cori-medium': {
        'name': 'Sonia / Cori -- UK Female (Piper Neural Studio)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/medium/en_GB-cori-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/medium/en_GB-cori-medium.onnx.json',
    },
    'en_GB-alba-medium': {
        'name': 'Blessica / Alba -- Female (Piper Neural Voice)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alba/medium/en_GB-alba-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alba/medium/en_GB-alba-medium.onnx.json',
    },
    'en_US-bryce-medium': {
        'name': 'Angelo / Bryce -- Male (Piper Neural Voice)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/bryce/medium/en_US-bryce-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/bryce/medium/en_US-bryce-medium.onnx.json',
    },
    'en_US-joe-medium': {
        'name': 'James / Joe -- Male (Piper Neural Voice)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx.json',
    },
    'en_US-kristin-medium': {
        'name': 'Rosa / Kristin -- Female (Piper Neural Voice)',
        'onnx': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kristin/medium/en_US-kristin-medium.onnx',
        'json': 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kristin/medium/en_US-kristin-medium.onnx.json',
    },
}


def download_file(url, dest_path):
    print(f"  Downloading: {url} -> {dest_path}")
    req = urllib.request.Request(
        url,
        headers={'User-Agent': 'TRUMPA-VoiceDownloader/1.0'}
    )
    with urllib.request.urlopen(req) as resp, open(dest_path, 'wb') as out_file:
        content_length = resp.getheader('Content-Length')
        total_size = int(content_length) if content_length else None
        downloaded = 0
        block_size = 1024 * 64

        while True:
            buffer = resp.read(block_size)
            if not buffer:
                break
            downloaded += len(buffer)
            out_file.write(buffer)
            if total_size:
                pct = (downloaded / total_size) * 100
                sys.stdout.write(f"\r  [{pct:5.1f}%] {downloaded // 1024} KB / {total_size // 1024} KB")
                sys.stdout.flush()
        print("\n  [OK] Complete.")


def main():
    os.makedirs(VOICES_DIR, exist_ok=True)
    print("=== TRUMPA Piper Voice Model Downloader ===")
    print(f"Target Directory: {VOICES_DIR}\n")

    for key, info in MODELS.items():
        onnx_file = os.path.join(VOICES_DIR, f"{key}.onnx")
        json_file = os.path.join(VOICES_DIR, f"{key}.onnx.json")

        print(f"[*] Voice Pack: {info['name']} ({key})")

        if not os.path.exists(onnx_file) or os.path.getsize(onnx_file) < 1000:
            download_file(info['onnx'], onnx_file)
        else:
            print(f"  [OK] {key}.onnx already exists ({os.path.getsize(onnx_file) // 1024} KB)")

        if not os.path.exists(json_file) or os.path.getsize(json_file) < 10:
            download_file(info['json'], json_file)
        else:
            print(f"  [OK] {key}.json already exists")

        print()

    print("=== All 9 Voice Models Ready! ===")


if __name__ == '__main__':
    main()
