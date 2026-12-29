# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""The device window shares the main application's fonts, DPI and controls."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import device_status as ds
import local_help
from ui_art import AMBER, BG, BLUE, CARD, GREEN, INK, LINE, MUTED, RED, svg


SWATCH = {'K': '#29384D', 'C': '#08A8D5', 'M': '#E04495', 'Y': '#F6BD20'}


def read_once(read, stop, out):
    try:
        result = read(stop.is_set)
    except Exception:
        # Never surface response bodies, addresses or raw driver exceptions in the UI.
        result = ds.Snapshot(ds.QueueInfo(), {}, note='暂时无法读取，请检查打印机连接后刷新。')
    if not stop.is_set():
        out.put(result)


class DeviceWindow:
    def __init__(self, app, parent, offline=False):
        self.app, self.parent = app, parent
        self.p = p = app.px
        self.stop = threading.Event()
        self.out = queue.Queue()
        self.timer = None
        self.reading = False
        self.previous = parent.grab_current()
        self.win = win = tk.Toplevel(parent)
        win.withdraw()
        win.title('设备状态 · 实验室打印机助手')
        win.configure(bg=BG)
        win.transient(parent)
        win.resizable(False, False)
        win.protocol('WM_DELETE_WINDOW', self.close)
        win.bind('<Escape>', lambda _: self.close())
        win.bind('<F5>', lambda _: self.refresh())
        win.bind('<F1>', lambda _: local_help.show(win))
        self.compact = app.available_height < p(565)
        self.build()
        self.show(ds.Snapshot(ds.QueueInfo(), {}), initial=True)
        win.update_idletasks()
        w, h = p(682), win.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width()-w)//2
        y = parent.winfo_rooty() + (parent.winfo_height()-h)//2
        if 0 <= parent.winfo_rootx() < win.winfo_screenwidth():
            x = max(0, min(x, win.winfo_screenwidth()-w-p(12)))
            y = max(p(32), min(y, win.winfo_screenheight()-h-p(56)))
        win.geometry(f'{w}x{h}+{x}+{y}')
        if not offline:
            win.deiconify()
            win.grab_set()
            self.refresh_btn.focus_set()
            self.refresh()

    def build(self):
        app, p, win = self.app, self.p, self.win
        compact = self.compact
        gap = p(8 if compact else 14)
        side = p(18)
        font = app.font_family
        head = ttk.Frame(win, padding=(side, p(9 if compact else 15)))
        head.pack(fill='x')
        self.refresh_btn = app.button(head, '刷新', self.refresh, 'Small.TButton', 'refresh')
        self.refresh_btn.pack(side='right')
        self.badge = tk.Label(head, font=(font, 10, 'bold'), padx=p(10), pady=p(4), bd=0)
        self.badge.pack(side='right', padx=(0, p(14)))
        ttk.Label(head, image=app.picture('print', 28, BLUE, gap=12)).pack(side='left')
        title = ttk.Frame(head)
        title.pack(side='left')
        ttk.Label(title, text='设备状态', style='Title.TLabel').pack(anchor='w')
        ttk.Label(title, text='HP Color LaserJet Pro MFP M477fdw', style='CardSub.TLabel').pack(anchor='w')
        tk.Frame(win, bg=LINE, height=1).pack(fill='x')
        stats = app.panel(win, 12, 10 if compact else 16)
        stats.pack(fill='x', padx=side, pady=gap)
        self.values, self.details = [], []
        for i, (label, icon) in enumerate((('网络连接', 'wifi'), ('打印状态', 'activity'),
                                          ('纸盒状态', 'trays'), ('本机队列', 'list'))):
            stats.columnconfigure(i*2, weight=1, uniform='metric')
            if i:
                tk.Frame(stats, bg=LINE, width=1).grid(row=0, column=i*2-1, sticky='ns', pady=p(4))
            block = ttk.Frame(stats)
            block.grid(row=0, column=i*2, sticky='ew')
            ttk.Label(block, text=label, style='CardSub.TLabel', compound='left',
                      image=app.picture(icon, 16, BLUE, gap=6)).pack()
            value = ttk.Label(block, font=(font, 12, 'bold'))
            value.pack(pady=p(2 if compact else 5))
            detail = ttk.Label(block, font=(font, 9), foreground=MUTED)
            detail.pack()
            self.values.append(value)
            self.details.append(detail)

        supplies = app.panel(win, 22, 10 if compact else 16)
        supplies.pack(fill='x', padx=side)
        row = ttk.Frame(supplies)
        row.pack(fill='x', pady=(0, p(5 if compact else 12)))
        self.heading = ttk.Label(row, text='碳粉余量', style='Section.TLabel', compound='left',
                                 image=app.picture('toner', 20, BLUE, gap=8))
        self.heading.pack(side='left')
        self.model = ttk.Label(row, style='CardSub.TLabel')
        self.model.pack(side='right')
        self.bars = {}
        for code, label in ds.COLORS.items():
            line = ttk.Frame(supplies)
            line.pack(fill='x', pady=p(3 if compact else 8))
            mark = tk.Label(line, text=code, font=('Segoe UI', 10, 'bold'),
                            bg=SWATCH[code], fg=INK if code == 'Y' else CARD, bd=0, width=2)
            mark.pack(side='left')
            ttk.Label(line, text=label, font=(font, 10, 'bold')).pack(side='left', padx=(p(10), p(18)))
            state = ttk.Label(line, anchor='e', width=9, style='CardSub.TLabel')
            state.pack(side='right')
            number = ttk.Label(line, width=6, font=('Segoe UI', 12, 'bold'), anchor='e')
            number.pack(side='right', padx=(p(8), 0))
            bar = tk.Canvas(line, height=p(12), width=1, bg=CARD, borderwidth=0, highlightthickness=0)
            bar.pack(side='left', fill='x', expand=True)
            bar.bind('<Configure>', lambda _, k=code: self.draw(k))
            self.bars[code] = (bar, number, state)
        tk.Frame(supplies, height=1, bg=LINE).pack(fill='x', pady=p(6 if compact else 11))
        self.notice = ttk.Label(supplies, style='CardSub.TLabel', compound='left')
        self.notice.pack(fill='x', anchor='w')
        footer = ttk.Frame(win, style='Page.TFrame')
        footer.pack(fill='x', padx=side, pady=gap)
        self.stamp = ttk.Label(footer, style='PageSub.TLabel')
        self.stamp.pack(side='left')
        app.button(footer, '关闭', self.close, 'Dialog.TButton').pack(side='right')

    def draw(self, code):
        bar = self.bars[code][0]
        width = round(bar.winfo_width()/self.app.scale)
        if width < 2:
            return
        level = self.supplies.get(code, ds.Supply()).percent
        shape = f'<rect width="{width}" height="12" rx="6" fill="#EBEFF6"/>'
        if level:
            n = max(1, round(width * level/100))
            shape += f'<rect width="{n}" height="12" rx="{min(6, n/2)}" fill="{SWATCH[code]}"/>'
        bar.image = svg(self.win, width, 12, shape, self.app.scale)
        bar.delete('all')
        bar.create_image(0, 0, image=bar.image, anchor='nw')

    def show(self, data, initial=False):
        self.data = data
        online = bool(data.network)
        if online:
            text, fg, bg = '●  在线', GREEN, '#E0F7EF'
        elif initial:
            text, fg, bg = '正在读取', BLUE, '#EDF2FF'
        else:
            text, fg, bg = '未连接', AMBER, '#FFF2DD'
        self.badge.configure(text=text, fg=fg, bg=bg)
        q = data.queue
        paper = data.paper
        if not paper or paper == '无告警':
            paper = q.paper or paper
        idle = data.state in ('就绪', '空闲')
        rows = (
            ('已连接' if online else '', data.network or '尚未确认', GREEN),
            (data.state, '打印机反馈', GREEN if idle else AMBER if data.state in ('需要处理', '有告警', '脱机') else INK),
            (paper, data.trays or ('Windows 提示' if q.paper else '纸型未报告'),
             GREEN if paper == '无告警' else AMBER),
            ('' if q.jobs is None else f'{q.jobs} 个', q.state or 'Windows 任务', AMBER if q.state else INK))
        for i, (value, detail, color) in enumerate(rows):
            self.values[i].configure(text=value or '—', foreground=color if value else MUTED)
            self.details[i].configure(text='读取中…' if initial else detail)
        missing, low, warning = [], [], []
        self.supplies = data.supplies
        prior = self.app.last_supplies
        history = False
        if online and any(s.percent is not None for s in data.supplies.values()):
            self.app.last_supplies = (time.monotonic(), data.updated, data.network, data.supplies)
        elif not initial and not online and prior and time.monotonic()-prior[0] < 600:
            history = True
            self.supplies = prior[3]
        models = {s.model for s in self.supplies.values()}
        same = len(self.supplies) == 4 and len(models) == 1 and '' not in models
        self.heading.configure(text='碳粉余量 · 上次记录' if history else '碳粉余量')
        label = f'粉盒型号  {next(iter(models))}' if same else '打印机估算值'
        self.model.configure(text=f'{prior[2]}  ·  {prior[1]}  ·  非实时' if history else label,
                             foreground=AMBER if history else MUTED)
        for code, name in ds.COLORS.items():
            s = self.supplies.get(code, ds.Supply())
            bar, num, state = self.bars[code]
            if s.condition and s.condition not in ('余量低', '余量极低'):
                warning.append(name)
            elif s.warning:
                low.append(name)
            if s.percent is None:
                missing.append(name)
            color = RED if s.percent == 0 else AMBER if s.warning else INK
            num.configure(text='—' if s.percent is None else f'{s.percent}%', foreground=color)
            detail = '读取中' if initial else '未报告' if online else '不可用'
            if s.percent is not None:
                detail = '上次记录' if history else s.model if s.model and not same else '正常'
            state.configure(text=s.warning or detail, foreground=color if s.warning else MUTED)
            self.draw(code)
        tip, color = '余量为设备估算值，纸盒显示纸型配置和已报告的告警。', MUTED
        if initial:
            tip = '正在读取打印机和本机队列，不会切换 WiFi。'
        elif data.note:
            tip, color = data.note, AMBER
        elif paper and paper != '无告警':
            tip, color = f'纸张提示：{paper}。请检查纸盒和进纸通道。', AMBER
        elif warning:
            tip, color = f'请检查{"、".join(warning)}粉盒，按打印机面板提示处理。', AMBER
        elif low:
            tip, color = f'{"、".join(low)}碳粉余量低，建议备好替换粉盒。', AMBER
        elif missing or not data.state or not paper:
            tip = '设备未提供全部数据。若持续缺失，请查看打印机面板。'
        self.notice.configure(text=tip, foreground=color, image=self.app.picture('info', 16, color, gap=7))
        stamp = ('上次检查  ' + data.updated + '    ·    ') if data.updated else ''
        self.stamp.configure(text=stamp + f'每 {ds.INTERVAL} 秒自动刷新  ·  F5 手动刷新')

    def refresh(self):
        if self.stop.is_set() or self.reading:
            return
        if self.timer is not None:
            self.win.after_cancel(self.timer)
        self.reading = True
        self.refresh_btn.configure(state='disabled')
        self.stamp.configure(text='正在刷新设备状态…')
        try:
            threading.Thread(target=read_once, args=(self.app.read_device_snapshot, self.stop, self.out),
                             daemon=True).start()
        except RuntimeError:
            self.out.put(ds.Snapshot(ds.QueueInfo(), {}, note='无法启动后台读取，请稍后刷新。'))
        self.timer = self.win.after(80, self.poll)

    def poll(self):
        self.timer = None
        if self.stop.is_set():
            return
        try:
            data = self.out.get_nowait()
        except queue.Empty:
            self.timer = self.win.after(80, self.poll)
            return
        self.reading = False
        self.refresh_btn.configure(state='normal')
        self.show(data)
        self.timer = self.win.after(ds.INTERVAL*1000, self.refresh)

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        if self.timer is not None:
            self.win.after_cancel(self.timer)
        self.win.destroy()
        self.app.device_window = None
        if self.previous is not None and self.previous.winfo_exists():
            self.previous.grab_set()
