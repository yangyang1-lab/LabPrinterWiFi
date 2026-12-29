# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Open the self-contained guide in the Windows HTML handler. No server or network."""
import os
from pathlib import Path
import sys
import tempfile
from tkinter import messagebox

GUIDE='LabPrinterWiFi_V1.5.1_Help.html'


def guide_path():
    bundled=Path(__file__).resolve().with_name(GUIDE)
    if not bundled.is_file():
        raise FileNotFoundError(GUIDE)
    # A one-file EXE removes its unpack directory on exit. Give the browser a
    # stable local path so a help tab can still be refreshed after the app exits.
    if not getattr(sys,'frozen',False) or not os.environ.get('LOCALAPPDATA'):
        return bundled
    dest=Path(os.environ['LOCALAPPDATA'])/'LabPrinterWiFi_OSS'/'Help'/GUIDE
    data=bundled.read_bytes()
    try:
        dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.is_file() and dest.read_bytes()==data:
            return dest
        with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as temp:
            tmp=Path(temp.name)
            temp.write(data)
        try:
            os.replace(tmp,dest)
        finally:
            tmp.unlink(missing_ok=True)
        return dest
    except OSError:
        return bundled


def show(parent):
    try:
        path=guide_path()
    except OSError:
        messagebox.showwarning('使用帮助','未找到本地帮助文件，请检查软件包是否完整。',parent=parent)
        return
    try:
        os.startfile(str(path))
    except OSError:
        messagebox.showwarning('使用帮助',f'未能打开帮助，请用浏览器打开以下本地文件。\n{path}',parent=parent)
