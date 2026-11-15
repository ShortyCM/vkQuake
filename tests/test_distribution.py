import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("distribution", ROOT / "Misc/check-distribution.py")
distribution = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(distribution)


class DistributionChecks(unittest.TestCase):
    def make_release(self, directory, *, license_version=3, expected_binary=None,
                     source_name="engine-source.zip", include_source=True, extra_binary=False):
        binary = b"test binary identity"
        source = directory / "engine-source.zip"
        with zipfile.ZipFile(source, "w") as package:
            package.writestr("engine.c", "/* Source fixture. */\n")
        source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
        if not include_source:
            source.unlink()
        manifest = {"components": [{
            "name": "engine",
            "binaries": {"vkQuake.exe": expected_binary or hashlib.sha256(binary).hexdigest()},
            "license_files": ["LICENSE.txt", "LICENSE-THIRDPARTY.txt"],
            "source_archive": source_name,
            "source_sha256": source_digest,
        }]}
        release = directory / "release.zip"
        with zipfile.ZipFile(release, "w") as package:
            package.writestr("LICENSE.txt", (ROOT / ("LICENSE.txt" if license_version == 3 else "LICENSE-GPL-2.0.txt")).read_bytes())
            package.writestr("LICENSE-GPL-2.0.txt", (ROOT / "LICENSE-GPL-2.0.txt").read_bytes())
            package.writestr("DISTRIBUTION.txt", (ROOT / "DISTRIBUTION.txt").read_bytes())
            package.writestr("LICENSE-THIRDPARTY.txt", (ROOT / "LICENSE-THIRDPARTY.txt").read_bytes())
            package.writestr("vkQuake.exe", binary)
            package.writestr("SOURCES.json", json.dumps(manifest))
            if extra_binary:
                package.writestr("unaccounted.dll", b"not in source manifest")
        return release

    def check_fixture(self, **options):
        with tempfile.TemporaryDirectory() as directory:
            return distribution.check(self.make_release(Path(directory), **options))

    def test_complete_paired_package(self):
        self.assertEqual(self.check_fixture(), [])

    def test_gplv2_release_is_rejected(self):
        self.assertTrue(any("GPLv3" in error for error in self.check_fixture(license_version=2)))

    def test_wrong_binary_identity_is_rejected(self):
        self.assertTrue(any("mismatched binary" in error for error in self.check_fixture(expected_binary="0" * 64)))

    def test_missing_source_is_rejected(self):
        self.assertTrue(any("source archive" in error for error in self.check_fixture(include_source=False)))

    def test_unaccounted_library_is_rejected(self):
        self.assertTrue(any("unaccounted.dll" in error for error in self.check_fixture(extra_binary=True)))

    def test_source_outside_release_directory_is_rejected(self):
        self.assertTrue(any("paired local file" in error for error in self.check_fixture(source_name="../source.zip")))


if __name__ == "__main__":
    unittest.main()
