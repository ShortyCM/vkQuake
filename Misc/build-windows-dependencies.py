#!/usr/bin/env python3
"""Build separately supplied, pinned Windows runtime dependencies from source.

All checkouts, builds, and installed files stay under ignored build/. Pass
--fetch to obtain missing pinned checkouts. No dependency source is vendored.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from source_identity import verify_archive_source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    parser.add_argument('--cmake', default='cmake')
    parser.add_argument('--generator', default='Visual Studio 18 2026')
    parser.add_argument('--only', action='append', help='Build only the named dependency (repeatable)')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    work = root / 'build/release-dependencies'
    prefix = work / 'sdk'
    logs = work / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    git = shutil.which('git')
    if Path('C:/Program Files/Git/cmd/git.exe').is_file():
        git = 'C:/Program Files/Git/cmd/git.exe'
    records = json.loads((root / 'Misc/windows-dependencies.json').read_text())
    options = {
        'curl': ['-DBUILD_CURL_EXE=OFF', '-DBUILD_LIBCURL_DOCS=OFF', '-DBUILD_MISC_DOCS=OFF',
                 '-DENABLE_CURL_MANUAL=OFF', '-DCURL_USE_SCHANNEL=ON', '-DCURL_USE_OPENSSL=OFF',
                 '-DCURL_USE_LIBPSL=OFF', '-DCURL_USE_LIBSSH2=OFF', '-DUSE_NGHTTP2=OFF',
                 '-DUSE_LIBIDN2=OFF', '-DCURL_ZLIB=OFF', '-DCURL_BROTLI=OFF', '-DCURL_ZSTD=OFF'],
        'ogg': ['-DINSTALL_DOCS=OFF'],
        'vorbis': [],
        'flac': ['-DBUILD_CXXLIBS=OFF', '-DBUILD_PROGRAMS=OFF', '-DBUILD_EXAMPLES=OFF',
                 '-DBUILD_DOCS=OFF', '-DINSTALL_MANPAGES=OFF', '-DWITH_OGG=OFF'],
        'opus': ['-DOPUS_BUILD_PROGRAMS=OFF', '-DOPUS_BUILD_TESTING=OFF'],
        'opusfile': [],
        'mpg123': ['-DBUILD_LIBOUT123=OFF', '-DBUILD_PROGRAMS=OFF', '-DNO_MESSAGES=ON',
                   '-DNETWORK=OFF', '-DUSE_MODULES=OFF'],
        'xmp': ['-DBUILD_STATIC=OFF', '-DBUILD_SHARED=ON', '-DWITH_UNIT_TESTS=OFF'],
        'SDL': ['-DSDL_SHARED=ON', '-DSDL_STATIC=OFF', '-DSDL_TESTS=OFF', '-DSDL_TEST_LIBRARY=OFF'],
    }
    for record in records:
        name = record['name']
        if args.only and name not in args.only:
            continue
        source = work / 'source' / name
        identity_path = source / 'SOURCE-IDENTITY.json'
        if not (source / '.git').is_dir() and not identity_path.is_file():
            if not args.fetch:
                parser.error('Missing ' + str(source) + '; use --fetch')
            source.mkdir(parents=True, exist_ok=True)
            subprocess.run([git, 'init', str(source)], check=True)
            subprocess.run([git, '-C', str(source), 'remote', 'add', 'origin', record['repository']], check=True)
            subprocess.run([git, '-C', str(source), 'fetch', '--depth', '1', 'origin', record['revision']], check=True)
            subprocess.run([git, '-C', str(source), 'checkout', '--detach', 'FETCH_HEAD'], check=True)
        git_args = [git, '-c', 'safe.directory=' + str(source), '-C', str(source)]
        if (source / '.git').is_dir():
            revision = subprocess.check_output([*git_args, 'rev-parse', 'HEAD'], text=True).strip()
            if subprocess.check_output([*git_args, 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
                parser.error(name + ' has modified tracked sources; use a clean pinned checkout')
        else:
            identity = verify_archive_source(source, record['revision'])
            revision = identity['revision']
        if revision != record['revision']:
            parser.error(name + ' source is not at the pinned revision')
        configure_source = source
        if name == 'mpg123':
            configure_source = source / 'ports/cmake'
        if name == 'opusfile':
            # The release uses autotools. Supply a small MSVC build definition
            # alongside its untouched source, matching Makefile.am's file list.
            configure_source = work / 'opusfile-cmake'
            configure_source.mkdir(exist_ok=True)
            (configure_source / 'CMakeLists.txt').write_text('''cmake_minimum_required(VERSION 3.16)
project(opusfile C)
find_package(Ogg CONFIG REQUIRED)
find_package(Opus CONFIG REQUIRED)
add_library(opusfile SHARED
    "${OPUSFILE_SOURCE}/src/info.c" "${OPUSFILE_SOURCE}/src/internal.c"
    "${OPUSFILE_SOURCE}/src/opusfile.c" "${OPUSFILE_SOURCE}/src/stream.c")
target_include_directories(opusfile PRIVATE "${OPUSFILE_SOURCE}/include" "${CMAKE_INSTALL_PREFIX}/include/opus")
target_compile_definitions(opusfile PRIVATE OP_DISABLE_HTTP OP_HAVE_LRINTF _CRT_SECURE_NO_WARNINGS)
target_link_libraries(opusfile PRIVATE Ogg::ogg Opus::opus)
set_target_properties(opusfile PROPERTIES WINDOWS_EXPORT_ALL_SYMBOLS ON)
install(TARGETS opusfile RUNTIME DESTINATION bin ARCHIVE DESTINATION lib)
install(FILES "${OPUSFILE_SOURCE}/include/opusfile.h" DESTINATION include)
''', encoding='utf-8')
        commands = [
            [args.cmake, '-S', str(configure_source), '-B', str(work / 'native' / name),
             '-G', args.generator, '-A', 'x64', '-DCMAKE_INSTALL_PREFIX=' + str(prefix),
             '-DCMAKE_PREFIX_PATH=' + str(prefix), '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
             '-DBUILD_SHARED_LIBS=ON', '-DBUILD_TESTING=OFF',
             '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreadedDLL',
             *(['-DOPUSFILE_SOURCE=' + source.as_posix()] if name == 'opusfile' else []), *options[name]],
            [args.cmake, '--build', str(work / 'native' / name), '--config', 'Release', '--parallel', '8'],
            [args.cmake, '--install', str(work / 'native' / name), '--config', 'Release'],
        ]
        log = logs / (name + '.log')
        print('Building ' + name + ' from ' + revision, flush=True)
        with log.open('w', encoding='utf-8') as output:
            for command in commands:
                result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT)
                if result.returncode:
                    output.flush()
                    print('\n'.join(log.read_text(errors='replace').splitlines()[-40:]))
                    raise RuntimeError(name + ' build failed; see ' + str(log))
        print('Installed ' + name, flush=True)
    # Preserve the existing engine link names while using the source-built DLLs.
    # Renaming an import library does not change the DLL name embedded in it.
    aliases = {'libcurl.lib': 'libcurl_imp.lib', 'libogg.lib': 'ogg.lib', 'libvorbis.lib': 'vorbis.lib',
               'libvorbisfile.lib': 'vorbisfile.lib', 'libopus.lib': 'opus.lib',
               'libopusfile.lib': 'opusfile.lib', 'libFLAC.lib': 'FLAC.lib',
               'libxmp.lib': 'xmp.lib', 'libmpg123.lib': 'mpg123.lib'}
    for destination_name, source_name in aliases.items():
        source_lib = prefix / 'lib' / source_name
        destination_lib = prefix / 'lib' / destination_name
        if source_lib.is_file() and source_lib != destination_lib:
            shutil.copy2(source_lib, destination_lib)
    (prefix / 'REVISIONS.json').write_text(json.dumps(records, indent=2) + '\n', encoding='utf-8')
    print('Dependency SDK: ' + str(prefix))


if __name__ == '__main__':
    main()
