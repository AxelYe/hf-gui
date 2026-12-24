#!/usr/bin/env python3
"""Zip a built executable together with the runtime locale files.
"""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT / 'dist'
SRC_LOCALE = ROOT / 'src' / 'hf_model_manager' / 'resources' / 'locale'
LOCALES = ('zh_CN.json', 'en_US.json')

from build import platform_tag  # noqa: E402  (scripts/ is on sys.path when run directly)


def add_file(archive: zipfile.ZipFile, source: Path, arcname: str, *, executable: bool = False) -> None:
    info = zipfile.ZipInfo.from_file(source, arcname)
    info.compress_type = zipfile.ZIP_DEFLATED
    if executable:
        info.external_attr = 0o100755 << 16
    with source.open('rb') as handle:
        archive.writestr(info, handle.read())


def package(platform: str, arch: str) -> Path:
    suffix = '.exe' if platform == 'windows' else ''
    binary = DIST_DIR / f'hf-model-manager-{platform}-{arch}{suffix}'
    if not binary.is_file():
        raise FileNotFoundError(f'built executable not found: {binary}')
    for name in LOCALES:
        if not (SRC_LOCALE / name).is_file():
            raise FileNotFoundError(f'locale file not found: {SRC_LOCALE / name}')
    output = DIST_DIR / f'hf-model-manager-{platform}-{arch}.zip'
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        add_file(archive, binary, binary.name, executable=True)
        for name in LOCALES:
            add_file(archive, SRC_LOCALE / name, f'locale/{name}')
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=('windows', 'linux', 'macos'))
    parser.add_argument('--arch', choices=('x64', 'arm64', 'x86'))
    args = parser.parse_args()
    platform, arch = (args.platform, args.arch) if args.platform and args.arch else platform_tag()
    try:
        output = package(platform, arch)
    except FileNotFoundError as exc:
        print(f'[package] {exc}', file=sys.stderr)
        return 1
    size_mb = output.stat().st_size / (1024 * 1024)
    print(f'[package] done: {output} ({size_mb:.1f} MB)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
