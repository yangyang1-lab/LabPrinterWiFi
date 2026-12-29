# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""File printing through a private Windows worker. No network switching or global defaults."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


class PrintError(Exception):
    pass


OFFICE = {'.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx'}
IMAGES = {'.png', '.jpg', '.jpeg', '.bmp'}
SUPPORTED = OFFICE | IMAGES | {'.pdf'}
M477 = 'HP Color LaserJet MFP M477fdw'
FIELDS = ('color','duplex','quality','paper','media','source')
PREFERRED = {
    'color': ('Grayscale','Monochrome'), 'duplex': ('OneSided',),
    'quality': ('Normal',), 'paper': ('ISOA4',), 'media': ('Plain',), 'source': ('AutoSelect',)
}
LABELS = {
    '': '驱动默认', 'Grayscale': '黑白', 'Monochrome': '黑白', 'Color':'彩色',
    'OneSided':'无', 'TwoSidedShortEdge':'短边翻转', 'TwoSidedLongEdge':'长边翻转',
    'Draft':'草稿', 'Normal':'标准', 'High':'高质量', 'Photographic':'照片', 'Text':'文本',
    'Automatic':'自动', 'Portrait':'纵向','Landscape':'横向',
    'AutoSelect':'自动选择', 'Manual':'手动送纸', 'Cassette':'纸盒', 'Tractor':'连续送纸',
    'Plain':'普通纸', 'CardStock':'卡纸', 'Label':'标签纸', 'Transparency':'透明胶片',
    'PhotographicHighGloss':'高光照片纸', 'PhotographicGlossy':'光面照片纸',
    'Envelope':'信封', 'Recycled':'再生纸', 'Letterhead':'信头纸',
    'ISOA4':'A4', 'ISOA5':'A5','ISOA3':'A3','ISOA6':'A6','ISOB5':'B5 (ISO)','JISB5':'B5 (JIS)',
    'NorthAmericaLetter':'Letter', 'NorthAmericaLegal':'Legal','NorthAmericaExecutive':'Executive',
    'NorthAmericaNumber10Envelope':'10 号信封','ISODLEnvelope':'DL 信封','ISOC5Envelope':'C5 信封',
    'NorthAmericaMonarchEnvelope':'Monarch 信封','JapanHagakiPostcard':'明信片','NorthAmerica4x6':'4 × 6 英寸',
    'Forward':'从前向后','Reverse':'从后向前',
    'GDI':'兼容打印 (GDI)','XPS':'标准打印 (XPS)',
}
FIXED = {'orientation':('Portrait','Landscape'), 'order':('Forward','Reverse')}
MODES = ('GDI','XPS')
SIDES = ('OneSided','TwoSidedShortEdge','TwoSidedLongEdge')


def default_mode(printer):
    name=printer.upper()
    return 'GDI' if 'HP' in name and 'M477' in name else 'XPS'


def worker_path():
    root=Path(__file__).resolve().parent
    return root/'PrintWorker.exe' if getattr(sys,'frozen',False) else root/'build'/'PrintWorker.exe'


def run_worker(action, **kwargs):
    worker = worker_path()
    if not worker.is_file():
        raise PrintError('缺少打印组件。源码运行前请先运行 python build_print.py。')
    data = json.dumps(dict(action=action, **kwargs),ensure_ascii=True).encode('utf-8')
    # No automatic retry on a submitted or indeterminate job. Office exports can take a while.
    timeout={'office':150,'preview':60,'print':None,'queues':25,'scan':None}.get(action,45)
    try:
        proc=subprocess.run([str(worker)],input=data,capture_output=True,timeout=timeout,
                            creationflags=subprocess.CREATE_NO_WINDOW)
        result=json.loads(proc.stdout.decode('utf-8-sig'))
        if not isinstance(result,dict):
            raise ValueError()
        if 'error' in result:
            raise PrintError(result['error'])
        if proc.returncode or (action=='print' and not result.get('submitted')):
            raise ValueError()
        return result
    except subprocess.TimeoutExpired:
        if action in ('scanners','scanOptions','scanCheck'):
            raise PrintError('读取扫描仪超时，请检查电源和连接，然后刷新。') from None
        if action=='office':
            raise PrintError('Office 转换超时，请检查是否有 Office 提示窗口，或将文件另存为 PDF。') from None
        raise PrintError('Windows 打印服务或文件处理超时，请检查后重试。') from None
    except (ValueError,OSError,subprocess.SubprocessError):
        if action.startswith('scan'):
            raise PrintError('扫描组件没有正常返回，请检查扫描仪和 Windows 扫描驱动。') from None
        if action=='print':
            raise PrintError('无法确认打印结果。请先查看 Windows 队列，避免重复提交。') from None
        raise PrintError('打印组件未能完成操作，请检查 Windows 打印服务和文件。') from None


def preferences_path():
    base=os.environ.get('LOCALAPPDATA')
    if not base:
        raise OSError('LocalAppData unavailable')
    return Path(base)/'LabPrinterWiFi_OSS'/'print_preferences.json'


def read_preferences():
    try:
        raw=json.loads(preferences_path().read_text(encoding='utf-8'))
        if not isinstance(raw,dict) or not isinstance(raw.get('printer'),str):
            raise ValueError()
        if not all(isinstance(raw.get(key),str) for key in (*FIELDS,*FIXED)):
            raise ValueError()
        if type(raw.get('copies')) is not int or not 1<=raw['copies']<=99:
            raise ValueError()
        return raw
    except FileNotFoundError:
        return {}
    except (ValueError,OSError):
        raise PrintError('无法读取打印偏好，请重新选择打印机并保存设置。') from None


def save_preferences(settings):
    # Whitelist: never persist a source name, path, thumbnail or page selection.
    path=preferences_path()
    values={k:settings[k] for k in ('printer',*FIELDS,*FIXED,'copies')}
    if settings.get('mode') in MODES:
        values['mode']=settings['mode']
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode='w',encoding='utf-8') as f:
        temp=Path(f.name)
        json.dump(values,f,ensure_ascii=False,indent=2)
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def select_queue(names, prefs):
    if prefs:
        return prefs['printer'] if prefs.get('printer') in names else ''
    if M477 in names:
        return M477
    hp=[q for q in names if 'M477' in q.upper() and 'HP' in q.upper()]
    return hp[0] if len(hp)==1 else ''


def duplex_options(caps, mode):
    supported=set(caps.get('duplex',[]))
    if mode=='GDI':
        supported.update(caps.get('gdiDuplex',[]))
    return [key for key in SIDES if key in supported] or ['']


def duplex_note(caps, mode):
    if not any(k.startswith('TwoSided') for k in duplex_options(caps,mode)):
        if mode=='XPS' and any(k.startswith('TwoSided') for k in duplex_options(caps,'GDI')):
            return '请选择“兼容打印 (GDI)”使用自动双面。'
        if caps.get('duplexFlag')==0:
            return '驱动报告自动双面不可用，请点“双面诊断”检查设备设置。'
        return '未检测到自动双面，请点“双面诊断”查看原因。'
    if mode=='GDI' and set(duplex_options(caps,mode))-set(caps.get('duplex',[])):
        return '已通过 Windows 驱动识别双面选项，打印前会核对翻转方式。'
    return ''


def options(caps, saved):
    values={}
    defaults={}
    changed=False
    mode=saved.get('mode') if saved.get('mode') in MODES else default_mode(caps['printer']+' '+caps.get('driver',''))
    for key in (*FIELDS,*FIXED):
        choices=list(FIXED[key]) if key in FIXED else list(dict.fromkeys([*caps.get(key,[]),'']))
        if key=='duplex':
            choices=duplex_options(caps,mode)
        if key=='color':
            black=next((k for k in PREFERRED[key] if k in choices),None)
            choices=[k for k in (black,'Color') if k and k in choices] or ['']
        if key=='source' and 'AutoSelect' not in choices:
            # HP PCL can expose only Manual via PrintTicket. Keep the driver's own tray
            # selection rather than accidentally asking someone to hand-feed each page.
            choices=['']+[x for x in choices if x]
        elif key in ('media','source') and len(choices)>1:
            choices.remove('')
        wanted=next((k for k in PREFERRED.get(key,()) if k in choices),'' if '' in choices else choices[0])
        if saved:
            if saved.get(key) in choices:
                wanted=saved[key]
            else:
                changed=True
        values[key]=choices
        defaults[key]=wanted
    # Preferences from 1.4.0 have no mode. Preserve their other choices.
    values['mode']=list(MODES)
    defaults['mode']=mode
    maximum=max(1,min(99,int(caps.get('copies') or 1)))
    defaults['copies']=min(maximum,saved.get('copies',1))
    if saved and defaults['copies']!=saved.get('copies'):
        changed=True
    return values,defaults,maximum,changed


def page_numbers(text, count, reverse=False):
    if not 1<=count<=100000:
        raise PrintError('文件页数无效或过多。')
    text=text.strip().replace('，',',').replace('–','-')
    if not text:
        chosen=list(range(1,count+1))
    else:
        seen=set()
        chosen=[]
        for part in text.split(','):
            match=re.fullmatch(r'\s*([0-9]{1,6})(?:\s*-\s*([0-9]{1,6}))?\s*',part)
            if not match:
                raise PrintError('页码格式示例为 1,3-5。留空打印全部页面。')
            start=int(match[1])
            end=int(match[2] or start)
            if not 1<=start<=end<=count:
                raise PrintError(f'页码应在 1 至 {count} 之间，区间请从小到大填写。')
            for n in range(start,end+1):
                if n in seen:
                    raise PrintError('页码重复，请核对页码范围。')
                seen.add(n)
                chosen.append(n)
    return chosen[::-1] if reverse else chosen


def preview_plan(caps, settings):
    """Paper and printable rectangle in driver units, followed by the raster options."""
    if not caps or not settings:
        return None
    default=caps.get('sheet')
    media=caps.get('sizes',{}).get(settings['paper'])
    if not media and not settings['paper'] and default and min(default[:2])>0:
        media=default[:2]
    if not media:
        mm={'ISOA4':(210,297),'ISOA3':(297,420),'ISOA5':(148,210),'ISOA6':(105,148),
            'NorthAmericaLetter':(215.9,279.4),'NorthAmericaLegal':(215.9,355.6)}
        media=[v*96/25.4 for v in mm.get(settings['paper'],(210,297))]
    w,h=sorted(media,reverse=settings['orientation']=='Landscape')
    left=right=top=bottom=24.0
    if default and len(default)==6 and min(default[:2])>0 and min(default[4:])>0:
        dw,dh,x,y,pw,ph=default
        left,top,right,bottom=[max(0,v) for v in (x,y,dw-x-pw,dh-y-ph)]
        if (dw>dh)!=(w>h):
            left,top,right,bottom=top,right,bottom,left
    if left+right>=w or top+bottom>=h:
        left=right=top=bottom=min(w,h)*.03
    return (w,h,left,top,w-left-right,h-top-bottom),settings['color'],settings['quality']


def preview_page(path, page, bounds=None, measure=False, plan=None):
    if not bounds:
        return run_worker('preview',path=str(path),page=page)
    # Use an uncompressed transfer for PDF to keep the UI thread responsive.
    with tempfile.TemporaryDirectory(prefix='LabView_') as folder:
        target=Path(folder)/('preview.ppm' if plan or Path(path).suffix.lower()=='.pdf' else 'preview.png')
        options=dict(sheet=plan[0],color=plan[1],quality=plan[2]) if plan else {}
        result=run_worker('preview',path=str(path),page=page,output=str(target),
                          viewWidth=bounds[0],viewHeight=bounds[1],measure=measure,**options)
        result.update(image=target.read_bytes(),bounds=bounds)
        if plan:
            result['plan']=plan
        return result


def prepare(path, folder, bounds=None, on_preview=None, plan=None):
    # Use one snapshot for both preview and output so subsequent edits cannot
    # change a selected job. The UI owns and removes this per-file directory.
    src=Path(path)
    ext=src.suffix.lower()
    if ext not in SUPPORTED or not src.is_file():
        raise PrintError('请选择 PDF、JPG、PNG、BMP、Word、Excel 或 PowerPoint 文件。')
    output=Path(folder)/('source'+(ext if ext in IMAGES else '.pdf'))
    if ext in OFFICE:
        run_worker('office',path=str(src.absolute()),output=str(output))
    else:
        shutil.copyfile(src,output)
    if on_preview:
        on_preview()
    return output,preview_page(output,1,bounds,measure=True,plan=plan)


def worker_settings(settings):
    job={k:settings[k] for k in ('printer',*FIELDS,'orientation','copies')}
    job['mode']=settings.get('mode',default_mode(job['printer']))
    if job['mode'] not in MODES:
        raise PrintError('请重新选择打印方式。')
    if settings.get('nativeDuplex'):
        if job['mode']!='GDI' or job['duplex'] not in SIDES:
            raise PrintError('请重新选择兼容打印和单双面设置。')
        job['nativeDuplex']=True
    return job


def validate_settings(settings):
    return run_worker('validate',**worker_settings(settings))


def open_properties(name):
    if not name or any(ch in name for ch in ('"', '\r', '\n', '\0', '/')):
        raise PrintError('请前往 Windows 设置打开对应打印机的属性。')
    # Use the system property sheet for this exact queue. No installer or update switches.
    system=Path(os.environ['SystemRoot'])/'System32'
    subprocess.Popen([str(system/'rundll32.exe'),'printui.dll,PrintUIEntry','/p','/n',name],
                     cwd=system,creationflags=subprocess.CREATE_NO_WINDOW)


def submit(path, settings, pages):
    job=worker_settings(settings)
    if not job['printer'] or not pages:
        raise PrintError('请确认打印机、文件和页码。')
    return run_worker('print',path=str(path),pages=pages,**job)
