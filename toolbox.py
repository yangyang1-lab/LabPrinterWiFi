# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Document tools, independent of WLAN operations and printer availability."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk
import documents
import preferences
from scan_pdf import ScanError
from ui_art import BG, CARD, INK, BLUE, MUTED, AMBER, GREEN, LINE


class Dialog:
    def __init__(self,app,parent,title,width,height):
        self.app,self.p=app,app.px
        self.parent=parent
        self.previous=parent.grab_current()
        self.busy=False
        self.win=w=tk.Toplevel(parent)
        w.withdraw()
        w.configure(bg=BG)
        w.title(title+' · '+app.version)
        w.transient(parent)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',lambda _:self.close())
        p=self.p
        width=min(p(width),w.winfo_screenwidth()-p(20))
        height=min(p(height),app.available_height)
        x=parent.winfo_rootx()+(parent.winfo_width()-width)//2
        y=parent.winfo_rooty()+(parent.winfo_height()-height)//2
        w.geometry(f'{width}x{height}+{max(0,x)}+{max(p(30),y)}')
        w.minsize(min(width,p(690)),min(height,p(458)))
        top=ttk.Frame(w,padding=(p(18),p(12)))
        top.pack(fill='x')
        ttk.Label(top,text=title,style='Title.TLabel').pack(side='left')
        self.subtitle=ttk.Label(top,style='CardSub.TLabel')
        self.subtitle.pack(side='left',padx=p(14))
        self.bottom=ttk.Frame(w,padding=(p(14),p(10)))
        self.bottom.pack(side='bottom',fill='x')
        self.status=ttk.Label(self.bottom,foreground=MUTED,wraplength=p(344))
        self.status.pack(side='left')
        self.body=app.panel(w,16,14)
        self.body.pack(fill='both',expand=True,padx=p(14),pady=p(12))

    def show(self):
        self.win.deiconify()
        self.win.grab_set()

    def close(self):
        if self.busy:
            return
        self.win.destroy()
        if self.previous and self.previous.winfo_exists():
            self.previous.grab_set()
            self.previous.lift()

    def run(self,work,done):
        if self.busy:
            return
        self.busy=True
        self._enabled=[]
        def freeze(parent):
            for child in parent.winfo_children():
                if isinstance(child,(ttk.Button,ttk.Checkbutton,ttk.Entry,ttk.Treeview)) and child.instate(['!disabled']):
                    child.state(['disabled'])
                    self._enabled.append(child)
                freeze(child)
        freeze(self.win)
        self.status.configure(text='正在生成文件，请稍候…',foreground=BLUE)
        self.win.configure(cursor='watch')
        results=queue.Queue()
        def worker():
            try:
                results.put((work(),None))
            except ScanError as exc:
                results.put((None,str(exc)))
            except Exception:
                results.put((None,'无法处理文件，请检查文件格式、保存权限和磁盘空间。'))
        def poll():
            try:
                value,error=results.get_nowait()
            except queue.Empty:
                self.win.after(80,poll)
                return
            self.busy=False
            for child in self._enabled:
                child.state(['!disabled'])
            self.win.configure(cursor='')
            if error:
                self.status.configure(text=error,foreground=AMBER)
            else:
                done(value)
        try:
            threading.Thread(target=worker,daemon=True).start()
        except RuntimeError:
            results.put((None,'后台任务未启动，请稍后重试。'))
        self.win.after(80,poll)

    def destination(self,filename):
        name=filedialog.asksaveasfilename(parent=self.win,title='另存为 PDF · 同名自动加序号',
            initialfile=filename,defaultextension='.pdf',filetypes=[('PDF 文件','*.pdf')],confirmoverwrite=False)
        return Path(name) if name else None


class Toolbox(Dialog):
    def __init__(self,app):
        super().__init__(app,app.root,'工具箱',764,524)
        p=self.p
        self.subtitle.configure(text='复印与文件处理')
        self.status.configure(text='在本机处理文件，原文件保持不变。')
        app.button(self.bottom,'关闭',self.close).pack(side='right')
        self.body.columnconfigure((0,1),weight=1,uniform='tile')
        self.body.rowconfigure((0,1),weight=1,uniform='tile')
        actions=[
            ('文件复印','copy','从扫描仪直接送到打印预览。\n确认后出纸，无需另存文件。',lambda:self.scan('copy')),
            ('证件排版','devices','扫描证件或导入正反面图片。\n将两面排到一张 A4 纸上。',self.card),
            ('PDF 工具','page','合并文档和图片，提取指定页。\n支持调整顺序、旋转和压缩。',lambda:PdfTools(app,self.win)),
            ('本地记录','clock','查看打印、复印和扫描记录。\n默认关闭，开启后可随时清除。',lambda:History(app,self.win))]
        for i,(title,glyph,detail,command) in enumerate(actions):
            tile=tk.Frame(self.body,bg='#F5F8FF',highlightbackground=LINE,highlightthickness=1,cursor='hand2')
            tile.grid(row=i//2,column=i%2,sticky='nsew',padx=p(6),pady=p(6))
            heading=tk.Label(tile,text=title,compound='left',fg=BLUE,bg=tile['bg'],
                font=(app.font_family,13,'bold'),image=app.picture(glyph,23,BLUE,gap=10))
            heading.pack(anchor='w',padx=p(17),pady=(p(15),p(6)))
            desc=tk.Label(tile,text=detail,fg=MUTED,bg=tile['bg'],font=(app.font_family,10),
                          justify='left',anchor='nw',wraplength=p(255))
            desc.pack(anchor='w',padx=p(17))
            def highlight(event,tile=tile):
                tile.configure(highlightbackground=BLUE if event.type==tk.EventType.Enter else LINE)
            tile.bind('<Enter>',highlight)
            tile.bind('<Leave>',highlight)
            tile.bind('<Return>',lambda e,f=command:f())
            tile.configure(takefocus=True,highlightcolor=BLUE)
            for widget in tile,heading,desc:
                widget.bind('<ButtonRelease-1>',lambda e,f=command:f())
        self.show()

    def scan(self,purpose):
        self.close()
        self.app.open_scan(purpose)

    def card(self):
        dialog=Dialog(self.app,self.win,'证件排版',540,266)
        dialog.subtitle.configure(text='正反面同页')
        ttk.Label(dialog.body,text='请选择证件来源',style='Section.TLabel').pack(anchor='w')
        ttk.Label(dialog.body,text='玻璃板扫描时，请将证件横放在左上角，正面朝下。',style='CardSub.TLabel').pack(
            anchor='w',pady=self.p(10))
        def scan():
            dialog.close()
            self.scan('card')
        def images():
            paths=[]
            for face in ('正','反'):
                file=filedialog.askopenfilename(parent=dialog.win,title=f'选择证件{face}面',
                    filetypes=[('图片','*.jpg *.jpeg *.png *.bmp')])
                if not file:
                    return
                paths.append(Path(file))
            dialog.close()
            Cards(self.app,self.win,paths)
        self.app.button(dialog.bottom,'玻璃板扫描',scan,'Primary.TButton').pack(side='right')
        self.app.button(dialog.bottom,'选择两张图片',images).pack(side='right',padx=self.p(8))
        dialog.show()


class History(Dialog):
    def __init__(self,app,parent):
        super().__init__(app,parent,'本地记录',790,536)
        self.subtitle.configure(text='保存在当前 Windows 用户目录')
        self.enabled, self.rows=preferences.history()
        self.flag=tk.BooleanVar(self.win,self.enabled)
        ttk.Checkbutton(self.body,text='在此电脑保留最近 50 条记录',command=self.toggle,
                        variable=self.flag).pack(anchor='w')
        ttk.Label(self.body,text='记录时间、操作、文件名和页数等摘要。关闭时清空记录，原文件不受影响。',
                  style='CardSub.TLabel').pack(anchor='w',pady=self.p(7))
        self.table=table(self,('时间','操作','文件名','摘要'),(124,66,260,204))
        app.button(self.bottom,'清空',lambda:self.remove(True)).pack(side='right')
        app.button(self.bottom,'删除选中',lambda:self.remove(False),'Link.TButton').pack(side='right',padx=self.p(10))
        self.render()
        self.show()

    def render(self):
        self.table.delete(*self.table.get_children())
        for i,row in enumerate(self.rows):
            self.table.insert('','end',iid=str(i),values=row)
        self.status.configure(text=f'已记录 {len(self.rows)} 条 · 仅表示已提交或保存。' if self.enabled else
                              '记录已关闭。',foreground=MUTED)

    def change(self,enabled,rows):
        try:
            preferences.set_history(enabled,rows)
        except OSError:
            self.status.configure(text='无法修改记录，请检查用户目录权限。',foreground=AMBER)
        else:
            self.enabled,self.rows=enabled,rows
            self.render()
        self.flag.set(self.enabled)

    def toggle(self):
        if self.rows and not self.flag.get() and not messagebox.askyesno('关闭并清空记录','要关闭记录并清空已有条目吗？',parent=self.win):
            self.flag.set(True)
            return
        self.change(self.flag.get(),[])

    def remove(self,all_rows):
        selected=self.table.selection()
        if not self.rows or (not selected and not all_rows):
            return
        if all_rows and not messagebox.askyesno('清空记录','要清空所有本地记录吗？',parent=self.win):
            return
        self.change(self.enabled,[] if all_rows else [r for i,r in enumerate(self.rows) if str(i) not in selected])


def table(dialog,labels,widths):
    area=ttk.Frame(dialog.body)
    area.pack(fill='both',expand=True)
    view=ttk.Treeview(area,columns=labels,show='headings',selectmode='browse',height=4)
    bar=ttk.Scrollbar(area,orient='vertical',command=view.yview)
    bar.pack(side='right',fill='y')
    view.configure(yscrollcommand=bar.set)
    view.pack(fill='both',expand=True)
    for key,width in zip(labels,widths):
        view.heading(key,text=key,anchor='w')
        view.column(key,width=dialog.p(width),minwidth=dialog.p(55),stretch=True)
    return view


class PdfTools(Dialog):
    def __init__(self,app,parent):
        super().__init__(app,parent,'PDF 工具',792,576)
        self.subtitle.configure(text='提取页面、按页拆分、合并文件与图片转 PDF')
        self.items=[]
        self.current=None
        self.result=None
        p=self.p
        actions=ttk.Frame(self.body)
        actions.pack(fill='x',pady=(0,p(10)))
        for label,command in [('添加文件',self.add),('上移',lambda:self.move(-1)),('下移',lambda:self.move(1)),
                              ('移除',lambda:self.move(0))]:
            app.button(actions,label,command,'Small.TButton').pack(side='left',padx=(0,p(6)))
        self.compression=tk.BooleanVar(self.win)
        ttk.Checkbutton(actions,text='压缩内容流并去重',variable=self.compression).pack(side='right')
        note=ttk.Label(self.body,text='导出会合并整个列表，拆分只处理选中的 PDF。表单、书签和签名可能丢失。',
                       style='CardSub.TLabel')
        note.pack(side='bottom',anchor='w',pady=(p(8),0))
        options=ttk.Frame(self.body)
        options.pack(side='bottom',fill='x',pady=(p(10),0))
        ttk.Label(options,text='选中项页码').pack(side='left')
        self.pages=tk.StringVar(self.win)
        self.angle=tk.StringVar(self.win,value='0°')
        self.entry=ttk.Entry(options,width=13,textvariable=self.pages)
        self.entry.pack(side='left',padx=p(8),expand=True,fill='x')
        ttk.Label(options,text='留空全部，例 3,1-2',style='CardSub.TLabel').pack(side='left')
        ttk.Label(options,text='顺时针').pack(side='left',padx=(p(18),p(6)))
        self.rotation=ttk.Combobox(options,width=7,textvariable=self.angle,values=('0°','90°','180°','270°'),state='readonly')
        self.rotation.pack(side='right')
        self.rotation.bind('<MouseWheel>',lambda _:'break')
        self.table=table(self,('文件名','提取页码','旋转'),(375,175,88))
        self.table.bind('<<TreeviewSelect>>',self.select)
        self.pages.trace_add('write',self.change)
        self.angle.trace_add('write',self.change)
        self.status.configure(text='按列表从上到下合并。')
        self.go=app.button(self.bottom,'导出 PDF',self.save,'Primary.TButton')
        self.go.pack(side='right')
        self.split_btn=app.button(self.bottom,'按页拆分',self.split)
        self.split_btn.pack(side='right',padx=(p(6),p(9)))
        self.open_btn=app.button(self.bottom,'打开文件夹',self.open_folder,'Link.TButton')
        self.open_btn.pack(side='right',padx=p(6))
        self.render()
        self.show()

    def values(self,i):
        path,expr,angle=self.items[i]
        return path.name,expr or '全部',str(angle)+'°'

    def render(self,i=0):
        self.current=None
        self.table.delete(*self.table.get_children())
        for n in range(len(self.items)):
            self.table.insert('','end',iid=str(n),values=self.values(n))
        if self.items:
            self.table.selection_set(str(i))
            self.table.see(str(i))
        self.select()
        self.go.configure(state='normal' if self.items else 'disabled')
        self.open_btn.configure(state='normal' if self.result else 'disabled')

    def select(self,_=None):
        selected=self.table.selection()
        i=int(selected[0]) if selected else None
        self.current=None
        _,expr,angle=self.items[i] if i is not None else ('','',0)
        self.pages.set(expr)
        self.angle.set(str(angle)+'°')
        self.entry.configure(state='normal' if i is not None else 'disabled')
        self.rotation.configure(state='readonly' if i is not None else 'disabled')
        self.current=i
        self.split_btn.configure(state='normal' if i is not None and self.items[i][0].suffix.lower()=='.pdf'
                                 else 'disabled')

    def change(self,*_):
        if self.current is not None:
            i=self.current
            self.items[i]=(self.items[i][0],self.pages.get().strip(),int(self.angle.get()[:-1]))
            self.table.item(str(i),values=self.values(i))

    def add(self):
        if self.busy:
            return
        files=filedialog.askopenfilenames(parent=self.win,title='添加文件',
                filetypes=[('PDF 或图片','*.pdf *.png *.jpg *.jpeg *.bmp')])
        if files:
            i=len(self.items)
            self.items.extend((Path(f),'',0) for f in files)
            self.render(i)

    def move(self,step):
        i=self.current
        if self.busy or i is None:
            return
        if not step:
            self.items.pop(i)
            self.render(max(0,min(i,len(self.items)-1)))
        elif 0<=i+step<len(self.items):
            self.items.insert(i+step,self.items.pop(i))
            self.render(i+step)

    def save(self):
        if self.busy or not self.items:
            return
        target=self.destination('整理文档.pdf')
        if target:
            items,compact=self.items.copy(),self.compression.get()
            self.run(lambda:documents.assemble(items,target,compact),self.done)

    def split(self):
        if self.busy or self.current is None:
            return
        item=self.items[self.current]
        dest=filedialog.askdirectory(parent=self.win,title='选择保存位置 · 将新建拆分文件夹')
        if dest:
            self.run(lambda:documents.split_pages(item,dest),self.done)

    def done(self,result):
        self.result,count=result
        self.open_btn.configure(state='normal')
        self.status.configure(text=f'已保存 {count} 页 · {self.result.name[:38]}',foreground=GREEN)

    def open_folder(self):
        try:
            os.startfile(self.result if self.result.is_dir() else self.result.parent)
        except OSError:
            self.status.configure(text='无法打开保存目录。',foreground=AMBER)


class Cards(Dialog):
    """Two independent crops in normalized coordinates on the oriented originals."""
    def __init__(self,app,parent,paths,paper=None):
        super().__init__(app,parent,'证件排版',830,615)
        self.subtitle.configure(text='在左侧拖框选取证件，右侧预览 A4 排版')
        self.paths=paths
        self.angles=[0,0]
        self.rects=[(0,0,1,1)]*2
        if paper:
            self.rects=[(0,0,min(1,85.6/(25.4*paper[0])),min(1,54/(25.4*paper[1])))]*2
        self.index=0
        self.drag=None
        self.thumbs=[]
        try:
            for path in paths:
                with Image.open(path) as original:
                    image=documents.oriented(original)
                    image.thumbnail((1500,1500),Image.Resampling.LANCZOS)
                    self.thumbs.append(image)
        except Exception:
            self.close()
            messagebox.showwarning('证件排版','无法打开图片，请重新选择。',parent=parent)
            return
        p=self.p
        bar=ttk.Frame(self.body)
        bar.pack(fill='x',pady=(0,p(9)))
        self.faces=[]
        for i,label in enumerate(('正面','反面')):
            button=app.button(bar,label,lambda i=i:self.show_face(i),'Small.TButton')
            button.pack(side='left',padx=(0,p(7)))
            self.faces.append(button)
        app.button(bar,'旋转 90°',self.rotate,'Link.TButton').pack(side='left')
        app.button(bar,'选取整图',self.reset,'Link.TButton').pack(side='left',padx=p(6))
        ttk.Label(bar,text='正反面同页  ·  等比缩放',style='CardSub.TLabel').pack(side='right')
        area=ttk.Frame(self.body)
        area.pack(fill='both',expand=True)
        area.columnconfigure(0,weight=3,uniform='view')
        area.columnconfigure(1,weight=2,uniform='view')
        area.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(area,width=1,height=1,bg='#E9EFF7',highlightthickness=0,cursor='crosshair')
        self.canvas.grid(row=0,column=0,sticky='nsew',padx=(0,p(10)))
        self.sheet=tk.Canvas(area,width=1,height=1,bg='#E9EFF7',highlightthickness=0)
        self.sheet.grid(row=0,column=1,sticky='nsew')
        self.canvas.bind('<Configure>',self.draw)
        self.sheet.bind('<Configure>',self.draw)
        self.canvas.bind('<Button-1>',self.begin)
        self.canvas.bind('<B1-Motion>',self.motion)
        self.canvas.bind('<ButtonRelease-1>',self.finish)
        self.status.configure(text='每面最多 85.6 × 54 mm，出纸尺寸受驱动缩放影响。')
        app.button(self.bottom,'复印预览',lambda:self.save(True),'Primary.TButton').pack(side='right')
        app.button(self.bottom,'保存 PDF',lambda:self.save(False)).pack(side='right',padx=p(8))
        self.show_face(0)
        self.show()

    def show_face(self,i):
        self.index=i
        self.drag=None
        for n,button in enumerate(self.faces):
            button.configure(style='Small.TButton' if n==i else 'Link.TButton')
        self.draw()

    def reset(self):
        self.rects[self.index]=(0,0,1,1)
        self.draw()

    def rotate(self):
        i=self.index
        self.angles[i]=(self.angles[i]+90)%360
        a,b,c,d=self.rects[i]
        self.rects[i]=(1-d,a,1-b,c)
        self.draw()

    def draw(self,_=None):
        c,s=self.canvas,self.sheet
        w,h=c.winfo_width(),c.winfo_height()
        sw,sh=s.winfo_width(),s.winfo_height()
        if min(w,h,sw,sh)<40:
            return
        c.delete('all')
        s.delete('all')
        self.photos=[]
        k=min((sw-22)/210,(sh-22)/297)
        s.create_rectangle((sw-210*k)/2,(sh-297*k)/2,(sw+210*k)/2,(sh+297*k)/2,fill=CARD,outline=LINE)
        for i,src in enumerate(self.thumbs):
            image=src.rotate(-self.angles[i],expand=True)
            rect=self.rects[i]
            region=image.crop([round(a*b) for a,b in zip(rect,image.size*2)])
            if min(region.size)>0:
                factor=min(85.6*k/region.width,54*k/region.height)
                region=region.resize((max(1,round(region.width*factor)),max(1,round(region.height*factor))),Image.Resampling.LANCZOS)
                self.photos.append(ImageTk.PhotoImage(region,master=s))
                s.create_image(sw/2,sh/2+(-1 if not i else 1)*.17*k*297,image=self.photos[-1])
            if i==self.index:
                factor=min((w-20)/image.width,(h-20)/image.height)
                image=image.resize((max(1,round(image.width*factor)),max(1,round(image.height*factor))),Image.Resampling.LANCZOS)
                self.photos.append(ImageTk.PhotoImage(image,master=c))
                c.create_image(w/2,h/2,image=self.photos[-1])
                self.bounds=((w-image.width)/2,(h-image.height)/2,image.width,image.height)
                self.outline(rect)

    def outline(self,rect):
        x,y,w,h=self.bounds
        a,b,c,d=rect
        self.canvas.delete('crop')
        self.canvas.create_rectangle(x+w*a,y+h*b,x+w*c,y+h*d,outline=BLUE,width=self.p(2),tags='crop')

    def point(self,e):
        x,y,w,h=self.bounds
        return max(0,min(1,(e.x-x)/w)),max(0,min(1,(e.y-y)/h))

    def begin(self,e):
        if hasattr(self,'bounds') and not self.busy:
            self.drag=self.point(e)

    def motion(self,e):
        if self.drag:
            x,y=self.drag
            u,v=self.point(e)
            rect=min(x,u),min(y,v),max(x,u),max(y,v)
            self.outline(rect)
            return rect

    def finish(self,e):
        rect=self.motion(e)
        self.drag=None
        if rect and rect[2]-rect[0]>.02 and rect[3]-rect[1]>.02:
            self.rects[self.index]=rect
        self.draw()

    def save(self,printing):
        if self.busy:
            return
        import tempfile
        sides=list(zip(self.paths,self.angles,self.rects))
        temp=tempfile.TemporaryDirectory(prefix='LabCard_',ignore_cleanup_errors=True) if printing else None
        target=Path(temp.name)/'证件排版.pdf' if temp else self.destination('证件排版.pdf')
        if not target:
            return
        def done(result):
            path,count=result
            if temp:
                self.status.configure(text='可返回此处继续调整选区。',foreground=MUTED)
                self.app.preview_copy(self.win,path,temp,card=True)
            else:
                self.status.configure(text='已保存 · '+path.name[:38],foreground=GREEN)
        self.run(lambda:documents.layout_cards(sides,target),done)
