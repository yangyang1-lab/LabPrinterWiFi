# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Maintainer-only source and binary publication after a successful Windows build."""
import ast
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

from github_release import GitHub, PROJECT, upload_release


ROOT = Path(__file__).resolve().parent
REMOTE = f'https://github.com/{PROJECT}.git'
MARKER = ROOT / '.git' / 'labprinter-auto-publish'
PENDING = ROOT / '.git' / 'labprinter-release-pending'
ENTRY = re.compile(r'HP_Printer_WiFi_V(\d+_\d+_\d+)\.py')
STATIC = {
    'Build_EXE.bat', '.gitattributes', '.gitignore', 'LICENSE', 'README.md',
    'README_ZYY.txt', 'CONTRIBUTING.md', 'dpi_manifest.xml', 'version_info_ZYY.txt',
    'Printer_Driver.txt', 'PrintWorker.cs', 'ScanWorker.cs',
    *('docs/images/' + name + '.png' for name in ('adf','full','print','setup','status')),
}


def git(*args, binary=False):
    result = subprocess.run(['git', *args], cwd=ROOT, check=True, stdout=subprocess.PIPE,
                            timeout=120, env=dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never'))
    return result.stdout if binary else result.stdout.decode('utf8').strip()


def version_tuple(value):
    if not re.fullmatch(r'V\d+\.\d+\.\d+', value):
        raise RuntimeError('Expected a release version such as V1.5.2.')
    return tuple(map(int, value[1:].split('.')))


def previous_version(base):
    names = git('ls-tree', '--name-only', base).splitlines()
    versions = [m[1] for name in names if (m := ENTRY.fullmatch(name))]
    if len(versions) != 1:
        raise RuntimeError('Cannot determine the published version.')
    return 'V' + versions[0].replace('_', '.')


def check_source(folder, version):
    main = 'HP_Printer_WiFi_' + version.replace('.', '_') + '.py'
    guide = 'LabPrinterWiFi_' + version + '_Help.html'
    files = {p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file()}
    if not {main, guide, 'printer_setup.py', 'LICENSE', 'build_versioned.py'} <= files:
        raise RuntimeError('Incomplete release tree.')
    safe = {'EXPECTED_MAC': '', 'DIRECT_PASSWORD': None, 'DIRECT_SSID': 'DIRECT-EXAMPLE',
            'APP_VERSION': version}
    module = ast.parse((folder/main).read_text('utf-8-sig'))
    found = {}
    for stmt in module.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
            key = stmt.targets[0].id
            if key in safe:
                if key in found or not isinstance(stmt.value, ast.Constant):
                    raise RuntimeError('Unexpected printer configuration.')
                found[key] = stmt.value.value
    if found != safe:
        raise RuntimeError('Refusing to publish a private or mismatched build.')
    for name in files:
        path = folder/name
        if name not in STATIC | {main, guide} and not re.fullmatch(r'[a-z][a-z0-9_]*\.py', name):
            raise RuntimeError('Unexpected release file: ' + name)
        if path.is_symlink():
            raise RuntimeError('Symlinks cannot be published.')
        if name.endswith('.png'):
            if not path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'):
                raise RuntimeError('Invalid screenshot.')
            continue
        text = path.read_text('utf-8-sig')
        if re.search(r'(?i)(github_pat_\w{20}|gh[pousr]_\w{25}|-----BEGIN [A-Z ]*PRIVATE KEY-----|'
                     r'[a-z]:[\\/]Users[\\/]|(?:password|api_key|token)\s*=\s*[\x22\x27][^\x22\x27\r\n]{8,}[\x22\x27])',
                     text) and not name.startswith('test_'):
            raise RuntimeError('Review potentially sensitive data in ' + name)


def verify_snapshot(tree, version, exe):
    import marshal
    from PyInstaller.archive.readers import CArchiveReader
    expected = ROOT / 'dist' / f'LabPrinterWiFi_{version}.exe'
    if exe != expected or exe.resolve() != expected or not exe.is_file():
        raise RuntimeError('Only the official open-source build can be attached.')
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    archive = git('archive', '--format=zip', tree, binary=True)
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(archive)) as release:
        release.extractall(tmp)
        check_source(Path(tmp), version)
        bundle = CArchiveReader(str(exe))
        modules = bundle.open_embedded_archive('PYZ.pyz')
        if 'printer_setup' not in modules.toc or not (Path(tmp)/'printer_setup.py').is_file():
            raise RuntimeError('Not an open-source build.')
        if bundle.extract('PrintWorker.exe') != (ROOT/'build'/'PrintWorker.exe').read_bytes():
            raise RuntimeError('The packaged print worker does not match the current build.')
        # An edit during compilation must not publish sources for a different build.
        for path in Path(tmp).glob('*.py'):
            if ENTRY.fullmatch(path.name):
                code = marshal.loads(bundle.extract(path.stem))
            elif path.stem in modules.toc:
                code = modules.extract(path.stem)
            else:
                continue
            if code != compile(path.read_bytes(), code.co_filename, 'exec'):
                raise RuntimeError('Rebuild after changes to ' + path.name)
        guide = 'LabPrinterWiFi_' + version + '_Help.html'
        from build_versioned import bundled_help
        if bundle.extract(guide).replace(b'\r\n', b'\n') != bundled_help(Path(tmp)/guide):
            raise RuntimeError('Rebuild after offline help changes.')
        for command in ([sys.executable, '-B', 'build_print.py'],
                        [sys.executable, '-B', '-m', 'unittest', '-q'], [str(exe), '--check-ui']):
            subprocess.run(command, cwd=tmp, timeout=300, check=True)
    if hashlib.sha256(exe.read_bytes()).hexdigest() != digest:
        raise RuntimeError('The EXE changed during verification.')
    return digest


def publish_binary(version, head, exe, digest):
    if git('ls-remote','origin','refs/heads/main').split()[0] != head:
        raise RuntimeError('Remote main does not match this release.')
    # Rebuilding may change the PE timestamp. Keep the verified bytes for draft retries.
    cache = ROOT / 'build' / 'pending-release'
    record = PENDING.read_text(encoding='ascii').split()
    if record[0] != head:
        raise RuntimeError('Release commit changed.')
    if len(record) == 2 and cache.is_file():
        payload = cache.read_bytes()
        digest = record[1]
    else:
        payload = exe.read_bytes()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise RuntimeError('EXE changed before upload.')
        cache.write_bytes(payload)
        PENDING.write_text(head + ' ' + digest + '\n', encoding='ascii')
    upload_release(GitHub(), version, head, payload, digest)
    PENDING.unlink(missing_ok=True)
    cache.unlink(missing_ok=True)


def publish(version, exe):
    if not MARKER.is_file() or MARKER.read_text('utf-8').strip() != PROJECT:
        return
    if (git('branch','--show-current') != 'main' or git('remote','get-url','origin') != REMOTE
            or git('remote','get-url','--push','--all','origin') != REMOTE):
        raise RuntimeError('Auto-publish requires the official main branch and origin.')
    base = git('rev-parse','refs/remotes/origin/main')
    previous = previous_version(base)
    if version_tuple(version) <= version_tuple(previous):
        if version == previous and PENDING.is_file():
            if (PENDING.read_text().split()[:1] != [base] or
                    git('rev-parse','HEAD') != base or git('status','--porcelain')):
                raise RuntimeError('Release recovery needs a clean, synchronized checkout.')
            digest = verify_snapshot(base, version, exe)
            publish_binary(version, base, exe, digest)
            return
        print('No new release. Nothing to publish.')
        return
    head = git('rev-parse','HEAD')
    if PENDING.is_file() and (head == base or PENDING.read_text().split()[:1] != [head]):
        raise RuntimeError('Resolve the unfinished release before publishing another version.')
    message = f'Release LabPrinterWiFi {version}'
    if head != base:
        # Allow a retry of our own interrupted push, never publish arbitrary local history.
        if (git('show','-s','--format=%P',head) != base or
                git('show','-s','--format=%s',head) != message or git('status','--porcelain')):
            raise RuntimeError('Unpublished local changes require review.')
    else:
        git('add','--update','--','.')
        git('add','--','HP_Printer_WiFi_' + version.replace('.', '_') + '.py',
            'LabPrinterWiFi_' + version + '_Help.html')
        if git('ls-files','--others','--exclude-standard'):
            raise RuntimeError('Review new source files before staging them for publication.')
    git('diff','--check',base,'--cached')
    tree = git('write-tree')
    digest = verify_snapshot(tree, version, exe)
    if (git('write-tree') != tree or git('diff','--name-only') or git('rev-parse','HEAD') != head
            or git('branch','--show-current') != 'main'):
        raise RuntimeError('Working tree changed during verification.')
    if head == base:
        git('commit','-m',message)
        head = git('rev-parse','HEAD')
    if git('rev-parse',head+'^{tree}') != tree or git('show','-s','--format=%P',head) != base:
        raise RuntimeError('Unexpected release commit.')
    PENDING.write_text(head + '\n', encoding='ascii')
    git('-c','push.followTags=false','-c','credential.username=yangyang1-lab',
        'push','origin',head+':refs/heads/main')
    publish_binary(version, head, exe, digest)
    print(f'Published {version}: https://github.com/{PROJECT}/commit/{head}')
