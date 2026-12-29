# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Desktop presentation for LabPrinterWiFi. No WLAN or credential access."""
import os
import time
import threading
import tkinter as tk
import tkinter.font as tkfont
import local_help
import update_check
from tkinter import ttk, messagebox

from ui_art import (BG, CARD, INK, MUTED, LINE, BLUE, GREEN, RED, AMBER, HERO,
                    icon, svg, brand, empty_wifi, printer, waves)


def open_project(parent, *, downloads=False):
    """Open the public repository only on explicit activation."""
    url = update_check.DOWNLOADS_URL if downloads else update_check.PROJECT_URL
    try:
        os.startfile(url)
    except OSError:
        messagebox.showwarning('开源项目', '无法打开默认浏览器，请手动访问以下地址。\n\n' + url,
                               parent=parent)


def auto_scroll(bar):
    """Reserve space for scrollbars only when a view has overflow."""
    def update(first, last):
        bar.set(first, last)
        if float(first) <= 0 and float(last) >= .99999:
            bar.grid_remove()
        else:
            bar.grid()
    return update


def network_hint(printer, local, age, wired=False, direct=False):
    if age>300:
        return '查询已过期，建议重新查询状态'
    if direct:
        return '本机处于直连，请先核对打印连接'
    if not printer:
        return '打印机网络未确认，请刷新列表'
    if not local:
        return '已接网线，先检查设备是否可用' if wired else '未识别唯一的本机 WiFi'
    if printer==local:
        return 'WiFi 同名，通常无需切换'
    if wired:
        return 'WiFi 不同，先检查有线连接'
    return 'WiFi 不同，可点「选中本机 WiFi」'


class Dashboard:
    def start_update_checks(self):
        # Only called by the interactive entry point, never by offline UI tests.
        self.update_job = self.root.after(2500, self.check_release)

    def check_release(self):
        self.update_job = None
        if self.busy:
            self.update_job = self.root.after(15000, self.check_release)
            return
        try:
            threading.Thread(target=update_check.worker, args=(self.events, self.version),
                             daemon=True, name='ReleaseCheck').start()
        except RuntimeError:
            self.apply_release(None)

    def apply_release(self, version):
        if self.update_job:
            self.root.after_cancel(self.update_job)
        # Keep a previously verified notification through a transient network failure.
        if version is not None:
            self.hide_update_tip()
            self.new_version = version
            if version and not self.update_btn.winfo_manager():
                self.update_btn.pack(side='right', before=self.project_btn)
            elif not version:
                self.update_btn.pack_forget()
        interval = update_check.RETRY_MS if version is None else update_check.CHECK_MS
        self.update_job = self.root.after(interval, self.check_release)

    def show_update_tip(self, _=None):
        if not self.new_version or self.update_tip is not None:
            return
        tip = self.update_tip = tk.Toplevel(self.root, bg=INK)
        tip.withdraw()
        tip.overrideredirect(True)
        tk.Label(tip, text=f'发现新版本 {self.new_version}，点击查看下载页',
                 fg=CARD, bg=INK, font=(self.font_family,9),
                 padx=self.px(10), pady=self.px(6)).pack()
        tip.update_idletasks()
        anchor = self.update_btn
        x = anchor.winfo_rootx() + anchor.winfo_width() - tip.winfo_reqwidth()
        y = anchor.winfo_rooty() - tip.winfo_reqheight() - self.px(5)
        tip.geometry(f'{x:+d}{y:+d}')
        tip.deiconify()
        tip.lift()

    def hide_update_tip(self, _=None):
        if self.update_tip is not None:
            self.update_tip.destroy()
            self.update_tip = None

    def open_update(self):
        self.hide_update_tip()
        open_project(self.root, downloads=True)

    def picture(self, name, size=18, color=BLUE, bg=None, gap=0):
        key = (name, size, color, bg, gap)
        if key not in self.images:
            self.images[key] = icon(self.root, name, self.px(size), color, bg, gap)
        return self.images[key]

    def configure_styles(self, install_indicators):
        root, p = self.root, self.px
        self.images = {}
        self.logo = brand(root, p(38))
        root.iconphoto(True, brand(root, 64), brand(root, 32), brand(root, 16))
        names = set(tkfont.families(root))
        self.font_family = next((f for f in ('Microsoft YaHei UI', 'Microsoft YaHei', '微软雅黑',
                                             'Noto Sans CJK SC', 'Segoe UI') if f in names),
                                tkfont.nametofont('TkDefaultFont').actual('family'))
        family = self.font_family
        for name in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont','TkCaptionFont',
                     'TkSmallCaptionFont','TkIconFont','TkTooltipFont','TkFixedFont'):
            try:
                tkfont.nametofont(name, root=root).configure(family=family, size=10)
            except tk.TclError:
                pass
        self.log_font = tkfont.Font(root=root, family=family, size=10)
        root.option_add('*TCombobox*Listbox.font', (family,10))
        s = ttk.Style(root)
        if 'clam' in s.theme_names():
            s.theme_use('clam')
        normal = (family,10)
        bold = (family,10,'bold')
        small = (family,9)
        s.configure('.', font=normal, background=CARD, foreground=INK)
        s.configure('Page.TFrame', background=BG)
        s.configure('CardInner.TFrame', background=CARD)
        s.configure('TFrame', background=CARD)
        s.configure('TLabel', font=normal, foreground=INK, background=CARD)
        for name, font, bg, color in (
            ('Title', (family,15,'bold'), CARD, INK), ('Section', (family,12,'bold'), CARD, INK),
            ('PageSub',small,BG,MUTED), ('CardSub',small,CARD,MUTED), ('Card',normal,CARD,INK),
            ('Target',(family,11,'bold'), '#EFF4FF', BLUE), ('Placeholder',normal,'#EFF4FF',MUTED),
            ('Badge',small,'#EDF2FF',BLUE),
            ('CountUnknown',(family,11,'bold'),CARD,MUTED), ('Tip',small,CARD,MUTED),
            ('DialogTitle',(family,14,'bold'), BG,INK)):
            s.configure(name+'.TLabel', font=font, background=bg, foreground=color)
        s.configure('Badge.TLabel', padding=(p(7),p(3)))
        for name, color in (('Ok',GREEN),('Muted',INK),('Warn',AMBER),('Error',RED),('',INK)):
            s.configure('Status'+name+'.TLabel',font=(family,11,'bold'),background=CARD,foreground=color)
            s.configure('Result'+name+'.TLabel',font=normal,background=CARD,foreground=color)
        # Nine-slice images give native ttk frames/buttons rounded, antialiased edges.
        def tile(fill, outline, radius):
            key = (fill,outline,radius)
            if key not in self.images:
                # Wider centers avoid thousands of tiny tile blits on high-DPI displays.
                n = 2*radius+(144 if radius>8 else 44)
                rect = (f'<rect x=".5" y=".5" width="{n-1}" height="{n-1}" rx="{radius}" '
                        f'fill="{fill}" stroke="{outline}" stroke-width="1"/>')
                self.images[key] = svg(root,n,n,rect,self.scale)
            return self.images[key]

        for name, fill, border, radius in (('Card', CARD, LINE, 14), ('Target', '#EFF4FF','#EFF4FF',9)):
            elem = name+'.surface'
            s.element_create(elem, 'image', tile(fill,border,radius), border=p(radius+1), width=0,height=0,sticky='nsew')
            s.layout(name+'.TFrame', [(elem, {'sticky':'nswe','children':[('Frame.padding',{'sticky':'nswe'})]})])
            s.configure(name+'.TFrame',background=BG if name=='Card' else CARD)
        for name, fill, edge, hover, pressed, fg, disabled, disabled_fg, font, pad in (
            ('TButton',CARD,'#D7DFED','#F0F5FF','#DFE9FF',INK,'#F5F7FC','#8290A7',normal,(14,8)),
            ('Dialog.TButton',CARD,'#D7DFED','#F0F5FF','#DFE9FF',INK,'#F5F7FC','#8290A7',normal,(14,8)),
            ('Primary.TButton',BLUE,BLUE,'#244BD2','#1B3CAE',CARD,'#DFE7F7','#64799F',(family,11,'bold'),(16,10)),
            ('Scan.TButton',CARD,CARD,'#EFF5FF','#DBE9FF','#2446BA','#CED8FF','#677CBF',bold,(16,10)),
            ('Query.TButton','#395AD2','#91ADFF','#476BEB','#2745B8',CARD,'#485FBD','#C3CFFF',normal,(15,10)),
            ('Small.TButton','#F0F5FF','#F0F5FF','#E4EBFF','#D8E3FF',BLUE,'#F5F7FB','#7E8DA7',small,(10,6)),
            ('Link.TButton',CARD,CARD,'#F2F5FD','#E4ECFC',BLUE,CARD,'#8995A9',small,(6,4))):
            elem = name+'.surface'
            s.element_create(elem,'image',tile(fill,edge,8),
                             ('disabled',tile(disabled,disabled,8)),
                             ('pressed',tile(pressed,pressed,8)),
                             ('active',tile(hover,hover,8)),
                             ('focus',tile(fill,'#74B6FF',8)),border=p(9),padding=0,width=0,height=0,sticky='nsew')
            s.layout(name, [(elem,{'sticky':'nswe','children':[
                ('Button.padding',{'sticky':'nswe','children':[('Button.label',{'sticky':'nswe'})]})]})])
            back='#414FCD' if name in ('Query.TButton','Scan.TButton') else BG if name=='Dialog.TButton' else CARD
            s.configure(name,font=font,foreground=fg,width=0,background=back,anchor='center',padding=tuple(map(p,pad)))
            s.map(name, foreground=[('disabled',disabled_fg),('!disabled',fg)],
                  background=[('disabled',back),('!disabled',back)])
        s.configure('TCheckbutton',background=CARD,foreground=INK,padding=(0,p(2)))
        s.map('TCheckbutton',background=[('active',CARD)],foreground=[('disabled','#8090A8')])
        self.checkbutton_images=install_indicators(root,s,p)
        for name in ('TEntry','TCombobox'):
            s.configure(name, padding=(p(10),p(7)),fieldbackground=CARD,foreground=INK,
                        bordercolor='#CCD6E7',lightcolor=CARD,darkcolor=CARD,arrowsize=p(14))
            s.map(name,fieldbackground=[('disabled','#F6F8FC'),('readonly',CARD),('!disabled',CARD)],
                  foreground=[('disabled','#7C8BA2')], arrowcolor=[('!disabled',MUTED)],
                  bordercolor=[('focus',BLUE),('disabled',LINE),('!focus','#CCD6E7')],
                  selectbackground=[('readonly',CARD)],selectforeground=[('readonly',INK)])
        s.configure('Treeview',font=normal,rowheight=p(39),background=CARD,fieldbackground=CARD,
                    foreground=INK,borderwidth=0,bordercolor=CARD,lightcolor=CARD,darkcolor=CARD,relief='flat')
        s.layout('Treeview',[('Treeview.treearea',{'sticky':'nsew'})])
        s.layout('Networks.Item',[('Treeitem.padding',{'sticky':'nswe','children':[
            ('Treeitem.image',{'side':'left','sticky':''}),('Treeitem.text',{'side':'left','sticky':'w'})]})])
        s.configure('Networks.Treeview',indent=0)
        s.configure('Treeview.Heading',font=small,padding=(p(9),p(7)),background='#F3F6FC',
                    foreground=MUTED,relief='flat',borderwidth=0,bordercolor='#F3F6FC',
                    lightcolor='#F3F6FC',darkcolor='#F3F6FC')
        s.map('Treeview',background=[('selected','#E8F0FF')],foreground=[('selected','#224FC8')])
        s.map('Treeview.Heading',background=[('active','#F3F6FC')])
        for axis in ('Vertical','Horizontal'):
            orient=axis+'.TScrollbar'
            s.layout(orient,[(orient+'.trough',{'sticky':'nswe','children':[(orient+'.thumb',{'sticky':'nswe'})]})])
            s.configure(orient,troughcolor='#F6F8FC',background='#CBD6E8',gripcount=0,arrowsize=p(9),
                        borderwidth=0,lightcolor='#CBD6E8',darkcolor='#CBD6E8',bordercolor='#F6F8FC')
            s.map(orient,background=[('active','#9BAFCF')])
        s.configure('Blue.Horizontal.TProgressbar',troughcolor=LINE,background=BLUE,
                    bordercolor=LINE,lightcolor=BLUE,darkcolor=BLUE,thickness=p(3),borderwidth=0)

    def button(self, parent, text, command, style='TButton', glyph=None, color=BLUE):
        opts = {}
        if glyph:
            opts = dict(image=(self.picture(glyph,16,color,gap=9),
                               'disabled',self.picture(glyph,16,'#8392AC',gap=9)), compound='left')
        return ttk.Button(parent,text=text,command=command,style=style,cursor='hand2',**opts)

    def panel(self, parent, x=18, y=14, style='Card.TFrame'):
        return ttk.Frame(parent,style=style,padding=(self.px(x),self.px(y)))

    def build_dashboard(self, version, host, limit):
        root, p = self.root, self.px
        self.version, self.host = version, host
        self.settings_window = None
        self.device_window = None
        self.last_supplies = None
        self.copy_timer = None
        self.printer_style = 'muted'
        self.printer_sampled = ''
        self.printer_seen = 0
        self.local_direct = self.local_wired = False
        header = ttk.Frame(root, padding=(p(24),p(10)))
        header.pack(fill='x')
        ttk.Label(header,image=self.logo).pack(side='left')
        title=ttk.Label(header,text='实验室打印机助手',style='Title.TLabel')
        title.pack(side='left',padx=(p(11),p(12)))
        badge=ttk.Label(header,text=version,style='Badge.TLabel')
        badge.pack(side='left')
        self.help_btn=self.button(header,'使用帮助',lambda:local_help.show(root),'Link.TButton','help')
        self.help_btn.pack(side='right',padx=(p(10),0))
        root.bind('<F1>',lambda _:local_help.show(root))
        self.settings_btn = self.button(header,'连接设置',self.open_settings,'TButton','settings',INK)
        self.settings_btn.pack(side='right')
        self.device_btn=self.button(header,'设备状态',self.open_device,'TButton','activity',BLUE)
        self.device_btn.pack(side='right',padx=(0,p(10)))
        self.tools_btn=self.button(header,'工具箱',self.open_tools,'TButton','trays',BLUE)
        self.tools_btn.pack(side='right',padx=(0,p(10)))
        self.print_window=None
        self.scan_window=None
        self.scan_btn=self.button(header,'文件扫描',self.open_scan,'TButton','scanner',BLUE)
        self.scan_btn.pack(side='right',padx=(0,p(10)))
        self.print_btn=self.button(header,'文件打印',self.open_print,'Primary.TButton','print',CARD)
        self.print_btn.pack(side='right',padx=(0,p(10)))
        self.control_label=ttk.Label(header,textvariable=self.control_text,style='CardSub.TLabel',
                                     image=self.picture('shield',16,BLUE,gap=7),compound='left')
        self.control_label.pack(side='right',padx=(0,p(18)))
        def header_size(event):
            title.configure(text='打印机助手' if event.width<p(985) else '实验室打印机助手')
            header.configure(padding=(p(10 if event.width<p(985) else 24),p(10)))
            self.help_btn.configure(text='帮助' if event.width<p(985) else '使用帮助')
            if event.width<p(1040):
                badge.pack_forget()
            elif not badge.winfo_manager():
                badge.pack(side='left')
            if event.width<p(1220):
                self.control_label.pack_forget()
            elif not self.control_label.winfo_manager():
                self.control_label.pack(side='right',padx=(0,p(18)))
        header.bind('<Configure>',header_size)
        tk.Frame(root,background=LINE,height=1).pack(fill='x')

        footer=ttk.Frame(root,padding=(p(24),p(5)))
        footer.pack(side='bottom',fill='x')
        track=tk.Frame(root,height=p(3),background=LINE)
        track.pack(side='bottom',fill='x')
        self.progress=ttk.Progressbar(track,mode='determinate',maximum=100,value=0,
                                     style='Blue.Horizontal.TProgressbar')
        self.progress.place(x=0,y=0,relwidth=1,relheight=1)
        self.result_label=ttk.Label(footer,textvariable=self.result_text,style='Result.TLabel',
                                    image=self.picture('info',17,BLUE,gap=9),compound='left',wraplength=p(620))
        self.project_btn=self.button(footer,'GitHub地址',
                                     lambda:open_project(root),'Link.TButton','expand')
        self.project_btn.pack(side='right')
        self.update_job = self.update_tip = None
        self.new_version = ''
        self.update_dot = svg(root,12,16,'<circle cx="6" cy="8" r="6" fill="#FFE4E6"/>'
                              '<circle cx="6" cy="8" r="4" fill="#E93247"/>',self.scale)
        self.update_btn = ttk.Button(footer,style='Link.TButton',cursor='hand2',
                                     image=self.update_dot, command=self.open_update, takefocus=True)
        for event in ('<Enter>', '<FocusIn>'):
            self.update_btn.bind(event,self.show_update_tip)
        for event in ('<Leave>', '<FocusOut>', '<Unmap>'):
            self.update_btn.bind(event,self.hide_update_tip)
        root.bind('<Unmap>', lambda e:self.hide_update_tip() if e.widget is root else None, add='+')
        ttk.Label(footer,textvariable=self.probe_time,style='CardSub.TLabel').pack(side='right',padx=p(14))
        self.result_label.pack(side='left',fill='x',expand=True)
        self.result_label.bind('<Configure>',lambda e:self.result_label.configure(
            wraplength=max(p(70),e.width-p(30))))

        shell=ttk.Frame(root,style='Page.TFrame')
        shell.pack(fill='both',expand=True)
        shell.columnconfigure(0,weight=1)
        shell.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(shell,bg=BG,highlightthickness=0,borderwidth=0)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        self.vscroll=ttk.Scrollbar(shell,orient='vertical',command=self.canvas.yview)
        self.vscroll.grid(row=0,column=1,sticky='ns')
        self.hscroll=ttk.Scrollbar(shell,orient='horizontal',command=self.canvas.xview)
        self.hscroll.grid(row=1,column=0,sticky='ew')
        self.hscroll.grid_remove()
        self.canvas.configure(yscrollcommand=auto_scroll(self.vscroll),xscrollcommand=self.hscroll.set)
        main=ttk.Frame(self.canvas,style='Page.TFrame',padding=(p(22),p(13)))
        self.main=main
        self.content_id=self.canvas.create_window(0,0,window=main,anchor='nw',width=1,height=1)
        self.canvas.bind('<Configure>',self.schedule_layout)
        main.bind('<Configure>',self.schedule_layout)
        main.columnconfigure(0,weight=3,uniform='workspace')
        main.columnconfigure(1,weight=2,uniform='workspace')
        self.build_printer(main)
        self.build_status(main,limit)
        self.build_network_list(main)
        self.build_target(main)
        self.build_log(main)
        self.compact=False
        self.buttons=[self.tools_btn,self.refresh_btn,self.query_btn,self.sync_btn,self.settings_btn,self.print_btn,
                      self.device_btn,self.scan_btn,self.entry,self.show_btn,self.switch_btn,self.remember_btn,self.forget_btn]

    def compact_layout(self,compact):
        if compact==self.compact:
            return
        self.compact=compact
        p=self.px
        self.main.configure(padding=(p(22),p(8 if compact else 13)))
        self.status_strip.grid_configure(pady=p(8 if compact else 13))
        self.status_strip.configure(padding=(p(18),p(7 if compact else 10)))
        self.hero.configure(height=p(96 if compact else 120))

    def build_printer(self,main):
        p=self.px
        hero=tk.Canvas(main,bg=BG,height=p(120),width=1,highlightthickness=0,borderwidth=0)
        hero.grid(row=0,column=0,columnspan=2,sticky='ew')
        self.artwork={h:(printer(self.root,self.scale*h/120),waves(self.root,self.scale*h/120)) for h in (96,120)}
        art,ribbon=self.artwork[120]
        body=hero.create_rectangle(0,0,1,p(120),fill=HERO,outline='')
        wave=hero.create_image(0,0,image=ribbon,anchor='nw')
        illustration=hero.create_image(0,0,image=art,anchor='nw')
        title=hero.create_text(p(169),p(32),anchor='w',text='HP Color LaserJet Pro MFP M477fdw',
                         font=('Segoe UI',15,'bold'),fill=CARD)
        self.hero=hero
        self.status_dot=hero.create_oval(p(170),p(59),p(178),p(67),fill='#C5D5FF',outline='')
        self.printer_font=tkfont.Font(root=self.root,family=self.font_family,size=10,weight='bold')
        self.line_width=p(360)
        self.printer_line=hero.create_text(p(186),p(63),anchor='w',text='',fill=CARD,font=self.printer_font)
        self.printer_note=hero.create_text(p(169),p(90),anchor='w',text='',font=(self.font_family,9),fill='#DBE7FF')
        self.refresh_btn=self.button(hero,'刷新 WiFi 列表',self.refresh,'Scan.TButton','refresh','#214CCB')
        self.query_btn=self.button(hero,'仅查询状态',lambda:self.refresh(query_only=True),'Query.TButton','query',CARD)
        refresh=hero.create_window(1,1,window=self.refresh_btn,anchor='e')
        query=hero.create_window(1,1,window=self.query_btn,anchor='e')
        def fit(event):
            w=event.width
            compact=self.compact
            art,ribbon=self.artwork[96 if compact else 120]
            center=event.height//2
            left=art.width()+p(3)
            hero.itemconfigure(illustration,image=art)
            hero.itemconfigure(wave,image=ribbon)
            hero.coords(body,p(80),0,w-p(25),event.height)
            hero.coords(wave,w-ribbon.width(),0)
            hero.coords(title,left,center-p(25 if compact else 28))
            hero.coords(self.status_dot,left+p(1),center-p(1),left+p(9),center+p(7))
            hero.coords(self.printer_line,left+p(17),center+p(3))
            hero.coords(self.printer_note,left,center+p(26 if compact else 30))
            right=w-p(24)
            x=right-self.refresh_btn.winfo_reqwidth()-p(11)
            total=x-self.query_btn.winfo_reqwidth()-left-p(30)
            if total<p(375):
                gap=p(22 if compact else 24)
                hero.coords(refresh,right,center-gap)
                hero.coords(query,right,center+gap)
                width=max(self.query_btn.winfo_reqwidth(),self.refresh_btn.winfo_reqwidth())
                hero.itemconfigure(query,width=width)
                total=right-width-left-p(36)
            else:
                hero.coords(refresh,right,center)
                hero.coords(query,x,center)
                hero.itemconfigure(query,width=0)
            self.line_width=max(p(310),total)
            self.paint_printer()
        hero.bind('<Configure>',fit)
        self.paint_printer()

    def current_network(self):
        ssid,_,state=self.printer_text.get().rpartition('  ·  ')
        return ssid if state=='已关联' else ''

    def switch_advice(self,target):
        if self.printer_sampled and time.monotonic()-self.printer_seen<=300 and self.current_network()==target:
            return '上次查询时打印机已连接这个 WiFi，通常无需再切换。'
        if self.original_ssid and self.original_ssid!=target:
            return '所选 WiFi 与本机当前 WiFi 不同，请核对目标网络。'
        if self.local_wired:
            return '本机有线网络已连接，建议先检查打印机是否可用。'
        return ''

    def paint_printer(self):
        color={'ok':'#56F2C2','warn':'#FFCD79'}.get(self.printer_style,'#C5D5FF')
        self.hero.itemconfigure(self.status_dot,fill=color)
        value=' '.join(self.printer_text.get().splitlines())
        ssid, sep, status=value.rpartition('  ·  ')
        if not sep:
            ssid,status=value,''
        prefix='打印机网络   '
        suffix=sep+status
        if self.printer_font.measure(prefix+ssid+suffix)>self.line_width:
            while ssid and self.printer_font.measure(prefix+ssid+'…'+suffix)>self.line_width:
                ssid=ssid[:-1]
            ssid+='…'
        self.hero.itemconfigure(self.printer_line,text=prefix+ssid+suffix)
        note='控制地址  '+self.host
        if self.printer_sampled:
            advice=network_hint(self.current_network(),self.original_ssid,time.monotonic()-self.printer_seen,
                                self.local_wired,self.local_direct)
            note=self.printer_sampled+'  查询   ·   '+advice
        else:
            note+='     /     查询状态不会切换打印机网络'
        self.hero.itemconfigure(self.printer_note,text=note)

    def build_status(self,main,limit):
        p=self.px
        strip=self.status_strip=self.panel(main,18,10)
        strip.grid(row=1,column=0,columnspan=2,sticky='ew',pady=p(13))
        for i in (0,2,4):
            strip.columnconfigure(i,weight=1,uniform='net')
        for i in (1,3):
            tk.Frame(strip,width=1,bg=LINE).grid(row=0,column=i,sticky='ns',padx=p(16),pady=p(4))

        def status(column,name,fg,bg,heading,value,detail,meter=False):
            frame=ttk.Frame(strip)
            frame.grid(row=0,column=column,sticky='nsew')
            frame.columnconfigure(1,weight=1)
            ttk.Label(frame,image=self.picture(name,42,fg,bg)).grid(
                row=0,column=0,rowspan=3,sticky='w',padx=(0,p(12)))
            title=ttk.Label(frame,text=heading,style='CardSub.TLabel')
            title.grid(row=0,column=1,sticky='w')
            label=ttk.Label(frame,textvariable=value,style='StatusMuted.TLabel',wraplength=p(180))
            label.grid(row=1,column=1,sticky='w',pady=(p(2),p(1)))
            sub=ttk.Label(frame,textvariable=detail,style='CardSub.TLabel',wraplength=p(180))
            sub.grid(row=2,column=1,columnspan=2,sticky='w')
            if meter:
                self.direct_heading=title
                self.direct_details_btn=self.button(frame,'详情',self.open_direct_clients,'Link.TButton')
                self.direct_details_btn.configure(state='disabled')
                self.direct_details_btn.grid(row=0,column=2,rowspan=2,sticky='e')
                slots=ttk.Frame(frame)
                slots.grid(row=1,column=1,sticky='w',padx=(p(52),0))
                self.direct_meter=[]
                for _ in range(limit):
                    segment=tk.Frame(slots,background=LINE,height=p(6),width=p(12))
                    segment.pack(side='left',padx=(0,p(3)))
                    self.direct_meter.append(segment)
            def fit(event):
                length=max(p(105),event.width-p(57))
                label.configure(wraplength=length)
                sub.configure(wraplength=length)
            frame.bind('<Configure>',fit)
            return label

        self.wired_label=status(0,'lan','#008673','#E1F7F1','本机有线网络',self.wired_text,self.wired_detail)
        self.wlan_label=status(2,'wifi',BLUE,'#E8F0FF','本机无线网络',self.wlan_text,self.wlan_detail)
        self.direct_count_label=status(4,'devices','#7651D7','#F2EFFF','直连设备 · 快照',
                                       self.direct_count_text,self.direct_count_detail,True)
        self.direct_count_label.configure(style='CountUnknown.TLabel')

    def build_network_list(self,main):
        p=self.px
        table=self.panel(main,16,14)
        table.grid(row=2,column=0,sticky='nsew',padx=(0,p(7)))
        table.columnconfigure(0,weight=1)
        table.rowconfigure(1,weight=1)
        top=ttk.Frame(table)
        top.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,p(12)))
        ttk.Label(top,text='可用无线网络',style='Section.TLabel',image=self.picture('wifi',21,gap=9),
                  compound='left').pack(side='left')
        ttk.Label(top,textvariable=self.count_text,style='CardSub.TLabel').pack(side='left',padx=p(10))
        self.sync_btn=self.button(top,'选中本机 WiFi',self.select_local,'Small.TButton','target')
        self.sync_btn.pack(side='right')
        self.tree=ttk.Treeview(table,columns=('ch','signal','mode'),show='tree headings',
                               height=4,selectmode='browse',cursor='hand2',style='Networks.Treeview')
        for name,title,width,minimum,anchor in (
            ('#0','网络名称 (SSID)',145,130,'w'),('ch','信道',66,55,'center'),
            ('signal','信号',72,52,'center'),('mode','认证方式',105,92,'center')):
            self.tree.heading(name,text=title,anchor=anchor)
            self.tree.column(name,width=p(width),minwidth=p(minimum),anchor=anchor,stretch=name=='#0')
        self.tree.tag_configure('even',background=CARD)
        self.tree.tag_configure('odd',background='#F8FAFE')
        self.tree.tag_configure('unsupported',foreground='#8490A6')
        self.tree.tag_configure('current',foreground=GREEN)
        self.tree.grid(row=1,column=0,sticky='nsew')
        for axis,position,sticky,view in [('vertical',(1,1),'ns',self.tree.yview),('horizontal',(2,0),'ew',self.tree.xview)]:
            scroll=ttk.Scrollbar(table,orient=axis,command=view)
            scroll.grid(row=position[0],column=position[1],sticky=sticky)
            self.tree.configure(**{('yscrollcommand' if axis=='vertical' else 'xscrollcommand'):auto_scroll(scroll)})
        self.tree.bind('<<TreeviewSelect>>',self.on_select)
        self.table_row_height=p(39)
        self.tree.bind('<Configure>',self.fit_table_rows)
        self.tree.bind('<Button-1>',lambda e:'break' if self.busy else None)
        self.tree.bind('<KeyPress>',lambda e:'break' if self.busy else None)
        self.empty=ttk.Frame(table)
        self.empty.grid(row=1,column=0,sticky='nsew')
        self.empty.columnconfigure(0,weight=1)
        self.empty.rowconfigure((0,4),weight=1)
        self.empty_art=empty_wifi(self.root,p(146))
        ttk.Label(self.empty,image=self.empty_art).grid(row=1,column=0)
        self.empty_title=ttk.Label(self.empty,text='尚未扫描无线网络',style='Section.TLabel')
        self.empty_title.grid(row=2,column=0,pady=(p(10),p(5)))
        self.empty_tip=ttk.Label(self.empty,text='点击上方「刷新 WiFi 列表」，查找打印机附近的网络。',
                                 style='CardSub.TLabel')
        self.empty_tip.grid(row=3,column=0)
        ttk.Label(table,text='仅支持 2.4 GHz WPA/WPA2-Personal 网络',style='Tip.TLabel',
                  image=self.picture('info',15,MUTED,gap=8),compound='left').grid(
                      row=3,column=0,columnspan=2,sticky='w',pady=(p(9),0))

    def fit_table_rows(self,event):
        # Keep the final visible network readable when the window or its DPI changes.
        heading=self.tree.winfo_reqheight()-4*self.table_row_height
        available=event.height-heading
        if available < self.px(150):
            return
        rows=max(1,round(available/self.px(39)))
        height=max(self.px(33),available//rows)
        if height!=self.table_row_height:
            self.table_row_height=height
            ttk.Style(self.root).configure('Networks.Treeview',rowheight=height)

    def build_target(self,main):
        p=self.px
        conf=self.panel(main,18,13)
        conf.grid(row=2,column=1,sticky='nsew',padx=(p(7),0))
        conf.columnconfigure(0,weight=1)
        ttk.Label(conf,text='目标网络配置',style='Section.TLabel',compound='left',
                  image=self.picture('target',20,gap=10)).grid(row=0,column=0,columnspan=2,sticky='w')
        area=self.panel(conf,12,9,'Target.TFrame')
        area.grid(row=1,column=0,columnspan=2,sticky='ew',pady=(p(9),p(8)))
        area.columnconfigure(0,weight=1)
        self.target_label=ttk.Label(area,textvariable=self.target_text,style='Placeholder.TLabel',
                                    wraplength=p(230),compound='left',image=self.picture('wifi',17,BLUE,gap=12))
        self.target_label.grid(row=0,column=0,sticky='w')
        self.mode_note=ttk.Label(area,text='',style='Placeholder.TLabel',font=(self.font_family,9))
        self.mode_note.grid(row=0,column=1,sticky='e')
        ttk.Label(conf,text='WiFi 密码').grid(row=2,column=0,sticky='w')
        self.show_btn=ttk.Checkbutton(conf,text='显示密码',variable=self.reveal,command=self.toggle_password)
        self.show_btn.grid(row=2,column=1,sticky='e')
        self.entry=ttk.Entry(conf,textvariable=self.password,show='•',width=10,font=(self.font_family,10))
        self.entry.grid(row=3,column=0,columnspan=2,sticky='ew',pady=(p(4),p(11)))
        ttk.Label(conf,text='认证方式').grid(row=4,column=0,sticky='w')
        self.mode_box=ttk.Combobox(conf,textvariable=self.mode,values=['自动','WPA_PSK','WPA2'],
                                   font=(self.font_family,10),state='readonly',width=11)
        self.mode_box.grid(row=4,column=1,sticky='e')
        self.remember_btn=ttk.Checkbutton(conf,text='记住此 WiFi 密码',variable=self.remember)
        self.remember_btn.grid(row=5,column=0,sticky='w',pady=(p(7),0))
        self.forget_btn=self.button(conf,'忘记密码',self.forget_password,'Link.TButton')
        self.forget_btn.grid(row=5,column=1,sticky='e',pady=(p(7),0))
        cred=ttk.Label(conf,textvariable=self.credential_text,style='CardSub.TLabel',wraplength=p(250))
        cred.grid(row=6,column=0,columnspan=2,sticky='nw',pady=(p(2),p(10)))
        conf.rowconfigure(6,weight=1)
        self.switch_btn=self.button(conf,'切换打印机 WiFi',self.switch,'Primary.TButton','switch',CARD)
        self.switch_btn.grid(row=7,column=0,columnspan=2,sticky='ew')
        ttk.Label(conf,text='切换前请确认无人打印',style='Tip.TLabel',compound='left',
                  image=self.picture('shield',15,MUTED,gap=8)).grid(row=8,column=0,columnspan=2,pady=(p(7),0))
        def wrap(event):
            cred.configure(wraplength=max(p(200),event.width-p(40)))
            self.target_label.configure(wraplength=max(p(120),event.width-p(207)))
        conf.bind('<Configure>',wrap)

    def build_log(self,main):
        p=self.px
        logframe=self.panel(main,16,8)
        logframe.grid(row=3,column=0,columnspan=2,sticky='nsew',pady=(p(13),0))
        logframe.columnconfigure(0,weight=1)
        logframe.rowconfigure(1,weight=1)
        tools=ttk.Frame(logframe)
        tools.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,p(4)))
        ttk.Label(tools,text='运行日志',style='Section.TLabel',image=self.picture('log',20,gap=10),
                  compound='left').pack(side='left')
        self.button(tools,'完整日志',self.open_log,'Link.TButton','expand').pack(side='right')
        tk.Frame(tools,bg=LINE,width=1,height=p(14)).pack(side='right',padx=p(8))
        self.copy_button=self.button(tools,'复制日志',self.copy_log,'Link.TButton','copy')
        self.copy_button.pack(side='right')
        self.logbox=self.log_widget(logframe,2)
        main.rowconfigure(2,weight=1)
        self.logbox.grid(row=1,column=0,sticky='nsew')
        bar=ttk.Scrollbar(logframe,orient='vertical',command=self.logbox.yview)
        bar.grid(row=1,column=1,sticky='ns')
        self.logbox.configure(yscrollcommand=auto_scroll(bar))

    def log_widget(self,parent,height):
        box=tk.Text(parent,width=20,height=height,wrap='word',font=self.log_font,state='disabled',
                    background=CARD,foreground='#354967',selectbackground='#DCE8FF',selectforeground=INK,
                    relief='flat',highlightthickness=0,borderwidth=0,padx=self.px(2),pady=self.px(2),
                    spacing1=self.px(1),spacing3=self.px(2))
        box.tag_configure('stamp',foreground='#6E7F9B',font=('Consolas',10))
        box.tag_configure('warn',foreground=AMBER)
        box.tag_configure('ok',foreground=GREEN)
        return box

    def open_device(self, parent=None):
        if self.busy:
            return
        if self.device_window is not None:
            self.device_window.win.lift()
            return
        from device_ui import DeviceWindow
        self.device_window=DeviceWindow(self, parent or self.root)

    def open_tools(self):
        if not self.busy:
            from toolbox import Toolbox
            Toolbox(self)

    def preview_copy(self,parent,path,temp,card=False):
        from print_ui import PrintWindow
        self.print_window=dialog=PrintWindow(self)
        dialog.copy_job=True
        dialog.copy_parent=parent
        dialog.copy_temp=temp
        dialog.win.title('复印预览 · '+self.version)
        dialog.choose.configure(text='返回调整',command=dialog.close)
        dialog.load_file(path)
        dialog.print_btn.configure(text='确认复印')
        dialog.saved_note.configure(text='确认后才会出纸，复印不自动覆盖打印偏好。')
        if card:
            dialog.saved_note.configure(text='请核对 A4 纵向、单面和尺寸，确认后出纸。')

    def open_scan(self,purpose='scan'):
        if self.busy:
            return
        if self.scan_window is not None:
            self.scan_window.win.lift()
            return
        from scan_ui import ScanWindow
        self.scan_window=ScanWindow(self,purpose=purpose)

    def open_print(self):
        if self.busy:
            return
        if self.print_window is not None:
            self.print_window.win.lift()
            return
        from print_ui import PrintWindow
        self.print_window=PrintWindow(self)

    def open_settings(self):
        if self.busy:
            return
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        root,p=self.root,self.px
        win=self.settings_window=tk.Toplevel(root)
        win.withdraw()
        win.title('连接设置')
        win.transient(root)
        win.configure(background=BG)
        short=self.available_height<p(500)
        outer=ttk.Frame(win,style='Page.TFrame',padding=p(12 if short else 20))
        outer.pack(fill='both',expand=True)
        if not short:
            ttk.Label(outer,text='连接设置',style='DialogTitle.TLabel').pack(anchor='w')
        ttk.Label(outer,text='下方四个选项仅本次有效。单无线网卡可能短暂断网。',style='PageSub.TLabel').pack(
            anchor='w',pady=(p(6),p(15)))
        pane=self.panel(outer,17,6)
        pane.pack(fill='both',expand=True)
        fields=[
            (self.auto,'自动临时直连','查询或切换时连接打印机，结束后恢复原 WiFi。关闭后需手动直连。'),
            (self.allow_radio,'允许临时开启 WiFi','仅在 WiFi 关闭时尝试开启，结束后恢复原开关。'),
            (self.allow_dhcp,'允许临时开启 DHCP','仅在 DHCP 关闭且影响直连时申请管理员授权，结束后恢复。'),
            (self.allow_temp_profile,'关联失败时使用临时配置重试','遇到指定错误时额外重试一次，不覆盖已保存的 WiFi。')]
        values=[tk.BooleanVar(win,value=variable.get()) for variable,_,_ in fields]
        checks=[]
        def toggle():
            for item in checks[1:]:
                item.configure(state='normal' if values[0].get() else 'disabled')
        for index,(_,title,detail) in enumerate(fields):
            if index:
                tk.Frame(pane,height=1,bg=LINE).pack(fill='x')
            check=ttk.Checkbutton(pane,text=title,variable=values[index],command=toggle)
            check.pack(anchor='w',pady=(p(5 if short else 10),p(2)))
            checks.append(check)
            ttk.Label(pane,text=detail,style='CardSub.TLabel',wraplength=p(427)).pack(
                anchor='w',padx=(p(26),0),pady=(0,p(5 if short else 11)))
        toggle()
        def close():
            self.settings_window=None
            win.destroy()
        def apply():
            if not self.busy:
                for (variable,_,_),value in zip(fields,values):
                    variable.set(value.get())
                self.auto_changed()
            close()
        actions=ttk.Frame(outer,style='Page.TFrame')
        actions.pack(fill='x',pady=(p(16),0))
        self.button(actions,'应用设置',apply,'Primary.TButton').pack(side='right')
        self.button(actions,'配置打印机',lambda:self.configure_device(win),'Dialog.TButton').pack(side='left')
        self.button(actions,'取消',close,'Dialog.TButton').pack(side='right',padx=p(10))
        win.protocol('WM_DELETE_WINDOW',close)
        win.bind('<Escape>',lambda _:close())
        win.resizable(False,False)
        win.update_idletasks()
        x=root.winfo_rootx()+(root.winfo_width()-win.winfo_reqwidth())//2
        y=root.winfo_rooty()+(root.winfo_height()-win.winfo_reqheight())//2
        win.geometry(f'+{x}+{y}')
        win.deiconify()
        win.grab_set()
        checks[0].focus_set()
