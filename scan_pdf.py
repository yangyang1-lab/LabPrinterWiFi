# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Local scan batches. Only a completed PDF is published to the chosen folder."""
import io
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time

from PIL import Image, ImageOps
import file_print as fp


PAPERS={'A4':(210/25.4,297/25.4),'A5':(148/25.4,210/25.4),'Letter':(8.5,11)}
LABELS={'Color':'彩色','Grayscale':'灰度','Monochrome':'黑白','AutoColor':'自动',
        'Flatbed':'玻璃板','Feeder':'自动进纸器','Full':'最大范围'}
KEYS=('device','source','paper','color','dpi','both','folder')


class ScanError(Exception):
    pass


class Cancelled(ScanError):
    pass


def preferences_path():
    return fp.preferences_path().with_name('scan_preferences.json')


def read_settings():
    try:
        data=json.loads(preferences_path().read_text(encoding='utf-8'))
        if not isinstance(data,dict):
            return {}
        types={'dpi':int,'both':bool}
        return {key:data[key] for key in KEYS if type(data.get(key)) is types.get(key,str)}
    except (ValueError,OSError):
        return {}


def save_settings(opts):
    path=preferences_path()
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=path.parent,delete=False) as temp:
        name=Path(temp.name)
    try:
        name.write_text(json.dumps({k:opts[k] for k in KEYS},ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(name,path)
    finally:
        name.unlink(missing_ok=True)


def scanner_index(items,previous):
    if not items:
        return -1
    for name in (previous,fp.M477):
        matched=[i for i,d in enumerate(items) if d['name']==name]
        if len(matched)==1:
            return matched[0]
    hp=[i for i,d in enumerate(items) if 'M477' in d['name'].upper()]
    if len(hp)==1:
        return hp[0]
    return 0 if len(items)==1 else -1


def target_path(folder,filename):
    directory=Path(folder.strip())
    if not directory.is_absolute():
        raise ScanError('请选择完整的保存文件夹。')
    name=filename.strip()
    if name.lower().endswith('.pdf'):
        name=name[:-4]
    if not name or name.endswith((' ','.')) or re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or len(name)>160:
        raise ScanError('请填写有效的文件名，勿包含路径或特殊符号。')
    if re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])',name.split('.')[0].strip()):
        raise ScanError('该文件名由 Windows 保留，请重新命名。')
    return directory/(name+'.pdf')


def check_destination(path):
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.scan-',suffix='.tmp'):
            pass
    except OSError:
        raise ScanError('无法写入该文件夹，请重新选择保存位置。') from None


def publish(temp,path):
    # Atomic no-replace on Windows, including simultaneous saves by another instance.
    for n in range(1,10000):
        candidate=path if n==1 else path.with_name(f'{path.stem} ({n}).pdf')
        try:
            if os.name=='nt':
                os.rename(temp,candidate)
            else:
                os.link(temp,candidate)
            return candidate
        except FileExistsError:
            continue
    raise ScanError('同名文件过多，请换一个文件名。')


def write_pdf(pages,target,stop):
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    if not pages:
        raise ScanError('没有可保存的扫描页。')
    check_destination(target)
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.scan-',suffix='.tmp',delete=False) as handle:
        temp=Path(handle.name)
    try:
        doc=canvas.Canvas(str(temp),pageCompression=1)
        doc.setTitle(target.stem)
        doc.setAuthor('LabPrinterWiFi')
        for file,width,height in pages:
            if stop.is_set():
                raise Cancelled()
            w,h=width*72,height*72
            doc.setPageSize((w,h))
            # Use the original scan for printing. The preview thumbnail is never embedded.
            iw,ih=ImageReader(str(file)).getSize()
            scale=min(w/iw,h/ih)
            dw,dh=iw*scale,ih*scale
            doc.drawImage(str(file),(w-dw)/2,(h-dh)/2,dw,dh)
            doc.showPage()
        doc.save()
        if stop.is_set():
            raise Cancelled()
        return publish(temp,target)
    finally:
        temp.unlink(missing_ok=True)


class Batch:
    def __init__(self,opts):
        self.opts=opts.copy()
        self.folder=tempfile.TemporaryDirectory(prefix='LabScan_',ignore_cleanup_errors=True)
        self.pages=[]
        self.previews=[]
        self.undo_stack=[]
        self.stop=threading.Event()
        self.current=None

    def close(self):
        self.folder.cleanup()

    def cancel(self):
        self.stop.set()
        current=self.current
        if current:
            try:
                (current/'cancel.flag').touch()
            except OSError:
                pass

    def count_in_progress(self):
        current=self.current
        try:
            return sum(1 for f in current.iterdir() if f.suffix.lower() in ('.jpg','.jpeg','.png','.bmp')) if current else 0
        except OSError:
            return 0

    def acquire(self):
        work=Path(tempfile.mkdtemp(dir=self.folder.name))
        self.current=work
        try:
            fields={name:self.opts[name] for name in ('scannerId','source','dpi','both','color','paper')}
            if self.stop.is_set():
                raise Cancelled()
            result=fp.run_worker('scan',output=str(work),**fields)
            if self.stop.is_set() or result.get('cancelled'):
                raise Cancelled()
            names=result.get('files',[])
            if not names or len(set(names))!=len(names):
                raise ScanError('未收到完整扫描页，请检查原稿和进纸器。')
            size=PAPERS.get(fields['paper']) or (float(result['width']),float(result['height']))
            if not all(math.isfinite(n) and 0<n<=200 for n in size):
                raise ScanError('扫描仪返回了无效的原稿尺寸。')
            new_pages=[]
            previews=[]
            for name in names:
                if self.stop.is_set():
                    raise Cancelled()
                path=work/name
                if name!=path.name or path.resolve().parent!=work.resolve() or not path.is_file():
                    raise ScanError('扫描文件缺失或路径无效。')
                with Image.open(path) as img:
                    if img.format not in ('JPEG','PNG','BMP'):
                        raise ScanError('扫描仪返回了不支持的图像格式。')
                    img.load()
                    if img.getexif().get(274,1)!=1:
                        # Preserve the orientation reported by the driver for both outputs.
                        img=ImageOps.exif_transpose(img)
                        path=work/('normalized-'+str(len(new_pages))+'.png')
                        img.save(path)
                    img.thumbnail((760,1000),Image.Resampling.LANCZOS)
                    preview=io.BytesIO()
                    img.convert('RGB').save(preview,'JPEG',quality=90)
                    previews.append(preview.getvalue())
                new_pages.append((path,*size))
            if self.stop.is_set():
                raise Cancelled()
            self.pages.extend(new_pages)
            self.previews.extend(previews)
            self.undo_stack.clear()
        finally:
            self.current=None

    def remember(self,index):
        self.undo_stack.append((self.pages.copy(),self.previews.copy(),index))
        del self.undo_stack[:-20]

    def edit(self,index,action):
        if action=='undo':
            if not self.undo_stack:
                raise ScanError('暂无可撤销的操作。')
            self.pages,self.previews,index=self.undo_stack.pop()
            return index
        if not 0<=index<len(self.pages):
            raise ScanError('请选择扫描页。')
        if action in ('left','right'):
            other=index+(-1 if action=='left' else 1)
            if not 0<=other<len(self.pages):
                return index
            self.remember(index)
            for items in self.pages,self.previews:
                items[index],items[other]=items[other],items[index]
            return other
        if action=='delete':
            if len(self.pages)==1:
                raise ScanError('请至少保留一页。')
            self.remember(index)
            self.pages.pop(index)
            self.previews.pop(index)
            return min(index,len(self.pages)-1)
        path,width,height=self.pages[index]
        with Image.open(path) as original:
            image=original.convert('RGB')
            if action=='enhance':
                # Ignore a small number of outliers. Keep pale originals intact for undo.
                image=ImageOps.autocontrast(image,cutoff=(0.1,1),preserve_tone=True)
            elif action in (90,180,270):
                image=image.rotate(-action,expand=True)
                if action!=180:
                    width,height=height,width
            else:
                raise ScanError('未知的页面操作。')
            with tempfile.NamedTemporaryFile(dir=self.folder.name,suffix='.png',delete=False) as out:
                image.save(out,'PNG',compress_level=2)
            image.thumbnail((760,1000),Image.Resampling.LANCZOS)
            preview=io.BytesIO()
            image.save(preview,'JPEG',quality=90)
        self.remember(index)
        self.pages[index]=(Path(out.name),width,height)
        self.previews[index]=preview.getvalue()
        return index

    def blanks(self):
        result=[]
        for i,data in enumerate(self.previews):
            with Image.open(io.BytesIO(data)) as image:
                w,h=image.size
                # Scanner borders can be dark. Never delete a suspected blank automatically.
                area=image.convert('L').crop((w//40,h//40,w-w//40,h-h//40))
                hist=area.histogram()
                if sum(hist[:205])<=sum(hist)*0.0015 and sum(hist[:230])<=sum(hist)*0.02:
                    result.append(i)
        return result

    def save(self,target,compact=False):
        if not compact:
            return write_pdf(self.pages,target,self.stop)
        with tempfile.TemporaryDirectory(dir=self.folder.name) as tmp:
            pages=[]
            for i,(path,w,h) in enumerate(self.pages):
                dest=Path(tmp)/f'{i}.jpg'
                with Image.open(path) as image:
                    image.thumbnail((round(w*160),round(h*160)),Image.Resampling.LANCZOS)
                    image.convert('RGB').save(dest,'JPEG',quality=80,optimize=True)
                pages.append((dest,w,h))
            return write_pdf(pages,target,self.stop)


def new_name():
    return time.strftime('扫描件_%Y%m%d_%H%M%S')
