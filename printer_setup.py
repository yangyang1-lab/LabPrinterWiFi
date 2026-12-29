# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""User-specific M477 binding. Only non-secret fields go into printer.json."""
from dataclasses import asdict, dataclass
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile
import tkinter as tk
from tkinter import messagebox, ttk

from ui_art import BG


@dataclass(frozen=True)
class Printer:
    ssid: str
    mac: str
    host: str
    queue: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.isprintable() for v in asdict(self).values()):
            raise ValueError('设备信息中有无效字符。')
        if not self.ssid.upper().startswith('DIRECT-') or not 8 <= len(self.ssid.encode('utf-8')) <= 32:
            raise ValueError('请输入以 DIRECT- 开头的完整直连名称，最多 32 字节。')
        if not re.fullmatch('[0-9a-f]{12}', self.mac) or int(self.mac[:2], 16) & 1 or int(self.mac,16)==0:
            raise ValueError('请核对打印机 WiFi Direct 接口的 MAC 地址。')
        try:
            addr = ipaddress.IPv4Address(self.host)
        except ValueError:
            raise ValueError('请填写直连 IPv4 地址，不带网址前缀或端口。') from None
        if not any(addr in ipaddress.ip_network(net) for net in
                   ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12', '169.254.0.0/16')):
            raise ValueError('仅支持本地私网或链路本地 IPv4 地址。')
        if not self.queue.strip() or len(self.queue)>255 or '\\' in self.queue or '/' in self.queue:
            raise ValueError('请填写 Windows 本机打印队列名称。')

    @property
    def credential(self):
        return self.mac + '/' + self.ssid


def location():
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise RuntimeError('找不到当前 Windows 用户的本地数据目录。')
    return Path(base) / 'LabPrinterWiFi_OSS' / 'printer.json'


def load():
    try:
        data = json.loads(location().read_text(encoding='utf-8'))
        return Printer(**data)
    except FileNotFoundError:
        return None
    except (ValueError, TypeError, OSError, RecursionError):
        raise RuntimeError('本机打印机配置无效，请在连接设置中重新配置。') from None


def save(profile, key, vault):
    """Keep the old profile intact if the vault or atomic file replacement fails."""
    if not re.fullmatch(r'[ -~]{8,63}', key):
        raise ValueError('直连密码须为 8 至 63 位可打印 ASCII 字符。')
    dest = location()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        stage = Path(tmp.name)
    try:
        stage.write_text(json.dumps(asdict(profile), ensure_ascii=False, indent=2), encoding='utf-8')
        previous = vault.read(profile.credential)
        vault.save(profile.credential, key)
        try:
            os.replace(stage, dest)
        except OSError:
            if previous is None:
                vault.forget(profile.credential)
            else:
                vault.save(profile.credential, previous)
            raise
    finally:
        stage.unlink(missing_ok=True)


def edit(app, parent, profile, commit):
    p = app.px
    win = tk.Toplevel(parent, bg=BG)
    win.withdraw()
    win.title('配置打印机')
    win.transient(parent)
    form = ttk.Frame(win, padding=p(18))
    form.pack(fill='both', expand=True)
    ttk.Label(form, text='配置打印机', style='Section.TLabel').grid(row=0, columnspan=2, sticky='w')
    ttk.Label(form, text='仅管理设备网络和查询耗材时需要。请核对打印机网络配置页。',
              style='CardSub.TLabel').grid(row=1, columnspan=2, sticky='w', pady=(p(4), p(10)))
    fields = {}
    for row, (name, label) in enumerate([('ssid', 'WiFi Direct 名称'), ('mac', '直连 MAC 地址'),
                                         ('host', '直连 IPv4 地址'), ('queue', 'Windows 队列名'),
                                         ('key', 'WiFi Direct 密码')], start=2):
        ttk.Label(form, text=label, style='CardSub.TLabel').grid(row=row,column=0,sticky='w',padx=(0,p(10)))
        box = ttk.Entry(form, width=36, font=(app.font_family, 10), show='●' if name=='key' else '')
        box.grid(row=row,column=1,sticky='ew',pady=p(4))
        if profile and name!='key':
            box.insert(0, getattr(profile, name))
        fields[name] = box
    ttk.Label(form, text='密码仅保存在 Windows 凭据管理器中。保存后，助手可为当前用户创建直连 WLAN 配置。'
              '请仅在可信网络中使用 HTTP 管理功能。', wraplength=p(435),
              style='CardSub.TLabel').grid(row=7,columnspan=2,sticky='w',pady=p(10))
    actions = ttk.Frame(form)
    actions.grid(row=8, columnspan=2, sticky='e')

    def close():
        fields['key'].delete(0, 'end')
        win.destroy()
        if parent.winfo_exists() and parent is not app.root:
            parent.grab_set()

    def submit():
        try:
            item = Printer(fields['ssid'].get(),
                           re.sub('[:-]', '', fields['mac'].get().strip().lower()),
                           fields['host'].get().strip(), fields['queue'].get().strip())
            commit(item, fields['key'].get())
        except (ValueError, RuntimeError) as err:
            messagebox.showwarning('未保存配置', str(err), parent=win)
            return
        except OSError:
            messagebox.showwarning('未保存配置', '请检查本机数据目录的写入权限。', parent=win)
            return
        close()

    app.button(actions,'取消',close,'Dialog.TButton').pack(side='left',padx=p(8))
    app.button(actions,'保存并启用',submit,'Primary.TButton').pack(side='left')
    win.bind('<Escape>', lambda _:close())
    win.protocol('WM_DELETE_WINDOW',close)
    win.resizable(False,False)
    win.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width()-win.winfo_reqwidth())//2
    y = parent.winfo_rooty() + (parent.winfo_height()-win.winfo_reqheight())//2
    win.geometry(f'+{max(0,x)}+{max(p(30),y)}')
    win.deiconify()
    win.grab_set()
    fields['ssid'].focus_set()
    return win
