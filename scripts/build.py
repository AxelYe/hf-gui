#!/usr/bin/env python3
"""Build a single-file executable with Nuitka for the current platform.

Nuitka does not cross-compile: run this script on each target OS (Windows,
Linux, macOS).  It picks the right flags for the host, bundles the locale
resources, and copies the result to dist/hf-model-manager-<os>-<arch>.
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_LOCALE = ROOT / 'src' / 'hf_model_manager' / 'resources' / 'locale'
SRC_DOCS = ROOT / 'src' / 'hf_model_manager' / 'resources' / 'docs'
ENTRY = ROOT / 'main.py'
BUILD_DIR = ROOT / 'build' / 'nuitka'
DIST_DIR = ROOT / 'dist'

APP_NAME = 'HF Model Manager'
COMPANY = 'HF Model Manager'


def app_version() -> str:
    text = (ROOT / 'src' / 'hf_model_manager' / '__init__.py').read_text(encoding='utf-8')
    match = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", text)
    return match.group(1) if match else '0.0.0'


def platform_tag() -> tuple[str, str]:
    if sys.platform.startswith('win'):
        os_name = 'windows'
    elif sys.platform == 'darwin':
        os_name = 'macos'
    else:
        os_name = 'linux'
    machine = platform.machine().lower()
    arch = {
        'amd64': 'x64',
        'x86_64': 'x64',
        'arm64': 'arm64',
        'aarch64': 'arm64',
        'x86': 'x86',
        'i386': 'x86',
        'i686': 'x86',
    }.get(machine, machine or 'unknown')
    return os_name, arch


def binary_name() -> str:
    os_name, arch = platform_tag()
    suffix = '.exe' if os_name == 'windows' else ''
    return f'hf-model-manager-{os_name}-{arch}{suffix}'


def numeric_version(version: str) -> str:
    parts = [p for p in re.split(r'[^0-9]+', version) if p][:4]
    while len(parts) < 4:
        parts.append('0')
    return '.'.join(parts)


def detect_local_windows_gcc() -> tuple[Path, Path] | None:
    """Find an MSYS2 gcc/g++ on this machine (used instead of downloading winlibs).

    Nuitka normally ignores gcc it did not download itself; passing
    --experimental=force-accept-windows-gcc plus CC/CXX makes it use this one.
    Set HF_MM_NO_LOCAL_GCC=1 to fall back to Nuitka's downloaded MinGW64.
    """
    if sys.platform != 'win32':
        return None
    roots: list[Path] = []
    for key in ('MSYS2_ROOT', 'MSYS2_HOME'):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value))
    roots += [Path(p) for p in ('C:\\msys64', 'D:\\msys64', 'E:\\msys64',
                                'C:\\tools\\msys64', 'D:\\tools\\msys64', 'E:\\tools\\msys64',
                                'D:\\programs\\msys64', 'E:\\programs\\msys64')]
    for entry in os.environ.get('PATH', '').split(os.pathsep):
        candidate = Path(entry)
        if candidate.name.lower() in ('ucrt64', 'mingw64', 'mingw32') and candidate.parent not in roots:
            roots.append(candidate.parent)
    for root in roots:
        for flavor in ('ucrt64', 'mingw64', 'mingw32'):
            gcc = root / flavor / 'bin' / 'gcc.exe'
            gxx = root / flavor / 'bin' / 'g++.exe'
            if gcc.is_file() and gxx.is_file():
                return gcc, gxx
    return None


def generate_windows_icon(target_dir: Path) -> Path | None:
    """Render the in-app logo to a multi-size .ico (Windows only) and PNG."""
    if sys.platform != 'win32':
        return None
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance() or QGuiApplication([])
        from hf_model_manager.ui.icons import app_icon

        icon = app_icon()
        sizes = [16, 24, 32, 48, 64, 128, 256]
        images: list[tuple[int, bytes]] = []
        for size in sizes:
            pixmap = icon.pixmap(size, size)
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.WriteOnly)
            pixmap.save(buffer, 'PNG')
            buffer.close()
            images.append((size, bytes(data)))
        header = struct.pack('<HHH', 0, 1, len(images))
        offset = 6 + 16 * len(images)
        entries = b''
        payload = b''
        for size, png in images:
            dim = 0 if size >= 256 else size
            entries += struct.pack('<BBBBHHII', dim, dim, 0, 0, 1, 32, len(png), offset)
            offset += len(png)
            payload += png
        target_dir.mkdir(parents=True, exist_ok=True)
        ico_path = target_dir / 'icon.ico'
        ico_path.write_bytes(header + entries + payload)
        del app
        return ico_path
    except Exception as exc:  # noqa: BLE001
        print(f'[build] could not generate icon, continuing without it: {exc}')
        return None


def build_command(*, jobs: int, debug: bool, icon: Path | None, force_accept_gcc: bool = False,
                  onefile_no_compression: bool = False) -> list[str]:
    version = app_version()
    cmd = [
        sys.executable, '-m', 'nuitka',
        '--onefile',
        '--assume-yes-for-downloads',
        '--enable-plugin=pyside6',
        f'--output-dir={BUILD_DIR}',
        f'--output-filename={binary_name()}',
        f'--jobs={jobs}',
        '--include-package=hf_model_manager',
        '--include-module=socks',
        '--include-module=urllib3.contrib.socks',
        f'--include-data-dir={SRC_LOCALE}=hf_model_manager/resources/locale',
        f'--include-data-dir={SRC_LOCALE}=locale',
        f'--include-data-dir={SRC_DOCS}=hf_model_manager/resources/docs',
        f'--include-data-dir={SRC_DOCS}=docs',
        f'--company-name={COMPANY}',
        f'--product-name={APP_NAME}',
        f'--file-description={APP_NAME} - Hugging Face model download manager',
        f'--file-version={numeric_version(version)}',
        f'--product-version={numeric_version(version)}',
    ]
    if force_accept_gcc:
        cmd.append('--experimental=force-accept-windows-gcc')
    if onefile_no_compression:
        cmd.append('--onefile-no-compression')
    if sys.platform == 'win32':
        cmd.append('--windows-console-mode=console' if debug else '--windows-console-mode=disable')
        if icon is not None:
            cmd.append(f'--windows-icon-from-ico={icon}')
    cmd.append(str(ENTRY))
    return cmd


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs', type=int, default=max(1, os.cpu_count() or 1), help='parallel C compiler jobs')
    parser.add_argument('--debug', action='store_true', help='keep the console window on Windows')
    parser.add_argument('--clean', action='store_true', help='discard Nuitka build cache before building')
    parser.add_argument(
        '--onefile-no-compression', action='store_true',
        help='disable Nuitka onefile zstd compression of the payload (larger binary, avoids zstd OOM)',
    )
    args = parser.parse_args()

    if not SRC_LOCALE.is_dir():
        print(f'locale resources not found: {SRC_LOCALE}', file=sys.stderr)
        return 1
    if not SRC_DOCS.is_dir():
        print(f'documentation resources not found: {SRC_DOCS}', file=sys.stderr)
        return 1
    if not ENTRY.is_file():
        print(f'entry script not found: {ENTRY}', file=sys.stderr)
        return 1

    env = os.environ.copy()
    force_accept_gcc = False
    if sys.platform == 'win32' and not env.get('HF_MM_NO_LOCAL_GCC'):
        local = detect_local_windows_gcc() if not (env.get('CC') and env.get('CXX')) else None
        if local is not None:
            env['CC'], env['CXX'] = (str(local[0]), str(local[1]))
            force_accept_gcc = True
            print(f'[build] local C compiler: {local[0]}')
        elif env.get('CC') and env.get('CXX'):
            force_accept_gcc = True
            print(f'[build] C compiler from environment: {env["CC"]}')
        else:
            print('[build] no local MSYS2 gcc found; Nuitka will use (or download) its MinGW64')

    icon = generate_windows_icon(BUILD_DIR)
    cmd = build_command(
        jobs=args.jobs, debug=args.debug, icon=icon, force_accept_gcc=force_accept_gcc,
        onefile_no_compression=args.onefile_no_compression,
    )
    if args.clean:
        cmd.insert(3, '--clean')
    print('[build] ' + ' '.join(cmd))
    result = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if result.returncode != 0:
        print(f'[build] Nuitka failed with exit code {result.returncode}', file=sys.stderr)
        return result.returncode

    built = BUILD_DIR / binary_name()
    if not built.is_file():
        print(f'[build] expected output missing: {built}', file=sys.stderr)
        return 1
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    destination = DIST_DIR / binary_name()
    try:
        shutil.copy2(built, destination)
    except PermissionError:
        print(
            f'[build] built successfully, but cannot overwrite {destination} because it is in use.\n'
            f'[build] close the running application, then copy:\n'
            f'[build]   {built}\n[build] to {destination}',
            file=sys.stderr,
        )
        return 1
    if sys.platform != 'win32':
        destination.chmod(0o755)
    size_mb = destination.stat().st_size / (1024 * 1024)
    print(f'[build] done: {destination} ({size_mb:.1f} MB)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())