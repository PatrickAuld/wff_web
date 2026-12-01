"""Build a resource-only test APK and evaluate the exact package before profiling."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from native_performance import inspect_face

PROFILES = {
    "pixel-watch-4-41mm": (426, 426, 60),
    "pixel-watch-4-45mm": (480, 480, 60),
}
ANDROID = "{http://schemas.android.com/apk/res/android}"


def checked(command):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise ValueError(f"{Path(command[0]).name} exited {result.returncode}\n{result.stdout}")
    return result.stdout


def profile(name):
    if name in PROFILES:
        return PROFILES[name]
    values = json.loads(Path(name).read_text())
    dimensions = tuple(values[key] for key in ("width", "height", "targetHz"))
    if any(type(value) is not int or not 1 <= value <= 16384 for value in dimensions):
        raise ValueError("Profile requires positive integer width, height, targetHz <= 16384")
    return dimensions


def build(args, face, work):
    if not args.build_tools or not args.android_jar or not args.keystore:
        raise ValueError("Building requires --build-tools, --android-jar and --keystore")
    if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", args.package):
        raise ValueError("Invalid Android package name")
    res = work / "res"
    (res / "raw").mkdir(parents=True)
    shutil.copyfile(face / "watchface.xml", res / "raw/watchface.xml")
    assets = face / "assets"
    if (assets / "res").is_dir():
        shutil.copytree(assets / "res", res, dirs_exist_ok=True)
    if assets.is_dir():
        for asset in assets.iterdir():
            if asset.is_file():
                (res / "drawable").mkdir(exist_ok=True)
                shutil.copyfile(asset, res / "drawable" / asset.name)
    if (face / "fonts").is_dir():
        shutil.copytree(face / "fonts", res / "font", dirs_exist_ok=True)
    if (face / "strings.xml").is_file():
        (res / "values").mkdir(exist_ok=True)
        shutil.copyfile(face / "strings.xml", res / "values/strings.xml")
    if (face / "preview.png").is_file():
        (res / "drawable-nodpi").mkdir()
        shutil.copyfile(face / "preview.png", res / "drawable-nodpi/device_preview.png")
        (res / "xml").mkdir()
        (res / "xml/watch_face_info.xml").write_text('<WatchFaceInfo><Preview value="@drawable/device_preview"/></WatchFaceInfo>')
    manifest = ET.Element("manifest", {"package": args.package, ANDROID+"versionCode": "1", ANDROID+"versionName": "1"})
    ET.SubElement(manifest, "uses-feature", {ANDROID+"name": "android.hardware.type.watch"})
    app = ET.SubElement(manifest, "application", {ANDROID+"hasCode": "false", ANDROID+"label": face.name})
    ET.SubElement(app, "property", {ANDROID+"name": "com.google.wear.watchface.format.version", ANDROID+"value": str(args.version)})
    ET.ElementTree(manifest).write(work / "AndroidManifest.xml", encoding="utf-8")
    aapt = args.build_tools / "aapt2"
    checked([aapt, "compile", "--dir", res, "-o", work / "resources.zip"])
    unsigned = work / "unsigned.apk"
    checked([aapt, "link", "--manifest", work / "AndroidManifest.xml", "-I", args.android_jar,
             "--min-sdk-version", str(args.min_sdk), "--target-sdk-version", str(args.min_sdk),
             "-o", unsigned, work / "resources.zip"])
    aligned = work / "aligned.apk"
    checked([args.build_tools / "zipalign", "4", unsigned, aligned])
    apk = work / "face.apk"
    checked([args.build_tools / "apksigner", "sign", "--ks", args.keystore, "--ks-pass", "pass:android",
             "--ks-key-alias", "androiddebugkey", "--out", apk, aligned])
    checked([args.build_tools / "apksigner", "verify", apk])
    return apk


def evaluate(args, out, report):
    face = args.face.resolve()
    width, height, hz = profile(args.profile)
    report.update(profile=args.profile, width=width, height=height, targetHz=hz, frameBudgetMs=1000/hz)
    xml = face / "watchface.xml"
    report["schemaValidation"] = checked(["java", "-jar", args.validator, str(args.version), "--stop-on-fail", xml]).strip()
    inventory = inspect_face(face)
    report["inventory"] = inventory
    report["perFrameScenario"] = {
        "screenRgbaBytes": width * height * 4,
        "millisecondExpressionsPerSecond": inventory["millisecondExpressionCount"] * hz,
        "assumption": "Every declared millisecond expression evaluated once per target frame across all branches."
    }
    with tempfile.TemporaryDirectory(dir=out) as folder:
        apk = args.apk or build(args, face, Path(folder))
        if not args.build_tools:
            raise ValueError("--build-tools is required to inspect the packaged manifest")
        tree = checked([args.build_tools / "aapt2", "dump", "xmltree", "--file", "AndroidManifest.xml", apk])
        properties = re.split(r"^\s*E: ", tree, flags=re.MULTILINE)
        declaration = next((p for p in properties if p.startswith("property ") and
                            '="com.google.wear.watchface.format.version"' in p), "")
        version = re.search(r':value\([^)]*\)="?(\d+)', declaration)
        if not version or int(version[1]) != args.version:
            raise ValueError("Packaged WFF version differs from the requested schema")
        with zipfile.ZipFile(apk) as package:
            if package.read("res/raw/watchface.xml") != xml.read_bytes():
                raise ValueError("APK XML differs from the evaluated face")
        if not args.apk:
            shutil.copyfile(apk, out / "face.apk")
        report["apkSha256"] = hashlib.sha256(apk.read_bytes()).hexdigest()
        memory = json.loads(checked(["java", "-jar", args.memory_evaluator, "--watch-face", apk, "--report"]))
        for key in ("maxActiveBytes", "maxAmbientBytes"):
            if type(memory.get(key)) is not int or memory[key] < 0:
                raise ValueError(f"Memory evaluator omitted {key}")
        report["memoryEstimate"] = memory
        if memory["maxActiveBytes"] > args.active_limit_mib * 2**20 or memory["maxAmbientBytes"] > args.ambient_limit_mib * 2**20:
            raise ValueError("Estimated package memory exceeds the configured budget")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("face", type=Path)
    parser.add_argument("--profile", default="pixel-watch-4-45mm", help="Built-in name or JSON profile path")
    parser.add_argument("--version", required=True, type=int, choices=range(1, 6))
    parser.add_argument("--apk", type=Path, help="Evaluate an existing APK instead of assembling a test package")
    parser.add_argument("--validator", required=True, type=Path)
    parser.add_argument("--memory-evaluator", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--build-tools", type=Path)
    parser.add_argument("--android-jar", type=Path)
    parser.add_argument("--keystore", type=Path, help="Standard Android debug keystore")
    parser.add_argument("--package", default="dev.wffweb.preview")
    parser.add_argument("--min-sdk", type=int, default=36)
    parser.add_argument("--active-limit-mib", type=int, default=100)
    parser.add_argument("--ambient-limit-mib", type=int, default=10)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"kind": "wff-device-preflight", "schemaVersion": 1, "passed": False,
              "activeLimitMiB": args.active_limit_mib, "ambientLimitMiB": args.ambient_limit_mib}
    try:
        evaluate(args, args.output, report)
        report["passed"] = True
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
        report["error"] = str(error)
        print(error, file=sys.stderr)
    finally:
        (args.output / "preflight.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
