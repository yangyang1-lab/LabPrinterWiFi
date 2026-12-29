# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Local PDF operations. Originals stay read-only and completed files never replace a path."""
from contextlib import ExitStack
from pathlib import Path
import tempfile

from PIL import Image, ImageOps
import file_print as fp
from scan_pdf import ScanError, check_destination, publish


def export(target,build):
    target=Path(target)
    if target.suffix.lower()!='.pdf':
        raise ScanError('请使用 .pdf 文件名。')
    check_destination(target)
    with tempfile.NamedTemporaryFile(dir=target.parent,prefix='.document-',suffix='.tmp',delete=False) as out:
        path=Path(out.name)
    try:
        count=build(path)
        if not count:
            raise ScanError('没有可以导出的页面。')
        return publish(path,target),count
    finally:
        path.unlink(missing_ok=True)


def oriented(image):
    image=ImageOps.exif_transpose(image)
    if image.mode in ('RGBA','LA') or 'transparency' in image.info:
        rgba=image.convert('RGBA')
        bg=Image.new('RGB',image.size,'white')
        bg.paste(rgba,mask=rgba.getchannel('A'))
        return bg
    return image.convert('RGB')


def fit(doc,image,center_x,center_y,width,height):
    from reportlab.lib.utils import ImageReader
    ratio=min(width/image.width,height/image.height)
    w,h=ratio*image.width,ratio*image.height
    doc.drawImage(ImageReader(image),center_x-w/2,center_y-h/2,w,h)


def card_image(path,angle,rect):
    with Image.open(path) as src:
        image=oriented(src).rotate(-angle,expand=True)
    x,y,x2,y2=rect
    if not (0<=x<x2<=1 and 0<=y<y2<=1):
        raise ScanError('请重新框选证件区域。')
    box=tuple(round(a*b) for a,b in zip(rect,image.size*2))
    if box[2]-box[0]<10 or box[3]-box[1]<10:
        raise ScanError('选区过小，请重新框选。')
    return image.crop(box)


def layout_cards(sides,target):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    if len(sides)!=2:
        raise ScanError('请依次选择证件正反两面。')
    def build(path):
        doc=Canvas(str(path),pagesize=A4,pageCompression=1)
        doc.setTitle('证件排版')
        doc.setAuthor('LabPrinterWiFi')
        for side,y in zip(sides,(0.67,0.33)):
            image=card_image(*side)
            fit(doc,image,A4[0]/2,A4[1]*y,85.6*mm,54*mm)
        doc.showPage()
        doc.save()
        return 1
    return export(target,build)


def image_pdf(src,folder,index):
    from reportlab.lib.pagesizes import A4,landscape
    from reportlab.pdfgen.canvas import Canvas
    with Image.open(src) as original:
        image=oriented(original)
    w,h=landscape(A4) if image.width>image.height else A4
    path=Path(folder)/f'image-{index}.pdf'
    doc=Canvas(str(path),pagesize=(w,h),pageCompression=1)
    fit(doc,image,w/2,h/2,w-32,h-32)
    doc.showPage()
    doc.save()
    return path


def assemble(items,target,compress=False):
    """Each source is (path, page expression, clockwise rotation). Return one PDF."""
    from pypdf import PdfReader, PdfWriter
    if not items:
        raise ScanError('请先添加 PDF 或图片。')
    def build(path):
        writer=PdfWriter()
        writer.add_metadata({'/Producer':'LabPrinterWiFi'})
        count=0
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for index,(src,selection,angle) in enumerate(items):
                src=Path(src)
                if angle not in (0,90,180,270):
                    raise ScanError('请选择正确的旋转角度。')
                if src.suffix.lower() in fp.IMAGES:
                    src=image_pdf(src,folder,index)
                elif src.suffix.lower()!='.pdf':
                    raise ScanError('只支持 PDF、PNG、JPG 或 BMP。')
                stream=stack.enter_context(src.open('rb'))
                reader=PdfReader(stream)
                if reader.is_encrypted:
                    raise ScanError(f'第 {index+1} 个文件已加密，请先提供可读取的副本。')
                try:
                    numbers=fp.page_numbers(selection,len(reader.pages))
                except fp.PrintError as exc:
                    raise ScanError(f'第 {index+1} 个文件，共 {len(reader.pages)} 页。{exc}') from None
                for number in numbers:
                    page=writer.add_page(reader.pages[number-1])
                    if angle:
                        page.rotate(angle)
                    if compress and page.get_contents() is not None:
                        page.compress_content_streams()
                    count+=1
            if compress:
                writer.compress_identical_objects()
            writer.write(str(path))
        return count
    try:
        return export(target,build)
    except (ScanError,OSError):
        raise
    except Exception:
        raise ScanError('文件受保护、已损坏或当前格式不支持。请逐个核对原文件。') from None


def split_pages(item,destination):
    """Write a new subdirectory only after all individual sheets were generated."""
    from pypdf import PdfReader, PdfWriter
    src,selection,angle=item
    if Path(src).suffix.lower()!='.pdf':
        raise ScanError('按页拆分需要选中一份 PDF。')
    try:
        with Path(src).open('rb') as stream, tempfile.TemporaryDirectory(dir=destination) as temp:
            reader=PdfReader(stream)
            if reader.is_encrypted:
                raise ScanError('该文件已加密，请先提供可读取的副本。')
            pages=fp.page_numbers(selection,len(reader.pages))
            stage=Path(temp)/'pages'
            stage.mkdir()
            for i,n in enumerate(pages,1):
                writer=PdfWriter()
                page=writer.add_page(reader.pages[n-1])
                if angle:
                    page.rotate(angle)
                writer.write(str(stage/f'{i:04d} - 第{n}页.pdf'))
            name=Path(src).stem[:80]+' - 拆分'
            for i in range(1,10000):
                target=Path(destination)/(name if i==1 else f'{name} ({i})')
                if target.exists():
                    continue
                try:
                    stage.rename(target)
                except FileExistsError:
                    continue
                return target,len(pages)
            raise ScanError('同名目录过多，请换一个位置。')
    except fp.PrintError as exc:
        raise ScanError(str(exc).replace('打印全部页面','选择全部页面')) from None
    except (ScanError,OSError):
        raise
    except Exception:
        raise ScanError('文件无法拆分，请检查原稿。') from None
