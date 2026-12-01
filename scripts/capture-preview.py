"""Compare a physical display capture with a browser replay at the device time."""
import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('face', type=Path)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--package', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ambient', action='store_true')
    parser.add_argument('--preview', type=Path, help='JSON preview inputs matching the selected face')
    parser.add_argument('--adb', default='adb')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_.]+', args.package):
        parser.error('Invalid package name')

    def adb(*command):
        return subprocess.check_output([args.adb, '-s', args.serial, *command], timeout=45)

    def shell(*command):
        return adb('shell', *command).decode().strip()

    out = args.output.resolve()
    face = args.face.resolve()
    timezone_id = shell('getprop', 'persist.sys.timezone')
    if not timezone_id:
        parser.error('Device did not report its timezone')
    installed = shell('pm', 'path', args.package).splitlines()
    base = next((line[8:] for line in installed if line.startswith('package:') and line.endswith('/base.apk')), None)
    if not base:
        parser.error('Expected face package is not installed')
    with tempfile.TemporaryDirectory() as directory:
        apk = Path(directory) / 'installed.apk'
        adb('pull', base, str(apk))
        with zipfile.ZipFile(apk) as package:
            if package.read('res/raw/watchface.xml') != (face / 'watchface.xml').read_bytes():
                parser.error('Installed XML differs from requested face')
        digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    preview = json.loads(args.preview.read_text()) if args.preview else {}
    if not isinstance(preview, dict):
        parser.error('Preview inputs must be a JSON object')
    out.mkdir(parents=True, exist_ok=False)
    start = int(shell('date', '+%s%3N'))
    native = adb('exec-out', 'screencap', '-p')
    end = int(shell('date', '+%s%3N'))
    if end < start or native[:8] != b'\x89PNG\r\n\x1a\n':
        parser.error('Invalid device clock interval or screenshot')
    width, height = struct.unpack('>II', native[16:24])
    if width != height:
        parser.error('Replay requires a square watch display')
    (out / 'native.png').write_bytes(native)
    scenario = dict(name='replay', time=datetime.fromtimestamp((start+end)/2000, timezone.utc).isoformat(),
                    timeZone=timezone_id, ambient=args.ambient, preview=preview)
    scenario_path = out / 'scenario.json'
    scenario_path.write_text(json.dumps(scenario, indent=2))
    provenance = dict(package=args.package, apkSha256=digest, model=shell('getprop', 'ro.product.model'),
                      fingerprint=shell('getprop', 'ro.build.fingerprint'), captureStartMs=start, captureEndMs=end,
                      width=width, height=height, serial=args.serial)
    (out / 'device.json').write_text(json.dumps(provenance, indent=2))
    (out / 'wallpaper.txt').write_text(shell('dumpsys', 'wallpaper'))
    (out / 'display.txt').write_text(shell('dumpsys', 'display'))
    repo = Path(__file__).resolve().parents[1]
    subprocess.run(['node','--import','tsx','scripts/preview-face.ts','--size',str(width),
                    '--scenario',scenario_path,'--output',out/'browser',face], cwd=repo, check=True)
    subprocess.run(['node','--import','tsx','scripts/diff-preview.ts',out/'native.png',
                    out/'browser'/face.name/'replay.png',out/'diff.png'], cwd=repo, check=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, zipfile.BadZipFile) as error:
        sys.exit(str(error))
