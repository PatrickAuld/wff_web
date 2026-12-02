"""Profile source-level WFF workload and validate packaged bitmap inputs without Android."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from device_preflight import checked, profile
from native_performance import fingerprint

SCENARIOS = {
    "subsecond": ("09:59:58.500", "09:59:58.517", False, False),
    "second": ("09:59:58.999", "09:59:59", False, False),
    "minute": ("09:58:59.999", "09:59:00", False, False),
    "hour": ("09:59:59.999", "10:00:00", False, False),
    "ambient-entry": ("10:00:00", "10:00:00", False, True),
    "ambient-minute": ("10:00:00", "10:01:00", True, True),
}


def sources(clock, ambient):
    t = datetime.fromisoformat("2024-01-15T" + clock).replace(tzinfo=timezone.utc)
    h, m, s, ms = t.hour, t.minute, t.second, t.microsecond // 1000
    epoch = int(t.timestamp())
    result = dict(IS_AMBIENT=ambient, MILLISECOND=ms, SECOND_MILLISECOND=s+ms/1000,
                  MINUTE_SECOND=m+s/60, SECONDS_IN_DAY=h*3600+m*60+s,
                  UTC_TIMESTAMP=epoch*1000+ms, SECONDS_SINCE_EPOCH=epoch,
                  MINUTES_SINCE_EPOCH=epoch//60, HOURS_SINCE_EPOCH=epoch//3600)
    for key, value in {"SECOND": s, "MINUTE": m, "HOUR_0_23": h, "HOUR_1_24": h or 24,
                       "HOUR_0_11": h % 12, "HOUR_1_12": h % 12 or 12}.items():
        result.update({key: value, key+"_Z": f"{value:02}", key+"_TENS_DIGIT": value//10,
                       key+"_UNITS_DIGIT": value%10})
        if key.startswith("HOUR"):
            result[key+"_MINUTE"] = value+m/60
    return result


def walk(element, path):
    yield element, path
    counts = Counter()
    for child in element:
        counts[child.tag] += 1
        yield from walk(child, f"{path}/{child.tag}[{counts[child.tag]}]")


def analyze(face, device):
    from PIL import Image
    xml = face / "watchface.xml"
    root = ET.parse(xml).getroot()
    if root.tag != "WatchFace" or root.find("Scene") is None:
        raise ValueError("Expected WatchFace containing Scene")
    width, height, hz = device
    sites, assets, diagnostics = {}, {}, []
    resource_names = set()
    for file in sorted((face / "assets").rglob("*")):
        if not file.is_file():
            continue
        relative = file.relative_to(face / "assets")
        if len(relative.parts) != 1 and not (len(relative.parts) == 3 and relative.parts[0] == "res"
                and relative.parts[1].split("-")[0] in ("drawable", "raw")):
            continue
        resource_names.add(file.stem)
        if file.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
            continue
        try:
            with Image.open(file) as image:
                image.verify()
            with Image.open(file) as image:
                area = 0
                for index in range(image.n_frames):
                    image.seek(index)
                    image.load()
                    area += image.width * image.height
                assets[str(relative)] = {"frames": image.n_frames, "decodedFrameBytes": area*4}
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            diagnostics.append(f"{relative}: {error}")
    for element, path in walk(root, "/WatchFace"):
        fields = dict(element.attrib)
        if element.tag == "Expression":
            fields["text()"] = element.text or ""
        for key, value in fields.items():
            refs = sorted(set(re.findall(r"\[([^\]]+)\]", value)))
            if refs:
                sites[f"{path}/@{key}"] = refs
            if key in ("resource", "thumbnail", "defaultImageResource") and re.fullmatch(r"(?:@drawable/)?[a-z][a-z0-9_]*", value):
                if value.split("/")[-1] not in resource_names:
                    diagnostics.append(f"{path}/@{key}: missing packaged resource {value}")
    scenarios, metrics = {}, {}
    known = sources("00:00:00", False)
    for name, (start, end, before, after) in SCENARIOS.items():
        a, b = sources(start, before), sources(end, after)
        changed = {key for key in a if a[key] != b[key]}
        affected = [path for path, refs in sites.items() if changed.intersection(refs)]
        scenarios[name] = affected
        metrics[name+"DependentFields"] = len(affected)
    metrics.update(xmlElements=sum(1 for _ in root.iter()), expressionFields=len(sites),
                   decodedFrameBytes=sum(a["decodedFrameBytes"] for a in assets.values()))
    return dict(schemaVersion=1, faceFamily=face.name, faceSha256=fingerprint(face),
                device=dict(width=width, height=height, targetHz=hz), metrics=metrics,
                assets=assets, scenarios=scenarios,
                unmodeledSources=sorted({r for refs in sites.values() for r in refs if r not in known}),
                diagnostics=diagnostics)


def compare(report, baseline):
    for key in ("schemaVersion", "device", "faceFamily"):
        if report[key] != baseline[key]:
            raise ValueError(f"Incompatible baseline {key}")
    if baseline["diagnostics"] or report["metrics"].keys() != baseline["metrics"].keys():
        raise ValueError("Baseline must be valid and have matching metrics")
    deltas = {}
    for key, value in report["metrics"].items():
        old = baseline["metrics"][key]
        if type(old) is not int or old < 0:
            raise ValueError(f"Invalid baseline metric {key}")
        deltas[key] = value - old
    return deltas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("face", type=Path)
    parser.add_argument("--profile", default="pixel-watch-4-45mm")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--fail-on-growth", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--validator", type=Path)
    parser.add_argument("--version", type=int, choices=range(1, 6))
    args = parser.parse_args()
    if args.fail_on_growth and not args.baseline:
        parser.error("--fail-on-growth requires --baseline")
    if bool(args.validator) != bool(args.version):
        parser.error("--validator and --version must be supplied together")
    report = analyze(args.face.resolve(), profile(args.profile))
    if args.validator:
        checked(["java", "-jar", args.validator, str(args.version), "--stop-on-fail", args.face/"watchface.xml"])
    if args.baseline:
        report["delta"] = compare(report, json.loads(args.baseline.read_text()))
    result = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end="")
    return int(bool(report["diagnostics"]) or
               (args.fail_on_growth and any(n > 0 for n in report["delta"].values())))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ET.ParseError, ValueError, KeyError, OSError, ImportError) as error:
        sys.exit(str(error))
