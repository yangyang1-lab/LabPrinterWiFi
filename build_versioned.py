# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Build a version-named Windows executable from APP_VERSION in the source."""
import argparse
import os
import ast
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def bundled_help(guide):
    """Include component notices in the executable's offline help."""
    import html
    import importlib.metadata as metadata
    import zipfile
    base = Path(sys.base_prefix)
    texts = [('Python ' + sys.version.split()[0], (base/'LICENSE.txt').read_text('utf-8'))]
    for package in ('Pillow','reportlab','pypdf','charset-normalizer','PyInstaller'):
        dist = metadata.distribution(package)
        files = [p for p in dist.files or () if '.dist-info/licenses/' in str(p)
                 and p.name.lower().startswith(('license','copying'))]
        if not files:
            raise RuntimeError('Missing third-party license for ' + package)
        for p in files:
            texts.append((package+' '+dist.version, dist.locate_file(p).read_text('utf-8')))
    for component in ('tcl','tk'):
        for archive in sorted((base/'tcl').glob('lib'+component+'*.zip')):
            with zipfile.ZipFile(archive) as z:
                texts.append((archive.stem, z.read(component+'_library/license.terms').decode('utf8')))
    items = ''.join('<h3>'+html.escape(title)+'</h3><pre style="white-space:pre-wrap;overflow-wrap:anywhere">'
                    +html.escape(body)+'</pre>' for title,body in texts)
    section = '<details><summary>第三方组件与许可</summary>'+items+'</details>'
    return guide.read_text('utf8').replace('<footer>', section+'<footer>',1).replace('\r\n','\n').encode()


def read_version(source):
    tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    values = [node.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == "APP_VERSION"
                      for target in node.targets)]
    if len(values) != 1:
        raise ValueError("Expected exactly one top-level APP_VERSION assignment")
    version = ast.literal_eval(values[0])
    if not isinstance(version, str) or not re.fullmatch(r"V[0-9]+(?:\.[0-9]+){1,3}", version):
        raise ValueError("APP_VERSION must be like V1.2.1")
    parts = tuple(int(p) for p in version[1:].split("."))
    if any(p > 65535 for p in parts):
        raise ValueError("Windows version components cannot exceed 65535")
    return version, parts + (0,) * (4 - len(parts))


def make_version_info(template, version_tuple, exe_name):
    numeric = ".".join(map(str, version_tuple))
    for key in ("filevers", "prodvers"):
        template, count = re.subn(r"\b" + key + r"=\([^)]*\)",
                                  key + "=" + str(version_tuple), template)
        if count != 1:
            raise ValueError("Invalid version resource: " + key)
    fields = {"FileVersion": numeric, "ProductVersion": numeric,
              "InternalName": exe_name, "OriginalFilename": exe_name + ".exe"}
    for key, value in fields.items():
        pattern = r"StringStruct\('" + key + r"', '[^']*'\)"
        template, count = re.subn(pattern, lambda _: f"StringStruct('{key}', '{value}')", template)
        if count != 1:
            raise ValueError("Invalid version resource field: " + key)
    return template


def write_icon(path):
    """Render the same printer mark at Windows taskbar and Explorer sizes."""
    import tkinter as tk
    from ui_art import brand
    root = tk.Tk()
    root.withdraw()
    try:
        sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
        frames = [brand(root, size).data(format='png') for size in sizes]
    finally:
        root.destroy()
    directory = bytearray(struct.pack('<HHH', 0, 1, len(frames)))
    offset = 6 + 16 * len(frames)
    for size, frame in zip(sizes, frames):
        if struct.unpack('>II', frame[16:24]) != (size, size):
            raise ValueError('Incorrect PNG icon size')
        directory.extend(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32, len(frame), offset))
        offset += len(frame)
    path.write_bytes(directory + b''.join(frames))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("source", help="Python application source filename")
    parser.add_argument("--check", action="store_true", help="Check version and name without building")
    args = parser.parse_args(argv)
    source = (ROOT / args.source).resolve()
    import tkinter
    if tkinter.TkVersion < 9:
        raise RuntimeError('Use Windows Python with Tk 9 for built-in SVG support (tested with Python 3.15).')
    for module in ('printer_ui.py', 'ui_art.py','file_print.py','print_ui.py','page_preview.py',
                   'device_status.py','device_ui.py','PrintWorker.cs','ScanWorker.cs',
                   'scan_ui.py','scan_pdf.py','update_check.py','build_print.py',
                   'preferences.py','documents.py','toolbox.py'):
        if not (ROOT / module).is_file():
            raise RuntimeError('Missing user interface module: ' + module)
    version, version_tuple = read_version(source)
    guide=ROOT/('LabPrinterWiFi_'+version+'_Help.html')
    if not guide.is_file() or not (ROOT/'local_help.py').is_file():
        raise RuntimeError('Missing offline guide or launcher')
    exe_name = "LabPrinterWiFi_" + version
    resource = make_version_info((ROOT / "version_info_ZYY.txt").read_text(encoding="utf-8-sig"),
                                 version_tuple, exe_name)
    output = ROOT / "dist" / (exe_name + ".exe")
    print(f"Application version: {version}", flush=True)
    print(f"Output: {output}", flush=True)
    if args.check:
        return 0
    if sys.platform != "win32":
        raise RuntimeError("Build the Windows executable on Windows")
    from build_print import compile_print
    worker=compile_print()
    with tempfile.TemporaryDirectory(prefix="labprinter_version_") as temp:
        icon = Path(temp) / "LabPrinter.ico"
        write_icon(icon)
        version_file = Path(temp) / "version_info.txt"
        version_file.write_text(resource, encoding="utf-8")
        help_file = Path(temp) / guide.name
        help_file.write_bytes(bundled_help(guide))
        cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
               "--windowed", "--noupx", "--add-binary", str(worker)+os.pathsep+".",
               "--add-data", str(help_file)+os.pathsep+".",
               "--icon", str(icon), "--name", exe_name, "--version-file", str(version_file),
               "--manifest", str(ROOT / "dpi_manifest.xml"), "--distpath", str(ROOT / "dist"),
               "--workpath", str(ROOT / "build"), str(source)]
        subprocess.run(cmd, cwd=ROOT, check=True)
    if not output.is_file():
        raise RuntimeError(f"Expected EXE not found: {output}")
    print(f"SUCCESS: {output}", flush=True)
    # Publishing is local opt-in only. Ordinary downloads and --check stay offline.
    if (ROOT / ".git" / "labprinter-auto-publish").is_file():
        from publish_source import publish
        publish(version, output)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
