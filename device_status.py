# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Read-only dashboard for the lab M477. No queue changes, scans or WLAN changes."""
import ctypes as c
from dataclasses import dataclass
import http.client
import ipaddress
import re
import time
from urllib.parse import urlsplit
import uuid
import xml.etree.ElementTree as ET

COLORS = {'K': '黑色', 'C': '青色', 'M': '品红', 'Y': '黄色'}
LIMIT = 256 * 1024
LOW = 10
INTERVAL = 30


@dataclass(frozen=True)
class QueueInfo:
    jobs: int | None = None
    state: str = ''
    paper: str = ''
    port: str = ''


@dataclass(frozen=True)
class Supply:
    percent: int | None = None
    model: str = ''
    condition: str = ''

    @property
    def warning(self):
        if self.condition:
            return self.condition
        if self.percent == 0:
            return '已用尽'
        if self.percent is not None and self.percent <= LOW:
            return '余量低'
        return ''


@dataclass(frozen=True)
class Snapshot:
    queue: QueueInfo
    supplies: dict
    network: str = ''
    state: str = ''
    paper: str = ''
    trays: str = ''
    note: str = ''
    updated: str = ''


def decode_queue(status, attributes, jobs, port):
    paper = next((s for mask, s in ((0x08, '卡纸'), (0x10, '缺纸'), (0x40, '纸张异常'),
                                     (0x20, '需要手动进纸'), (0x800, '出纸槽已满'))
                  if status & mask), '')
    state = next((s for mask, s in ((0x01, '已暂停'), (0x80, '脱机'), (0x400000, '盖板打开'),
                                     (0x02, '队列错误'), (0x100000, '需要处理'), (0x400, '打印中'))
                  if status & mask), '')
    return QueueInfo(jobs, '脱机' if attributes & 0x400 else state, paper, port)


def read_queue(name):
    """PRINTER_INFO_2W, count only. Do not enumerate jobs or read their names."""
    class Info(c.Structure):
        _fields_ = [('server', c.c_void_p), ('printer', c.c_void_p), ('share', c.c_void_p),
                    ('port', c.c_wchar_p), ('unused', c.c_void_p * 9),
                    ('attributes', c.c_uint32), ('schedule', c.c_uint32 * 4),
                    ('status', c.c_uint32), ('jobs', c.c_uint32), ('ppm', c.c_uint32)]
    api = c.WinDLL('winspool.drv')
    handle, size = c.c_void_p(), c.c_uint32()
    if not api.OpenPrinterW(name, c.byref(handle), None):
        return QueueInfo()
    try:
        api.GetPrinterW(handle, 2, None, 0, c.byref(size))
        if not c.sizeof(Info) <= size.value <= 4 * 1024 * 1024:
            return QueueInfo()
        data = c.create_string_buffer(size.value)
        if not api.GetPrinterW(handle, 2, data, len(data), c.byref(size)):
            return QueueInfo()
        q = Info.from_buffer(data)
        return decode_queue(q.status, q.attributes, q.jobs, q.port or '')
    finally:
        api.ClosePrinter(handle)


def local_ip(addr):
    try:
        ip = ipaddress.IPv4Address(addr)
    except (ipaddress.AddressValueError, ValueError, TypeError):
        return ''
    # Only a literal LAN or link-local IPv4 address, never a URL or arbitrary DNS name.
    if any(ip in ipaddress.IPv4Network(net) for net in
           ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12', '169.254.0.0/16')):
        return str(ip)
    return ''


def ipp_addresses(node):
    """Read the IPP endpoint registered by Windows, including a multi-string IP property."""
    api = c.WinDLL('cfgmgr32')
    dev = c.c_uint32()
    if api.CM_Locate_DevNodeW(c.byref(dev), 'SWD\\IPP\\' + node, 0):
        return
    for guid, pid in (('656A3BB3-ECC0-43FD-8477-4AE0404A96CD', 12297),
                      ('87B5D949-B013-46FE-8410-01D2B5474B7B', 17)):
        prop = uuid.UUID(guid).bytes_le + pid.to_bytes(4, 'little')
        data = c.create_unicode_buffer(2048)
        size, kind = c.c_uint32(c.sizeof(data)), c.c_uint32()
        if api.CM_Get_DevNode_PropertyW(dev, prop, c.byref(kind), data, c.byref(size), 0):
            continue
        if kind.value not in (18, 0x2012):
            continue
        for item in data[:size.value // c.sizeof(c.c_wchar)].split('\0'):
            try:
                yield local_ip(urlsplit(item).hostname if '://' in item else item)
            except ValueError:
                continue


def addresses(name, port):
    import winreg as reg
    base = r'SYSTEM\CurrentControlSet'
    candidates = [local_ip(port.removeprefix('IP_'))]
    if port and not any(ch in port for ch in '\\/,'):
        try:
            key = base + '\\Control\\Print\\Monitors\\Standard TCP/IP Port\\Ports\\' + port
            with reg.OpenKey(reg.HKEY_LOCAL_MACHINE, key) as tcp:
                candidates.append(local_ip(reg.QueryValueEx(tcp, 'IPAddress')[0]))
        except OSError:
            pass
    try:
        with reg.OpenKey(reg.HKEY_LOCAL_MACHINE, base + r'\Enum\SWD\IPP') as devices:
            for index in range(reg.QueryInfoKey(devices)[0]):
                try:
                    node = reg.EnumKey(devices, index)
                    with reg.OpenKey(devices, node) as item:
                        if reg.QueryValueEx(item, 'FriendlyName')[0].casefold() == name.casefold():
                            candidates.extend(ipp_addresses(node))
                except (OSError, AttributeError):
                    continue
    except OSError:
        pass
    return list(dict.fromkeys(ip for ip in candidates if ip))[:2]


def fetch(connection, path):
    conn = connection()
    try:
        conn.request('GET', path, headers={'Accept': 'application/xml, text/xml',
                                           'Cache-Control': 'no-cache', 'Connection': 'close'})
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError('Unavailable')
        raw = reply.read(LIMIT + 1)
        if len(raw) > LIMIT or b'\0' in raw or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('Invalid XML')
        root = ET.fromstring(raw)
        for el in root.iter():
            el.tag = el.tag.rsplit('}', 1)[-1]
        if root.tag.lower() == 'html':
            raise ValueError('Unexpected HTML')
        return root
    finally:
        conn.close()


def field(el, key):
    return (el.findtext(key) or '').strip()


def supplies_from(root):
    supplies = {}
    for item in root.iter('ConsumableInfo'):
        code = field(item, 'ConsumableLabelCode').upper()
        if code not in COLORS or field(item, 'ConsumableTypeEnum').lower() != 'toner':
            continue
        raw = field(item, 'ConsumablePercentageLevelRemaining')
        percent = int(raw) if re.fullmatch('[0-9]{1,3}', raw) and int(raw) <= 100 else None
        model = field(item, 'ConsumableSelectibilityNumber')
        state = field(item, 'ConsumableLifeState/ConsumableState').lower()
        condition = {'verylow': '余量极低', 'low': '余量低', 'empty': '已用尽',
                     'missing': '未安装', 'depleted': '已用尽', 'error': '异常'}.get(state, '')
        supplies[code] = Supply(percent, model if re.fullmatch('[A-Za-z0-9-]{1,9}', model) else '', condition)
    return supplies


def status_from(root):
    category = field(root, 'Status/StatusCategory').lower()
    state = {'ready': '就绪', 'idle': '空闲', 'printing': '打印中', 'processing': '处理中',
             'busy': '忙碌', 'copying': '复印中', 'scanning': '扫描中', 'sleep': '休眠',
             'sleeping': '休眠', 'powersave': '节能中', 'warmingup': '预热中',
             'initializing': '初始化', 'paused': '已暂停', 'offline': '脱机',
             'error': '需要处理', 'warning': '有告警', 'attention': '需要处理'}.get(category, '')
    alerts = []
    for alert in root.iter('Alert'):
        token = re.sub('[^a-z]', '', field(alert, 'ProductStatusAlertID').lower())
        alerts.append(token)
        if field(alert, 'Severity').lower() in ('error', 'critical', 'fatal'):
            state = '需要处理'
    paper = ''
    for label, terms in (('卡纸', ('jam',)), ('缺纸', ('outofpaper', 'paperout', 'mediaout', 'nomedia',
                        'loadpaper', 'loadtray', 'loadmedia', 'trayempty', 'trayisempty', 'inputtrayempty')),
                        ('纸盒打开', ('trayopen', 'traymissing')), ('纸张不符', ('mediamismatch', 'sizemismatch', 'papermismatch')),
                        ('纸张不足', ('medialow', 'paperlow', 'traylow')), ('出纸槽已满', ('binfull',))):
        if any(term in token for token in alerts for term in terms):
            paper = label
            break
    if not paper and state in ('就绪', '空闲', '打印中', '复印中', '扫描中') and root.find('AlertTable') is not None:
        paper = '无告警'
    return state, paper


def trays_from(root):
    rows = []
    for tray in root.iter('InputTray'):
        number = re.fullmatch(r'Tray([0-9]{1,2})', field(tray, 'InputBin'), re.I)
        size = field(tray, 'MediaSizeName').lower().split('_')
        paper = next((x.upper() for x in size if re.fullmatch('[ab][0-9]|letter|legal', x)), '')
        if size == ['any']:
            paper = '任意'
        if number and paper:
            rows.append(f'{number[1]} 号 {paper}')
    return ' · '.join(rows[:2])


READ_ERRORS = (OSError, RuntimeError, ValueError, ET.ParseError, http.client.HTTPException)


def query(connection, network, verify, queue, stopped):
    identity = fetch(connection, '/IoMgmt/Adapters')
    if not verify(identity):
        return None
    return read_pages(connection, network, queue, stopped)


def read_pages(connection, network, queue, stopped):
    """Called only after the same endpoint has passed the application's identity check."""
    def page(name, parser, default):
        if stopped():
            return default
        try:
            root = fetch(connection, f'/DevMgmt/{name}.xml')
            if root.tag == name:
                return parser(root)
        except READ_ERRORS:
            pass
        return default
    state, paper = page('ProductStatusDyn', status_from, ('', ''))
    supplies = page('ConsumableConfigDyn', supplies_from, {})
    trays = page('MediaHandlingDyn', trays_from, '')
    return Snapshot(queue, supplies, network, state, paper, trays, updated=time.strftime('%H:%M:%S'))


def collect(name, verify, direct, stopped):
    try:
        queue = read_queue(name)
    except (OSError, AttributeError):
        queue = QueueInfo()
    targets = addresses(name, queue.port)
    mismatch = False
    def attempt(connection, network):
        nonlocal mismatch
        try:
            sample = query(connection, network, verify, queue, stopped)
            if sample is None:
                mismatch = True
            return sample
        except READ_ERRORS:
            return None
    for ip in targets:
        if stopped():
            break
        sample = attempt(lambda: http.client.HTTPConnection(ip, 80, timeout=2), '局域网')
        if sample:
            return sample
    if not stopped():
        try:
            connection = direct()
        except READ_ERRORS:
            connection = None
        if connection:
            sample = attempt(connection, 'WiFi Direct')
            if sample:
                return sample
    note = ('设备身份不符，请核对打印机端口。' if mismatch else
            '无法访问打印机，请检查电源、网络和设备网页。' if targets else
            '未找到设备地址，请检查 Windows 中的 HP 打印队列或已连接的直连网络。')
    return Snapshot(queue, {}, note=note, updated=time.strftime('%H:%M:%S'))
