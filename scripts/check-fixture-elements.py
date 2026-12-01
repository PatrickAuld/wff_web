"""Check the visual fixture corpus against concrete element names in Google's validator."""
import argparse
import io
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validator", type=Path)
    args = parser.parse_args()
    xs = "{http://www.w3.org/2001/XMLSchema}"
    required = set()
    with zipfile.ZipFile(args.validator) as jar, zipfile.ZipFile(io.BytesIO(jar.read("docs.zip"))) as schemas:
        for path in schemas.namelist():
            if path.endswith(".xsd"):
                for el in ET.fromstring(schemas.read(path)).iter(xs + "element"):
                    if el.get("name") and el.get("abstract") != "true":
                        required.add(el.get("name"))
    exercised = set()
    for path in (Path(__file__).resolve().parents[1] / "test/fixtures").glob("*/fixture.json"):
        fixture = json.loads(path.read_text())
        if fixture["scenarios"]:
            exercised.update(el.tag for el in ET.parse(path.parent / fixture.get("watchface", "watchface.xml")).iter())
    if not required:
        sys.exit("Validator contains no XSD element declarations")
    missing = sorted(required - exercised)
    print(f"{len(required) - len(missing)}/{len(required)} concrete WFF element names appear in visual fixtures")
    if missing:
        sys.exit("Missing from visual fixtures: " + ", ".join(missing))


if __name__ == "__main__":
    main()
