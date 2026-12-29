# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Scan documents from the desktop. Hardware acquisition is only started by the Scan button."""
import io
import os
from pathlib import Path
import queue
import threading
import tempfile
import preferences
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk
import file_print as fp
import local_help
import scan_pdf as pdf
from ui_art import BLUE, BG, GREEN, CARD, MUTED, AMBER, LINE, INK, PaperGuide, svg


def run_task(work,results):
    try:
        results.put((work(),None))
    except pdf.Cancelled:
        results.put((None,'已取消，未保存新文件。'))
    except (fp.PrintError,pdf.ScanError) as exc:
        results.put((None,str(exc)))
    except OSError:
        results.put((None,'无法读写文件，请检查保存目录、磁盘空间和扫描图像。'))
    except Exception:
        results.put((None,'处理扫描文件失败，请核对扫描仪和文件设置。'))


def illustration(root,scale):
    return svg(root,170,166,"""
        <circle cx="85" cy="84" r="78" fill="#E4ECFF"/>
        <rect x="43" y="20" width="90" height="129" rx="8" fill="#CFDCF5"/>
        <rect x="40" y="16" width="90" height="128" rx="8" fill="white" stroke="#C3D1F0"/>
        <path d="M57 37h37" stroke="#547AEC" stroke-width="7" stroke-linecap="round"/>
        <path d="M57 53h56M57 63h49M57 73h54M57 121h53" stroke="#C7D5F2" stroke-width="4" stroke-linecap="round"/>
        <path d="M58 110v-9M72 110V86M86 110V95M100 110V83" stroke="#9AB4F3" stroke-width="8"/>
        <path d="M24 55V35q0-5 5-5h17M124 30h17q5 0 5 5v20M146 109v18q0 5-5 5h-17M46 132H29q-5 0-5-5v-18"
              stroke="#3C60DB" stroke-width="3.5" fill="none" stroke-linecap="round"/>
        <path d="M21 81h128" stroke="#1BC5AB" stroke-width="10" opacity=".13" stroke-linecap="round"/>
        <path d="M17 81h136" stroke="#0AB299" stroke-width="2.5" stroke-linecap="round"/>""",scale)


class ScanWindow:
    def __init__(self,app,offline=False,purpose='scan'):
        self.app,self.p=app,app.px
        self.purpose=purpose
        self.title={'scan':'文件扫描','copy':'文件复印','card':'证件扫描'}[purpose]
        self.blank_pages=[]
        p=self.p
        self.win=w=tk.Toplevel(app.root)
        w.withdraw()
        w.title(self.title+' · '+app.version)
        w.transient(app.root)
        w.configure(bg=BG)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',lambda _:self.close())
        w.bind('<F1>',lambda _:local_help.show(w))
        self.prefs={} if offline else pdf.read_settings()
        self.folder=tk.StringVar(w,value=self.prefs.get('folder') or str(Path.home()/'扫描文件'))
        self.filename=tk.StringVar(w,value=pdf.new_name())
        self.multi=tk.BooleanVar(w,value=False)
        self.review=tk.BooleanVar(w,value=False)
        self.compress=tk.BooleanVar(w,value=False)
        self.both=tk.BooleanVar(w,value=False)
        self.devices=[]
        self.sources=[]
        self.values={}
        self.fields={}
        self.batch=None
        self.saved=None
        self.previews=[]
        self.guide_requested=False
        self.page=0
        self.photo=None
        self.results=queue.Queue()
        self.pending=''
        self.timer=None
        self.closed=False
        self.continuing=False
        self.compact=app.available_height<p(608)
        self.build()
        self.controls()
        w.update_idletasks()
        width=min(p(940),app.root.winfo_screenwidth()-p(36))
        height=min(app.available_height,max(w.winfo_reqheight()+p(10),p(523 if self.compact else 624)))
        x=app.root.winfo_rootx()+(app.root.winfo_width()-width)//2
        y=app.root.winfo_rooty()+(app.root.winfo_height()-height)//2
        w.geometry(f'{width}x{height}+{x}+{max(p(32),y)}')
        w.minsize(min(width,p(765)),min(height,w.winfo_reqheight()))
        if not offline:
            w.deiconify()
            w.grab_set()
            self.reload()

    def build(self):
        p,app,w=self.p,self.app,self.win
        small=self.compact
        gap=p(9 if small else 15)
        head=ttk.Frame(w,padding=(p(18),p(8 if small else 12)))
        head.pack(fill='x')
        ttk.Label(head,text=self.title,image=app.picture('scanner',24,BLUE,gap=10),
                  compound='left',style='Title.TLabel').pack(side='left')
        tk.Frame(head,width=1,height=p(22),bg=LINE).pack(side='left',padx=p(17))
        ttk.Label(head,text='扫描仪',style='CardSub.TLabel').pack(side='left')
        app.button(head,'使用帮助',lambda:local_help.show(w),'Link.TButton','help').pack(side='right')
        self.refresh=app.button(head,'刷新',self.reload,'Small.TButton','refresh')
        self.refresh.pack(side='right',padx=(0,p(8)))
        self.device=ttk.Combobox(head,state='readonly',font=(app.font_family,10),width=12)
        self.device.pack(side='left',fill='x',expand=True,padx=p(10))
        self.device.bind('<<ComboboxSelected>>',lambda _:self.detect())
        self.device.bind('<MouseWheel>',lambda _:'break')
        tk.Frame(w,bg=LINE,height=1).pack(fill='x')

        bottom=ttk.Frame(w,padding=(p(17),p(8 if small else 12)))
        bottom.pack(side='bottom',fill='x')
        self.main=app.button(bottom,'开始扫描',self.start_scan,'Primary.TButton','scanner',CARD)
        self.main.pack(side='right')
        self.more=app.button(bottom,'继续扫描',self.start_scan)
        self.cancel_btn=app.button(bottom,'取消扫描',self.cancel)
        self.open_pdf=app.button(bottom,'打开 PDF',lambda:self.open_saved(False),'Small.TButton')
        self.open_dir=app.button(bottom,'打开文件夹',lambda:self.open_saved(True),'Link.TButton','folder')
        self.notice=ttk.Label(bottom,text='选择扫描仪后开始扫描。',foreground=MUTED,wraplength=p(355))
        self.notice.pack(side='left',fill='x',expand=True)
        rail=tk.Frame(w,bg=LINE,height=p(3))
        rail.pack(side='bottom',fill='x')
        self.progress=ttk.Progressbar(rail,mode='indeterminate')

        body=ttk.Frame(w,style='Page.TFrame',padding=(gap,gap))
        body.pack(fill='both',expand=True)
        body.columnconfigure(0,weight=1)
        body.rowconfigure(0,weight=1)
        left=app.panel(body,16,10 if small else 16)
        left.grid(row=0,column=0,sticky='nsew')
        left.columnconfigure(0,weight=1)
        left.rowconfigure(1,weight=1)
        title=ttk.Frame(left)
        title.grid(row=0,column=0,sticky='ew')
        self.preview_title=ttk.Label(title,text='扫描预览',style='Section.TLabel')
        self.preview_title.pack(side='left')
        self.count=ttk.Label(title,style='Badge.TLabel',text='等待扫描')
        self.count.pack(side='right')
        self.guide_btn=app.button(title,'放纸示意',self.toggle_guide,'Link.TButton')
        self.canvas=canvas=tk.Canvas(left,width=1,height=1,highlightthickness=0,bg='#EFF4FC')
        canvas.grid(row=1,column=0,sticky='nsew',pady=(gap,p(7)))
        self.art=illustration(w,app.scale*(.78 if small else 1))
        self.guide=PaperGuide(canvas,app.font_family,app.scale)
        canvas.bind('<Configure>',self.draw)
        canvas.bind('<MouseWheel>',lambda e:self.turn(-1 if e.delta>0 else 1))
        nav=ttk.Frame(left)
        nav.grid(row=2,column=0,sticky='ew')
        self.prev=app.button(nav,'上一页',lambda:self.turn(-1),'Link.TButton')
        self.prev.pack(side='left')
        self.next=app.button(nav,'下一页',lambda:self.turn(1),'Link.TButton')
        self.next.pack(side='right')
        self.index=ttk.Label(nav,anchor='center',text='— / —',style='CardSub.TLabel')
        self.index.pack(expand=True,fill='both')
        self.toolbar=ttk.Frame(left)
        self.toolbar.grid(row=3,column=0,sticky='ew',pady=(p(5),0))
        for text,op in [('转 90°',90),('转 180°',180),('前移','left'),('后移','right')]:
            app.button(self.toolbar,text,lambda op=op:self.edit(op),'Link.TButton').pack(side='left')
        self.tools=app.button(self.toolbar,'更多 ▾',self.more_tools,'Small.TButton')
        self.tools.pack(side='right')
        self.toolbar.grid_remove()

        right=app.panel(body,18,10 if small else 17)
        right.grid(row=0,column=1,padx=(gap,0),sticky='ns')
        right.columnconfigure(0,minsize=p(329))
        right.rowconfigure(3,weight=1)
        ttk.Label(right,text='扫描设置',style='Section.TLabel').grid(row=0,column=0,sticky='w')
        self.review_box=ttk.Checkbutton(right,text='扫描后整理',variable=self.review)
        if self.purpose!='card':
            self.review_box.grid(row=0,column=0,sticky='e')
        form=ttk.Frame(right)
        form.grid(row=1,column=0,sticky='ew')
        for i in (0,1):
            form.columnconfigure(i,weight=1,uniform='options')
        style=ttk.Style(w)
        if small:
            for base in ('TCombobox','TEntry'):
                style.configure('ScanSmall.'+base,padding=(p(6),p(3)))
        for i,(key,label) in enumerate((('source','原稿来源'),('color','颜色'),('paper','原稿尺寸'),('dpi','分辨率'))):
            r,c=2*(i//2),i%2
            pad=(0,p(6)) if c==0 else (p(6),0)
            ttk.Label(form,text=label,style='CardSub.TLabel').grid(row=r,column=c,sticky='w',padx=pad,
                       pady=(p(6 if small else 13),p(3)))
            box=ttk.Combobox(form,state='readonly',width=9,font=(app.font_family,10),
                             style='ScanSmall.TCombobox' if small else 'TCombobox')
            box.grid(row=r+1,column=c,sticky='ew',padx=pad)
            box.bind('<MouseWheel>',lambda _:'break')
            self.fields[key]=box
        self.fields['source'].bind('<<ComboboxSelected>>',lambda _:self.set_source())
        self.extra=ttk.Checkbutton(right,text='连续扫描多页，合成一个 PDF',variable=self.multi)
        self.extra.grid(row=2,column=0,sticky='w',pady=(gap,p(5)))
        self.tip=ttk.Label(right,text='原稿正面朝下，贴齐玻璃板上的定位标记。',style='CardSub.TLabel',wraplength=p(329))
        self.tip.grid(row=3,column=0,sticky='nw')
        tk.Frame(right,bg=LINE,height=1).grid(row=4,column=0,sticky='ew',pady=p(9 if small else 15))
        save=ttk.Frame(right)
        save.grid(row=5,column=0,sticky='ew')
        ttk.Label(save,text='保存为 PDF',style='Section.TLabel').pack(side='left')
        self.browse=app.button(save,'选择文件夹',self.pick_folder,'Link.TButton','folder')
        self.browse.pack(side='right')
        self.path=ttk.Entry(right,textvariable=self.folder,width=12,font=(app.font_family,9),
                            style='ScanSmall.TEntry' if small else 'TEntry')
        self.path.grid(row=6,column=0,sticky='ew',pady=(p(5),gap))
        ttk.Label(right,text='文件名',style='CardSub.TLabel').grid(row=7,column=0,sticky='w')
        fileline=ttk.Frame(right)
        fileline.grid(row=8,column=0,sticky='ew',pady=(p(4),0))
        ttk.Label(fileline,text='.pdf',foreground=MUTED).pack(side='right',padx=(p(8),0))
        self.name=ttk.Entry(fileline,textvariable=self.filename,width=10,font=(app.font_family,10),
                            style='ScanSmall.TEntry' if small else 'TEntry')
        self.name.pack(fill='x',expand=True)
        if self.purpose!='scan':
            for r in range(5,9):
                for widget in right.grid_slaves(row=r):
                    widget.grid_remove()
            card=self.purpose=='card'
            ttk.Label(right,text='正反面同页' if card else '扫描后复印',style='Section.TLabel').grid(row=5,column=0,sticky='w')
            description=('① 正面朝下，证件横放在玻璃板左上角。\n② 扫描后翻面，放回原位再扫一次。\n③ 框选两面，保存 PDF 或确认复印。' if card else
                         '扫描后将自动打开打印预览。\n勾选「扫描后整理」可在复印前编辑页面。\n点击「确认复印」才会出纸。')
            ttk.Label(right,text=description,style='CardSub.TLabel',wraplength=p(329)).grid(
                row=6,column=0,sticky='w',pady=(p(9),p(16)))
        else:
            self.compact_box=ttk.Checkbutton(save,text='压缩',variable=self.compress)
            self.compact_box.pack(side='left',padx=p(10))
        self.draw()

    def status(self,text,color=MUTED):
        self.notice.configure(text=text,foreground=color)

    def controls(self):
        busy=bool(self.pending)
        held=self.batch is not None and bool(self.batch.pages)
        active=bool(self.sources) and not (held or busy)
        self.refresh.configure(state='disabled' if busy or held else 'normal')
        self.review_box.configure(state='normal' if active else 'disabled')
        if self.purpose=='scan':
            self.compact_box.configure(state='disabled' if busy else 'normal')
        self.device.configure(state='disabled' if busy or held or not self.devices else 'readonly')
        for box in self.fields.values():
            box.configure(state='readonly' if active else 'disabled')
        self.extra.configure(state='normal' if active and (self.value('source')=='Flatbed' or
                             self.current_source().get('duplex')) else 'disabled')
        if self.purpose=='card':
            self.extra.grid_remove()
        for item in (self.name,self.path,self.browse):
            item.configure(state='disabled' if busy else 'normal')
        for item in (self.more,self.cancel_btn,self.open_pdf,self.open_dir):
            item.pack_forget()
        def add(button):
            button.pack(before=self.notice,side='right',padx=(0,self.p(8)))
        self.main.configure(text='保存 PDF' if held else '开始扫描',
            command=self.save if held else self.start_scan,state='normal' if not busy and (active or held) else 'disabled')
        if self.purpose=='card':
            self.extra.configure(state='disabled')
            if held and len(self.batch.pages)==2:
                self.main.configure(text='证件排版',command=self.card_layout)
            else:
                self.main.configure(text='扫描反面' if held else '扫描正面',command=self.start_scan)
        elif self.purpose=='copy' and held:
            self.main.configure(text='复印预览',command=self.make_copy)
        if self.pending=='scan':
            self.cancel_btn.configure(text='取消扫描',state='normal')
            add(self.cancel_btn)
        elif held and not busy:
            if self.purpose!='card':
                add(self.more)
            self.cancel_btn.configure(text='放弃',state='normal')
            add(self.cancel_btn)
        elif self.saved and not busy:
            add(self.open_pdf)
            add(self.open_dir)
        self.navigate()

    def guide_source(self):
        if self.sources and (not self.previews or self.guide_requested):
            return self.value('source')
        return None

    def toggle_guide(self):
        if not self.previews or not self.sources:
            return
        self.guide_requested=not self.guide_requested
        self.navigate()
        self.draw()

    def navigate(self):
        n=len(self.previews)
        source=self.guide_source()
        if n and self.batch and not source and not self.pending and self.purpose!='card':
            self.toolbar.grid()
        else:
            self.toolbar.grid_remove()
        self.preview_title.configure(text='放纸示意' if source else '扫描预览')
        if n and self.sources:
            self.guide_btn.configure(text='返回预览' if source else '放纸示意')
            if not self.guide_btn.winfo_manager():
                self.guide_btn.pack(side='right',padx=(0,self.p(6)))
        else:
            self.guide_btn.pack_forget()
        if source or not n:
            self.prev.pack_forget()
            self.next.pack_forget()
            self.index.configure(text=(f'已保留 {n} 页预览' if n else '扫描后可在这里查看原稿'))
        else:
            if not self.prev.winfo_manager():
                self.prev.pack(side='left',before=self.index)
                self.next.pack(side='right',before=self.index)
            self.index.configure(text=f'{self.page+1} / {n}'+(' · 疑似空白' if self.page in self.blank_pages else ''))
            self.prev.configure(state='normal' if self.page>0 else 'disabled')
            self.next.configure(state='normal' if self.page<n-1 else 'disabled')
        label='扫描中' if self.pending=='scan' else '正在保存' if self.pending=='save' else (
            ('已保存' if self.saved else '待保存')+f' · {n} 页' if n else pdf.LABELS.get(source,'等待扫描'))
        self.count.configure(text=label)
        if n and self.batch and not self.pending and self.purpose!='scan':
            self.count.configure(text=f'已扫描 · {n} 页')

    def draw(self,_=None):
        c,p=self.canvas,self.p
        w,h=c.winfo_width(),c.winfo_height()
        c.delete('all')
        source=self.guide_source()
        if source:
            self.guide.draw(source,w,h)
        elif not self.previews:
            c.create_image(w//2,h//2-p(22),image=self.art)
            c.create_text(w//2,h//2+self.art.height()//2,text='选择扫描仪后查看放纸方向',
                          fill=MUTED,font=(self.app.font_family,10))
        elif w>p(35) and h>p(35):
            with Image.open(io.BytesIO(self.previews[self.page])) as img:
                img.thumbnail((w-p(28),h-p(28)),Image.Resampling.LANCZOS)
                self.photo=ImageTk.PhotoImage(img,master=self.win)
                c.create_rectangle((w-img.width)//2-1,(h-img.height)//2-1,(w+img.width)//2+1,
                                   (h+img.height)//2+1,outline='#D2DBEC',fill=CARD)
                c.create_image(w//2,h//2,image=self.photo)

    def turn(self,step):
        if not self.guide_source() and 0<=self.page+step<len(self.previews):
            self.page+=step
            self.navigate()
            self.draw()
        return 'break'

    def start(self,kind,work,done,label):
        if self.pending:
            return
        self.pending=kind
        self.done=done
        self.controls()
        self.status(label)
        self.progress.place(x=0,y=0,relwidth=1,relheight=1)
        self.progress.start(14)
        try:
            threading.Thread(target=run_task,args=(work,self.results),daemon=True).start()
        except RuntimeError:
            self.results.put((None,'无法启动后台任务，请稍后重试。'))
        self.timer=self.win.after(100,self.poll)

    def poll(self):
        self.timer=None
        try:
            result,error=self.results.get_nowait()
        except queue.Empty:
            if self.pending=='scan' and self.batch and not self.batch.stop.is_set():
                n=self.batch.count_in_progress()
                if n:
                    self.status(f'正在扫描，已接收 {n} 页…')
            self.timer=self.win.after(240,self.poll)
            return
        kind,self.pending=self.pending,''
        self.progress.stop()
        self.progress.place_forget()
        if error:
            if kind=='scan' and self.batch:
                if not self.batch.pages:
                    self.clear_batch()
                else:
                    error=error+' 之前的扫描页已保留。'
            if kind=='save':
                error='未能保存 PDF，已保留扫描页。请选择其他目录后重试。'
            self.status(error,AMBER)
        else:
            self.done(result)
        self.controls()

    def reset_sources(self):
        self.sources=[]
        self.guide_requested=False
        for box in self.fields.values():
            box.set('')
        self.tip.configure(text='请选择扫描仪和原稿来源。')
        self.draw()

    def reload(self):
        if self.pending or self.batch:
            return
        self.reset_sources()
        self.devices=[]
        self.device.set('')
        self.start('devices',lambda:fp.run_worker('scanners')['devices'],self.set_devices,'正在查找 Windows 扫描仪…')

    def set_devices(self,devices):
        self.devices=devices
        names=[d['name'] for d in devices]
        self.device.configure(values=[n if names.count(n)==1 else f'{n}  ({i+1})' for i,n in enumerate(names)])
        i=pdf.scanner_index(devices,self.prefs.get('device'))
        if i<0:
            self.status('请选择扫描仪。' if names else '未找到扫描仪。请在 Windows 添加扫描设备或安装 HP 扫描驱动，再刷新。',AMBER)
            return
        self.device.current(i)
        self.detect()

    def detect(self):
        i=self.device.current()
        if i<0 or self.pending:
            return
        scanner=self.devices[i]['id']
        self.reset_sources()
        self.start('options',lambda:fp.run_worker('scanOptions',scannerId=scanner)['sources'],
                   self.set_options,'正在读取扫描仪支持的选项…')

    def value(self,key):
        i=self.fields[key].current()
        return self.values[key][i] if 0<=i<len(self.values.get(key,[])) else None

    def fill(self,key,values,wanted):
        self.values[key]=values
        box=self.fields[key]
        box.configure(values=[f'{v} dpi' if key=='dpi' else pdf.LABELS.get(v,v) for v in values])
        box.current(values.index(wanted) if wanted in values else 0)

    def set_options(self,options):
        if self.purpose=='card':
            options=[s for s in options if s['source']=='Flatbed']
            if not options:
                self.status('证件扫描需要玻璃板，请更换扫描仪或在工具箱中选择图片。',AMBER)
                return
        self.sources=options
        saved=self.prefs if self.prefs.get('device')==self.devices[self.device.current()]['name'] else {}
        self.fill('source',[s['source'] for s in options],saved.get('source','Flatbed'))
        self.multi.set(False)
        self.both.set(saved.get('both',False))
        self.set_source(saved)
        self.status('扫描仪已就绪，请放好原稿。',GREEN)

    def current_source(self):
        return next((s for s in self.sources if s['source']==self.value('source')),{})

    def set_source(self,saved=None):
        s=self.current_source()
        if not s:
            return
        for key,candidates,initial in [('color','colors','Color'),('paper','sizes','A4'),('dpi','dpi',300)]:
            wanted=saved.get(key) if saved is not None else self.value(key)
            self.fill(key,s[candidates],wanted if wanted in s[candidates] else initial)
        if s['source']=='Feeder':
            self.extra.configure(text='双面扫描' if s['duplex'] else '进纸器仅支持单面扫描',variable=self.both)
            if not s['duplex']:
                self.both.set(False)
            self.tip.configure(text='第一页正面朝上，标题端先进。多页自动合并。')
        else:
            self.extra.configure(text='连续扫描多页，合成一个 PDF',variable=self.multi)
            if self.purpose=='copy':
                self.extra.configure(text='连续扫描多页，合并复印')
            self.tip.configure(text='文字面朝下，贴齐玻璃板左上角的定位标记。')
        self.guide_requested=bool(self.previews)
        self.controls()
        self.draw()

    def pick_folder(self):
        folder=filedialog.askdirectory(parent=self.win,title='选择 PDF 保存文件夹',initialdir=self.folder.get())
        if folder:
            self.folder.set(folder)
            self.path.xview_moveto(1)

    def options(self):
        device=self.devices[self.device.current()]
        s=self.current_source()
        return dict(device=device['name'],scannerId=device['id'],folder=self.folder.get(),
                    both=bool(s['duplex'] and self.both.get()),**{k:self.value(k) for k in self.fields})

    def target(self):
        return pdf.target_path(self.folder.get(),self.filename.get())

    def clear_batch(self):
        if self.batch:
            self.batch.close()
            self.batch=None

    def start_scan(self):
        if self.pending or not self.sources:
            return
        try:
            dest=self.target() if self.purpose=='scan' else None
            if not self.batch:
                self.batch=pdf.Batch(self.options())
                self.continuing=self.review.get() or (self.value('source')=='Flatbed' and self.multi.get())
                self.blank_pages=[]
                self.saved=None
                self.previews=[]
                self.page=0
                self.draw()
        except (pdf.ScanError,OSError) as exc:
            self.status(str(exc) if isinstance(exc,pdf.ScanError) else '无法创建扫描暂存目录。',AMBER)
            return
        batch=self.batch
        batch.stop.clear()
        def work():
            if dest:
                pdf.check_destination(dest)
            batch.acquire()
        self.start('scan',work,self.scanned,'正在扫描，请勿移动原稿…')

    def scanned(self,_):
        self.previews=list(self.batch.previews)
        self.guide_requested=False
        self.page=len(self.previews)-1 if self.continuing else 0
        self.blank_pages=[]
        self.draw()
        if self.purpose=='card':
            if len(self.previews)==2:
                self.card_layout()
            else:
                self.status('正面已扫描，请将证件翻面放回原位，点击「扫描反面」。',BLUE)
        elif self.continuing or self.batch.stop.is_set():
            self.status(f'已扫描 {len(self.previews)} 页，可继续扫描或整理页面。',BLUE)
        elif self.purpose=='copy':
            self.make_copy()
        else:
            self.save()

    def edit(self,action):
        if self.pending or not self.batch:
            return
        index,batch=self.page,self.batch
        if action=='delete' and not messagebox.askyesno('删除此页',f'删除第 {index+1} 页？可以通过「更多」撤销。',parent=self.win):
            return
        def done(page):
            self.page=page
            self.guide_requested=False
            self.blank_pages=[]
            self.previews=list(batch.previews)
            self.draw()
            self.status('已更新预览。可在「更多」中撤销编辑。',BLUE)
        self.start('edit',lambda:batch.edit(index,action),done,'正在处理扫描页…')

    def find_blanks(self):
        if self.pending or not self.batch:
            return
        def done(pages):
            self.blank_pages=pages
            if pages:
                self.page=next((p for p in pages if p>self.page),pages[0])
                self.guide_requested=False
                self.draw()
                self.status(f'共 {len(pages)} 页疑似空白，已定位一页。请核对后手动删除。',AMBER)
            else:
                self.status('未发现明显的空白页。',GREEN)
        self.start('edit',self.batch.blanks,done,'正在检查疑似空白页…')

    def more_tools(self):
        if self.pending or not self.batch:
            return
        previous=getattr(self,'edit_menu',None)
        if previous:
            previous.destroy()
        menu=self.edit_menu=tk.Menu(self.win,tearoff=False,font=(self.app.font_family,10))
        menu.add_command(label='撤销上一步',command=lambda:self.edit('undo'),
            state='normal' if self.batch.undo_stack else 'disabled')
        menu.add_command(label='增强本页对比度',command=lambda:self.edit('enhance'))
        menu.add_command(label='查找下一张疑似空白页',command=self.find_blanks)
        menu.add_command(label='删除本页',command=lambda:self.edit('delete'),
                         state='normal' if len(self.batch.pages)>1 else 'disabled')
        if self.purpose=='scan':
            menu.add_separator()
            menu.add_command(label='复印预览…',command=self.make_copy)
        menu.tk_popup(self.tools.winfo_rootx(),self.tools.winfo_rooty())

    def card_layout(self):
        from toolbox import Cards
        pages=self.batch.pages
        if len(pages)!=2:
            self.status('请使用玻璃板分两次扫描证件。',AMBER)
            return
        self.status('两面扫描完成，可调整选区或重新排版。',GREEN)
        Cards(self.app,self.win,[p[0] for p in pages],pages[0][1:])

    def make_copy(self):
        if self.pending or not self.batch:
            return
        batch=self.batch
        batch.stop.clear()
        def work():
            temp=tempfile.TemporaryDirectory(prefix='LabCopy_',ignore_cleanup_errors=True)
            try:
                return batch.save(Path(temp.name)/'复印原稿.pdf'),temp
            except Exception:
                temp.cleanup()
                raise
        def ready(result):
            self.status('已生成复印预览，原稿保留到放弃或关闭。',GREEN)
            self.app.preview_copy(self.win,*result)
        self.start('copy',work,ready,'正在准备复印预览…')

    def save(self):
        if self.pending or not self.batch or not self.batch.pages:
            return
        try:
            destination=self.target()
        except pdf.ScanError as exc:
            self.status(str(exc),AMBER)
            return
        batch=self.batch
        batch.stop.clear()
        compact=self.compress.get()
        self.start('save',lambda:batch.save(destination,compact),self.finished,'正在生成本地 PDF…')

    def finished(self,path):
        self.saved=path
        self.prefs=dict(self.batch.opts,folder=str(path.parent))
        self.clear_batch()
        self.filename.set(pdf.new_name())
        label=path.name if len(path.name)<=34 else path.name[:20]+'…'+path.name[-11:]
        self.status(f'已保存 {len(self.previews)} 页 · {label}',GREEN)
        if not preferences.record('扫描',path.name,f'{len(self.previews)} 页 · PDF'):
            self.status('扫描件已保存，未能写入本地记录。',AMBER)
        self.app.write_log(f'文件扫描完成，已在本地保存 {len(self.previews)} 页 PDF。')
        try:
            pdf.save_settings(self.prefs)
        except OSError:
            self.status('PDF 已保存，但未能记住扫描偏好。',AMBER)

    def cancel(self):
        if self.pending=='scan':
            self.batch.cancel()
            self.cancel_btn.configure(state='disabled')
            self.status('正在取消，请等待扫描仪停止…',AMBER)
        elif not self.pending and self.batch and messagebox.askyesno('放弃扫描页',
                f'将丢弃尚未保存的 {len(self.batch.pages)} 页，确认放弃吗？',parent=self.win):
            self.clear_batch()
            self.previews=[]
            self.page=0
            self.status('已放弃本次扫描。')
            self.draw()
            self.controls()

    def open_saved(self,folder):
        if self.saved:
            try:
                os.startfile(self.saved.parent if folder else self.saved)
            except OSError:
                self.status('打开失败，请检查文件位置和默认 PDF 阅读器。',AMBER)

    def close(self):
        if self.closed:
            return
        if self.pending in ('scan','save','edit','copy'):
            self.status('正在处理扫描文件，请等待完成或先取消扫描。',AMBER)
            return
        if self.batch and self.batch.pages:
            self.cancel()
            if self.batch:
                return
        self.closed=True
        if self.timer is not None:
            self.win.after_cancel(self.timer)
        self.clear_batch()
        self.app.scan_window=None
        self.win.destroy()
