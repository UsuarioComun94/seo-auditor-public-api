from pathlib import Path
import hashlib
import json
import urllib.request
import sys

BASE = Path(__file__).resolve().parent
LOCK = json.loads((BASE / 'engine.lock.json').read_text())
VENDOR = BASE / 'vendor'

def blob_sha(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()

def verify_engine():
    for path, expected in LOCK['files'].items():
        f = VENDOR / path
        if not f.is_file() or blob_sha(f.read_bytes()) != expected:
            raise RuntimeError(f'Motor ausente o distinto del commit fijado: {path}. Ejecutar python install_engine.py.')

def install():
    for path, expected in LOCK['files'].items():
        dest = VENDOR / path
        if dest.exists() and blob_sha(dest.read_bytes()) == expected:
            continue
        url = f"https://raw.githubusercontent.com/{LOCK['repository']}/{LOCK['commit']}/{path}"
        with urllib.request.urlopen(url, timeout=20) as response:
            data = response.read(1_000_001)
        if len(data) > 1_000_000 or blob_sha(data) != expected:
            raise RuntimeError(f'Integridad del blob incorrecta: {path}')
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + '.tmp')
        tmp.write_bytes(data)
        tmp.replace(dest)
    verify_engine()
    print(f"Motor original verificado: {LOCK['commit']}")

if __name__ == '__main__':
    if '--verify' in sys.argv:
        verify_engine()
    else:
        install()
