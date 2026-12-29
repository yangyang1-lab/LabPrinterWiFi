# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Named, driver-aware settings and optional local activity, separate from job data."""
import json
import os
from pathlib import Path
import tempfile
import time
import file_print as fp


def _read(name):
    try:
        data=json.loads(fp.preferences_path().with_name(name+'.json').read_text('utf8'))
        if isinstance(data,dict):
            return data
    except (ValueError,OSError):
        pass
    return {}


def _write(name,data):
    path=fp.preferences_path().with_name(name+'.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
        temp=Path(stream.name)
    try:
        temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def presets(printer):
    saved=_read('presets').get(printer)
    if not isinstance(saved,dict):
        return {}
    return {name:item for name,item in saved.items()
            if name.strip() and len(name)<=24 and isinstance(item,dict)
            and all(isinstance(item.get(k),str) for k in (*fp.FIELDS,*fp.FIXED,'mode'))
            and item['mode'] in fp.MODES and type(item.get('copies')) is int and 1<=item['copies']<=99}


def update_preset(printer,name,settings=None):
    name=name.strip()
    if not name or len(name)>24 or not name.isprintable():
        raise fp.PrintError('请输入 1 至 24 个可见字符作为预设名。')
    data=_read('presets')
    items=presets(printer)
    if settings is None:
        items.pop(name,None)
    else:
        if name not in items and len(items)>=20:
            raise fp.PrintError('每台打印机可保存 20 套预设，请先删除不再使用的预设。')
        items[name]={k:settings[k] for k in (*fp.FIELDS,*fp.FIXED,'mode','copies')}
    data[printer]=items
    _write('presets',data)


def templates(caps,mode):
    choices,base,_,_=fp.options(caps,{'mode':mode})
    black=next((k for k in fp.PREFERRED['color'] if k in choices['color']),None)
    for name,color,side,orientation in (
            ('日常文档 · 黑白单面',black,'OneSided','Portrait'),
            ('论文阅读 · 黑白双面',black,'TwoSidedLongEdge','Portrait'),
            ('横向表格 · 黑白单面',black,'OneSided','Landscape'),
            ('彩色演示 · 横向单面','Color','OneSided','Landscape')):
        settings=dict(base,color=color,duplex=side,orientation=orientation,copies=1)
        yield name,settings if color in choices['color'] and side in choices['duplex'] else None


def history():
    data=_read('history')
    entries=data.get('entries')
    if data.get('enabled') is not True or not isinstance(entries,list):
        return False,[]
    return True,[row for row in entries[:50] if isinstance(row,list) and len(row)==4
                 and all(isinstance(v,str) for v in row)]


def set_history(enabled,entries=()):
    _write('history',dict(enabled=enabled,entries=list(entries)[:50] if enabled else []))


def record(kind,name,detail):
    enabled,entries=history()
    if enabled:
        row=[time.strftime('%m-%d  %H:%M'),kind,Path(name).name,detail]
        try:
            set_history(True,[row,*entries])
        except OSError:
            return False
    return True
