#!/usr/bin/env python3
"""Check a release ZIP's license files and paired source archives.

This checks packaging evidence, not the legal sufficiency of a source archive.
SOURCES.json in the ZIP maps every shipped executable/library to its SHA-256,
license files, and a corresponding source ZIP supplied beside the binary ZIP:

{"components": [{"name": "component", "binaries": {"file.dll": "sha256"},
  "license_files": ["LICENSE-component.txt"],
  "source_archive": "component-source.zip", "source_sha256": "sha256"}]}

Source provenance and completeness still require review. A URL to an upstream
project is not substituted for the paired source archives by this check.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(archive):
    errors = []
    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        files = set(names)
        if len(files) != len(names):
            errors.append("duplicate ZIP entry names")
        for name in ("LICENSE.txt", "LICENSE-GPL-2.0.txt", "DISTRIBUTION.txt", "LICENSE-THIRDPARTY.txt"):
            if name not in files:
                errors.append("missing " + name)
        if "LICENSE.txt" in files and b"Version 3, 29 June 2007" not in package.read("LICENSE.txt"):
            errors.append("LICENSE.txt does not contain GPLv3")
        if "phonon.dll" in files:
            for name in ("SteamAudio-LICENSE.txt", "SteamAudio-THIRDPARTY.txt", "SteamAudio-BUILDINFO.txt"):
                if name not in files:
                    errors.append("missing " + name)
        if "SOURCES.json" not in files:
            errors.append("missing SOURCES.json with exact binary/source identities")
            return errors
        manifest = json.loads(package.read("SOURCES.json"))
        covered = set()
        components = manifest.get("components", [])
        if not isinstance(components, list) or not components:
            errors.append("SOURCES.json must contain a nonempty components list")
            return errors
        for component in components:
            label = component.get("name", "unnamed component")
            binaries = component.get("binaries", {})
            if not isinstance(binaries, dict) or not binaries:
                errors.append(label + ": no binary identities")
                continue
            for name, expected in binaries.items():
                if name in covered:
                    errors.append(name + ": assigned to multiple components")
                covered.add(name)
                if name not in files or digest(package.read(name)) != expected:
                    errors.append(label + ": missing or mismatched binary " + name)
            licenses = component.get("license_files", [])
            if not licenses or any(name not in files or not package.read(name).strip() for name in licenses):
                errors.append(label + ": missing license/notice files")
            source_name = component.get("source_archive", "")
            if not source_name or Path(source_name).name != source_name or "/" in source_name or "\\" in source_name:
                errors.append(label + ": source_archive must name a paired local file")
                continue
            source = archive.parent / source_name
            if not source.is_file() or digest(source.read_bytes()) != component.get("source_sha256"):
                errors.append(label + ": missing or mismatched source archive " + source_name)
            elif not zipfile.is_zipfile(source):
                errors.append(label + ": source archive is not a ZIP")
            else:
                with zipfile.ZipFile(source) as sources:
                    if not sources.namelist() or sources.testzip() is not None:
                        errors.append(label + ": empty or corrupt source archive")
        for name in sorted(files):
            if Path(name).suffix.lower() in (".exe", ".dll") and name not in covered:
                errors.append("no corresponding-source identity for " + name)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        errors = check(args.archive)
    except (OSError, ValueError, TypeError, AttributeError, zipfile.BadZipFile) as error:
        errors = [str(error)]
    result = {"archive": str(args.archive.resolve()), "packaging_checks_passed": not errors, "errors": errors}
    if args.report:
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
