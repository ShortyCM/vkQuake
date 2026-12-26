#!/usr/bin/env python3
"""Package source-built Windows runtimes with their complete source bundle."""
import argparse
from collections import defaultdict
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile


ROOT = Path(__file__).resolve().parent.parent
GIT = 'C:/Program Files/Git/cmd/git.exe'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(source, *args):
    return subprocess.check_output([GIT, '-c', 'safe.directory=' + str(source), '-C', str(source), *args])


def tracked(source):
    return [name for name in git(source, 'ls-files', '-z').decode().split('\0') if name]


def export_source(package, source, prefix, paths=None, revision=None, modified=None):
    paths = paths if paths is not None else tracked(source)
    files = {}
    excluded = ('.dll', '.exe', '.pdb', '.obj', '.iobj', '.ipdb', '.a', '.zip', '.appimage')
    for name in sorted(set(paths)):
        path = source / name
        if not path.is_file() or path.suffix.lower() in excluded:
            continue
        if path.suffix.lower() == '.lib' and name != 'Windows/misc/x64/vulkan-1.lib':
            continue
        if name.startswith(('test-dev/data/', 'test/data/', 'tests/')):
            # Test vectors are not needed to build these dependency libraries.
            # Keep engine tests and source; this filter applies only to deps.
            if source != ROOT:
                continue
        data = path.read_bytes()
        if modified and name in modified:
            data = modified[name] + data
        package.writestr(prefix + '/' + name, data)
        files[name] = sha(data)
    identity = {'revision': revision or git(source, 'rev-parse', 'HEAD').decode().strip(), 'files': files}
    package.writestr(prefix + '/SOURCE-IDENTITY.json', json.dumps(identity, indent=2) + '\n')
    return identity


def dependency_notice(source):
    sections = []
    seen = set()
    for name in tracked(source):
        path = source / name
        if not path.is_file():
            continue
        if re.search(r'(^|/)(COPYING[^/]*|LICENSE[^/]*|AUTHORS|PATENTS)$', name, re.I):
            text = path.read_text(encoding='utf-8', errors='replace').strip()
            if text and text not in seen:
                seen.add(text)
                sections.append(name + '\n\n' + text)
        elif path.suffix.lower() in ('.c', '.h', '.cpp', '.cc', '.hpp'):
            text = path.read_text(encoding='utf-8', errors='replace')
            for block in re.findall(r'/\*.*?\*/', text, re.S):
                if len(block) > 16000 or 'copyright' not in block.lower():
                    continue
                if not re.search(r'permission|redistribution|SPDX-License-Identifier|license', block, re.I):
                    continue
                if 'Simple DirectMedia Layer' in block and '1997-' in block:
                    continue
                if block not in seen:
                    seen.add(block)
                    sections.append(name + '\n\n' + block)
    if not sections:
        raise RuntimeError('No notices found for ' + str(source))
    return ('\n\n' + '=' * 72 + '\n\n').join(sections) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--steam-audio-source', required=True, type=Path)
    parser.add_argument('--runtime-sdk', type=Path, default=ROOT / 'build/release-dependencies/sdk')
    parser.add_argument('--steam-audio-sdk', type=Path, default=ROOT / 'build/steam-audio/sdk')
    parser.add_argument('--executable', type=Path, default=ROOT / 'Windows/VisualStudio/Build-vkQuake/x64/Release/vkQuake.exe')
    parser.add_argument('--output', type=Path, default=ROOT / 'Packaging/Windows/vkQuake-1.38.0-3dfx-rgss-steam-audio-windows-x64.zip')
    parser.add_argument('--dumpbin', type=Path)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    source_archive = args.output.with_name(args.output.stem + '-sources.zip')
    dumpbin = args.dumpbin or Path(shutil.which('dumpbin') or sorted(Path('C:/Program Files/Microsoft Visual Studio').glob('*/*/VC/Tools/MSVC/*/bin/Hostx64/x64/dumpbin.exe'))[-1])
    runtimes = {p.name.lower(): p for p in (args.runtime_sdk / 'bin').glob('*.dll')}
    phonon = args.steam_audio_sdk / 'lib/windows-x64/phonon.dll'
    runtimes['phonon.dll'] = phonon
    payload = {'vkQuake.exe': args.executable, 'phonon.dll': phonon}
    pending = list(payload.values())
    while pending:
        path = pending.pop()
        output = subprocess.check_output([str(dumpbin), '/DEPENDENTS', str(path)], text=True)
        for name in re.findall(r'^\s+([\w.-]+\.dll)\s*$', output, re.M | re.I):
            dependency = runtimes.get(name.lower())
            if dependency is not None:
                if dependency.name not in payload:
                    payload[dependency.name] = dependency
                    pending.append(dependency)
            elif not (name.lower().startswith(('api-ms-win-', 'ext-ms-win-')) or
                      (Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32' / name).is_file()):
                raise RuntimeError('Unresolved runtime dependency: ' + name)
    if 'libcurl.dll' not in payload:
        raise RuntimeError('Build with the pinned runtime SDK including libcurl before packaging')
    records = json.loads((ROOT / 'Misc/windows-dependencies.json').read_text())
    dependencies = {r['name']: ROOT / 'build/release-dependencies/source' / r['name'] for r in records}
    source_revisions = {r['name']: r['revision'] for r in records}
    print('Exporting the exact engine and dependency sources.', flush=True)
    with zipfile.ZipFile(source_archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as sources:
        engine_paths = tracked(ROOT)
        new_paths = git(ROOT, 'ls-files', '--others', '--exclude-standard', '-z').decode().split('\0')
        engine_paths += [name for name in new_paths if name and (name.startswith(('Misc/', '.github/actions/', 'Windows/VisualStudio/', 'tests/')) or name in ('DISTRIBUTION.txt', 'LICENSE-GPL-2.0.txt', 'LICENSE-THIRDPARTY.txt'))]
        engine_identity = export_source(sources, ROOT, 'vkQuake', paths=engine_paths)
        for record in records:
            export_source(sources, dependencies[record['name']], 'vkQuake/build/release-dependencies/source/' + record['name'], revision=record['revision'])
        sdk_source = args.steam_audio_source.resolve()
        sdk_paths = [name for name in tracked(sdk_source) if name.startswith(('core/src/', 'core/build/', 'core/data/', 'core/git/')) or name in ('core/CMakeLists.txt', 'core/README.md', 'core/THIRDPARTY.md', 'LICENSE.md', 'README.md', 'TRADEMARK_RIGHTS.md')]
        sdk_identity = export_source(sources, sdk_source, 'vkQuake/build/steam-audio-upstream', paths=sdk_paths)
        sdk_core = ROOT / 'build/steam-audio/source/core'
        sdk_dependencies = json.loads((sdk_core / 'build/dependencies.json').read_text())
        for name, dep in sdk_dependencies.items():
            source = sdk_core / 'deps-build' / name / 'src' / name
            export_source(sources, source, 'vkQuake/build/steam-audio/source/core/deps-build/' + name + '/src/' + name,
                          revision=dep['fetch']['tag'], modified={'CMakeLists.txt': b'# Modified by Valve Steam Audio: install the static zlib target only.\n'} if name == 'zlib' else None)
        sources.writestr('vkQuake/REBUILD.ps1', '''param([string]$CMake = 'cmake', [string]$MSBuild = 'msbuild', [string]$Generator = 'Visual Studio 18 2026', [string]$Python = 'python')
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & $Python Misc/build-windows-dependencies.py --cmake $CMake --generator $Generator
    if ($LASTEXITCODE) { throw 'Dependency build failed' }
    & $Python Misc/build-steam-audio.py build/steam-audio-upstream --cmake $CMake --generator $Generator
    if ($LASTEXITCODE) { throw 'Steam Audio build failed' }
    & $MSBuild Windows/VisualStudio/vkquake.sln /p:Configuration=Release /p:Platform=x64 "/p:RuntimeSDK=$PSScriptRoot/build/release-dependencies/sdk" /m /nologo /v:minimal
    if ($LASTEXITCODE) { throw 'vkQuake build failed' }
} finally { Pop-Location }
''')
        sources.writestr('SOURCE-README.txt', 'Corresponding Source for vkQuake with 3dfx RGSS and Steam Audio, GPLv3.\n\nThe vkQuake directory contains the exact engine source and pinned dependency sources.\nDependencies are under ignored build/ directories, outside the Git-tracked project.\n\nFrom a Visual Studio Developer PowerShell with Python 3, Git, CMake, the Windows SDK\nand Vulkan SDK installed, run vkQuake/REBUILD.ps1. CMake and MSBuild paths and the\nVisual Studio generator can be passed as parameters. Set VULKAN_SDK to the Vulkan SDK.\nThe default generator is Visual Studio 2026; Visual Studio 2022 can also be selected.\nOriginal source notices, dependency licenses, local patches, and file identities are retained.\n')
    source_digest = sha(source_archive.read_bytes())
    component_for = {'vkQuake.exe': 'vkQuake', 'libcurl.dll': 'curl', 'phonon.dll': 'steam-audio', 'SDL3.dll': 'SDL',
                     'ogg.dll': 'ogg', 'vorbis.dll': 'vorbis', 'vorbisfile.dll': 'vorbis',
                     'opus.dll': 'opus', 'opusfile.dll': 'opusfile', 'FLAC.dll': 'flac',
                     'libmpg123-0.dll': 'mpg123', 'libsyn123-0.dll': 'mpg123', 'libxmp.dll': 'xmp'}
    components = defaultdict(dict)
    for name, path in payload.items():
        if name not in component_for:
            raise RuntimeError('No source component for ' + name)
        components[component_for[name]][name] = sha(path.read_bytes())
    text_payload = {}
    for name in ('LICENSE.txt', 'LICENSE-GPL-2.0.txt', 'DISTRIBUTION.txt', 'LICENSE-THIRDPARTY.txt', 'readme.md'):
        text_payload[name] = (ROOT / name).read_bytes()
    for name in ('LICENSE.md', 'THIRDPARTY.md', 'BUILDINFO.txt'):
        text_payload['SteamAudio-' + {'LICENSE.md': 'LICENSE.txt', 'THIRDPARTY.md': 'THIRDPARTY.txt', 'BUILDINFO.txt': 'BUILDINFO.txt'}[name]] = (args.steam_audio_sdk / name).read_bytes()
    manifest = {'distribution_license': 'GPL-3.0', 'source_archive': source_archive.name, 'components': []}
    for name, binaries in sorted(components.items()):
        licenses = ['LICENSE.txt', 'LICENSE-THIRDPARTY.txt'] if name == 'vkQuake' else ['SteamAudio-LICENSE.txt', 'SteamAudio-THIRDPARTY.txt'] if name == 'steam-audio' else ['LICENSE-' + name + '.txt']
        if name in dependencies:
            text_payload[licenses[0]] = dependency_notice(dependencies[name]).encode('utf-8')
        source_directory = 'vkQuake' if name == 'vkQuake' else 'vkQuake/build/steam-audio-upstream' if name == 'steam-audio' else 'vkQuake/build/release-dependencies/source/' + name
        source_revision = engine_identity['revision'] if name == 'vkQuake' else sdk_identity['revision'] if name == 'steam-audio' else source_revisions[name]
        manifest['components'].append({'name': name, 'binaries': binaries, 'license_files': licenses, 'source_archive': source_archive.name, 'source_sha256': source_digest, 'source_directory': source_directory, 'source_revision': source_revision})
    text_payload['SOURCES.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    text_payload['BUILDINFO.txt'] = ('vkQuake 1.38.0 - 3dfx RGSS and Steam Audio\nDistribution license: GPLv3\nSource base commit: ' + engine_identity['revision'] + '\nSource files: SOURCE-IDENTITY.json in the paired source archive\nCorresponding source: ' + source_archive.name + '\nSource archive SHA256: ' + source_digest + '\n').encode()
    staging = args.output.with_suffix('.zip.tmp')
    with zipfile.ZipFile(staging, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for name, path in sorted(payload.items()):
            package.write(path, name)
        for name, data in sorted(text_payload.items()):
            package.writestr(name, data)
    spec = importlib.util.spec_from_file_location('distribution', ROOT / 'Misc/check-distribution.py')
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    errors = checker.check(staging)
    if errors:
        raise RuntimeError('\n'.join(errors))
    staging.replace(args.output)
    report = {'archive': str(args.output), 'sha256': sha(args.output.read_bytes()), 'bytes': args.output.stat().st_size,
              'source_archive': str(source_archive), 'source_sha256': source_digest, 'source_bytes': source_archive.stat().st_size,
              'binary_files': sorted(payload), 'packaging_checks_passed': True, 'source_base_commit': engine_identity['revision']}
    (ROOT / 'build/license-audit').mkdir(parents=True, exist_ok=True)
    (ROOT / 'build/license-audit/corrected-package.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
