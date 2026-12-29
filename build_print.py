# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Build the local Windows print worker using the installed .NET Framework and WinRT metadata."""
from pathlib import Path
import os
import subprocess

ROOT = Path(__file__).resolve().parent


def compile_print(offline=False):
    win = Path(os.environ['SystemRoot'])
    fx = win / 'Microsoft.NET/Framework64/v4.0.30319'
    metadata = win / 'System32/WinMetadata'
    refs = [fx / (name + '.dll') for name in (
        'System.Runtime', 'System.Runtime.InteropServices.WindowsRuntime',
        'System.Runtime.WindowsRuntime', 'System.Xaml', 'System.Web.Extensions', 'Microsoft.CSharp', 'System.Drawing',
        'WPF/WindowsBase', 'WPF/PresentationCore', 'WPF/PresentationFramework',
        'WPF/System.Printing', 'WPF/ReachFramework')]
    refs += [metadata / ('Windows.' + n + '.winmd') for n in
             ('Foundation', 'Storage', 'Data', 'Graphics', 'UI', 'Devices')]
    target = ROOT / 'build' / ('OfflineTest.exe' if offline else 'PrintWorker.exe')
    target.parent.mkdir(exist_ok=True)
    subprocess.run([str(fx / 'csc.exe'), '/nologo', '/target:exe', '/platform:x64',
                    *(['/define:OFFLINE_TEST'] if offline else []),
                    '/codepage:65001', '/optimize+', '/out:' + str(target),
                    *('/reference:' + str(r) for r in refs), str(ROOT / 'PrintWorker.cs'), str(ROOT / 'ScanWorker.cs')],
                   cwd=ROOT, check=True)
    return target


if __name__ == '__main__':
    print(compile_print())
