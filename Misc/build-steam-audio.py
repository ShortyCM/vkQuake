#!/usr/bin/env python3
"""Build Valve's native SDK from an existing source checkout (Windows x64).

Uses the SDK's pinned dependency manifest and dependency builder. All generated
files, including the SDK's plugin-copy post-build steps, stay under build/.
No SDK source or prebuilt SDK is downloaded. Only missing third-party
dependencies are fetched by Valve's build script.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from source_identity import verify_archive_source


def run(*args, **kwargs):
    subprocess.run([str(x) for x in args], check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Existing ValveSoftware/steam-audio checkout")
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--output", type=Path, help="SDK output directory (default: ignored build/steam-audio/sdk)")
    parser.add_argument("--headers-only", action="store_true", help="Prepare SDK headers and notices without building a runtime (all platforms)")
    parser.add_argument("--generator", default="Visual Studio 18 2026")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parent.parent
    source = args.source.resolve()
    core = repo / "build/steam-audio/source/core"
    out = args.output.resolve() if args.output else repo / "build/steam-audio/sdk"
    if not (source / "core/src/core/phonon.h").is_file():
        parser.error("source must contain core/src/core/phonon.h")
    # SDK files are generated build inputs, never repository source files.
    if out == repo or (repo in out.parents and repo / "build" not in out.parents):
        parser.error("SDK output inside vkQuake must be under ignored build/")
    if args.headers_only:
        version = re.search(r"project\(Phonon VERSION (\d+)\.(\d+)\.(\d+)\)",
                            (source / "core/CMakeLists.txt").read_text())
        if not version:
            parser.error("cannot determine Steam Audio version")
        header = (source / "core/src/core/phonon_version.h.in").read_text()
        for part, value in zip(("MAJOR", "MINOR", "PATCH"), version.groups()):
            header = header.replace("@PROJECT_VERSION_" + part + "@", value)
        (out / "include").mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "core/src/core/phonon.h", out / "include/phonon.h")
        shutil.copy2(source / "LICENSE.md", out / "LICENSE.md")
        if not (out / "THIRDPARTY.md").exists():
            shutil.copy2(source / "core/THIRDPARTY.md", out / "THIRDPARTY.md")
        (out / "include/phonon_version.h").write_text(header, encoding="utf-8")
        print("Steam Audio headers prepared in", out)
        return
    # The SDK has post-build steps that copy into its sibling plugin folders.
    # Stage the user's source locally so these cannot modify their checkout.
    for directory in ("src", "build", "data", "git"):
        shutil.copytree(source / "core" / directory, core / directory,
                        dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for filename in ("CMakeLists.txt", "README.md", "THIRDPARTY.md"):
        shutil.copy2(source / "core" / filename, core / filename)
    # 4.8.1's non-IPP convolution has an aligned load in its unaligned SIMD
    # branch. A 512-sample FFT has 513 complex bins, so odd Ambisonic channels
    # reliably trigger an access violation. Keep the one-line fix reviewable.
    git = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/cmd/git.exe"
    if not git.is_file():
        git = shutil.which("git") or "git"
    run(git, "apply", "--unsafe-paths", "--directory=" + str(core), repo / "Misc/steam-audio-pffft-alignment.patch", cwd=repo)
    # Speaker gains must interpolate over samples, not output channels.
    run(git, "apply", "--unsafe-paths", "--directory=" + str(core), repo / "Misc/steam-audio-panning.patch", cwd=repo)
    for filename, description in (
            ("src/core/array_math.cpp", "Use an unaligned SIMD load for the unaligned convolution branch."),
            ("src/core/panning_effect.cpp", "Interpolate speaker gains over samples instead of channels.")):
        path = core / filename
        path.write_text("// Modified for vkQuake: " + description + "\n" + path.read_text(), encoding="utf-8")
    manifest_path = core / "build/dependencies.json"
    manifest = json.loads(manifest_path.read_text())
    manifest = {k: manifest[k] for k in ("flatbuffers", "pffft", "zlib", "mysofa")}
    for name, dep in manifest.items():
        archived_source = core / 'deps-build' / name / 'src' / name
        if (archived_source / 'SOURCE-IDENTITY.json').is_file():
            verify_archive_source(archived_source, dep['fetch']['tag'])
            # The archive contains the exact source after Valve's dependency
            # patch was applied. Keep it intact without requiring a Git reset.
            dep['fetch'].pop('patch', None)
        dep.setdefault("configure", {}).setdefault("cmake", []).append({
            "flags": ["-DCMAKE_POLICY_VERSION_MINIMUM=3.15"]})
    manifest_path.write_text(json.dumps(manifest, indent=2))
    builder = core / "build/get_dependencies.py"
    text = builder.read_text()
    text = text.replace("return 'Visual Studio 17 2022'", "return " + repr(args.generator))
    # Preserve prominent modification notices in redistributed patched sources.
    builder.write_text("# Modified for vkQuake: select the requested Visual Studio generator.\n" + text, encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = str(Path(args.cmake).resolve().parent) + os.pathsep + env["PATH"]
    git_dir = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/cmd"
    if git_dir.is_dir():
        env["PATH"] = str(git_dir) + os.pathsep + env["PATH"]
    import sys
    run(sys.executable, builder, "--platform", "windows", "--architecture", "x64",
        "--toolchain", "vs2022", cwd=core / "build", env=env)
    native = repo / "build/steam-audio/native"
    options = ["-D" + name + "=OFF" for name in (
        "STEAMAUDIO_BUILD_TESTS", "STEAMAUDIO_BUILD_ITESTS", "STEAMAUDIO_BUILD_BENCHMARKS",
        "STEAMAUDIO_BUILD_SAMPLES", "STEAMAUDIO_BUILD_DOCS", "STEAMAUDIO_ENABLE_IPP",
        "STEAMAUDIO_ENABLE_EMBREE", "STEAMAUDIO_ENABLE_RADEONRAYS", "STEAMAUDIO_ENABLE_TRUEAUDIONEXT")]
    run(args.cmake, "-S", core, "-B", native, "-G", args.generator, "-A", "x64", *options, env=env)
    run(args.cmake, "--build", native, "--config", "Release", "--target", "phonon", "--parallel", env=env)
    (out / "lib/windows-x64").mkdir(parents=True, exist_ok=True)
    (out / "include").mkdir(parents=True, exist_ok=True)
    for filename in ("phonon.dll", "phonon.lib"):
        shutil.copy2(native / "src/core/Release" / filename, out / "lib/windows-x64" / filename)
    shutil.copy2(core / "src/core/phonon.h", out / "include/phonon.h")
    shutil.copy2(native / "src/core/phonon_version.h", out / "include/phonon_version.h")
    shutil.copy2(source / "LICENSE.md", out / "LICENSE.md")
    shutil.copy2(source / "core/THIRDPARTY.md", out / "THIRDPARTY.md")
    # Include notices for the exact dependencies selected by this build, including
    # FlatBuffers and zlib, which Valve's core THIRDPARTY.md does not reproduce.
    with (out / "THIRDPARTY.md").open("a", encoding="utf-8") as notices:
        for name, license_name in (("flatbuffers", "LICENSE.txt"), ("pffft", "LICENSE.txt"),
                                   ("zlib", "LICENSE"), ("mysofa", "LICENSE")):
            license_path = core / "deps-build" / name / "src" / name / license_name
            notices.write("\n\n## Build dependency: " + name + "\n\n" + license_path.read_text())
    revision = subprocess.run([str(git), "-c", "safe.directory=" + str(source), "-C", str(source), "rev-parse", "HEAD"],
                              capture_output=True, text=True)
    source_revision = (verify_archive_source(source)['revision'] if (source / 'SOURCE-IDENTITY.json').is_file()
                       else revision.stdout.strip() if revision.returncode == 0
                       else "local source (git revision unavailable)")
    digest = hashlib.sha256((out / "lib/windows-x64/phonon.dll").read_bytes()).hexdigest()
    (out / "BUILDINFO.txt").write_text(
        "Steam Audio native SDK, Windows x64 Release\n"
        "Source: https://github.com/ValveSoftware/steam-audio\n"
        "Revision: " + source_revision + "\n"
        "Build: Misc/build-steam-audio.py\n"
        "Local fix: Misc/steam-audio-pffft-alignment.patch\n"
        "Local fix: Misc/steam-audio-panning.patch\n"
        "Build adjustments: select four pinned dependencies, add CMake policy compatibility, select Visual Studio generator\n"
        "Features: built-in HRTF, default CPU ray tracer, PFFFT convolution, libmysofa\n"
        "Disabled: IPP, Embree, Radeon Rays, TrueAudio Next, samples, tests, documentation\n"
        "phonon.dll SHA256: " + digest + "\n", encoding="utf-8")
    print("Steam Audio runtime built from", source, "and installed to", out)


if __name__ == "__main__":
    main()
