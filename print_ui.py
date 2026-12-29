# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Print dialog. Tk stays on the main thread, conversion and spooling run in a separate process."""
from pathlib import Path
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
import preferences

import file_print as fp
import local_help
from ui_art import BG, CARD, INK, BLUE, MUTED, GREEN, AMBER, LINE
from printer_ui import auto_scroll
from page_preview import PageStrip


class PrintWindow:
    def __init__(self, app, offline=False):
        self.app=app
        self.copy_job=False
        self.win=win=tk.Toplevel(app.root)
        win.withdraw()
        win.title('文件打印 · '+app.version)
        win.configure(bg=BG)
        self.p=p=app.px
        self.pending={}
        self.results=queue.Queue()
        self.source=None
        self.folder=None
        self.total=self.page=0
        self.page_size=None
        self.wait_window=None
        self.duplex_dialog=None
        self.caps=None
        self.prefs={}
        self.choices={}
        self.fields={}
        self.closed=False
        self.full=False
        self.zoom=1.0
        self.redraw_id=None
        self.zoom_text=tk.StringVar(win,value='100%')
        self.color=tk.StringVar(win)
        self.name=tk.StringVar(win)
        self.filename=tk.StringVar(win,value='尚未选择文件')
        self.message=tk.StringVar(win,value='正在读取本机打印队列…')
        self.range=tk.StringVar(win)
        self.copies=tk.StringVar(win,value='1')
        self.index=tk.StringVar(win,value='— / —')
        self.page_note=tk.StringVar(win)
        self.preview_duplex=False
        self.valid_selection=True
        self.summary=tk.StringVar(win,value='页码留空时打印全部页面')
        self.maximum=1
        self.build()
        win.protocol('WM_DELETE_WINDOW',self.close)
        win.bind('<Escape>',lambda _:self.toggle_full() if self.full else self.close())
        win.bind('<F11>',lambda _:self.toggle_full())
        win.bind('<F1>',lambda _:local_help.show(win))
        win.bind('<Control-plus>',lambda _:self.adjust_zoom(1))
        win.bind('<Control-equal>',lambda _:self.adjust_zoom(1))
        win.bind('<Control-minus>',lambda _:self.adjust_zoom(-1))
        win.bind('<Control-0>',lambda _:self.set_zoom(1.0))
        win.bind('<Control-o>',lambda _:self.choose_file())
        self.range.trace_add('write',self.changed)
        self.copies.trace_add('write',self.changed)
        width=min(p(1190),app.root.winfo_screenwidth()-p(36))
        height=min(p(810),app.available_height)
        win.minsize(min(p(880),width),min(p(480),height))
        x=app.root.winfo_rootx()+(app.root.winfo_width()-width)//2
        y=app.root.winfo_rooty()+(app.root.winfo_height()-height)//2
        win.geometry(f'{width}x{height}+{max(0,x)}+{max(p(32),y)}')
        self.controls()
        self.timer=win.after(80,self.poll)
        if not offline:
            win.state('zoomed')
            win.lift()
            win.grab_set()
            try:
                self.prefs=fp.read_preferences()
            except fp.PrintError as err:
                messagebox.showwarning('打印偏好',str(err),parent=win)
            self.reload()

    def build(self):
        p,app=self.p,self.app
        win=self.win
        win.columnconfigure(0,weight=1)
        win.rowconfigure(1,weight=1)
        self.top=top=ttk.Frame(win,padding=(p(18),p(12)))
        top.grid(row=0,column=0,sticky='ew')
        top.columnconfigure(3,weight=1)
        ttk.Label(top,text='文件打印',style='Title.TLabel',compound='left',
                  image=app.picture('print',24,BLUE,gap=9)).grid(row=0,column=0)
        tk.Frame(top,width=1,height=p(22),bg=LINE).grid(row=0,column=1,padx=p(18))
        ttk.Label(top,text='打印机',style='CardSub.TLabel').grid(row=0,column=2)
        self.devices=ttk.Combobox(top,textvariable=self.name,width=15,state='readonly',font=(app.font_family,10))
        self.devices.grid(row=0,column=3,sticky='ew',padx=p(10))
        self.devices.bind('<<ComboboxSelected>>',lambda _:self.read_caps())
        self.devices.bind('<MouseWheel>',lambda _:'break')
        self.refresh=app.button(top,'刷新',self.reload,'Small.TButton','refresh')
        self.refresh.grid(row=0,column=4)
        self.device_btn=app.button(top,'设备状态',lambda:app.open_device(win),'Small.TButton','activity')
        self.device_btn.grid(row=0,column=5,padx=(p(6),0))
        mode_label=ttk.Label(top,text='打印方式',style='CardSub.TLabel')
        mode_label.grid(row=0,column=6,padx=(p(18),0))
        def fit_header(event):
            if event.width<p(990):
                mode_label.grid_remove()
            elif not mode_label.winfo_manager():
                mode_label.grid()
        top.bind('<Configure>',fit_header)
        mode=ttk.Combobox(top,width=14,state='readonly',font=(app.font_family,10))
        mode.grid(row=0,column=7,padx=(p(8),0))
        mode.bind('<<ComboboxSelected>>',self.mode_changed)
        mode.bind('<MouseWheel>',lambda _:'break')
        self.fields['mode']=mode
        self.help_btn=app.button(top,'使用帮助',lambda:local_help.show(win),'Link.TButton','help')
        self.help_btn.grid(row=0,column=8,padx=(p(10),0))

        self.bottom=bottom=ttk.Frame(win,padding=(p(18),p(11)))
        bottom.grid(row=3,column=0,sticky='ew')
        self.print_btn=app.button(bottom,'开始打印',self.print_file,'Primary.TButton','print',CARD)
        self.print_btn.pack(side='right')
        self.save_btn=app.button(bottom,'保存为默认',self.save)
        self.save_btn.pack(side='right',padx=p(10))
        self.presets_btn=app.button(bottom,'打印预设 ▾',self.show_presets,'Small.TButton')
        self.presets_btn.pack(side='right')
        self.notice=ttk.Label(bottom,textvariable=self.message,foreground=MUTED,wraplength=p(555))
        self.notice.pack(side='left',fill='x',expand=True)
        self.rail=rail=tk.Frame(win,height=p(3),background=LINE)
        rail.grid(row=2,column=0,sticky='ew')
        self.progress=ttk.Progressbar(rail,mode='indeterminate',style='Blue.Horizontal.TProgressbar')
        self.main=main=ttk.Frame(win,style='Page.TFrame',padding=(p(14),p(12)))
        main.grid(row=1,column=0,sticky='nsew')
        main.columnconfigure(0,weight=1)
        main.rowconfigure(0,weight=1)

        self.left=left=app.panel(main,12,10)
        left.grid(row=0,column=0,sticky='nsew')
        left.columnconfigure(0,weight=1)
        left.rowconfigure(1,weight=1)
        head=ttk.Frame(left)
        head.grid(row=0,column=0,sticky='ew',pady=(0,p(9)))
        self.choose=app.button(head,'选择文件',self.choose_file,'Small.TButton','folder')
        self.choose.pack(side='left')
        self.full_btn=app.button(head,'全屏预览',self.toggle_full,'Link.TButton','expand')
        self.full_btn.pack(side='right')
        ttk.Label(head,textvariable=self.page_note,style='CardSub.TLabel',foreground=BLUE).pack(side='right',padx=p(6))
        ttk.Label(head,textvariable=self.filename,style='CardSub.TLabel',width=1).pack(
            side='left',expand=True,fill='x',padx=p(10))

        self.viewport=view=ttk.Frame(left)
        view.grid(row=1,column=0,sticky='nsew')
        view.columnconfigure(0,weight=1)
        view.rowconfigure(0,weight=1)
        self.preview=box=tk.Canvas(view,bg='#E9EFF7',highlightthickness=0,width=1,height=p(150),cursor='hand2',
                                   xscrollincrement=1,yscrollincrement=1)
        self.strip=PageStrip(box,p,app.font_family,self.page_changed)
        box.grid(row=0,column=0,sticky='nsew')
        for axis,r,c,stick in [('vertical',0,1,'ns'),('horizontal',1,0,'ew')]:
            vertical=axis=='vertical'
            bar=ttk.Scrollbar(view,orient=axis,command=box.yview if vertical else box.xview)
            bar.grid(row=r,column=c,sticky=stick)
            if vertical:
                bar.bind('<Button-1>',lambda _:self.strip.stop_wheel(),add='+')
                update=auto_scroll(bar)
                def scrolled(first,last):
                    update(first,last)
                    self.strip.refresh()
                box.configure(yscrollcommand=scrolled)
            else:
                box.configure(xscrollcommand=auto_scroll(bar))
        box.bind('<Configure>',self.draw)
        box.bind('<MouseWheel>',self.scroll)
        view.bind('<Configure>',self.schedule_preview)
        box.bind('<Button-1>',self.press)
        box.bind('<B1-Motion>',lambda e:box.scan_dragto(e.x,e.y,gain=1) if self.total else None)
        box.bind('<Next>',lambda _:self.flip(1))
        box.bind('<Prior>',lambda _:self.flip(-1))
        nav=ttk.Frame(left)
        nav.grid(row=2,column=0,sticky='ew',pady=(p(8),0))
        self.prev=app.button(nav,'上一页',lambda:self.flip(-1),'Link.TButton')
        self.prev.pack(side='left')
        ttk.Label(nav,textvariable=self.index,anchor='center',style='CardSub.TLabel').pack(side='left',padx=p(5))
        self.next=app.button(nav,'下一页',lambda:self.flip(1),'Link.TButton')
        self.next.pack(side='left')
        self.fit_width=app.button(nav,'适宽',lambda:self.set_zoom(0),'Small.TButton')
        self.fit_width.pack(side='right')
        self.fit_page=app.button(nav,'整页',lambda:self.set_zoom(1.0),'Small.TButton')
        self.fit_page.pack(side='right',padx=(p(4),p(1)))
        self.plus=app.button(nav,'＋',lambda:self.adjust_zoom(1),'Link.TButton')
        self.plus.pack(side='right')
        ttk.Label(nav,textvariable=self.zoom_text,anchor='center',width=6,foreground=INK).pack(side='right')
        self.minus=app.button(nav,'－',lambda:self.adjust_zoom(-1),'Link.TButton')
        self.minus.pack(side='right')

        # Keep every setting visible. Short windows use paired controls, never a scrolling form.
        self.right=panel=app.panel(main,16,12)
        panel.grid(row=0,column=1,sticky='nsew',padx=(p(12),0))
        panel.columnconfigure(0,minsize=p(352),weight=1)
        panel.rowconfigure(1,weight=1)
        self.heading=heading=ttk.Frame(panel)
        heading.grid(row=0,column=0,sticky='ew',pady=(0,p(8)))
        ttk.Label(heading,text='打印设置',style='Section.TLabel').pack(side='left')
        self.profile_label=ttk.Label(heading,text='当前电脑',style='Badge.TLabel')
        self.profile_label.pack(side='left',padx=p(9))
        self.restore_btn=app.button(heading,'恢复默认',self.reset_defaults,'Link.TButton')
        self.restore_btn.pack(side='right')
        self.duplex_btn=app.button(heading,'双面诊断',self.duplex_diagnosis,'Link.TButton')
        self.duplex_btn.pack(side='right',padx=(0,p(5)))
        self.form=form=ttk.Frame(panel)
        form.grid(row=1,column=0,sticky='new')
        self.colors={}
        self.labels={}
        self.lines=[]
        style=ttk.Style(win)
        style.configure('Print.TSpinbox',padding=(p(9),p(7)),arrowsize=p(13),
            fieldbackground=CARD,background=CARD,bordercolor='#CCD6E7',arrowcolor=MUTED,
            lightcolor=CARD,darkcolor=CARD)
        for base in ('TCombobox','TEntry','Print.TSpinbox'):
            style.configure('Compact.'+base,padding=(p(6),p(2)))
        self.groups=[
            ('布局',[('orientation','方向'),('duplex','双面打印'),('order','页序')]),
            ('纸张 / 质量',[('source','纸张来源'),('media','媒体'),('color','颜色'),
                             ('paper','纸张尺寸'),('quality','打印质量')]),
            ('打印范围',[('copies','份数'),('range','页码范围')])]
        for title,rows in self.groups:
            line=ttk.Frame(form)
            self.lines.append(line)
            ttk.Label(line,text=title,font=(app.font_family,10,'bold'),foreground=BLUE).pack(side='left')
            tk.Frame(line,bg=LINE,height=1).pack(side='left',fill='x',expand=True,padx=(p(10),0))
            for key,label in rows:
                self.labels[key]=ttk.Label(form,text=label,style='CardSub.TLabel')
                if key=='range':
                    widget=ttk.Entry(form,textvariable=self.range,width=8,font=(app.font_family,10))
                elif key=='copies':
                    widget=ttk.Spinbox(form,textvariable=self.copies,from_=1,to=99,width=8,
                                       font=(app.font_family,10),style='Print.TSpinbox')
                elif key=='color':
                    widget=ttk.Frame(form)
                else:
                    widget=ttk.Combobox(form,width=9,state='readonly',font=(app.font_family,10))
                    widget.bind('<<ComboboxSelected>>',self.changed)
                # Intercept the wheel before the native combobox / spinbox class binding.
                widget.bind('<MouseWheel>',lambda _:'break')
                widget.bind('<TouchpadScroll>',lambda _:'break')
                self.fields[key]=widget
        self.example=ttk.Label(form,text='留空打印全部页面，例 1,3-5',style='CardSub.TLabel')
        self.rule=tk.Frame(panel,bg=LINE,height=1)
        self.rule.grid(row=2,column=0,sticky='ew',pady=p(9))
        ttk.Label(panel,textvariable=self.summary,foreground=BLUE,wraplength=p(342)).grid(
            row=3,column=0,sticky='w')
        self.saved_note=ttk.Label(panel,text='提交后自动保存设置，页码只用于当前文件。',style='CardSub.TLabel')
        self.saved_note.grid(row=4,column=0,sticky='w',pady=(p(5),0))
        self.settings_layout=None
        self.layout_settings(p(720))
        panel.bind('<Configure>',lambda e:self.layout_settings(e.height))

    def layout_settings(self,height):
        p=self.p
        layout='normal' if height>=p(694) else 'paired' if height>=p(484) else 'compact'
        if layout==self.settings_layout:
            return
        self.settings_layout=layout
        paired=layout!='normal'
        compact=layout=='compact'
        self.right.configure(padding=(p(16),p(6 if compact else 12)))
        self.heading.grid_configure(pady=(0,p(2 if compact else 8)))
        self.rule.grid_configure(pady=p(3 if compact else 9))
        if compact:
            self.saved_note.grid_remove()
        else:
            self.saved_note.grid()
        for key in self.labels:
            if key!='color':
                base={'range':'TEntry','copies':'Print.TSpinbox'}.get(key,'TCombobox')
                self.fields[key].configure(style=('Compact.' if compact else '')+base)
        self.form.columnconfigure(0,weight=int(paired),uniform='pair' if paired else '')
        self.form.columnconfigure(1,weight=1,uniform='pair' if paired else '')
        if paired:
            for line in self.lines:
                line.grid_remove()
            keys=('orientation','duplex','order','copies','source','media','paper','quality','color','range')
            for i,key in enumerate(keys):
                r,c=2*(i//2),i%2
                pad=(p(6),0) if c else (0,p(6))
                self.labels[key].grid(row=r,column=c,sticky='w',padx=pad,pady=(p(1 if compact else 8),p(1 if compact else 3)))
                self.fields[key].grid(row=r+1,column=c,sticky='ew',padx=pad,pady=0)
            self.labels['range'].configure(text='页码范围 · 如 1,3-5')
            self.example.grid_remove()
        else:
            self.labels['range'].configure(text='页码范围')
            r=0
            for line,(_,rows) in zip(self.lines,self.groups):
                line.grid(row=r,column=0,columnspan=2,sticky='ew',pady=(p(11 if r else 2),p(5)))
                r+=1
                for key,_ in rows:
                    self.labels[key].grid(row=r,column=0,sticky='w',padx=(0,p(19)),pady=0)
                    self.fields[key].grid(row=r,column=1,sticky='ew',padx=0,pady=p(3 if key!='color' else 8))
                    r+=1
            self.example.grid(row=r,column=1,sticky='w',pady=(p(2),p(8)))

    def scroll(self,event):
        if self.total and event.delta:
            if event.state & 4:
                self.adjust_zoom(1 if event.delta>0 else -1)
            else:
                step=max(self.p(54),self.preview.winfo_height()/6)
                distance=max(1,round(step*abs(event.delta)/120))
                delta=-distance if event.delta>0 else distance
                if event.state & 1:
                    self.preview.xview_scroll(delta,'units')
                else:
                    self.strip.wheel(delta)
        return 'break'

    def press(self,event):
        if self.total:
            self.strip.stop_wheel()
            self.preview.focus_set()
            self.strip.retry(event.y)
            self.preview.scan_mark(event.x,event.y)
        else:
            self.choose_file()

    def toggle_full(self):
        if 'job' in self.pending or 'verify' in self.pending or self.wait_window is not None:
            return
        self.full=not self.full
        if self.full:
            self.saved_state=self.win.state()
            for widget in (self.top,self.bottom,self.rail,self.right):
                widget.grid_remove()
            self.win.attributes('-fullscreen',True)
        else:
            self.win.attributes('-fullscreen',False)
            for widget in (self.top,self.bottom,self.rail,self.right):
                widget.grid()
            if self.saved_state in ('normal','zoomed'):
                self.win.state(self.saved_state)
        self.full_btn.configure(text='退出全屏  Esc' if self.full else '全屏预览')
        self.preview.focus_set()
        self.schedule_preview()

    def bounds(self):
        w=max(1,self.viewport.winfo_width()-self.p(26))
        h=max(1,self.viewport.winfo_height()-self.p(24))
        if self.zoom==0:
            return w,100000
        return max(1,round(w*self.zoom)),max(1,round(h*self.zoom))

    def fit_ratio(self):
        if not self.page_size:
            return 1.0
        w,h=self.page_size
        return max(w/max(1,self.viewport.winfo_width()-self.p(26)),
                   h/max(1,self.viewport.winfo_height()-self.p(24)))

    def set_zoom(self,zoom):
        if not self.source or 'job' in self.pending:
            return
        self.zoom=zoom
        self.schedule_preview()

    def at_limit(self):
        if not self.page_size:
            return False
        w,h=self.page_size
        return max(w,h)>=4607 or w*h>=9985000

    def adjust_zoom(self,direction):
        if direction>0 and self.at_limit():
            self.status('当前已是最大预览尺寸，可拖动查看细节。')
            return
        current=self.fit_ratio() if self.at_limit() or not self.zoom else self.zoom
        steps=(0.5,0.75,1,1.25,1.5,1.75,2,2.5,3,4,5,6,8)
        if direction>0:
            self.set_zoom(next((x for x in steps if x>current+0.01),steps[-1]))
        else:
            self.set_zoom(next((x for x in reversed(steps) if x<current-0.01),steps[0]))

    def schedule_preview(self,_=None):
        if self.redraw_id:
            self.win.after_cancel(self.redraw_id)
            self.redraw_id=None
        if self.source and self.strip.source and not self.closed:
            self.redraw_id=self.win.after(160,self.resize_preview)

    def resize_preview(self):
        self.redraw_id=None
        if not self.source or not self.strip.source or self.closed:
            return
        target=self.bounds()
        if target==self.strip.bounds or min(target)<5:
            return
        if 'file' in self.pending or 'job' in self.pending:
            self.schedule_preview()
            return
        self.strip.layout(target)

    def page_changed(self,n,width,height):
        self.page=n
        self.page_size=(width,height)
        self.index.set(f'{n} / {len(self.strip.order)}')
        self.update_page_note()
        self.zoom_text.set(f'{round(self.fit_ratio()*100)}%')
        self.navigation()

    def update_page_note(self):
        if not self.strip.order or not 1<=self.page<=len(self.strip.order):
            self.page_note.set('')
            return
        n=self.page
        source=self.strip.order[n-1]
        label=f'原稿第 {source} 页'
        if self.preview_duplex:
            side='正面' if n%2 else '背面'
            label+=f'  ·  第 {(n+1)//2} 张{side}'
        self.page_note.set(label)

    def draw(self,_=None):
        if self.strip.tops:
            box=self.preview
            if self.strip.bounds==self.bounds() and self.strip.viewport!=(box.winfo_width(),box.winfo_height()):
                self.strip.layout(self.strip.bounds)
            else:
                self.schedule_preview()
            return
        box=self.preview
        box.delete('all')
        w,h=box.winfo_width(),box.winfo_height()
        if w<5 or h<5:
            return
        p=self.p
        box.configure(scrollregion=(0,0,w,h),cursor='hand2')
        self.zoom_text.set('100%')
        box.create_image(w/2,h/2-p(45),image=self.app.picture('page',60,BLUE,'#DFE8FF'))
        box.create_text(w/2,h/2+p(6),text='点击选择文件',font=(self.app.font_family,12,'bold'),fill=BLUE)
        box.create_text(w/2,h/2+p(47),text='PDF、JPG、PNG、BMP\nWord、Excel、PowerPoint',
                        font=(self.app.font_family,9),fill=MUTED,justify='center')

    def status(self,text,color=MUTED):
        self.notice.configure(foreground=color)
        self.message.set(text)

    def show_import_wait(self,description):
        p=self.p
        self.old_grab=self.win.grab_current()
        self.old_focus=self.win.focus_get()
        popup=self.wait_window=tk.Toplevel(self.win)
        popup.withdraw()
        popup.title('正在导入文件')
        popup.transient(self.win)
        popup.overrideredirect(True)
        popup.attributes('-alpha',self.win.attributes('-alpha'))
        popup.configure(bg='#BFCEE9',padx=1,pady=1,cursor='watch')
        popup.protocol('WM_DELETE_WINDOW',lambda:None)
        card=ttk.Frame(popup,padding=(p(24),p(22)))
        card.pack(fill='both',expand=True)
        card.columnconfigure(1,weight=1)
        ttk.Label(card,image=self.app.picture('page',44,BLUE,'#EAF1FF')).grid(
            row=0,column=0,rowspan=2,padx=(0,p(14)))
        ttk.Label(card,text='正在导入文件',style='Section.TLabel').grid(row=0,column=1,sticky='w')
        name=self.filename.get()
        if len(name)>24:
            name=name[:14]+'…'+name[-9:]
        ttk.Label(card,text=name,style='CardSub.TLabel').grid(row=1,column=1,sticky='w',pady=(p(4),0))
        self.wait_bar=ttk.Progressbar(card,mode='indeterminate',length=p(360),style='Blue.Horizontal.TProgressbar')
        self.wait_bar.grid(row=2,column=0,columnspan=2,sticky='ew',pady=(p(19),p(13)))
        self.wait_text=tk.StringVar(popup,value=description)
        ttk.Label(card,textvariable=self.wait_text,style='CardSub.TLabel').grid(row=3,column=0,columnspan=2,sticky='w')
        popup.update_idletasks()
        x=self.win.winfo_rootx()+(self.win.winfo_width()-popup.winfo_reqwidth())//2
        y=self.win.winfo_rooty()+(self.win.winfo_height()-popup.winfo_reqheight())//2
        popup.geometry(f'+{x}+{y}')
        popup.deiconify()
        popup.lift()
        popup.grab_set()
        popup.focus_set()
        self.wait_bar.start(12)

    def hide_import_wait(self):
        popup=self.wait_window
        if popup is None:
            return
        self.wait_window=None
        self.wait_bar.stop()
        popup.destroy()
        self.wait_bar=self.wait_text=None
        if self.old_grab is not None and self.old_grab.winfo_exists():
            self.old_grab.grab_set()
        target=self.old_focus
        if target is not None and target.winfo_exists():
            target.focus_set()
        else:
            self.win.focus_set()
        self.old_focus=self.old_grab=None

    def start(self,key,work,done,description):
        if key in self.pending:
            return
        if not self.pending:
            self.progress.place(x=0,y=0,relwidth=1,relheight=1)
            self.progress.start(12)
        self.pending[key]=(done,description)
        self.status(description)
        self.controls()
        if key=='file':
            self.show_import_wait(description)
        results=self.results
        def run():
            try:
                results.put((key,work(),None))
            except fp.PrintError as e:
                results.put((key,None,str(e)))
            except Exception:
                results.put((key,None,'无法处理所选文件或打印设置。请检查文件和打印机。'))
        try:
            threading.Thread(target=run,daemon=False).start()
        except RuntimeError:
            results.put((key,None,'无法启动后台任务，请稍后再试。'))

    def poll(self):
        try:
            while True:
                key,value,error=self.results.get_nowait()
                if key=='stage':
                    if self.wait_window is not None:
                        self.wait_text.set(value)
                        self.status(value)
                    continue
                done,_=self.pending.pop(key)
                if not self.pending:
                    self.progress.stop()
                    self.progress.place_forget()
                try:
                    if not error:
                        done(value)
                except (TypeError,ValueError,KeyError,tk.TclError,fp.PrintError) as e:
                    error=str(e) if isinstance(e,fp.PrintError) else '未能解析文档或打印设备信息。'
                finally:
                    if key=='file':
                        self.hide_import_wait()
                        if error:
                            self.release()
                            self.filename.set('尚未选择文件')
                            self.index.set('— / —')
                            self.draw()
                            self.changed()
                if error:
                    self.status(error,AMBER)
                    if key=='job':
                        self.app.write_log('文件打印 · '+error)
                    messagebox.showwarning('文件打印',error,parent=self.wait_window or self.win)
                elif self.pending:
                    self.status(next(iter(self.pending.values()))[1])
                self.controls()
        except queue.Empty:
            pass
        if not self.closed:
            self.strip.poll()
            self.timer=self.win.after(25 if self.strip.request or self.wait_window else 80,self.poll)

    def reload(self):
        self.caps=None
        self.start('device',lambda:fp.run_worker('queues')['names'],self.set_names,'正在读取 Windows 打印机…')

    def set_names(self,names):
        self.devices.configure(values=names)
        self.name.set(fp.select_queue(names,self.prefs))
        if self.name.get():
            self.read_caps()
        elif not names:
            self.status('没有找到打印机。请先在 Windows 中安装打印机。',AMBER)
        elif self.prefs:
            self.status('上次使用的打印机不可用，请手动选择。',AMBER)
        else:
            self.status('请选择 Windows 中已安装的打印机。')

    def read_caps(self):
        printer=self.name.get()
        self.caps=None
        self.start('device',lambda:fp.run_worker('caps',printer=printer),self.set_caps,'正在读取驱动支持的选项，可先选择文件…')

    def reset_defaults(self):
        if self.caps and 'job' not in self.pending:
            self.set_caps(self.caps,reset=True)
            self.profile_label.configure(text='初始设置')
            self.status('已恢复初始设置。点击“保存为默认”可记住这组设置。')

    def mode_changed(self,_=None):
        if not self.caps:
            return
        mode=self.choices['mode'][self.fields['mode'].current()]
        available=fp.duplex_options(self.caps,mode)
        field=self.fields['duplex']
        old=self.choices['duplex'][field.current()]
        self.choices['duplex']=available
        field.configure(values=[fp.LABELS[k] for k in available])
        field.current(available.index(old) if old in available else 0)
        self.changed()
        note=fp.duplex_note(self.caps,mode)
        if old not in available:
            self.status('双面选项已变化，请重新核对。'+note,AMBER)
        else:
            self.status(note or '已切换打印方式，请核对打印设置。')

    def verify_current(self):
        try:
            settings=self.settings()
        except fp.PrintError as exc:
            self.status(str(exc),AMBER)
            return
        def done(actual):
            side=actual.get('duplex','')
            if settings['duplex'] and side!=settings['duplex']:
                raise fp.PrintError('驱动未确认所选的单双面方式，请检查设备设置。未发送打印任务。')
            label='单面' if side=='OneSided' else fp.LABELS.get(side,'驱动默认')
            text=('驱动已接受当前设置，单双面方式为“'+label+'”。' if side in fp.SIDES else
                  '驱动未明确返回单双面方式，请在打印机属性中检查双面打印单元。')
            self.status(text,GREEN if side in fp.SIDES else AMBER)
            messagebox.showinfo('双面诊断',text+'\n\n本次只验证设置，未发送打印任务。',parent=self.win)
        self.start('verify',lambda:fp.validate_settings(settings),done,'正在验证打印设置，不会提交任务…')

    def duplex_diagnosis(self):
        if self.pending or not self.caps:
            return
        if self.duplex_dialog is not None:
            self.duplex_dialog.lift()
            return
        p=self.p
        win=self.duplex_dialog=tk.Toplevel(self.win)
        win.withdraw()
        win.transient(self.win)
        win.title('双面诊断')
        win.configure(bg=BG)
        win.resizable(False,False)
        parent=self.win.grab_current()
        def close():
            self.duplex_dialog=None
            win.destroy()
            if parent is not None and parent.winfo_exists():
                parent.grab_set()
            self.win.focus_set()
        def verify():
            close()
            self.verify_current()
        def properties():
            try:
                fp.open_properties(self.name.get())
            except (OSError,fp.PrintError):
                messagebox.showwarning('打印机属性','请在 Windows 的“打印机和扫描仪”中打开这台打印机的属性。',parent=win)
            else:
                close()
                self.status('检查设备设置后，点击顶部“刷新”重新读取驱动。')
        win.protocol('WM_DELETE_WINDOW',close)
        win.bind('<Escape>',lambda _:close())
        panel=self.app.panel(win,20,16)
        panel.pack(fill='x',padx=p(14),pady=p(14))
        mode=self.choices['mode'][self.fields['mode'].current()]
        ready=any(k.startswith('TwoSided') for k in self.choices['duplex'])
        color=GREEN if ready else AMBER
        title='已识别自动双面' if ready else '当前打印方式未识别自动双面'
        ttk.Label(panel,text=title,style='Section.TLabel',foreground=color,compound='left',
                  image=self.app.picture('check' if ready else 'info',20,color,gap=8)).pack(anchor='w')
        def line(text,style='Card.TLabel'):
            ttk.Label(panel,text=text,style=style,wraplength=p(432),justify='left').pack(anchor='w',pady=(p(8),0))
        line('打印机  '+self.name.get()+'\n驱动程序  '+(self.caps.get('driver') or '未报告'),'CardSub.TLabel')
        def modes(kind):
            return '、'.join('单面' if x=='OneSided' else fp.LABELS[x] for x in fp.duplex_options(self.caps,kind))
        line('兼容打印 (GDI)    '+modes('GDI')+'\n标准打印 (XPS)    '+modes('XPS'))
        tk.Frame(panel,bg=LINE,height=1).pack(fill='x',pady=(p(14),p(3)))
        if not ready and mode=='XPS' and len(fp.duplex_options(self.caps,'GDI'))>1:
            line('请先把顶部的打印方式切换到“兼容打印 (GDI)”。')
        if not ready:
            line('1. 打开“打印机属性”，在“设备设置”中找到“可安装选项”。')
            line('2. 对支持自动双面的机型，选“自动配置 → 立即更新”。\n    也可将“双面打印单元”设为“已安装”。')
            line('3. 应用设置后回到文件打印，点击顶部“刷新”，再检查双面选项。')
        else:
            line('“无”表示单面。双面可按装订方向选择长边或短边翻转。')
            line('建议使用 A4 和普通纸。若没有自动选纸，可将纸张来源设为“驱动默认”。')
        line('验证只检查驱动是否接受设置，不会发送打印任务。','CardSub.TLabel')
        footer=ttk.Frame(win,style='Page.TFrame')
        footer.pack(fill='x',padx=p(16),pady=(0,p(14)))
        self.app.button(footer,'打印机属性',properties,'Dialog.TButton').pack(side='left')
        self.app.button(footer,'关闭',close,'Dialog.TButton').pack(side='right')
        self.app.button(footer,'验证当前设置',verify,'Dialog.TButton').pack(side='right',padx=p(8))
        win.update_idletasks()
        width=p(510)
        x=self.win.winfo_rootx()+(self.win.winfo_width()-width)//2
        y=self.win.winfo_rooty()+(self.win.winfo_height()-win.winfo_reqheight())//2
        win.geometry(f'{width}x{win.winfo_reqheight()}+{x}+{max(p(32),y)}')
        win.deiconify()
        win.grab_set()
        win.focus_set()

    def show_presets(self):
        if not self.caps or self.pending:
            return
        printer=self.name.get()
        previous=getattr(self,'preset_menu',None)
        if previous:
            previous.destroy()
        menu=self.preset_menu=tk.Menu(self.win,tearoff=False,font=(self.app.font_family,10))
        for title,settings in preferences.templates(self.caps,self.settings(visual_only=True)['mode']):
            menu.add_command(label=title if settings else title+'（驱动不支持）',
                             state='normal' if settings else 'disabled',
                             command=lambda s=settings:self.apply_preset(s))
        saved=preferences.presets(printer)
        menu.add_separator()
        if saved:
            remove=tk.Menu(menu,tearoff=False,font=(self.app.font_family,10))
            for name,settings in saved.items():
                menu.add_command(label=name,command=lambda s=settings:self.apply_preset(s))
                remove.add_command(label=name,command=lambda n=name:self.edit_preset(n))
            menu.add_cascade(label='删除预设',menu=remove)
            menu.add_separator()
        menu.add_command(label='将当前设置另存为预设…',command=self.edit_preset)
        anchor=self.presets_btn
        menu.update_idletasks()
        menu.tk_popup(anchor.winfo_rootx(),anchor.winfo_rooty())

    def edit_preset(self,remove=None):
        printer=self.name.get()
        try:
            if remove:
                if not messagebox.askyesno('删除预设',f'删除本机的「{remove}」预设？',parent=self.win):
                    return
                preferences.update_preset(printer,remove)
                self.status('已删除预设。',GREEN)
                return
            settings=self.settings()
            name=simpledialog.askstring('保存打印预设','为这套设置命名（仅用于当前打印机，不含页码）',parent=self.win)
            if name is None:
                return
            name=name.strip()
            if name in preferences.presets(printer) and not messagebox.askyesno('同名预设',
                    f'用当前设置替换「{name}」？',parent=self.win):
                return
            preferences.update_preset(printer,name,settings)
            self.status(f'已保存「{name}」，可从打印预设中选用。',GREEN)
        except fp.PrintError as exc:
            self.status(str(exc),AMBER)
        except OSError:
            self.status('无法更新预设，请检查用户目录权限。',AMBER)

    def apply_preset(self,settings):
        if settings and self.caps and not self.pending:
            if fp.options(self.caps,settings)[3]:
                self.status('当前驱动不再支持这套预设，已保留原设置。',AMBER)
                return
            self.set_caps(self.caps,override=settings)
            self.profile_label.configure(text='已用预设')
            self.status('预设已应用，当前文件的页码范围保持不变。',GREEN)

    def set_caps(self,caps,reset=False,override=None):
        if self.name.get()!=caps['printer']:
            raise fp.PrintError('打印机已变化，请刷新。')
        saved=self.prefs if not reset and self.prefs.get('printer')==self.name.get() else {}
        if override:
            saved=override
        elif self.copy_job:
            saved=dict(saved,copies=1,order='Forward',orientation='Portrait',duplex='OneSided',paper='ISOA4')
        self.choices,defaults,self.maximum,changed=fp.options(caps,saved)
        for key,choices in self.choices.items():
            box=self.fields[key]
            if key=='color':
                for radio in self.colors.values():
                    radio.destroy()
                self.colors.clear()
                self.color.set(defaults[key])
                for choice in choices:
                    radio=ttk.Radiobutton(box,text=fp.LABELS.get(choice,choice),value=choice,
                                          variable=self.color,command=self.changed,cursor='hand2')
                    radio.pack(side='left',padx=(0,self.p(12)))
                    self.colors[choice]=radio
                continue
            box.configure(values=[fp.LABELS.get(x,x) for x in choices])
            box.current(choices.index(defaults[key]))
        self.fields['copies'].configure(to=self.maximum)
        self.copies.set(str(defaults['copies']))
        self.caps=caps
        self.changed()
        self.profile_label.configure(text='已载入偏好' if saved and not changed else '本机设置')
        note=fp.duplex_note(caps,defaults['mode'])
        if note and not any(k.startswith('TwoSided') for k in self.choices['duplex']):
            self.status(note,AMBER)
        elif defaults['source']=='Manual' and 'AutoSelect' not in self.choices['source']:
            self.status('已载入手动送纸。如需从纸盒取纸，请把纸张来源改为“驱动默认”。',AMBER)
        elif changed:
            self.status('部分旧选项已更新，请核对当前设置。',AMBER)
        elif note:
            self.status(note)
        else:
            self.status('已载入上次的打印设置。' if saved else '打印机已选择，请核对打印设置。')
        self.controls()

    def controls(self):
        frozen='job' in self.pending or 'verify' in self.pending
        self.duplex_btn.configure(state='normal' if self.caps and not self.pending else 'disabled')
        self.presets_btn.configure(state='normal' if self.caps and not self.pending else 'disabled')
        loading='file' in self.pending
        devices='device' in self.pending
        self.devices.configure(state='disabled' if devices or frozen else 'readonly')
        self.refresh.configure(state='disabled' if devices or frozen else 'normal')
        self.device_btn.configure(state='normal' if self.name.get()==fp.M477 and not self.pending else 'disabled')
        self.choose.configure(state='disabled' if loading or frozen else 'normal')
        self.full_btn.configure(state='disabled' if frozen else 'normal')
        self.navigation()
        for k,box in self.fields.items():
            if k=='color':
                for radio in self.colors.values():
                    radio.configure(state='normal' if self.caps and not frozen else 'disabled')
                continue
            state='normal' if k in ('range','copies') else 'readonly'
            if frozen or (not self.caps and k!='range') or (k=='range' and (not self.source or loading)):
                state='disabled'
            box.configure(state=state)
        self.save_btn.configure(state='normal' if self.caps and not frozen else 'disabled')
        self.restore_btn.configure(state='normal' if self.caps and not frozen else 'disabled')
        self.update_print_button()

    def update_print_button(self):
        ready=self.caps and self.source and self.valid_selection and not self.pending
        self.print_btn.configure(state='normal' if ready else 'disabled')

    def navigation(self):
        ready=self.source and 'file' not in self.pending and 'job' not in self.pending
        self.prev.configure(state='normal' if ready and self.page>1 else 'disabled')
        self.next.configure(state='normal' if ready and self.page<len(self.strip.order) else 'disabled')
        for button in (self.plus,self.minus,self.fit_page,self.fit_width):
            button.configure(state='normal' if ready else 'disabled')
        if self.at_limit():
            self.plus.configure(state='disabled')

    def settings(self,visual_only=False):
        if not self.caps or self.caps['printer']!=self.name.get():
            raise fp.PrintError('请先选择打印机。')
        number=self.copies.get().strip()
        if visual_only:
            number='1'
        if not number.isdecimal() or len(number)>2 or not 1<=int(number)<=self.maximum:
            raise fp.PrintError(f'份数请填写 1 至 {self.maximum} 的整数。')
        result={'printer':self.name.get(),'copies':int(number)}
        for key,options in self.choices.items():
            if key=='color':
                if self.color.get() not in options:
                    raise fp.PrintError('请重新选择颜色。')
                result[key]=self.color.get()
                continue
            idx=self.fields[key].current()
            if not 0<=idx<len(options):
                raise fp.PrintError('请重新确认打印设置。')
            result[key]=options[idx]
        if (result['mode']=='GDI' and result['duplex'] in fp.SIDES
                and result['duplex'] not in self.caps.get('duplex',[])
                and result['duplex'] in self.caps.get('gdiDuplex',[])):
            result['nativeDuplex']=True
        return result

    def changed(self,*_):
        self.profile_label.configure(text='打印偏好')
        self.valid_selection=True
        if not self.total:
            self.summary.set('页码留空时打印全部页面')
            return
        try:
            options=self.settings(visual_only=True) if self.caps else {}
            plan=fp.preview_plan(self.caps,options)
            self.preview_duplex=options.get('duplex','').startswith('TwoSided')
            pages=fp.page_numbers(self.range.get(),self.total,options.get('order')=='Reverse')
            self.strip.configure_job(plan,pages)
            self.update_page_note()
            if self.caps:
                settings=self.settings()
                copies=settings['copies']
                sheets=(len(pages)+1)//2 if self.preview_duplex else len(pages)
                side=fp.LABELS[options['duplex']] if self.preview_duplex else '单面'
                paper=fp.LABELS.get(options['paper'],options['paper'])
                estimate=f'预计 {sheets*copies} 张 · {paper} · {side}' if options['duplex'] else f'{paper} · 单双面跟随驱动'
                self.summary.set(f"{len(pages)} 页 × {copies} 份 · {estimate} · {fp.LABELS[options['color']]}")
            else:
                self.summary.set(f'已选 {len(pages)} 页')
        except fp.PrintError as err:
            self.valid_selection=False
            self.summary.set(str(err))
            self.page_note.set('请核对页码或份数')
        self.update_print_button()

    def save(self):
        try:
            settings=self.settings()
            fp.save_preferences(settings)
        except (OSError,fp.PrintError) as e:
            self.status(str(e) if isinstance(e,fp.PrintError) else '无法保存偏好，请检查本机用户目录权限。',AMBER)
            return False
        self.prefs=settings
        self.profile_label.configure(text='偏好已保存')
        self.status('设置已保存，下次打开自动载入。',GREEN)
        return True

    def choose_file(self):
        if self.copy_job:
            return
        if 'file' in self.pending or 'job' in self.pending or 'verify' in self.pending:
            return
        path=filedialog.askopenfilename(parent=self.win,title='选择打印文件',
            filetypes=[('支持的文件',' '.join('*'+ext for ext in sorted(fp.SUPPORTED))),
                       ('PDF','*.pdf'),('图片','*.png *.jpg *.jpeg *.bmp'),
                       ('Word','*.docx *.doc'),('Excel','*.xlsx *.xls'),('PowerPoint','*.pptx *.ppt')])
        if path:
            self.load_file(path)

    def release(self):
        if self.redraw_id:
            self.win.after_cancel(self.redraw_id)
            self.redraw_id=None
        self.strip.clear(self.folder)
        self.folder=None
        self.source=None
        self.page_size=None
        self.page_note.set('')
        self.zoom=1.0
        self.page=self.total=0

    def load_file(self,path):
        if 'file' in self.pending or 'job' in self.pending or 'verify' in self.pending:
            return
        self.release()
        self.range.set('')
        self.filename.set(Path(path).name)
        self.index.set('— / —')
        self.draw()
        try:
            self.folder=tempfile.TemporaryDirectory(prefix='LabPrint_',ignore_cleanup_errors=True)
        except OSError:
            self.filename.set('尚未选择文件')
            self.status('无法创建预览临时目录，请检查可用空间。',AMBER)
            self.controls()
            return
        directory=self.folder.name
        bounds=self.bounds()
        plan=fp.preview_plan(self.caps,self.settings(visual_only=True)) if self.caps else None
        def prepared(result):
            source,first=result
            self.source=source
            self.show_page(first,1)
            self.schedule_preview()
            self.changed()
            self.status('滚轮翻页，Ctrl + 滚轮缩放。纸张边距和颜色以实际出纸为准。')
        note='正在转换 Office 文档，请稍候…' if Path(path).suffix.lower() in fp.OFFICE else '正在读取文件，请稍候…'
        results=self.results
        def preview_ready():
            results.put(('stage','正在生成首页预览，请稍候…',None))
        self.start('file',lambda:fp.prepare(path,directory,bounds,on_preview=preview_ready,plan=plan),prepared,note)

    def show_page(self,result,n):
        self.total=result['count']
        self.strip.open(result,self.source)
        if n!=1:
            self.strip.jump(n)

    def flip(self,direction):
        if 'job' not in self.pending and self.source:
            self.strip.jump(self.page+direction)

    def print_file(self):
        if self.pending or not self.source:
            return
        try:
            settings=self.settings()
            pages=fp.page_numbers(self.range.get(),self.total,settings['order']=='Reverse')
        except fp.PrintError as err:
            self.status(str(err),AMBER)
            return
        if settings['copies']>1:
            if not messagebox.askyesno('确认打印份数',
                    f"即将打印 {settings['copies']} 份，每份 {len(pages)} 页。\n打印机：{settings['printer']}\n\n继续打印吗？",
                    parent=self.win):
                return
        path=self.source
        def success(result):
            remembered=self.copy_job or self.save()
            text='已提交到 Windows 打印队列。' if remembered else '已提交到 Windows 打印队列，偏好保存失败。'
            self.status(text,GREEN if remembered else AMBER)
            kind='复印' if self.copy_job else '打印'
            detail=f"{len(pages)} 页 × {settings['copies']} 份 · {fp.LABELS[settings['color']]}"
            if not preferences.record(kind,self.filename.get(),detail):
                self.status('打印已提交，未能写入本地记录。',AMBER)
            job_id=result.get('jobId')
            label=f" #{job_id}" if job_id else ''
            self.app.write_log(f"{settings['mode']} 已提交打印任务{label}，每份 {len(pages)} 页，共 {settings['copies']} 份。")
        self.start('job',lambda:fp.submit(path,settings,pages),success,'正在生成并提交打印任务，请勿重复打印…')

    def close(self):
        if self.duplex_dialog is not None:
            self.duplex_dialog.lift()
            return
        if 'verify' in self.pending:
            self.status('正在验证驱动设置，请稍候。',AMBER)
            return
        if self.app.device_window is not None:
            self.app.device_window.win.lift()
            return
        if 'job' in self.pending or 'file' in self.pending:
            self.status('正在处理文件或提交打印，请等待操作完成。',AMBER)
            return
        self.closed=True
        self.win.after_cancel(self.timer)
        self.release()
        self.strip.close()
        self.app.print_window=None
        self.win.destroy()
        if self.copy_job:
            self.copy_temp.cleanup()
            if self.copy_parent.winfo_exists():
                self.copy_parent.lift()
                self.copy_parent.grab_set()
