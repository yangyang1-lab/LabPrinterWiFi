# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""HP M477fdw Windows WiFi 助手 V1.6.0，使用 Python 标准库与 Tk 9。
仅授权设备。配置设备后才启用打印机直连。
无线关联不等于 IP 可达或实际打印成功。
"""
import http.client
import socket
import base64
import secrets
import hmac
import struct
import threading
import re
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

HOST = "192.168.88.1"
PORT = 80
BASE = f"http://{HOST}"
ADAPTERS = "/IoMgmt/Adapters"
NETWORKS = "/IoMgmt/Adapters/wifi0/WifiNetworks"
ACTIVE = "/IoMgmt/Adapters/wifi0/Profiles/Active"
REFERER = BASE + "/set_config_network_Wireless.html?tab=Networking&menu=NetWireless"
# V1.2.7: actual document GET confirmed by browser capture.
DIRECT_CLIENTS_PAGE = "/set_config_directPrint.html?tab=Networking&menu=DirectWifi"
MAX_BODY = 512 * 1024
SWITCH_TIMEOUT = 60
POLL_INTERVAL = 3
SUPPORTED_MODES = {"WPA_PSK", "WPA2"}
CONTROL_TIMEOUT = 60
CONTROL_HTTP_TIMEOUT = 4
# 每个工作线程拥有独立的 TCP 出口；不修改 Windows 全局路由、地址或代理。
_control_route = threading.local()


class DirectHTTPConnection(http.client.HTTPConnection):
    """单个 socket 绑定无线网卡及其 IPv4；Windows IP_UNICAST_IF=31。"""
    def __init__(self, host, port, interface_index, source_ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self.interface_index = interface_index
        self.source_ip = source_ip

    def connect(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            # Windows 要求 IPv4 接口索引以网络字节序传入。
            sock.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_UNICAST_IF', 31),
                            struct.pack('!I', self.interface_index))
            if self.source_ip:
                sock.bind((self.source_ip, 0))
            sock.connect((self.host, self.port))
        except BaseException:
            sock.close()
            raise
        self.sock = sock


# 实机抓包的原始 XML 模板。保留原始命名空间、大小写及空格。
# 按抓包替换 SSID、PassPhrase、EncryptionType、AuthenticationMode。
# 不包含真实实验室密码。
PROFILE = (
    '<?xml version="1.0" encoding="UTF-8" ?><io:Profile  '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
    'xmlns:dd="http://www.hp.com/schemas/imaging/con/dictionaries/1.0/" '
    'xmlns:io="http://www.hp.com/schemas/imaging/con/ledm/iomgmt/2008/11/30" '
    'xmlns:wifi="http://www.hp.com/schemas/imaging/con/wifi/2009/06/26" '
    'xmlns:ipdyn="http://www.hp.com/schemas/imaging/con/ledm/internalprintdyn/2008/03/21" '
    '><io:AdapterProfile><io:WifiProfile><wifi:SSID>{ssid}</wifi:SSID> '
    '<wifi:CommunicationMode>infrastructure</wifi:CommunicationMode> '
    '<wifi:EncryptionType>{mode}</wifi:EncryptionType>'
    '<wifi:AuthenticationMode>{mode}</wifi:AuthenticationMode>'
    '<io:KeyInfo><io:WpaPassPhraseInfo><wifi:RsnEncryption>AESOrTKIP</wifi:RsnEncryption>'
    '<wifi:RsnAuthorization>autoWPA</wifi:RsnAuthorization>'
    '<wifi:PassPhrase>{password}</wifi:PassPhrase></io:WpaPassPhraseInfo>'
    '</io:KeyInfo></io:WifiProfile></io:AdapterProfile></io:Profile>'
)


def build_payload(ssid, password, mode):
    if mode not in SUPPORTED_MODES:
        raise ValueError("仅支持已抓包验证的 WPA_PSK、WPA2 配置格式。")
    if not 1 <= len(ssid.encode("utf-8")) <= 32 or any(ord(c) < 32 or ord(c) == 127 for c in ssid):
        raise ValueError("SSID 必须为 1–32 个 UTF-8 字节且不含控制字符。")
    if not 8 <= len(password) <= 63 or any(not 32 <= ord(c) <= 126 for c in password):
        raise ValueError("V1.6.0 仅支持 8–63 个可打印 ASCII 字符的 WPA/WPA2-Personal 密码。")
    return PROFILE.format(mode=mode, ssid=ssid.encode("utf-8").hex().upper(),
                          password=password.encode("utf-8").hex().upper()).encode("utf-8")


def request(method, path, body=None):
    """直接连接本地设备，不使用系统 HTTP 代理，不自动重试或跟随重定向。"""
    headers = {
        "Accept": "application/xml, text/xml, */*",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": REFERER,
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if method == "GET" and path == DIRECT_CLIENTS_PAGE:
        # Clear any previous source; only the current client-page request may supply it.
        _control_route.client_page_source = ''
        # This is a document request, not the LEDM XML API.
        headers["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        headers.pop("X-Requested-With", None)
    if method == "PUT":
        headers.update({"Content-Type": "application/x-www-form-urlencoded", "Origin": BASE})
    index = getattr(_control_route, 'index', None)
    source = getattr(_control_route, 'source', None)
    timeout = getattr(_control_route, 'timeout', 8)
    conn = (DirectHTTPConnection(HOST, PORT, index, source, timeout) if index
            else http.client.HTTPConnection(HOST, PORT, timeout=timeout))
    try:
        conn.request(method, path, body=body, headers=headers)
        if method == 'GET' and path == DIRECT_CLIENTS_PAGE:
            # Identify this query's actual TCP source. Only trust it for deduction
            # if the request used the selected WLAN interface (index is bound).
            if index:
                try:
                    _control_route.client_page_source = conn.sock.getsockname()[0]
                except (AttributeError, OSError, IndexError, TypeError):
                    _control_route.client_page_source = source or ''
        res = conn.getresponse()
        data = res.read(MAX_BODY + 1)
        if len(data) > MAX_BODY:
            raise ValueError("响应过大，已停止读取。")
        return res.status, data
    finally:
        conn.close()


def check_http(code, expected):
    if code in (401, 403):
        raise RuntimeError(f"HTTP {code}：设备要求认证或禁止访问，V1.6.0 不支持管理员认证。")
    if code not in expected:
        raise RuntimeError(f"HTTP {code}：响应不符合抓包结果，请检查 EWS 网页。")


def parse_xml(data):
    # 防止把 HTML 登录页或错误页面误认为设备 XML。
    if not data.strip():
        raise ValueError("没有收到 XML 响应。")
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("拒绝包含 DTD 或 ENTITY 的 XML。")
    root = ET.fromstring(data)
    if local(root.tag).lower() == "html":
        raise ValueError("设备返回 HTML 而非 XML，可能需要认证。")
    return root


def local(tag):
    return tag.rsplit("}", 1)[-1]


def decode_ssid(text):
    # 抓包表明 SSID 使用 HEX；若不是有效 UTF-8，保留原值。
    if re.fullmatch(r"(?:[0-9A-Fa-f]{2}){1,32}", text):
        try:
            value = bytes.fromhex(text).decode("utf-8")
            if value.isprintable():
                return value
        except UnicodeDecodeError:
            pass
    return text


# 原始状态诊断仅展示允许的字段和标签路径，
# 未知字段只显示名称，不输出未知值，避免误打印凭据或密钥。
def child(node, name):
    """仅取当前节点的直接子元素，防止混用不同适配器的状态。"""
    if node is not None:
        for item in node:
            if local(item.tag) == name:
                return item
    return None


def value(node, name):
    item = child(node, name)
    return (item.text or "").strip() if item is not None else ""


def adapter_rows(root):
    rows = []
    for node in root.iter():
        if local(node.tag) != "HardwareConfig":
            continue
        network = child(node, "WifiNetwork")
        if network is None:
            continue
        rows.append({
            "ssid": decode_ssid(value(network, "SSID")),
            "mode": value(network, "CommunicationMode"),
            "connected": value(node, "IsConnected").lower(),
            "bssid": value(network, "BSSID"),
            "channel": value(network, "Channel"),
        })
    return rows


def infrastructure_rows(root):
    return [r for r in adapter_rows(root) if r["mode"].lower() == "infrastructure"]


def associated(row, target):
    # SSID 与连接标志必须属于同一个基础设施模式适配器。
    # BSSID 缺失或为零均不判定成功。
    bssid = re.sub(r"[:-]", "", row["bssid"])
    return (row["ssid"] == target and row["connected"] == "true"
            and re.fullmatch(r"[0-9a-fA-F]{12}", bssid) is not None
            and bssid != "0" * 12)


def network_rows(root):
    rows = []
    for node in root.iter():
        if local(node.tag) != "WifiNetwork":
            continue
        rows.append({
            "ssid": decode_ssid(value(node, "SSID")),
            "channel": value(node, "Channel"),
            "mode": value(node, "CommunicationMode"),
            "signal": value(child(node, "SignalInfo"), "SignalStrength"),
            "encryption": [(x.text or "").strip() for x in node
                           if local(x.tag) == "EncryptionType"],
            "compatibility": value(node, "Compatibility"),
        })
    return rows


def infer_mode(row):
    # 依据两次实机浏览器抓包：混合 WPA/WPA2 使用 WPA_PSK；
    # 仅 WPA2 使用 WPA2。其他认证类型暂不猜测。
    types = set(row["encryption"])
    if row["mode"].lower() != "infrastructure" or not row["ssid"]:
        return None
    if not types or not types <= SUPPORTED_MODES:
        return None
    if not row["channel"].isdigit() or not 1 <= int(row["channel"]) <= 14:
        return None
    return "WPA_PSK" if "WPA_PSK" in types else "WPA2"


# ===== Windows 本机无线网络控制 =====
import ctypes as C
import hashlib
import os
import sys
import queue
import contextlib
import tkinter as tk
from tkinter import ttk, messagebox
from dataclasses import dataclass, replace

DIRECT_SSID = 'DIRECT-EXAMPLE'
DIRECT_PASSWORD = None
# 单独命名的备用配置，不覆盖用户已有的同名 SSID 配置。
DIRECT_RETRY_PROFILE = 'LabPrinterWiFi ZYY M477'
DIRECT_TEMP_PROFILE = 'LabPrinterWiFi ZYY M477 Temporary'
WLAN_MODE_TEMPORARY = 1
DRIVER_DISCONNECTED = 0x00038002
NETWORK_UNAVAILABLE = 0x0002800B
WLAN_PROFILE_USER = 2
ERROR_ALREADY_EXISTS = 183


def direct_profile_xml(profile_name=None):
    """仅在内存中生成 Windows WLAN XML；不写临时明文文件。"""
    from xml.sax.saxutils import escape
    if not DIRECT_PASSWORD:
        raise RuntimeError('请先在连接设置中配置打印机。')
    if profile_name is None:
        profile_name = DIRECT_SSID
    name = escape(DIRECT_SSID)
    key = escape(DIRECT_PASSWORD)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">'
        f'<name>{escape(profile_name)}</name><SSIDConfig><SSID>'
        f'<hex>{DIRECT_SSID.encode("utf-8").hex().upper()}</hex><name>{name}</name>'
        '</SSID></SSIDConfig><connectionType>ESS</connectionType>'
        '<connectionMode>manual</connectionMode>'
        '<MSM><security><authEncryption><authentication>WPA2PSK</authentication>'
        '<encryption>AES</encryption><useOneX>false</useOneX></authEncryption>'
        '<sharedKey><keyType>passPhrase</keyType><protected>false</protected>'
        f'<keyMaterial>{key}</keyMaterial></sharedKey></security></MSM></WLANProfile>'
    )

EXPECTED_MAC = ''
D = C.c_uint32
P = C.c_void_p

# ===== Windows 凭据管理器：按 SSID 记忆用户主动保存的密码 =====
# CRED_TYPE_GENERIC + CRED_PERSIST_LOCAL_MACHINE：当前 Windows 用户、本机持久化。
# 不读取 Windows 已保存的 WLAN 密码，不写明文文件，不使用云服务。
CRED_PREFIX = 'LabPrinterWiFi-OSS/WiFi/'
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168

class CREDENTIALW(C.Structure):
    _fields_ = [
        ('Flags', D), ('Type', D), ('TargetName', C.c_wchar_p),
        ('Comment', C.c_wchar_p), ('LastWrittenLow', D), ('LastWrittenHigh', D),
        ('CredentialBlobSize', D), ('CredentialBlob', P), ('Persist', D),
        ('AttributeCount', D), ('Attributes', P), ('TargetAlias', C.c_wchar_p),
        ('UserName', C.c_wchar_p),
    ]


class CredentialStore:
    @staticmethod
    def target(ssid):
        # SSID 区分大小写，而 Windows 凭据目标名称不一定区分大小写。
        # 使用原始 SSID 的 SHA-256 构造稳定且不会混淆大小写的目标名。
        return CRED_PREFIX + hashlib.sha256(ssid.encode('utf-8')).hexdigest()

    @staticmethod
    def _api():
        if os.name != 'nt':
            raise RuntimeError('密码记忆功能仅支持 Windows。')
        lib = C.WinDLL('Advapi32.dll', use_last_error=True)
        lib.CredWriteW.argtypes = [C.POINTER(CREDENTIALW), D]
        lib.CredWriteW.restype = C.c_int
        lib.CredReadW.argtypes = [C.c_wchar_p, D, D, C.POINTER(C.POINTER(CREDENTIALW))]
        lib.CredReadW.restype = C.c_int
        lib.CredDeleteW.argtypes = [C.c_wchar_p, D, D]
        lib.CredDeleteW.restype = C.c_int
        lib.CredFree.argtypes = [P]
        lib.CredFree.restype = None
        return lib

    @staticmethod
    def _fail(operation, code):
        return RuntimeError(f'Windows 凭据管理器{operation}失败（错误 {code}）。')

    def read(self, ssid):
        lib = self._api()
        ptr = C.POINTER(CREDENTIALW)()
        if not lib.CredReadW(self.target(ssid), CRED_TYPE_GENERIC, 0, C.byref(ptr)):
            code = C.get_last_error()
            if code == ERROR_NOT_FOUND:
                return None
            raise self._fail('读取', code)
        try:
            cred = ptr.contents
            size = cred.CredentialBlobSize
            if not cred.CredentialBlob or not 8 <= size <= 63:
                raise RuntimeError('已保存凭据格式异常，请忘记密码后重新保存。')
            # 仅支持此前已验证的 8–63 位可打印 ASCII 密码。
            password = C.string_at(cred.CredentialBlob, size).decode('ascii')
            if any(not 32 <= ord(c) <= 126 for c in password):
                raise RuntimeError('已保存凭据格式异常，请忘记密码后重新保存。')
            return password
        except UnicodeError:
            raise RuntimeError('已保存凭据格式异常，请忘记密码后重新保存。') from None
        finally:
            lib.CredFree(C.cast(ptr, P))

    def save(self, ssid, password):
        # 不能用空凭据覆盖现有记录。
        if not 8 <= len(password) <= 63 or any(not 32 <= ord(c) <= 126 for c in password):
            raise ValueError('不保存格式无效的密码。')
        lib = self._api()
        blob = C.create_string_buffer(password.encode('ascii'))
        cred = CREDENTIALW()
        cred.Type = CRED_TYPE_GENERIC
        cred.TargetName = self.target(ssid)
        cred.Comment = '实验室打印机助手：用户主动记忆的 WiFi 密码'
        cred.UserName = ssid  # Windows 凭据管理器中可识别该网络
        cred.CredentialBlobSize = len(password)
        cred.CredentialBlob = C.cast(blob, P)
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        try:
            if not lib.CredWriteW(C.byref(cred), 0):
                raise self._fail('保存', C.get_last_error())
        finally:
            C.memset(blob, 0, C.sizeof(blob))

    def forget(self, ssid):
        lib = self._api()
        if lib.CredDeleteW(self.target(ssid), CRED_TYPE_GENERIC, 0):
            return True
        code = C.get_last_error()
        if code == ERROR_NOT_FOUND:
            return False
        raise self._fail('删除', code)


class GUID(C.Structure):
    _fields_ = [('data1', D), ('data2', C.c_uint16), ('data3', C.c_uint16), ('data4', C.c_ubyte * 8)]

class IFINFO(C.Structure):
    _fields_ = [('guid', GUID), ('description', C.c_wchar * 256), ('state', D)]

class PROFILEINFO(C.Structure):
    _fields_ = [('name', C.c_wchar * 256), ('flags', D)]

class SSID(C.Structure):
    _fields_ = [('length', D), ('data', C.c_ubyte * 32)]

# 只读取官方 WLAN_CONNECTION_ATTRIBUTES 的前缀，不访问后面的字段。
class CONNPREFIX(C.Structure):
    _fields_ = [('state', D), ('mode', D), ('profile', C.c_wchar * 256), ('ssid', SSID), ('bss', D)]

class CONNPARAMS(C.Structure):
    _fields_ = [('mode', D), ('profile', C.c_wchar_p), ('ssid', P), ('bssid_list', P), ('bss', D), ('flags', D)]

@dataclass(frozen=True)
class Connection:
    state: int
    profile: str = ''
    ssid: str = ''
    bss: int = 1
    mode: int = 0

# Native WiFi: WLAN_INTF_OPCODE radio_state=4; DOT11_RADIO_STATE on=1, off=2.
RADIO_ON = 1
RADIO_OFF = 2
RADIO_OPCODE = 4
ERROR_RADIO_OFF = 0x80342002

class PHY_RADIO_STATE(C.Structure):
    _fields_ = [('index', D), ('software', D), ('hardware', D)]

class RADIO_STATE(C.Structure):
    _fields_ = [('count', D), ('phys', PHY_RADIO_STATE * 64)]

# Windows Native WiFi ACM 通知；仅采集本打印机的关联事件，不读取配置 XML/口令。
WLAN_NOTIFICATION_SOURCE_ACM = 0x00000008
ACM_SCAN_COMPLETE, ACM_SCAN_FAIL = 7, 8
ACM_CONNECTION_START, ACM_CONNECTION_COMPLETE, ACM_CONNECTION_ATTEMPT_FAIL = 9, 10, 11

class WLAN_NOTIFICATION_DATA(C.Structure):
    _fields_ = [('source', D), ('code', D), ('guid', GUID), ('size', D), ('data', P)]

class WLAN_CONNECTION_NOTICE(C.Structure):
    _fields_ = [('mode', D), ('profile', C.c_wchar * 256), ('ssid', SSID),
                ('bss', D), ('security', C.c_int), ('reason', D), ('flags', D)]

class WLAN_AVAILABLE_NETWORK(C.Structure):
    _fields_ = [('profile', C.c_wchar * 256), ('ssid', SSID), ('bss', D),
                ('bssids', D), ('connectable', C.c_int), ('reason', D),
                ('phy_count', D), ('phys', D * 8), ('more_phys', C.c_int),
                ('quality', D), ('security', C.c_int), ('auth', D),
                ('cipher', D), ('flags', D), ('reserved', D)]

class DirectAssociationError(RuntimeError):
    """电脑未成功关联打印机直连网络；此时尚未写入打印机。"""

class LocalWiFiError(RuntimeError):
    """可直接展示给使用者的本机无线前置条件异常。"""

class ControlChannelError(RuntimeError):
    """无线关联成功并不意味着打印机 HTTP 控制通道已就绪。"""


class DHCPConfigurationError(ControlChannelError):
    """控制 WLAN 的 DHCP 关闭且无有效 IPv4，等待用户确认设置。"""


class WLANError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = int(code)


class WLAN:
    def __init__(self):
        if os.name != 'nt':
            raise RuntimeError('自动连接功能仅支持 Windows。')
        self.lib = C.WinDLL('wlanapi.dll')
        specs = {
            'WlanOpenHandle': [D, P, C.POINTER(D), C.POINTER(P)],
            'WlanCloseHandle': [P, P],
            'WlanEnumInterfaces': [P, P, C.POINTER(P)],
            'WlanGetProfileList': [P, C.POINTER(GUID), P, C.POINTER(P)],
            'WlanSetProfile': [P, C.POINTER(GUID), D, C.c_wchar_p, C.c_wchar_p, C.c_int, P, C.POINTER(D)],
            'WlanQueryInterface': [P, C.POINTER(GUID), D, P, C.POINTER(D), C.POINTER(P), P],
            'WlanSetInterface': [P, C.POINTER(GUID), D, D, P, P],
            'WlanConnect': [P, C.POINTER(GUID), C.POINTER(CONNPARAMS), P],
            'WlanDisconnect': [P, C.POINTER(GUID), P],
            'WlanScan': [P, C.POINTER(GUID), C.POINTER(SSID), P, P],
            'WlanGetAvailableNetworkList': [P, C.POINTER(GUID), D, P, C.POINTER(P)],
            'WlanRegisterNotification': [P, D, C.c_int, P, P, P, C.POINTER(D)],
            'WlanReasonCodeToString': [D, D, C.c_wchar_p, P],
        }
        for name, args in specs.items():
            f = getattr(self.lib, name); f.argtypes = args; f.restype = D
        self.lib.WlanFreeMemory.argtypes = [P]
        self.lib.WlanFreeMemory.restype = None
        self._notice_cb = None
        self.h = P(); version = D()
        self.check(self.lib.WlanOpenHandle(2, None, C.byref(version), C.byref(self.h)), 'WlanOpenHandle')

    @staticmethod
    def check(code, name):
        if code:
            code = int(code) & 0xFFFFFFFF
            tip = ''
            if code == ERROR_RADIO_OFF:
                raise WLANError(code, '本机 WiFi 开关已关闭或正在关闭，请开启 WiFi 后重试（0x80342002）。')
            if code == 5:
                tip = '。访问被拒绝；Windows 11 可在设置→隐私和安全性→位置检查 WLAN API 权限，或使用手动直连模式'
            if code == 1062:
                tip = '。请检查 WLAN AutoConfig 服务'
            raise WLANError(code, f'{name} Windows 错误 {code}{tip}')

    def __enter__(self): return self
    def __exit__(self, *_):
        try:
            if self._notice_cb is not None:
                self.lib.WlanRegisterNotification(self.h, 0, 0, None, None, None, None)
        finally:
            self.lib.WlanCloseHandle(self.h, None)
            self._notice_cb = None

    def _list(self, struct, call):
        ptr = P()
        self.check(call(C.byref(ptr)), struct.__name__)
        try:
            n = D.from_address(ptr.value).value
            if n > 10000:
                raise RuntimeError('Windows 返回异常列表长度。')
            return [struct.from_buffer_copy(C.string_at(ptr.value + 8 + i*C.sizeof(struct), C.sizeof(struct))) for i in range(n)]
        finally:
            self.lib.WlanFreeMemory(ptr)

    def interfaces(self):
        return self._list(IFINFO, lambda p: self.lib.WlanEnumInterfaces(self.h, None, p))

    def profiles(self, iface):
        return [x.name for x in self._list(PROFILEINFO, lambda p: self.lib.WlanGetProfileList(self.h, C.byref(iface.guid), None, p))]

    def ensure_direct_profile(self, iface, profile_name=None):
        """仅添加缺失的当前用户 profile，绝不覆盖已有密码或组策略配置。"""
        if profile_name is None:
            profile_name = DIRECT_SSID
        if profile_name not in (DIRECT_SSID, DIRECT_RETRY_PROFILE):
            raise ValueError('不允许创建其他 WLAN 配置。')
        if profile_name in self.profiles(iface):
            return False
        reason = D()
        code = self.lib.WlanSetProfile(self.h, C.byref(iface.guid), WLAN_PROFILE_USER,
                                       direct_profile_xml(profile_name), None, 0, None, C.byref(reason))
        if code == ERROR_ALREADY_EXISTS and profile_name in self.profiles(iface):
            return False
        self.check(code, f'WlanSetProfile（直连配置，原因码 {reason.value}）')
        if profile_name not in self.profiles(iface):
            raise RuntimeError('Windows 未报告已创建的打印机直连配置，请检查 WLAN 服务或系统策略。')
        return True

    def notices(self, iface):
        """ACM 回调只入队；句柄关闭前保留回调对象，避免 ctypes 回调被回收。"""
        events = queue.Queue()
        guid = bytes(iface.guid)
        callback_type = C.WINFUNCTYPE(None, C.POINTER(WLAN_NOTIFICATION_DATA), P)
        def callback(ptr, context):
            try:
                item = ptr.contents
                if item.source != WLAN_NOTIFICATION_SOURCE_ACM or bytes(item.guid) != guid:
                    return
                if item.code in (ACM_SCAN_COMPLETE, ACM_SCAN_FAIL):
                    events.put((int(item.code), '', 0))
                elif item.code in (ACM_CONNECTION_START, ACM_CONNECTION_COMPLETE, ACM_CONNECTION_ATTEMPT_FAIL):
                    if not item.data or item.size < C.sizeof(WLAN_CONNECTION_NOTICE):
                        return
                    row = WLAN_CONNECTION_NOTICE.from_buffer_copy(C.string_at(item.data, C.sizeof(WLAN_CONNECTION_NOTICE)))
                    if row.ssid.length > 32:
                        return
                    ssid = bytes(row.ssid.data[:row.ssid.length]).decode('utf-8', errors='replace')
                    if ssid != DIRECT_SSID:
                        return
                    # 临时连接的配置名可以为空。只按模式和目标 SSID 标记，不读取 XML。
                    if row.mode == WLAN_MODE_TEMPORARY:
                        events.put((int(item.code), DIRECT_TEMP_PROFILE, int(row.reason)))
                    elif row.profile in (DIRECT_SSID, DIRECT_RETRY_PROFILE):
                        events.put((int(item.code), row.profile, int(row.reason)))
            except Exception:
                # 不允许异常穿过 Windows 回调边界。
                return
        self._notice_cb = callback_type(callback)
        code = self.lib.WlanRegisterNotification(self.h, WLAN_NOTIFICATION_SOURCE_ACM, 0,
                                                 C.cast(self._notice_cb, P), None, None, None)
        self.check(code, 'WlanRegisterNotification')
        return events

    def scan_direct(self, iface):
        # 广播名称已知；仅发起针对该 SSID 的主动扫描，不收集其他网络名称。
        raw = DIRECT_SSID.encode('utf-8')
        target = SSID(); target.length = len(raw); target.data[:len(raw)] = raw
        self.check(self.lib.WlanScan(self.h, C.byref(iface.guid), C.byref(target), None, None), 'WlanScan')

    def available_direct(self, iface):
        rows = self._list(WLAN_AVAILABLE_NETWORK, lambda ptr: self.lib.WlanGetAvailableNetworkList(
            self.h, C.byref(iface.guid), 0, None, ptr))
        return [(int(r.quality), bool(r.connectable), int(r.reason), int(r.auth), int(r.cipher)) for r in rows
                if r.ssid.length <= 32 and bytes(r.ssid.data[:r.ssid.length]) == DIRECT_SSID.encode('utf-8')]

    def reason_text(self, reason):
        if not reason:
            return '未提供失败原因'
        buf = C.create_unicode_buffer(512)
        if self.lib.WlanReasonCodeToString(reason, len(buf), buf, None) == 0:
            return ' '.join(buf.value.split())[:400] or '未提供原因文本'
        return '未提供原因文本'

    def query(self, iface, opcode, struct):
        ptr = P(); n = D()
        self.check(self.lib.WlanQueryInterface(self.h, C.byref(iface.guid), opcode, None, C.byref(n), C.byref(ptr), None), 'WlanQueryInterface')
        try:
            if n.value < C.sizeof(struct): raise RuntimeError('Windows 返回的 WLAN 状态长度异常。')
            return struct.from_buffer_copy(C.string_at(ptr, C.sizeof(struct)))
        finally:
            self.lib.WlanFreeMemory(ptr)

    def radio_states(self, iface):
        x = self.query(iface, RADIO_OPCODE, RADIO_STATE)
        if not 1 <= x.count <= 64:
            raise RuntimeError('Windows 未报告有效的无线电状态。')
        rows = tuple((int(p.index), int(p.software), int(p.hardware)) for p in x.phys[:x.count])
        if len({r[0] for r in rows}) != len(rows):
            raise RuntimeError('Windows 返回重复的无线 PHY 索引。')
        return rows

    def set_radio(self, iface, index, software):
        # Hardware state is ignored by WlanSetInterface; never try to override hardware.
        x = PHY_RADIO_STATE(index, software, 0)
        self.check(self.lib.WlanSetInterface(self.h, C.byref(iface.guid), RADIO_OPCODE,
                                            C.sizeof(x), C.byref(x), None), 'WlanSetInterface')

    def current(self, iface):
        # 状态与连接属性为两次独立查询，期间可能恰好断开。
        # ERROR_INVALID_STATE (5023) 时重新读取状态，避免把过渡状态误报为故障。
        for attempt in range(3):
            state = self.query(iface, 6, D).value
            if state not in (1, 2):
                return Connection(state)
            try:
                x = self.query(iface, 7, CONNPREFIX)
            except WLANError as exc:
                if exc.code != 5023 or attempt == 2:
                    raise
                time.sleep(0.15)
                continue
            if x.state not in (1, 2):
                return Connection(x.state)
            if x.ssid.length > 32:
                raise RuntimeError('Windows 返回异常 SSID 长度。')
            # 非 UTF-8 SSID 不能可靠同步，但原 profile 仍可用于恢复。
            ssid = bytes(x.ssid.data[:x.ssid.length]).decode('utf-8', errors='replace')
            return Connection(x.state, x.profile, ssid, x.bss, x.mode)

    def connect(self, iface, profile, bss=1):
        p = CONNPARAMS(0, profile, None, None, bss, 2 if bss == 2 else 0)
        self.check(self.lib.WlanConnect(self.h, C.byref(iface.guid), C.byref(p), None), 'WlanConnect')

    def connect_temporary_direct(self, iface):
        # WlanConnect 的 temporary_profile 模式接收 XML，不调用 WlanSetProfile。
        p = CONNPARAMS(WLAN_MODE_TEMPORARY, direct_profile_xml(DIRECT_TEMP_PROFILE),
                       None, None, 1, 0)
        self.check(self.lib.WlanConnect(self.h, C.byref(iface.guid), C.byref(p), None), 'WlanConnect')
        self._temporary_direct_guid = bytes(iface.guid)

    def disconnect(self, iface):
        self.check(self.lib.WlanDisconnect(self.h, C.byref(iface.guid), None), 'WlanDisconnect')


def wait_local(wlan, iface, predicate, timeout=35):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = wlan.current(iface)
        if predicate(last): return last
        time.sleep(1)
    raise RuntimeError('等待电脑无线网络状态超时。请检查 Windows WiFi 列表。')


def printer_matches(root):
    if not EXPECTED_MAC or not DIRECT_SSID:
        return False
    # 限定已配置的打印机，不仅仅依赖默认 IP。
    for node in root.iter():
        if local(node.tag) != 'HardwareConfig': continue
        net = child(node, 'WifiNetwork')
        mac = re.sub(r'[:-]', '', value(node, 'MacAddress')).lower()
        if mac == EXPECTED_MAC and decode_ssid(value(net, 'SSID')) == DIRECT_SSID:
            return True
    return False


def read_printer(log):
    code, data = request('GET', ADAPTERS)
    check_http(code, {200})
    root = parse_xml(data)
    if not printer_matches(root):
        raise RuntimeError('设备身份与已配置的打印机不一致，已停止操作。')
    return root


def connected_direct_endpoint():
    """只使用已经关联的直连网卡，不启动控制流程、不连接或修复 WLAN。"""
    with WLAN() as wlan:
        for iface in wlan.interfaces():
            try:
                if direct_linked(wlan.current(iface)):
                    index = interface_index(iface)
                    return lambda: DirectHTTPConnection(HOST, PORT, index, None, 2)
            except (OSError, RuntimeError):
                continue
    return None


def read_device_snapshot(stopped):
    import device_status
    from file_print import M477
    if not EXPECTED_MAC:
        return device_status.Snapshot(device_status.read_queue(M477), {},
            note='如需查询耗材，请在「连接设置」中配置打印机。')
    return device_status.collect(M477, printer_matches, connected_direct_endpoint, stopped)


def sample_direct_supplies():
    """Opportunistic read inside an existing verified, bound query session only."""
    import device_status as ds
    index = getattr(_control_route, 'index', None)
    source = getattr(_control_route, 'source', None)
    if not index:
        return None
    conn = lambda: DirectHTTPConnection(HOST, PORT, index, source, 2)
    try:
        page = ds.fetch(conn, '/DevMgmt/ConsumableConfigDyn.xml')
        if page.tag == 'ConsumableConfigDyn':
            return ds.supplies_from(page)
    except ds.READ_ERRORS:
        pass
    return None


def interface_index(iface):
    """将 WLAN GUID 转成 Windows IPv4 接口索引，不依赖本地化网卡名称。"""
    api = C.WinDLL('iphlpapi.dll')
    to_luid = api.ConvertInterfaceGuidToLuid
    to_luid.argtypes = [C.POINTER(GUID), C.POINTER(C.c_uint64)]
    to_luid.restype = D
    to_index = api.ConvertInterfaceLuidToIndex
    to_index.argtypes = [C.POINTER(C.c_uint64), C.POINTER(D)]
    to_index.restype = D
    luid = C.c_uint64(); index = D()
    WLAN.check(to_luid(C.byref(iface.guid), C.byref(luid)), 'ConvertInterfaceGuidToLuid')
    WLAN.check(to_index(C.byref(luid), C.byref(index)), 'ConvertInterfaceLuidToIndex')
    if not 0 < index.value < (1 << 24):
        raise RuntimeError('Windows 未报告有效的 IPv4 接口索引。')
    return index.value


def read_direct_ipv4(index, timeout=6):
    """仅查询选定 WLAN 的 IPv4，不修改 DHCP、静态地址或系统路由。"""
    if not isinstance(index, int) or not 0 < index < (1 << 24):
        raise ValueError('无效的无线接口索引。')
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$rows = @(Get-NetIPAddress -InterfaceIndex INDEX_VALUE -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object {
    [PSCustomObject]@{ip=$_.IPAddress;prefix=[int]$_.PrefixLength;state=[string]$_.AddressState}
})
ConvertTo-Json -InputObject $rows -Depth 3 -Compress
""".replace('INDEX_VALUE', str(index))
    exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    proc = subprocess.run([exe,'-NoLogo','-NoProfile','-NonInteractive','-Command',script],
                          capture_output=True, timeout=timeout, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode:
        raise RuntimeError('Windows IPv4 查询失败。')
    rows = json.loads(proc.stdout.decode('utf-8-sig'))
    if not isinstance(rows, list):
        raise ValueError('Windows IPv4 数据格式异常。')
    return rows


def direct_ipv4_summary(rows):
    """挑选选定网卡的可用 IPv4，优先与打印机同网段；忽略 APIPA 等。"""
    host = ipaddress.IPv4Address(HOST)
    valid = []; descriptions = []
    for row in rows:
        try:
            ip = ipaddress.IPv4Address(row['ip'])
            prefix = int(row['prefix'])
            net = ipaddress.IPv4Network((ip, prefix), strict=False)
            state = str(row.get('state', ''))
        except (ValueError, TypeError, KeyError):
            continue
        descriptions.append(f'{ip}/{prefix} ({state or "未知状态"})')
        if (state.casefold() not in ('preferred', '4') or ip.is_link_local or ip.is_unspecified
                or ip.is_loopback or ip.is_multicast or ip == host
                or ip == ipaddress.IPv4Address('255.255.255.255')):
            continue
        valid.append((host in net, prefix, str(ip)))
    # 在有多个地址时优先同网段、最具体前缀。若只有异网段地址，仍可使用绑定接口测试。
    valid.sort(reverse=True)
    source = valid[0][2] if valid else None
    onlink = bool(valid and valid[0][0])
    return source, onlink, '；'.join(descriptions) or '未报告 IPv4'


def transport_error(exc):
    # 不记录服务器响应体、请求体、密码；保留诊断所需的异常类型及系统错误号。
    code = getattr(exc, 'winerror', None) or getattr(exc, 'errno', None)
    return f'{type(exc).__name__}（错误码 {code}）' if code is not None else type(exc).__name__


@contextlib.contextmanager
def direct_route(wlan, iface, log):
    """绑定仅在本次控制任务内生效，结束立即清理，再恢复原网络。"""
    index = None
    try:
        index = interface_index(iface)
        log(f'控制网卡 IPv4 接口索引：{index}；HTTP 将绑定该无线网卡。')
    except (RuntimeError, OSError, AttributeError) as exc:
        log(f'无法取得控制网卡索引（{transport_error(exc)}）；使用原有系统路由，仍验证打印机身份。')
    _control_route.index = index
    _control_route.source = None
    try:
        yield index
    finally:
        _control_route.index = None
        _control_route.source = None
        _control_route.timeout = 8


# ===== V1.2.8/9: 只在自动直连模式恢复尚未取得有效 IPv4 的选定 WLAN =====
DHCP_GRACE = 22  # 首次启动或无线驱动初始化时，允许正常 DHCP 稍慢
DHCP_REPAIR_LIMIT = 135
DHCP_TEMP_LIMIT = 180  # additional backup, temporary enable and first DHCP lease
DHCP_RENEW_TIMEOUT = 20


def report_progress(callback, text):
    if callback is not None:
        callback(text)


def read_direct_dhcp(index, timeout=6):
    """只读查询实际控制 WLAN 的 IPv4 DHCP 开关与接口名称；未知不等于关闭。"""
    if not isinstance(index, int) or not 0 < index < (1 << 24):
        raise ValueError('无效的无线接口索引。')
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$rows = @(Get-NetIPInterface -InterfaceIndex INDEX_VALUE -AddressFamily IPv4 -ErrorAction Stop)
if ($rows.Count -ne 1) { throw 'Unconfirmed IPv4 interface' }
$row = $rows[0]
$result = @{index=[int]$row.InterfaceIndex;alias=[string]$row.InterfaceAlias;dhcp=[string]$row.Dhcp}
ConvertTo-Json -InputObject $result -Compress
""".replace('INDEX_VALUE', str(index))
    exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    proc = subprocess.run([exe, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
                          capture_output=True, timeout=timeout,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if proc.returncode:
        raise RuntimeError('Windows DHCP 状态查询失败。')
    result = json.loads(proc.stdout.decode('utf-8-sig'))
    if not isinstance(result, dict) or result.get('index') != index:
        raise ValueError('DHCP 查询结果接口不一致。')
    alias = str(result.get('alias') or '').strip().replace('\r', ' ').replace('\n', ' ')[:80]
    state = str(result.get('dhcp', '')).strip().casefold()
    return (state if state in ('enabled', 'disabled') else 'unknown'), alias


def dhcp_setting_advice(index, alias=''):
    name = f'{alias}（接口 {index}）' if alias else f'无线接口 {index}'
    return (f'检测到控制无线网卡 {name} 未启用 IPv4 DHCP，且当前没有可用 IPv4 地址。'
            '\n请先确认此网卡不需要固定 IP，如原有静态配置请记录并征得授权。'
            '\n1. Win + R，输入 ncpa.cpl 并回车。'
            f'\n2. 右键对应的无线网卡 {name}，选择属性。'
            '\n3. 双击 Internet 协议版本 4（TCP/IPv4），选择“自动获得 IP 地址”，确定后重试。'
            '\n未勾选临时 DHCP 选项时，软件不会修改 DHCP 开关或静态 IP。勾选后仅在确有需要时弹出 Windows 管理员授权窗口。请勿修改有线网卡。')


# ===== V1.3.1 opt-in: temporary IPv4 DHCP (ActiveStore only) =====
def is_windows_admin():
    try:
        return os.name == 'nt' and bool(C.windll.shell32.IsUserAnAdmin())
    except (OSError, AttributeError):
        return False


def pending_dhcp_backup():
    from pathlib import Path
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise RuntimeError('未确认本机 LocalAppData，不能安全保存恢复记录。')
    return Path(base) / 'LabPrinterWiFi_OSS' / 'dhcp_pending.json'


def wlan_guid_text(iface):
    import uuid
    return str(uuid.UUID(bytes_le=C.string_at(C.byref(iface.guid), 16)))


def dhcp_ps_identity(index, guid):
    """Only integer interface index and canonical UUID may be inserted into PowerShell."""
    import uuid
    if type(index) is not int or not 0 < index < (1 << 24):
        raise ValueError('无效的无线接口索引。')
    guid = str(uuid.UUID(guid))
    return r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$idx = INDEX_VALUE
$adapter = @(Get-NetAdapter -IncludeHidden -ErrorAction Stop | Where-Object {$_.ifIndex -eq $idx})
if ($adapter.Count -ne 1 -or [guid]$adapter[0].InterfaceGuid -ne [guid]'GUID_VALUE') {
    throw 'WLAN identity mismatch'
}
""".replace('INDEX_VALUE',str(index)).replace('GUID_VALUE',guid)


def run_dhcp_ps(script, timeout=18):
    exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32',
                       'WindowsPowerShell','v1.0','powershell.exe')
    proc = subprocess.run([exe,'-NoLogo','-NoProfile','-NonInteractive','-Command',script],
                          capture_output=True, timeout=timeout,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode:
        raise RuntimeError('Windows 未确认无线 IPv4 配置操作（可能受权限、驱动或策略限制）。')
    return proc.stdout.decode('utf-8-sig')


def dhcp_snapshot_script(index, guid):
    """Generate a read-only snapshot script for the selected interface."""
    return dhcp_ps_identity(index,guid)+r"""
function ReadStore($store) {
    $ifs = @(Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -PolicyStore $store -ErrorAction Stop)
    if ($ifs.Count -ne 1) { throw 'IPv4 interface not unique' }
    $i = $ifs[0]
    try {
        $addresses = @(Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -PolicyStore $store -ErrorAction Stop)
    } catch {
        if ($_.FullyQualifiedErrorId -notlike 'CmdletizationQuery_NotFound*') { throw }
        $addresses = @()
    }
    try {
        $routeRows = @(Get-NetRoute -InterfaceIndex $idx -AddressFamily IPv4 -PolicyStore $store -ErrorAction Stop)
    } catch {
        if ($_.FullyQualifiedErrorId -notlike 'CmdletizationQuery_NotFound*') { throw }
        $routeRows = @()
    }
    $ips = @($addresses | ForEach-Object {
            @{ip=[string]$_.IPAddress;prefix=[int]$_.PrefixLength;origin=[string]$_.PrefixOrigin;
              suffix=[string]$_.SuffixOrigin;skip=[bool]$_.SkipAsSource}
        })
    $routes = @($routeRows |
        Where-Object {$_.Protocol -ne 'Local' -or $_.NextHop -ne '0.0.0.0'} |
        ForEach-Object {
            @{prefix=[string]$_.DestinationPrefix;hop=[string]$_.NextHop;
              metric=[int]$_.RouteMetric;protocol=[string]$_.Protocol}
        })
    @{dhcp=[string]$i.Dhcp;autoMetric=[string]$i.AutomaticMetric;metric=[int]$i.InterfaceMetric;
      ips=$ips;routes=$routes}
}
$dns = @(Get-DnsClientServerAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction Stop)
if ($dns.Count -ne 1) { throw 'DNS state not unique' }
$result = @{index=$idx;guid=[string]$adapter[0].InterfaceGuid;alias=[string]$adapter[0].Name;
    active=(ReadStore 'ActiveStore');persistent=(ReadStore 'PersistentStore');
    dns=@($dns[0].ServerAddresses)}
ConvertTo-Json -InputObject $result -Depth 7 -Compress
"""


def read_temporary_dhcp_config(index, guid):
    import uuid
    raw = json.loads(run_dhcp_ps(dhcp_snapshot_script(index,guid)))
    if raw.get('index') != index or uuid.UUID(raw['guid']) != uuid.UUID(guid):
        raise RuntimeError('无线网卡身份快照不匹配，未继续。')
    # Normalize and strictly validate the subset we can restore. No shell strings from raw data.
    def store(x):
        dhcp=str(x['dhcp']).casefold()
        auto=str(x['autoMetric']).casefold()
        metric=int(x['metric'])
        if dhcp not in ('enabled','disabled') or auto not in ('enabled','disabled') or metric<0:
            raise ValueError('IPv4 配置状态未确认。')
        ips=[]
        for p in x['ips']:
            addr=ipaddress.IPv4Address(p['ip'])
            prefix=int(p['prefix'])
            if not 0<=prefix<=32 or type(p['skip']) is not bool:
                raise ValueError('IPv4 参数异常。')
            ips.append({'ip':str(addr),'prefix':prefix,'origin':str(p['origin']).casefold(),
                        'suffix':str(p['suffix']).casefold(),'skip':p['skip']})
        routes=[]
        for r in x['routes']:
            metric_r=int(r['metric'])
            if not 0<=metric_r<=65535:
                raise ValueError('路由指标异常。')
            routes.append({'prefix':str(ipaddress.IPv4Network(r['prefix'])),
                           'hop':str(ipaddress.IPv4Address(r['hop'])),
                           'metric':metric_r,'protocol':str(r['protocol']).casefold()})
        return {'dhcp':dhcp,'autoMetric':auto,'metric':None if auto=='enabled' else metric,
                'ips':sorted(ips,key=lambda r:(r['ip'],r['prefix'])),
                'routes':sorted(routes,key=lambda r:(r['prefix'],r['hop'],r['metric']))}
    return {'index':index,'guid':str(uuid.UUID(guid)),
            'alias':str(raw.get('alias') or '')[:80],
            'active':store(raw['active']),'persistent':store(raw['persistent']),
            'dns':[str(ipaddress.IPv4Address(p)) for p in raw['dns'] if p not in (None,'')]}


def static_dhcp_restore_plan(cfg):
    """Fail closed for multi-address, custom routes, active-only static changes or unknown origins."""
    a=cfg['active']; p=cfg['persistent']
    if a['dhcp']!='disabled' or p['dhcp']!='disabled':
        raise RuntimeError('DHCP 活动与持久状态不一致或并未关闭，跳过临时修改。')
    def manual_ips(x, persistent=False):
        result=[]
        for row in x['ips']:
            if row['origin']=='manual' and row['suffix']=='manual' and not row['skip']:
                ip=ipaddress.IPv4Address(row['ip'])
                if ip.is_unspecified or ip.is_loopback or ip.is_multicast or int(ip)==0xffffffff:
                    raise RuntimeError('不支持该静态 IPv4，保留现有设置。')
                result.append(row)
            elif not persistent and ipaddress.IPv4Address(row['ip']).is_link_local and row['origin']!='manual' and not row['skip']:
                # APIPA dynamically self-assigned address is not a static configuration.
                continue
            else:
                raise RuntimeError('存在特殊 IPv4 地址或来源，不能安全自动恢复。')
        return result
    ips=manual_ips(a)
    if len(ips)>1 or ips!=manual_ips(p,True):
        raise RuntimeError('无线网卡存在多个静态 IPv4 或临时配置与持久配置不一致，未修改。')
    if a['routes']!=p['routes'] or len(a['routes'])>1:
        raise RuntimeError('无线网卡存在复杂路由或临时路由，未修改。')
    route=a['routes'][0] if a['routes'] else None
    if route:
        if (not ips or route['prefix']!='0.0.0.0/0' or route['protocol']!='netmgmt' or
                route['hop']=='0.0.0.0' or ipaddress.IPv4Address(route['hop']) not in
                ipaddress.IPv4Network((ips[0]['ip'],ips[0]['prefix']),strict=False)):
            raise RuntimeError('无线网卡存在特殊默认网关或自定义路由，未修改。')
    if (a['autoMetric'],a['metric'])!=(p['autoMetric'],p['metric']):
        raise RuntimeError('无线网卡活动与持久接口跃点设置不一致，未修改。')
    return {'address':ips[0] if ips else None,'gateway':route}


def temporary_dhcp_script(cfg, action, plan=None):
    """Use ActiveStore explicitly; never change DNS configuration or persistent settings."""
    index=cfg['index']; guid=cfg['guid']
    prefix=dhcp_ps_identity(index,guid)
    if action=='enable':
        # Verify the current state immediately before dispatching the only write.
        body=r"""
$ipif = @(Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -PolicyStore ActiveStore -ErrorAction Stop)
if ($ipif.Count -ne 1 -or $ipif[0].Dhcp -ne 'Disabled') { throw 'DHCP changed before operation' }
& (Join-Path ([Environment]::SystemDirectory) 'netsh.exe') interface ipv4 set address "name=$idx" source=dhcp store=active | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'DHCP enable failed' }
"""
    elif action=='restore':
        if plan is None:
            raise ValueError('缺少恢复方案。')
        if plan['address'] is not None:
            ip=ipaddress.IPv4Address(plan['address']['ip'])
            network=ipaddress.IPv4Network((ip,int(plan['address']['prefix'])),strict=False)
            gateway=plan['gateway']
            gw_args='gateway=none'
            if gateway is not None:
                gw=ipaddress.IPv4Address(gateway['hop'])
                metric=int(gateway['metric'])
                if gw not in network or not 0<=metric<=65535:
                    raise ValueError('网关恢复参数异常。')
                gw_args=f'gateway={gw} gwmetric={metric}'
            body=(f'\n& (Join-Path ([Environment]::SystemDirectory) \'netsh.exe\') interface ipv4 set address '
                  f'"name=$idx" source=static address={ip} mask={network.netmask} {gw_args} store=active | Out-Null\n'
                  "if ($LASTEXITCODE -ne 0) { throw 'Static IPv4 restore failed' }\n")
        else:
            # Original had no manually set IPv4. Disable only ActiveStore DHCP,
            # then remove only DHCP-origin residual addresses and routes, never
            # arbitrary/manual entries.
            body=r"""
Set-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -PolicyStore ActiveStore -Dhcp Disabled -Confirm:$false -ErrorAction Stop
$leases = @(Get-NetIPAddress -AddressFamily IPv4 -PolicyStore ActiveStore -ErrorAction Stop |
    Where-Object {$_.InterfaceIndex -eq $idx -and $_.PrefixOrigin -eq 'Dhcp'})
foreach ($lease in $leases) {
    Remove-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -IPAddress $lease.IPAddress -PrefixOrigin Dhcp -PolicyStore ActiveStore -Confirm:$false -ErrorAction Stop
}
$leaseRoutes = @(Get-NetRoute -AddressFamily IPv4 -PolicyStore ActiveStore -ErrorAction Stop |
    Where-Object {$_.InterfaceIndex -eq $idx -and $_.Protocol -eq 'Dhcp'})
foreach ($route in $leaseRoutes) {
    Remove-NetRoute -InterfaceIndex $idx -AddressFamily IPv4 -DestinationPrefix $route.DestinationPrefix -NextHop $route.NextHop -Protocol Dhcp -PolicyStore ActiveStore -Confirm:$false -ErrorAction Stop
}
"""
    else:
        raise ValueError('未知 DHCP 操作。')
    return prefix+body

def temporary_dhcp_command(cfg, action, plan=None):
    run_dhcp_ps(temporary_dhcp_script(cfg,action,plan),timeout=20)


def verify_original_dhcp_config(original, current, plan):
    """Verify static configuration and effective IPv4 DNS, not the volatile APIPA value."""
    if (current['guid']!=original['guid'] or current['index']!=original['index'] or
            current['persistent']!=original['persistent'] or current['dns']!=original['dns']):
        return False
    try:
        return static_dhcp_restore_plan(current)==plan
    except (RuntimeError,ValueError,KeyError,TypeError):
        return False


def launch_elevated_dhcp(script):
    """Request UAC for the system PowerShell only. Never restart the GUI elevated."""
    if os.name != 'nt':
        raise RuntimeError('临时 DHCP 授权仅支持 Windows。')
    from ctypes import wintypes as W
    class SHELLEXECUTEINFO(C.Structure):
        _fields_=[('cbSize',W.DWORD),('fMask',W.ULONG),('hwnd',W.HWND),
                  ('lpVerb',W.LPCWSTR),('lpFile',W.LPCWSTR),('lpParameters',W.LPCWSTR),
                  ('lpDirectory',W.LPCWSTR),('nShow',C.c_int),('hInstApp',W.HINSTANCE),
                  ('lpIDList',C.c_void_p),('lpClass',W.LPCWSTR),('hkeyClass',W.HKEY),
                  ('dwHotKey',W.DWORD),('hIconOrMonitor',W.HANDLE),('hProcess',W.HANDLE)]
    kernel=C.WinDLL('kernel32',use_last_error=True)
    kernel.GetSystemDirectoryW.argtypes=[W.LPWSTR,W.UINT]
    kernel.GetSystemDirectoryW.restype=W.UINT
    buf=C.create_unicode_buffer(32768)
    n=kernel.GetSystemDirectoryW(buf,len(buf))
    if not 0<n<len(buf):
        raise RuntimeError('无法确认 Windows 系统目录，未申请权限。')
    exe=os.path.join(buf.value,'WindowsPowerShell','v1.0','powershell.exe')
    argument=base64.b64encode(script.encode('utf-16le')).decode('ascii')
    params=subprocess.list2cmdline(['-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',argument])
    if len(params)+len(exe)>30000:
        raise RuntimeError('DHCP 授权参数过长，未申请权限。')
    info=SHELLEXECUTEINFO()
    info.cbSize=C.sizeof(info); info.fMask=0x40|0x100
    info.lpVerb='runas'; info.lpFile=exe; info.lpParameters=params
    info.lpDirectory=buf.value; info.nShow=0
    shell=C.WinDLL('shell32',use_last_error=True)
    shell.ShellExecuteExW.argtypes=[C.POINTER(SHELLEXECUTEINFO)]
    shell.ShellExecuteExW.restype=W.BOOL
    kernel.CloseHandle.argtypes=[W.HANDLE]; kernel.CloseHandle.restype=W.BOOL
    ole=C.WinDLL('ole32')
    ole.CoInitializeEx.argtypes=[C.c_void_p,W.DWORD]; ole.CoInitializeEx.restype=C.c_long
    initialized=ole.CoInitializeEx(None,2|4) in (0,1)
    try:
        if not shell.ShellExecuteExW(C.byref(info)):
            code=C.get_last_error()
            if code==1223:
                raise RuntimeError('用户取消了 Windows 管理员权限申请，未修改 DHCP。')
            raise RuntimeError(f'Windows 未允许启动 DHCP 授权助手（错误 {code}）。')
        if info.hProcess:
            kernel.CloseHandle(info.hProcess)
    finally:
        if initialized:
            ole.CoUninitialize()


def elevated_dhcp_script(original,plan,port,token):
    """Fixed one-shot worker; no external scripts, filenames, or received commands."""
    if type(port) is not int or not 1<=port<=65535 or len(token)!=32:
        raise ValueError('授权通道参数异常。')
    if static_dhcp_restore_plan(original)!=plan:
        raise ValueError('恢复方案与原配置不一致。')
    # Only fixed code and validated literals; the JSON is data, never evaluated.
    expected=base64.b64encode(json.dumps(original,ensure_ascii=True).encode('utf-8')).decode('ascii')
    encoded_token=base64.b64encode(token).decode('ascii')
    preamble=r"""
$ErrorActionPreference = 'Stop'
$env:PSModulePath = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\Modules'
$expected = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('EXPECTED_VALUE')) | ConvertFrom-Json
$token = [Convert]::FromBase64String('TOKEN_VALUE')
""".replace('EXPECTED_VALUE',expected).replace('TOKEN_VALUE',encoded_token)
    blocks=('$snapshot = {\n'+dhcp_snapshot_script(original['index'],original['guid'])+'\n}\n'
            '$enable = {\n'+temporary_dhcp_script(original,'enable')+'\n}\n'
            '$restore = {\n'+temporary_dhcp_script(original,'restore',plan)+'\n}\n')
    worker=r"""
function IPKey($rows,$ignoreAPIPA) {
    $lines = @($rows | Where-Object {$_ -ne $null} | ForEach-Object {
        if (-not ($ignoreAPIPA -and $_.ip -like '169.254.*' -and $_.origin -ne 'manual' -and -not $_.skip)) {
            "$($_.ip)|$($_.prefix)|$($_.origin)|$($_.suffix)|$($_.skip)"
        }
    } | Sort-Object)
    $lines -join ';'
}
function RouteKey($rows) {
    @($rows | Where-Object {$_ -ne $null} | ForEach-Object {
        "$($_.prefix)|$($_.hop)|$($_.metric)|$($_.protocol)"
    } | Sort-Object) -join ';'
}
function StoreKey($s,$active) {
    $metric = if ($s.autoMetric -eq 'enabled') { '' } else { $s.metric }
    "$($s.dhcp)|$($s.autoMetric)|$metric|$(IPKey $s.ips $active)|$(RouteKey $s.routes)"
}
function SamePersistent($c) {
    ((StoreKey $c.persistent $false) -eq (StoreKey $expected.persistent $false))
}
function SameOriginal($c) {
    ((SamePersistent $c) -and ((StoreKey $c.active $true) -eq (StoreKey $expected.active $true)) -and
        ((@($c.dns | Where-Object {$_}) -join ';') -eq (@($expected.dns | Where-Object {$_}) -join ';')))
}
function ReadConfig { & $snapshot | ConvertFrom-Json }
function SendStatus([byte]$b) {
    try { $stream.WriteByte($b); $stream.Flush() } catch {}
}
$client = New-Object Net.Sockets.TcpClient
$attempted = $false
$verified = $false
$stream = $null
try {
    $client.Connect('127.0.0.1',PORT_VALUE)
    $stream = $client.GetStream()
    $stream.ReadTimeout = 60000
    $stream.WriteTimeout = 5000
    $stream.Write($token,0,$token.Length); $stream.Flush()
    # Only a single GO byte is recognized. No commands or paths arrive over IPC.
    if ($stream.ReadByte() -ne 71) { throw 'Not authorized by parent session' }
    $current = ReadConfig
    if (-not (SameOriginal $current)) { throw 'Original WLAN config changed after authorization' }
    $attempted = $true
    & $enable | Out-Null
    $current = ReadConfig
    if (-not (SamePersistent $current) -or $current.active.dhcp -ne 'enabled') {
        throw 'Temporary DHCP not verified'
    }
    SendStatus 69
    # Any byte, EOF, or a bounded timeout ends the transaction and triggers restore.
    $stream.ReadTimeout = 420000
    [void]$stream.ReadByte()
} catch {
    if ($stream) { SendStatus 70 }
} finally {
    if ($attempted) {
        try {
            $current = ReadConfig
            if (-not (SameOriginal $current)) {
                if (-not (SamePersistent $current)) { throw 'Persistent configuration changed' }
                $manual = IPKey @($current.active.ips | Where-Object {$_.origin -eq 'manual'}) $false
                $expectedManual = IPKey @($expected.active.ips | Where-Object {$_.origin -eq 'manual'}) $false
                if ($manual -and $manual -ne $expectedManual) { throw 'Manual IPv4 changed' }
                $routes = RouteKey @($current.active.routes | Where-Object {$_.protocol -ne 'dhcp'})
                if ($routes -and $routes -ne (RouteKey $expected.active.routes)) { throw 'Custom route changed' }
                & $restore | Out-Null
            }
            for ($i=0;$i -lt 3;$i++) {
                if (SameOriginal (ReadConfig)) { $verified=$true; break }
                Start-Sleep -Seconds 1
            }
        } catch {}
    } else { $verified = $true }
    if ($stream) {
        if ($verified) { SendStatus 83 } else { SendStatus 88 }
        $stream.Dispose()
    }
    $client.Close()
}
""".replace('PORT_VALUE',str(port))
    return preamble+blocks+worker


class UacDhcpSession:
    """One ephemeral privileged transaction; restoration is performed by the same helper."""
    def __init__(self):
        self.sock=None

    def start(self,original,plan,recheck,log):
        token=secrets.token_bytes(32)
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
            if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            listener.bind(('127.0.0.1',0)); listener.listen(2)
            script=elevated_dhcp_script(original,plan,listener.getsockname()[1],token)
            log('已确认当前控制 WLAN 的 DHCP 关闭，正在申请 Windows UAC 权限；请在系统弹窗中确认（Windows PowerShell）。主软件无需重启。')
            launch_elevated_dhcp(script)
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                listener.settimeout(max(0.1,deadline-time.monotonic()))
                conn,_=listener.accept()
                try:
                    conn.settimeout(min(3,max(0.1,deadline-time.monotonic())))
                    proof=b''
                    while len(proof)<32:
                        chunk=conn.recv(32-len(proof))
                        if not chunk: break
                        proof+=chunk
                    if not hmac.compare_digest(proof,token):
                        conn.close()
                        continue
                    recheck()
                    conn.settimeout(90)
                except (OSError,RuntimeError,ValueError,TypeError,KeyError):
                    conn.close()
                    raise
                except BaseException:
                    conn.close()
                    raise
                # Take ownership before sending GO, including partial send failures.
                self.sock=conn
                conn.sendall(b'G')
                if conn.recv(1)!=b'E':
                    raise RuntimeError('授权助手未确认临时 DHCP 已开启；正在检查原配置。')
                log('Windows 管理员授权成功，临时 DHCP 助手已就绪。')
                return
            raise RuntimeError('未收到授权助手响应，未发送 DHCP 修改指令。')

    def finish(self,log):
        if self.sock is None:
            return
        conn=self.sock; self.sock=None
        try:
            conn.settimeout(100)
            try: conn.sendall(b'R')
            except OSError: pass
            deadline=time.monotonic()+100
            while time.monotonic()<deadline:
                conn.settimeout(max(0.1,deadline-time.monotonic()))
                status=conn.recv(1)
                if status==b'S':
                    log('授权助手已完成 IPv4 恢复，正在独立核实。')
                    return
                if status==b'X' or not status:
                    break
        finally:
            conn.close()
        raise RuntimeError('授权助手未确认恢复；将再次读取网卡实际配置。')


class TemporaryDHCP:
    def __init__(self):
        self.original=None
        self.plan=None
        self.backup=None
        self.attempted=False
        self.helper=None

    def enable(self,wlan,iface,index,log):
        if self.attempted:
            raise RuntimeError('本次已尝试临时开启 DHCP，不再重复修改。')
        if not direct_linked(wlan.current(iface)) or interface_index(iface)!=index:
            raise RuntimeError('控制 WLAN 状态已改变，未修改。')
        guid=wlan_guid_text(iface)
        original=read_temporary_dhcp_config(index,guid)
        plan=static_dhcp_restore_plan(original)
        backup=pending_dhcp_backup()
        backup.parent.mkdir(parents=True,exist_ok=True)
        # Exclusive creation: a previous interrupted or parallel task may own recovery.
        try:
            with backup.open('x',encoding='utf-8') as f:
                json.dump({'format':1,'config':original,'plan':plan},f,ensure_ascii=False,indent=2)
                f.flush(); os.fsync(f.fileno())
        except FileExistsError as exc:
            raise RuntimeError('存在上次未确认的 DHCP 恢复记录，请先核对原无线配置再继续。') from exc
        self.original=original
        self.plan=plan
        self.backup=backup
        log(f'已保存控制无线网卡恢复记录：{backup}（不含密码）。')
        if not direct_linked(wlan.current(iface)) or interface_index(iface)!=index:
            raise RuntimeError('备份后无线连接发生变化，停止临时开启 DHCP。')
        current=read_temporary_dhcp_config(index,guid)
        if not verify_original_dhcp_config(original,current,plan):
            raise RuntimeError('备份后 IPv4 配置已变化，未修改；请核对恢复记录。')
        # Mark recovery obligation before the first mutation, even if it times out.
        self.attempted=True
        if is_windows_admin():
            temporary_dhcp_command(original,'enable')
        else:
            def recheck():
                if not direct_linked(wlan.current(iface)) or interface_index(iface)!=index or wlan_guid_text(iface)!=guid:
                    raise RuntimeError('授权期间无线连接已变化，未修改 DHCP。')
                if not verify_original_dhcp_config(original,read_temporary_dhcp_config(index,guid),plan):
                    raise RuntimeError('授权期间 IPv4 配置已变化，未修改 DHCP。')
            self.helper=UacDhcpSession()
            self.helper.start(original,plan,recheck,log)
        current=read_temporary_dhcp_config(index,guid)
        if current['persistent']!=original['persistent']:
            raise RuntimeError('检测到持久 IPv4 配置变化，停止打印机操作并保留恢复记录。')
        if current['active']['dhcp']!='enabled':
            raise RuntimeError('Windows 未确认临时 DHCP 已开启。')
        log('控制 WLAN 已临时开启 DHCP（仅 ActiveStore），等待正常分配 IPv4。')

    def restore(self,log):
        if not self.attempted:
            return
        original=self.original
        if self.helper is not None:
            try:
                self.helper.finish(log)
            except (OSError,RuntimeError) as exc:
                log(f'授权助手恢复响应未确认（{exc}）；将读取实际 IPv4 配置。')
        current=read_temporary_dhcp_config(original['index'],original['guid'])
        if current['persistent']!=original['persistent']:
            raise RuntimeError('持久 IPv4 配置已变化，停止自动覆盖；请按备份核对。')
        if not verify_original_dhcp_config(original,current,self.plan):
            if self.helper is not None:
                raise RuntimeError('授权助手结束后仍未核实原 IPv4 配置，已保留恢复记录。')
            # Avoid overwriting a different manual configuration that may have been
            # created by the user while the operation was running.
            manual=[x for x in current['active']['ips'] if x['origin']=='manual']
            expected=[self.plan['address']] if self.plan['address'] else []
            if manual and manual!=expected:
                raise RuntimeError('活动静态地址与备份不同，停止自动覆盖。')
            other_routes=[x for x in current['active']['routes'] if x['protocol']!='dhcp']
            if other_routes and other_routes!=original['active']['routes']:
                raise RuntimeError('活动自定义路由与备份不同，停止自动覆盖。')
            temporary_dhcp_command(original,'restore',self.plan)
            for _ in range(3):
                current=read_temporary_dhcp_config(original['index'],original['guid'])
                if verify_original_dhcp_config(original,current,self.plan):
                    break
                time.sleep(1)
            else:
                raise RuntimeError('Windows 未确认 DHCP、原静态 IPv4、网关和 DNS 均恢复。')
        if self.backup.exists():
            record=json.loads(self.backup.read_text(encoding='utf-8'))
            if record!={'format':1,'config':original,'plan':self.plan}:
                raise RuntimeError('原配置已核实，但恢复记录内容已改变，为安全保留该文件。')
            self.backup.unlink()
        self.attempted=False
        log('已核实原 DHCP 开关、静态 IPv4/网关及有效 IPv4 DNS；本次恢复记录已清理。')


def renew_direct_dhcp(wlan, iface, index, log, timeout=DHCP_RENEW_TIMEOUT):
    """只续租当前 WLAN 的 DHCP 租约；不释放地址、不启用 DHCP、不改静态配置。
    返回 (是否允许后续同一 WLAN 重连, 诊断文本)，不将方法成功等同于 IP 成功。
    """
    try:
        if not direct_linked(wlan.current(iface)) or interface_index(iface) != index:
            return False, '无线连接或接口索引已变化，跳过 DHCP 续租'
        import uuid
        guid = str(uuid.UUID(bytes_le=C.string_at(C.byref(iface.guid), 16)))
        # 同时核对 WLAN GUID 和 IPv4 接口索引，拒绝不唯一或不匹配的 WMI 对象。
        script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$cfg = @(Get-CimInstance -ClassName Win32_NetworkAdapterConfiguration -Filter 'InterfaceIndex = INDEX_VALUE' -OperationTimeoutSec 10)
if ($cfg.Count -ne 1 -or [guid]$cfg[0].SettingID -ne [guid]'GUID_VALUE') {
    $result = @{state='mismatch'}
} elseif ($cfg[0].DHCPEnabled -eq $false) {
    $result = @{state='static'}
} elseif ($cfg[0].DHCPEnabled -ne $true) {
    $result = @{state='unknown'}
} else {
    $r = Invoke-CimMethod -InputObject $cfg[0] -MethodName RenewDHCPLease -OperationTimeoutSec 10
    $result = @{state='renew';code=[uint32]$r.ReturnValue}
}
ConvertTo-Json -InputObject $result -Compress
""".replace('INDEX_VALUE', str(index)).replace('GUID_VALUE', guid)
        exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
        proc = subprocess.run([exe, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
                              capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if proc.returncode:
            return True, 'DHCP 续租调用失败（可能是 Windows 权限或服务限制）；不提升权限，等待后尝试无线重连'
        result = json.loads(proc.stdout.decode('utf-8-sig'))
        state = result.get('state')
        if state == 'mismatch':
            return False, 'DHCP 配置对象与所选 WLAN 不匹配，停止自动修改'
        if state == 'static':
            return False, '所选 WLAN 未启用 DHCP（可能使用静态 IP）；保留现有配置，不执行自动重连。请检查 ncpa.cpl 中该 WLAN 的 IPv4 自动获取设置。'
        if state != 'renew':
            return True, '未确认 DHCP 配置，未续租；等待后仅尝试无线重连'
        code = int(result['code'])
        if code == 0:
            return True, 'Windows 已返回 DHCP 续租成功，等待有效 IPv4'
        if code == 1:
            return True, 'Windows 返回需重启；不会自动重启，等待后尝试无线重连'
        return True, f'Windows DHCP 续租未成功（返回码 {code}），等待后尝试无线重连'
    except (RuntimeError, OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
        return True, f'DHCP 续租未确认（{transport_error(exc)}），等待后仅尝试无线重连'


def reconnect_direct_for_dhcp(wlan, iface, index, log, mark_reconnect, timeout=30):
    """断开并重新连接同一打印机配置一次，不切换无线电开关、不触碰其他网卡。"""
    end = time.monotonic() + timeout
    current = wlan.current(iface)
    temporary = current.mode == WLAN_MODE_TEMPORARY
    if (not direct_linked(current) or current.bss != 1
            or (temporary and getattr(wlan, '_temporary_direct_guid', None) != bytes(iface.guid))
            or (not temporary and not current.profile)
            or interface_index(iface) != index):
        raise RuntimeError('直连状态或无线接口已变化，不能安全执行自动重连')
    # 记录恢复责任，即使断开调用失败也保留原网络恢复流程。
    mark_reconnect()
    wlan.disconnect(iface)
    def disconnected(c):
        if c.state in (1, 2) and c.ssid != DIRECT_SSID:
            raise RuntimeError('本机已连接其他 WiFi，停止直连修复')
        return c.state == 4
    wait_local(wlan, iface, disconnected, timeout=min(8, max(0.1, end-time.monotonic())))
    if wlan.current(iface).state != 4 or interface_index(iface) != index:
        raise RuntimeError('断开后无线接口状态已变化，停止直连修复')
    if temporary:
        wlan.connect_temporary_direct(iface)
    else:
        wlan.connect(iface, current.profile, current.bss)
    def rejoined(c):
        if c.state in (1, 2) and c.ssid != DIRECT_SSID:
            raise RuntimeError('本机已连接其他 WiFi，停止直连修复')
        return direct_linked(c)
    wait_local(wlan, iface, rejoined, timeout=max(0.1, end-time.monotonic()))
    log('已重新关联打印机 WiFi Direct，继续等待 DHCP 与管理接口。')


def wait_control(log, timeout=CONTROL_TIMEOUT, wlan=None, iface=None, index=None, mark_reconnect=None, progress=None, temporary_dhcp=None):
    """先等正常 DHCP；仅自动模式允许有限续租及重连。所有打印机请求均为 GET。"""
    start = time.monotonic(); end = start + timeout
    last_detail = '未收到打印机管理接口响应'
    last_addr = None; last_link = None
    query_unavailable = False; source = None; onlink = False
    ip_probe_due = start
    repair_enabled = mark_reconnect is not None and wlan is not None and iface is not None and bool(index)
    bad_since = None; bad_samples = 0
    renewed = False; reconnected = False; reconnect_allowed = False
    repair_details = []
    dhcp_disabled = False
    temporary_enabled = False
    repair_limit = DHCP_REPAIR_LIMIT
    offlink_checked = False
    dhcp_blocked = False
    dhcp_alias = ''
    last_confirmed_addr = None
    http_retries = 0
    report_progress(progress, '正在检查 WiFi Direct 控制通道')
    previous_timeout = getattr(_control_route, 'timeout', 8)
    try:
        while time.monotonic() < end:
            if wlan is not None and iface is not None:
                try:
                    c = wlan.current(iface)
                    linked = c.state in (1, 2) and c.ssid == DIRECT_SSID
                    link = (c.state, c.ssid)
                    if link != last_link:
                        log(f'控制网卡 WLAN 状态：{c.state}，SSID：{c.ssid or "未连接/过渡中"}')
                        last_link = link
                    if not linked:
                        last_detail = '电脑尚未保持打印机 WiFi Direct 连接'
                except (RuntimeError,OSError) as exc:
                    linked = False
                    last_detail = f'无线状态读取异常（{transport_error(exc)}）'
                if not linked:
                    report_progress(progress, '等待电脑无线直连重新就绪')
                    bad_since = None; bad_samples = 0
                    source = None; _control_route.source = None
                    ip_probe_due = time.monotonic()
                    time.sleep(min(1.5, max(0, end-time.monotonic())))
                    continue
            fresh_probe = False
            if index and time.monotonic() >= ip_probe_due:
                try:
                    rows = read_direct_ipv4(index, timeout=max(0.1, min(6, end-time.monotonic())))
                    source, onlink, description = direct_ipv4_summary(rows)
                    query_unavailable = False
                    fresh_probe = True
                    last_confirmed_addr = description
                    if source and (onlink or temporary_dhcp is None):
                        bad_since = None; bad_samples = 0
                        dhcp_disabled = False
                    else:
                        if bad_since is None:
                            bad_since = time.monotonic()
                        bad_samples += 1
                    if description != last_addr:
                        log(f'直连网卡 IPv4：{description}')
                        last_addr = description
                        if source:
                            log(f'控制请求源地址：{source}' + ('（与打印机同网段）' if onlink else '（与打印机不在同一已报告网段，将测试该接口）'))
                        else:
                            log('IPv4 尚未就绪，继续等待；此时不发送打印机配置。')
                    _control_route.source = source
                except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                    query_unavailable = True
                    bad_since = None; bad_samples = 0
                    source = None
                    _control_route.source = None
                    if last_addr != 'query_failed':
                        log(f'读取无线 IPv4 失败（{transport_error(exc)}）；仍尝试绑定无线接口访问，不修改系统配置。')
                        last_addr = 'query_failed'
                ip_probe_due = time.monotonic() + 3
            if index and not source and not query_unavailable:
                apipa = any(part.strip().startswith('169.254.') for part in (last_addr or '').split('；'))
                stage = '检测到 169.254.x.x 自动私有地址（APIPA），可能 DHCP 分配失败' if apipa else '直连网卡尚未取得可用 IPv4，可能 DHCP 尚未完成'
                last_detail = f'{stage}（{last_addr or "未报告"}）'
                report_progress(progress, '等待无线网卡获得 IPv4 地址')
                # DHCP 已确认关闭时，下一次成功的 IPv4 查询仍无可用地址才提前结束。
                # 如果已获得有效地址则照常验证 HTTP，不会因为静态 IP 而误拦截。
                if dhcp_disabled and fresh_probe:
                    dhcp_blocked = True
                    last_detail = dhcp_setting_advice(index, dhcp_alias)
                    log('IPv4 仍未就绪，已确认 DHCP 关闭；不进行无效续租或重连。')
                    break
                if (repair_enabled and fresh_probe and bad_samples >= 2 and bad_since is not None
                        and time.monotonic()-bad_since >= DHCP_GRACE):
                    if not renewed:
                        report_progress(progress, '正在检查控制无线网卡 DHCP 设置')
                        try:
                            dhcp_state, dhcp_alias = read_direct_dhcp(index, timeout=min(6, max(0.1, end-time.monotonic())))
                        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                            dhcp_state = 'unknown'
                            log(f'DHCP 开关查询未确认（{transport_error(exc)}）；保留既有 WMI 校验及恢复机制。')
                        else:
                            log(f'控制无线网卡（接口 {index}）IPv4 DHCP：{dhcp_state}')
                        if dhcp_state == 'disabled':
                            if temporary_dhcp is not None and not temporary_enabled:
                                report_progress(progress, '正在备份原配置并临时开启 DHCP，请按需确认 Windows 授权')
                                try:
                                    enable_started=time.monotonic()
                                    temporary_dhcp.enable(wlan,iface,index,log)
                                    start+=time.monotonic()-enable_started
                                except (RuntimeError,OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError) as exc:
                                    detail=str(exc) if isinstance(exc,RuntimeError) else transport_error(exc)
                                    raise DHCPConfigurationError('未能安全临时开启 DHCP。\n'+detail+'\n未发送打印机 WiFi 切换指令。') from exc
                                temporary_enabled=True
                                repair_limit=DHCP_TEMP_LIMIT
                                end=min(start+repair_limit,max(end,time.monotonic()+55))
                                bad_since=None; bad_samples=0
                                ip_probe_due=time.monotonic()
                                continue
                            dhcp_disabled = True
                            log(dhcp_setting_advice(index, dhcp_alias))
                            ip_probe_due = time.monotonic()
                            continue
                        if time.monotonic() >= end:
                            break
                        renewed = True
                        report_progress(progress, '自动修复 1/2：正在尝试 DHCP 续租')
                        log(f'自动修复 1/2：{stage}。仅尝试为控制 WLAN 续租 DHCP。')
                        reconnect_allowed, detail = renew_direct_dhcp(wlan, iface, index, log)
                        repair_details.append(detail); log(detail)
                        # 续租之后必须重新等待地址；不是立即断开。
                        if reconnect_allowed:
                            end = min(start+repair_limit, max(end,time.monotonic()+45))
                        bad_since = None; bad_samples = 0
                        ip_probe_due = time.monotonic()
                        continue
                    if reconnect_allowed and not reconnected:
                        reconnected = True
                        report_progress(progress, '自动修复 2/2：正在重新连接 WiFi Direct')
                        log('自动修复 2/2：续租后 IPv4 仍未就绪，只重连当前 WiFi Direct 一次。')
                        try:
                            reconnect_direct_for_dhcp(wlan, iface, index, log, mark_reconnect,
                                                      timeout=min(30, max(0.1,start+repair_limit-time.monotonic())))
                        except (RuntimeError, OSError, AttributeError) as exc:
                            detail = f'自动重连未确认（{transport_error(exc)}）'
                            repair_details.append(detail); log(detail)
                            last_detail = '无线重连未成功，无法确认打印机控制通道'
                            break
                        repair_details.append('已执行一次无线重连，继续检查 IPv4')
                        end = min(start+repair_limit,max(end,time.monotonic()+25))
                        bad_since = None; bad_samples = 0
                        ip_probe_due = time.monotonic()
                        continue
                time.sleep(min(1.5, max(0, end-time.monotonic())))
                continue
            # A static address from another subnet can also make the printer
            # unreachable. Only consider a change after read-only HTTP attempts
            # failed, the mismatch persisted, and the user explicitly opted in.
            if (temporary_dhcp is not None and not temporary_enabled and not offlink_checked
                    and index and fresh_probe and source and not onlink and not query_unavailable
                    and http_retries>0 and bad_since is not None and bad_samples>=2
                    and time.monotonic()-bad_since>=DHCP_GRACE):
                offlink_checked=True
                report_progress(progress,'正在检查异网段无线地址的 DHCP 设置')
                try:
                    dhcp_state,dhcp_alias=read_direct_dhcp(index,timeout=min(6,max(0.1,end-time.monotonic())))
                except (RuntimeError,OSError,ValueError,subprocess.SubprocessError):
                    dhcp_state='unknown'
                if dhcp_state=='disabled':
                    log('控制 WLAN 地址不在打印机同网段，HTTP 多次不通，确认 DHCP 关闭；已获用户临时开启授权。')
                    report_progress(progress, '正在备份原配置并临时开启 DHCP，请按需确认 Windows 授权')
                    try:
                        enable_started=time.monotonic()
                        temporary_dhcp.enable(wlan,iface,index,log)
                        start+=time.monotonic()-enable_started
                    except (RuntimeError,OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError) as exc:
                        detail=str(exc) if isinstance(exc,RuntimeError) else transport_error(exc)
                        raise DHCPConfigurationError('未能安全临时开启 DHCP。\n'+detail+'\n未发送打印机 WiFi 切换指令。') from exc
                    temporary_enabled=True
                    repair_limit=DHCP_TEMP_LIMIT
                    end=min(start+repair_limit,max(end,time.monotonic()+55))
                    source=None; _control_route.source=None
                    bad_since=None; bad_samples=0
                    ip_probe_due=time.monotonic()
                    continue
            remaining = end-time.monotonic()
            if remaining <= 0:
                break
            _control_route.timeout = min(CONTROL_HTTP_TIMEOUT, remaining)
            report_progress(progress, '正在验证打印机管理接口' if not http_retries else f'管理接口暂未响应，正在重试 GET（第 {http_retries} 次）')
            try:
                root = read_printer(log)
                log(f'打印机管理接口 GET HTTP 200，设备身份已核验（{time.monotonic()-start:.0f}s）。')
                if renewed:
                    log('自动修复后控制通道已可用；打印机身份核验成功。')
                if temporary_enabled:
                    log('临时 DHCP 控制通道已可用；操作结束后将恢复原无线 IPv4 配置。')
                return root
            except (OSError, http.client.HTTPException, ET.ParseError) as exc:
                error = transport_error(exc)
                http_retries += 1
                last_detail = f'HTTP 通信失败（{error}）'
                if query_unavailable:
                    last_detail += '；当前无线 IPv4 读取未确认'
                report_progress(progress, f'管理接口暂未响应，等待重试（已失败 {http_retries} 次）')
                log(f'[{time.monotonic()-start:.0f}s] 管理接口暂不可用：{error}；继续只读查询。')
                time.sleep(min(1.5, max(0, end-time.monotonic())))
        diagnosis = f'无线直连控制通道未就绪（约 {time.monotonic()-start:.0f} 秒）。\n{last_detail}。'
        if last_confirmed_addr:
            diagnosis += f'\n最近一次确认的直连网卡 IPv4：{last_confirmed_addr}。'
        if query_unavailable:
            diagnosis += '\n最后一次 IPv4 状态读取未确认，请勿将上述地址当作实时值。'
        if dhcp_disabled and last_detail != dhcp_setting_advice(index, dhcp_alias):
            diagnosis += '\n\n' + dhcp_setting_advice(index, dhcp_alias)
        if repair_details:
            diagnosis += '\n\n自动修复结果：\n' + '\n'.join(repair_details)
        if renewed and not source:
            diagnosis += '\n仍未确认有效 IPv4，请检查 WLAN 是否使用自动获取 IP、打印机直连名额及 DHCP 服务；不能仅凭此报错判断已满员。'
        diagnosis += ('\n\n未发送打印机 WiFi 切换指令。请尝试手动连接打印机 WiFi Direct，'
                      f'查看 Windows 中 WLAN 的 IPv4，并在浏览器打开 {BASE}。'
                      '\n请勿修改有线网卡或盲目设置静态 IP。')
        log('控制通道未就绪：' + last_detail + '。')
        if dhcp_blocked:
            raise DHCPConfigurationError(diagnosis)
        raise ControlChannelError(diagnosis)
    finally:
        _control_route.timeout = previous_timeout


def restore_local(wlan, iface, original, log):
    """根据网卡实际状态恢复；已恢复时不重复操作，不修改有线网卡。"""
    current = wlan.current(iface)
    log(f'本机恢复前 WLAN 状态：{current.state}，SSID：{current.ssid or "未连接/过渡中"}')
    if original.profile:
        def matches(c):
            return c.state in (1, 2) and c.profile == original.profile and c.ssid == original.ssid
        if matches(current):
            log('电脑已处于原 WiFi，无需重复连接；互联网可用性未检查。')
            return
        log(f'正在恢复电脑原 WiFi：{original.ssid or original.profile}')
        try:
            wlan.connect(iface, original.profile, original.bss)
        except RuntimeError as exc:
            # 调用结果与实际关联状态可能存在竞争；最终以状态查询为准。
            log(f'恢复连接调用异常：{exc}；重新检查实际状态。')
            try:
                wait_local(wlan, iface, matches, timeout=10)
            except RuntimeError:
                raise exc from None
        else:
            wait_local(wlan, iface, matches)
        log('电脑原 WiFi 已重新关联；互联网可用性未检查。')
        return

    # 操作前 WLAN 未连接：只需回到 disconnected，而不是重新连接任何 WiFi。
    def disconnected(c):
        if c.state == 4:
            return True
        if c.state in (1, 2) and c.ssid != DIRECT_SSID:
            raise RuntimeError(f'Windows 已连接其他 WiFi（{c.ssid or "未知 SSID"}），为避免中断该网络，不强制断开。')
        return False

    if disconnected(current):
        log('电脑操作前 WLAN 未连接，当前也未连接，无需恢复；有线网卡未修改。')
        return
    if current.state == 3:
        log('临时直连正在断开，等待最终状态。')
        wait_local(wlan, iface, disconnected, timeout=15)
    else:
        log('电脑操作前 WLAN 未连接，正在结束临时直连或连接尝试。')
        try:
            wlan.disconnect(iface)
        except RuntimeError as exc:
            log(f'断开调用异常：{exc}；重新检查实际状态。')
        # 即使断开接口返回错误，也以最终实际状态为准；未恢复仍会抛出异常。
        wait_local(wlan, iface, disconnected, timeout=15)
    log('已确认 WLAN 恢复为未连接；有线网卡未修改。')


def get_radio(wlan, iface, log=None):
    """旧驱动不支持此查询时保留原连接路径；不能据此盲目开启无线电。"""
    try:
        return wlan.radio_states(iface)
    except (RuntimeError, OSError) as exc:
        if log:
            log(f'本机 WiFi 开关状态未能读取：{exc}；不自动修改开关。')
        return None


def radio_kind(rows):
    if not rows:
        return 'unknown'
    if any(sw == RADIO_ON and hw == RADIO_ON for _,sw,hw in rows):
        return 'on'
    if all(hw == RADIO_OFF for _,sw,hw in rows):
        return 'hardware_off'
    if (any(sw == RADIO_OFF and hw == RADIO_ON for _,sw,hw in rows)
            and all(sw == RADIO_OFF or hw == RADIO_OFF for _,sw,hw in rows)):
        return 'software_off'
    if all(sw == RADIO_OFF or hw == RADIO_OFF for _,sw,hw in rows):
        return 'off_unknown'
    return 'unknown'


def wait_radio(wlan, iface, predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while True:
        rows = get_radio(wlan, iface)
        if rows and predicate(rows):
            return rows
        if time.monotonic() >= deadline:
            raise LocalWiFiError('无线开关状态未在规定时间内确认。请在 Windows 中检查 WiFi 开关及飞行模式。')
        time.sleep(0.4)


def restore_radio(wlan, iface, original_rows, log):
    """只恢复本次已获授权临时开启前的已知软件开关状态，不写硬件状态。"""
    original = {i: sw for i,sw,hw in original_rows if sw in (RADIO_ON, RADIO_OFF)}
    current = wlan.radio_states(iface)
    for i,sw,hw in current:
        if i in original and sw != original[i]:
            # Re-read in case a previous PHY write also changed this PHY.
            latest = {j:s for j,s,h in wlan.radio_states(iface)}
            if latest.get(i) != original[i]:
                wlan.set_radio(iface, i, original[i])
    def matches(rows):
        states = {i:sw for i,sw,hw in rows}
        return all(states.get(i) == sw for i,sw in original.items())
    wait_radio(wlan, iface, matches)
    log('已核实恢复操作前的 WiFi 软件开关状态；有线网卡未修改。')


def select_control_interface(wlan):
    """优先已连接打印机或已有配置；首次使用允许选择唯一可用网卡。"""
    interfaces = wlan.interfaces()
    if not interfaces:
        raise LocalWiFiError('未找到可用无线网卡。请确认电脑安装了无线网卡及驱动，并已在 Windows 中启用网卡。仅有有线网卡的电脑暂不支持自动无线直连。')
    available = []
    for iface in interfaces:
        current = wlan.current(iface)
        if current.state not in (1, 2, 4):
            # 部分驱动在软件开关关闭时报告 not_ready (0)。允许后续进行开关检查。
            if current.state != 0 or radio_kind(get_radio(wlan, iface)) not in ('software_off','hardware_off','off_unknown'):
                continue
        available.append((iface, current, bool({DIRECT_SSID, DIRECT_RETRY_PROFILE}.intersection(wlan.profiles(iface)))))
    direct = [(i,c) for i,c,_ in available if c.state in (1,2) and c.ssid == DIRECT_SSID]
    saved = [(i,c) for i,c,has_profile in available if has_profile]
    connected = [(i,c) for i,c,_ in available if c.state in (1,2)]
    if direct:
        return direct[0]
    if len(saved) == 1:
        return saved[0]
    if len(saved) > 1:
        raise RuntimeError('多张无线网卡均有打印机配置，无法自动确定控制网卡。请先手动连接打印机，再刷新。')
    if len(available) == 1:
        return available[0][:2]
    if not available:
        raise LocalWiFiError('无线网卡未就绪，请检查 WiFi 开关、飞行模式及驱动，并等待网络稳定后重试。')
    if len(connected) == 1:
        return connected[0]
    raise RuntimeError('有多张可用无线网卡，无法自动选择。请先手动连接打印机，或只启用一张要使用的 WLAN 网卡。')


def ensure_direct_profile(wlan, iface, log):
    if wlan.ensure_direct_profile(iface):
        log('首次使用：已自动创建打印机 WiFi Direct 配置（当前 Windows 用户，按需连接）。')
    else:
        log('已存在打印机 WiFi Direct 配置，直接复用，不覆盖。')


def initialize_direct_profile(log, notify_local):
    """启动时仅创建配置，不连接、不修改原有网络、不访问打印机。"""
    try:
        with WLAN() as wlan:
            iface, current = select_control_interface(wlan)
            kind = radio_kind(get_radio(wlan, iface, log))
            if kind in ('software_off','hardware_off','off_unknown'):
                notify_local('本机 WiFi 已关闭')
                log('启动检测：本机 WiFi 关闭，暂缓直连配置；操作时按需创建，不在启动时开启 WiFi。')
                return '本机 WiFi 已关闭；可手动开启或授权临时开启'
            label = current.ssid or 'WLAN 未连接（可能使用有线网络）'
            notify_local(label)
            ensure_direct_profile(wlan, iface, log)
    except (LocalWiFiError, WLANError) as exc:
        # 启动只是准备阶段，不因无网卡/权限/无线开关弹出阻断式错误。
        log(f'启动检查：{exc}；实际操作时将重新检查。')
        return '直连配置暂未确认；请检查本机无线网络'
    return 'WiFi Direct 配置就绪；可直接刷新或切换'


def direct_linked(c):
    return c.state in (1, 2) and c.ssid == DIRECT_SSID


def describe_reason(wlan, reason):
    try:
        text = wlan.reason_text(reason)
    except (RuntimeError, OSError, AttributeError):
        text = '系统未返回原因文本'
    return f'0x{reason:08X}（{text}）'


def drain_notices(events, wlan, log, profile=None, reasons=None):
    """保留本次关联的原因链。尝试失败本身不代表连接已经结束。"""
    reason = None; scanned = None
    if events is None:
        return reason, scanned
    while True:
        try:
            code, name, value = events.get_nowait()
        except queue.Empty:
            break
        if code in (ACM_SCAN_COMPLETE, ACM_SCAN_FAIL):
            scanned = code == ACM_SCAN_COMPLETE
            if code == ACM_SCAN_FAIL:
                log('Windows 报告无线扫描失败，将继续检查缓存及连接结果。')
        elif name == profile:
            if value and reasons is not None and code in (ACM_CONNECTION_COMPLETE, ACM_CONNECTION_ATTEMPT_FAIL):
                if value not in reasons:
                    reasons.append(value)
            if code == ACM_CONNECTION_COMPLETE:
                log('Windows 关联完成通知：' + (describe_reason(wlan, value) if value else '成功'))
                if value:
                    reason = value
            elif code == ACM_CONNECTION_ATTEMPT_FAIL:
                log('Windows 关联尝试失败通知：' + describe_reason(wlan, value))
    return reason, scanned


def preflight_direct(wlan, iface, events, log, progress=None, *, require_fresh=False):
    """扫描只是辅助诊断，未发现 SSID 也不能断言它不在范围内。"""
    try:
        report_progress(progress, '正在扫描本机附近的打印机 WiFi Direct')
        drain_notices(events, wlan, log)
        try:
            wlan.scan_direct(iface)
        except WLANError as exc:
            if exc.code != 170:
                raise
            log('WlanScan Windows 错误 170：无线网卡暂忙，等待 2 秒后仅重试一次扫描。')
            report_progress(progress, '无线网卡暂忙，等待重新扫描')
            time.sleep(2)
            drain_notices(events, wlan, log)
            wlan.scan_direct(iface)
            log('本机无线扫描重试已提交。')
        log('正在重新扫描打印机 WiFi Direct（本机无线网卡）……')
        end = time.monotonic() + 4.5
        scanned = None
        while time.monotonic() < end:
            _, scanned = drain_notices(events, wlan, log)
            if scanned is not None:
                break
            time.sleep(0.3)
        if require_fresh and not scanned:
            log('未确认扫描完成，不依据缓存发起额外的临时连接。')
            return 'unknown'
        rows = wlan.available_direct(iface)
        if rows:
            for quality, connectable, reason, auth, cipher in dict.fromkeys(rows):
                log(f'本机发现打印机直连：信号 {quality}%，可连接={connectable}，认证={auth}，加密={cipher}'
                    + (f'；原因 {describe_reason(wlan, reason)}' if reason else ''))
            if not any(row[1] for row in rows):
                return 'blocked'
            # DOT11_AUTH_ALGO_RSNA_PSK (7) + DOT11_CIPHER_ALGO_CCMP (4)
            if not any(ok and auth == 7 and cipher == 4 for _, ok, _, auth, cipher in rows):
                return 'incompatible'
            return 'visible'
        log('本机本次扫描未列出打印机直连；可能是距离、频道、休眠或扫描缓存。')
        return 'not_seen'
    except WLANError as exc:
        log(f'本机扫描未完成：{exc}；不将扫描失败直接视为打印机离线。')
        if exc.code == 5:
            log('请检查 Windows 11 位置服务及桌面应用权限；扫描结果不可用于信号判断。')
    except (OSError, RuntimeError, AttributeError) as exc:
        log(f'本机扫描诊断不可用：{transport_error(exc)}。')
    return 'unknown'


def log_wlan_driver(iface, log):
    """首次失败时只读所选网卡。查询失败、超时、意外的输出均不影响恢复。"""
    model = ' '.join(iface.description.split())[:180] or '未知'
    version = '未确认'
    try:
        script = dhcp_ps_identity(interface_index(iface), wlan_guid_text(iface))
        raw = run_dhcp_ps(script + '\n[Console]::Write([string]$adapter[0].DriverVersion)\n', timeout=4)
        if re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,5}', raw.strip()) and len(raw.strip()) <= 64:
            version = raw.strip()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        pass
    log(f'关联诊断：无线网卡 {model}，驱动版本 {version}。')


def association_state(wlan, iface):
    """网卡忙或正在切换状态时暂不判定，权限或无线开关问题保留原提示。"""
    try:
        return wlan.current(iface)
    except WLANError as exc:
        if exc.code in (170, 5023):
            return None
        if exc.code in (5, ERROR_RADIO_OFF, 1062):
            raise LocalWiFiError(str(exc)) from exc
        raise


def wait_association_ready(wlan, iface, log, progress, delay):
    """等待同一接口稳定，迟到的成功优先。既不主动断开，也不重置网卡。"""
    report_progress(progress, '等待无线网卡稳定后重新扫描')
    log(f'等待无线网卡稳定至少 {delay} 秒，期间持续检查是否已经连上打印机。')
    end = time.monotonic() + 8
    previous = since = None
    while time.monotonic() < end:
        current = association_state(wlan, iface)
        if current is not None and direct_linked(current):
            return current
        if current is None or current.state not in (1, 2, 4):
            previous = since = None
        elif current != previous:
            previous, since = current, time.monotonic()
        elif time.monotonic() - since >= delay:
            return current
        time.sleep(0.5)
    return None


def attempt_direct(wlan, iface, profile, events, log, timeout, reasons):
    """返回空字符串表示已核实目标 SSID，其他结果仅表示本轮失败。"""
    try:
        if profile == DIRECT_TEMP_PROFILE:
            wlan.connect_temporary_direct(iface)
        else:
            wlan.connect(iface, profile, 1)
    except WLANError as exc:
        if exc.code in (ERROR_RADIO_OFF, 5, 1062):
            raise LocalWiFiError(str(exc)) from exc
        return str(exc)

    end = time.monotonic() + timeout
    last_state = terminal = None
    while True:
        current = association_state(wlan, iface)
        if current is not None:
            if direct_linked(current):
                return ''
            state = (current.state, current.ssid)
            if state != last_state:
                log(f'本机关联阶段：WLAN 状态={current.state}，SSID={current.ssid or "未连接/过渡中"}')
                last_state = state
        reason, _ = drain_notices(events, wlan, log, profile, reasons)
        terminal = reason or terminal
        if time.monotonic() >= end or (terminal and current is not None and current.state in (0, 1, 2, 4)):
            break
        time.sleep(min(0.5, max(0, end-time.monotonic())))
    if terminal:
        return 'Windows 原因码 ' + describe_reason(wlan, terminal)
    return '在规定时间内未确认本机无线关联'


def connect_direct(wlan, iface, log, timeout=35, progress=None, allow_temp_profile=True):
    """普通与备用配置各一次；仅对指定原因码允许追加一次临时连接。"""
    initial = wlan.current(iface)
    if direct_linked(initial):
        log('本机已关联打印机 WiFi Direct，跳过重复连接。')
        return
    events = None
    try:
        events = wlan.notices(iface)
    except (RuntimeError, OSError, AttributeError) as exc:
        log(f'Windows 关联事件监听未启用：{exc}；继续使用状态轮询。')

    attempts = 0
    history = []
    reasons = []
    last = ''
    visibility = 'unknown'
    for profile, stage in ((DIRECT_SSID, '正在连接打印机 WiFi Direct'),
                           (DIRECT_RETRY_PROFILE, '正在重试打印机 WiFi Direct'),
                           (DIRECT_TEMP_PROFILE, '正在用临时配置修复直连')):
        temporary = profile == DIRECT_TEMP_PROFILE
        if temporary:
            if not allow_temp_profile:
                log('未勾选临时配置重试，结束本次关联。')
                break
            if not any(code in (DRIVER_DISCONNECTED, NETWORK_UNAVAILABLE) for code in reasons):
                log('上一次失败未匹配临时配置重试条件。')
                break
            log('关联诊断：准备重新扫描，仅在目标可连接且支持 WPA2-PSK/AES 时尝试临时配置。')
        if attempts:
            ready = wait_association_ready(wlan, iface, log, progress, 4 if temporary else 2)
            if ready is None:
                log('8 秒内未确认网卡稳定，停止追加连接。')
                break
            if direct_linked(ready):
                log('等待期间已确认本机直连，取消后续重试。')
                return
            if ready.state in (1, 2) and (ready.ssid, ready.profile) != (initial.ssid, initial.profile):
                log('已连接其他 WiFi，停止追加连接。')
                break
        if profile == DIRECT_RETRY_PROFILE:
            try:
                wlan.ensure_direct_profile(iface, profile)
            except (RuntimeError, OSError) as exc:
                log(f'备用直连配置无法创建：{exc}。保留原配置，改用原配置重试。')
                profile = DIRECT_SSID

        visibility = preflight_direct(wlan, iface, events, log, progress=progress, require_fresh=temporary)
        drain_notices(events, wlan, log)
        current = association_state(wlan, iface)
        if current is not None and direct_linked(current):
            log('重新扫描期间已确认本机直连，无需再次发起连接。')
            return
        if attempts and (current is None or current.state not in (1, 2, 4) or
                         (current.state in (1, 2) and (current.ssid, current.profile) != (initial.ssid, initial.profile))):
            log('扫描期间无线状态发生变化，停止追加连接。')
            break
        if temporary and visibility != 'visible':
            log('未确认目标可连接且与临时配置兼容，跳过额外重试。')
            break

        attempts += 1
        label = '一次性临时配置，不覆盖已保存的 WiFi' if temporary else profile
        report_progress(progress, stage)
        log(f'正在连接打印机 WiFi Direct（第 {attempts} 次，配置：{label}）……')
        reasons = []
        last = attempt_direct(wlan, iface, profile, events, log, timeout, reasons)
        if not last:
            log(f'本机无线关联成功（第 {attempts} 次）。')
            return
        history.extend(reasons)
        log(f'第 {attempts} 次直连未成功：{last}。')
        if attempts == 1:
            report_progress(progress, '正在读取无线网卡型号和驱动版本')
            log_wlan_driver(iface, log)

    current = association_state(wlan, iface)
    if current is not None and direct_linked(current):
        log('已确认本机直连，无需继续修复。')
        return
    summary = '、'.join(f'0x{code:08X}' for code in dict.fromkeys(history))
    if summary:
        log(f'关联诊断：本次收到的失败原因码为 {summary}。')
    advice = {
        'not_seen': '最近扫描未发现打印机，请检查距离和打印机 WiFi Direct 开关。',
        'blocked': 'Windows 将该网络标为不可连接，请检查网卡支持的认证方式和系统策略。',
        'incompatible': '扫描未确认 WPA2-PSK/AES 兼容性，请核对打印机直连安全设置和无线驱动。',
        'unknown': '扫描结果未确认，请检查 Windows 的 WLAN 服务、位置权限和无线驱动。',
    }.get(visibility, '请核对直连密码、打印机连接确认方式和本机无线驱动。')
    if DRIVER_DISCONNECTED in history:
        advice += '\n驱动在关联过程中断开，请对比其他电脑的连接结果并检查无线驱动。'
    if NETWORK_UNAVAILABLE in history and visibility == 'visible':
        advice += '\n扫描能看到目标，但 Windows 报告网络不可用，请检查直连配置兼容性。'
    raise DirectAssociationError(
        f'电脑未能关联打印机 WiFi Direct（已尝试 {attempts} 次，尚未进入 DHCP 阶段）。\n'
        + (f'关联原因码：{summary}\n' if summary else '') + last + '。\n\n' + advice
        + f'\n请用 Windows 手动连接 {DIRECT_SSID}。若成功，可取消勾选“自动临时直连”后查询。'
        + '\n请复制完整运行日志给开发者。本次尚未发送打印机 WiFi 配置指令。')


@contextlib.contextmanager
def control_session(auto, log, notify_local, allow_radio=False, report_release=None, progress=None,
                    allow_dhcp=False, allow_temp_profile=True):
    # DHCP 修复只在操作开始、尚未发送打印机配置时执行；恢复机制及计数语义不变。
    def report(state):
        if report_release is not None:
            report_release(state)
    if not auto:
        notify_local('手动直连模式（不修改电脑网络）')
        try:
            yield wait_control(log, timeout=25, progress=progress), ''
        finally:
            report('kept')
        return
    with WLAN() as wlan:
        report_progress(progress, '正在检查本机无线网卡')
        iface, original = select_control_interface(wlan)
        if original.state in (1,2) and original.ssid != DIRECT_SSID and (
                not original.profile or original.mode == WLAN_MODE_TEMPORARY):
            raise RuntimeError('无法获取原 WiFi 配置名，不能保证恢复，已停止。')
        if original.profile and original.ssid != DIRECT_SSID and original.bss not in (1,2):
            raise RuntimeError('无法识别原网络类型，已停止。')
        radio_before = get_radio(wlan, iface, log)
        kind = radio_kind(radio_before)
        changed = False
        radio_changed = False
        repair_reconnected = False
        temporary_dhcp = TemporaryDHCP() if allow_dhcp else None
        def mark_reconnect():
            nonlocal repair_reconnected
            repair_reconnected = True
        try:
            if original.ssid != DIRECT_SSID:
                if kind == 'hardware_off':
                    raise LocalWiFiError('无线网卡的硬件无线开关已关闭。请检查物理开关、飞行模式或系统限制，手动开启 WiFi 后重试。')
                if kind == 'off_unknown':
                    raise LocalWiFiError('WiFi 已关闭，但无法确认可以自动开启。请手动开启 WiFi、检查飞行模式后重试。')
                if kind == 'software_off':
                    if not allow_radio:
                        raise LocalWiFiError('本机 WiFi 开关未开启。请在 Windows 中打开 WiFi，或勾选软件中的“WiFi 关闭时允许临时开启”，再重试。')
                    if original.state in (1,2) or original.profile:
                        raise LocalWiFiError('无线开关与连接状态不一致，请等待 Windows 网络状态稳定后重试。')
                    notify_local('操作前 WiFi 开关关闭；已授权临时开启')
                    report_progress(progress, '正在临时开启电脑 WiFi')
                    log('按用户授权临时开启 WiFi；操作结束后恢复原开关。')
                    # 先记下恢复责任，哪怕设置调用出错也检查和恢复可能的部分修改。
                    radio_changed = True
                    for i,sw,hw in radio_before:
                        if sw == RADIO_OFF and hw == RADIO_ON:
                            # 一个 PHY 的修改可能已连带打开其它 PHY。
                            if radio_kind(wlan.radio_states(iface)) == 'on':
                                break
                            try:
                                wlan.set_radio(iface, i, RADIO_ON)
                            except WLANError as exc:
                                log(f'临时开启 WiFi 调用失败（0x{exc.code:08X}）。')
                                raise LocalWiFiError('Windows 未允许软件自动开启 WiFi。请手动打开 WiFi，并检查飞行模式、驱动和系统权限后重试。') from exc
                    wait_radio(wlan, iface, lambda r: radio_kind(r) == 'on')
                    # Windows 可能自动重连保存的网络，仍以开关关闭为原始状态。
                    wait_local(wlan, iface, lambda c: c.state in (1,2,4), timeout=15)
                    log('已确认 WiFi 开关开启。')
                    report_progress(progress, '等待无线网卡初始化')
                    log('无线开关刚开启，等待 1.5 秒以减轻初始化时扫描冲突。')
                    time.sleep(1.5)
                ensure_direct_profile(wlan, iface, log)
            label = original.ssid or ('WiFi 开关关闭' if kind=='software_off' else 'WLAN 未连接（可能使用有线网络）')
            notify_local(label)
            log(f'本机操作前网络：{label}')
            if original.ssid != DIRECT_SSID:
                changed = True
                connect_direct(wlan, iface, log, progress=progress, allow_temp_profile=allow_temp_profile)
            else:
                log('电脑已经连接打印机 WiFi Direct，无需切换。')
            log('本机无线关联已确认，开始等待直连 IPv4 与打印机管理接口。')
            with direct_route(wlan, iface, log) as index:
                root = wait_control(log, wlan=wlan, iface=iface, index=index, mark_reconnect=mark_reconnect, progress=progress, temporary_dhcp=temporary_dhcp)
                log('控制通道可用，设备身份已核对。')
                yield root, original.ssid if original.ssid != DIRECT_SSID else ''
        finally:
            ipv4_restore_failed=False
            if temporary_dhcp is not None and temporary_dhcp.attempted:
                report_progress(progress,'正在还原本机无线 IPv4 配置')
                try:
                    temporary_dhcp.restore(log)
                except Exception as exc:
                    ipv4_restore_failed=True
                    detail=str(exc) if isinstance(exc,RuntimeError) else transport_error(exc)
                    log(f'警告：本机 IPv4 配置恢复未确认（{detail}）。恢复记录：{temporary_dhcp.backup}。请核对备份；不要盲目修改有线网卡。')
            if radio_changed or changed or repair_reconnected:
                report_progress(progress, '正在恢复本机操作前的 WiFi 状态')
                try:
                    if radio_changed:
                        # 原 WiFi 开关关闭：恢复软件电源状态本身即结束临时连接。
                        restore_radio(wlan, iface, radio_before, log)
                    else:
                        restore_local(wlan, iface, original, log)
                except Exception as e:
                    detail = str(e) if isinstance(e, RuntimeError) else type(e).__name__
                    log(f'警告：电脑原网络恢复未确认（{detail}）。请手动检查 Windows WiFi 列表及开关。')
                    notify_local('恢复未确认，请手动检查 WiFi')
                    report('unconfirmed')
                else:
                    # restore_local 已核实原 WiFi 或 disconnected；restore_radio 已核实原开关。
                    # 这不是打印机端的释放确认，因此仅用于恢复后估计。
                    report('unconfirmed' if ipv4_restore_failed else ('kept' if original.ssid == DIRECT_SSID else 'released'))
            else:
                log('电脑无线网络连接状态保持原状。')
                report('unconfirmed' if ipv4_restore_failed else 'kept')
            if ipv4_restore_failed:
                notify_local('IPv4 恢复未确认，请检查恢复记录和完整日志')


# ===== 打印机查询、扫描与切换 =====
def status_label(root):
    rows = infrastructure_rows(root)
    if not rows: return '未识别路由器无线状态'
    r = rows[0]
    state = '已关联' if associated(r, r['ssid']) and r['ssid'] else '未关联 / 未确认'
    return f"{r['ssid'] or '未知 SSID'}  ·  {state}"


# ===== WiFi Direct 客户端列表（实机抓包确认的只读页面） =====
# 上限来自该打印机面板。实际数量只来自 EWS 客户端表格。
DIRECT_LIMIT = 5


@dataclass(frozen=True)
class DirectCount:
    count: int | None
    sampled: str
    source: str = ''
    clients: tuple = ()  # tuple[(IPv4, MAC), ...]；只在当前进程内保留
    local_ip: str = ''   # 自动模式中已核验的控制 socket 源 IPv4
    release_state: str = 'pending'  # pending / kept / released / unconfirmed


def _compact_label(s):
    return re.sub(r'[\s\u200b\ufeff:：]+', '', s).casefold()


_CLIENT_SECTIONS = (
    '已连接的客户端数', '已连接客户端数', '已连接的客户端', '已连接客户端',
    '已连接的客户机数', '已连接的设备数', '已连接设备数',
    'Number of Connected Clients', 'Connected Client Count', 'Connected Clients',
    'Number of Connected Devices', 'Connected Devices',
)
_SECTION_LABELS = tuple(_compact_label(t) for t in _CLIENT_SECTIONS)
_IP_LABELS = {_compact_label(t) for t in ('IP 地址', 'IPv4 地址', 'IP Address', 'IPv4 Address')}
_MAC_LABELS = {_compact_label(t) for t in ('硬件地址', 'MAC 地址', '物理地址', 'Hardware Address', 'MAC Address', 'Physical Address')}
_EMPTY_LABELS = {_compact_label(t) for t in (
    '无', '无已连接的客户端', '无已连接客户端', '没有已连接的客户端', '没有已连接客户端',
    '没有连接的客户端', '未连接任何客户端', '无连接设备', '没有连接的设备',
    'None', 'No connected clients', 'No clients connected', 'No connected devices',
    'No devices connected', 'No clients', '0', '0/5', '0 台', '0 个',
)}


class _DirectClientsHTML(HTMLParser):
    """读 HTML 中的实际表格；支持嵌套布局表格和 th/td 混用。

    不执行脚本，不读取 input 值、表单、密码或 Cookie，不把整页 IP 当作客户端。
    仅保存单元格可见文字，不对外输出 HTML。
    """
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.tables = []
        self.section_seen = False
        self.tail = ''
        self.skip = []

    @staticmethod
    def _hidden(attrs):
        a = dict(attrs)
        style = re.sub(r'\s+', '', a.get('style') or '').casefold()
        return ('hidden' in a or 'display:none' in style or 'visibility:hidden' in style)

    @staticmethod
    def _close_cell(table):
        if table['cell'] is not None:
            if table['row'] is None:
                table['row'] = []
            table['row'].append(' '.join(''.join(table['cell']).split()))
            table['cell'] = None

    def _close_row(self, table):
        self._close_cell(table)
        if table['row'] is not None:
            table['rows'].append((tuple(table['row']), self.section_seen))
            table['row'] = None

    def handle_starttag(self, tag, attrs):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.append(tag)
            return
        if tag in ('script','style','template','noscript','head','textarea','select'):
            self.skip.append(tag)
            return
        if tag == 'table':
            hidden = self._hidden(attrs) or bool(self.stack and self.stack[-1]['hidden'])
            self.stack.append({'rows': [], 'row': None, 'cell': None, 'hidden': hidden})
            return
        if not self.stack or self.stack[-1]['hidden']:
            return
        table = self.stack[-1]
        if tag == 'tr':
            self._close_row(table)
            table['row'] = []
        elif tag in ('th','td'):
            self._close_cell(table)
            if table['row'] is None:
                table['row'] = []
            table['cell'] = []
        elif tag == 'br' and table['cell'] is not None:
            table['cell'].append(' ')

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if not self.stack:
            return
        table = self.stack[-1]
        if tag == 'table':
            self._close_row(table)
            self.stack.pop()
            if not table['hidden']:
                self.tables.append(table['rows'])
        elif tag in ('td','th'):
            self._close_cell(table)
        elif tag == 'tr':
            self._close_row(table)

    def handle_data(self, text):
        if self.skip or (self.stack and self.stack[-1]['hidden']):
            return
        # 可见标题可能被 span/b 标签拆成几段。
        if not self.section_seen:
            self.tail = (self.tail + _compact_label(text))[-256:]
            self.section_seen = any(t in self.tail for t in _SECTION_LABELS)
        if self.stack and self.stack[-1]['cell'] is not None:
            self.stack[-1]['cell'].append(text)


def _client_address(ip, mac):
    try:
        addr = ipaddress.IPv4Address(ip.strip())
        if addr.is_unspecified or addr.is_multicast or addr.is_loopback or str(addr) in (HOST,'255.255.255.255'):
            return None
    except ValueError:
        return None
    raw = mac.strip()
    if not re.fullmatch(r'(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}|[0-9a-fA-F]{12}', raw):
        return None
    raw = re.sub(r'[:-]', '', raw).lower()
    if raw in ('0'*12, 'f'*12):
        return None
    return str(addr), ':'.join(raw[i:i+2] for i in range(0,12,2))


def parse_direct_clients(data):
    """返回经确认的客户端元组；无法确认时返回 None，而不是 0。

    已验证的是网页地址和浏览器显示的两列，尚未取得真实响应 HTML。
    若 HTML 只有 JS 动态行或布局无法识别，保守返回 None。
    """
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        # 旧固件中文页面也可能使用 GBK；英文标签在两种编码下均可读取。
        text = data.decode('gb18030', errors='replace')
    parser = _DirectClientsHTML()
    parser.feed(text)
    parser.close()
    candidates = []
    for rows in parser.tables:
        for i,(cells, scoped) in enumerate(rows):
            if not scoped:
                continue
            labels = tuple(_compact_label(c) for c in cells)
            ipcols = [j for j,x in enumerate(labels) if x in _IP_LABELS]
            maccols = [j for j,x in enumerate(labels) if x in _MAC_LABELS]
            if len(ipcols) != 1 or len(maccols) != 1 or ipcols[0] == maccols[0]:
                continue
            # 只识别实机截图的 IP / MAC 两列，允许布局附加的空白单元格。
            if any(x and j not in (ipcols[0],maccols[0]) for j,x in enumerate(labels)):
                continue
            entries = []
            empty = False
            valid = True
            for cells2,_ in rows[i+1:]:
                nonempty = [x for x in cells2 if x.strip()]
                if not nonempty:
                    continue
                if len(nonempty)==1 and _compact_label(nonempty[0]) in _EMPTY_LABELS:
                    empty = True
                    continue
                if len(cells2) <= max(ipcols[0],maccols[0]):
                    valid = False
                    break
                item = _client_address(cells2[ipcols[0]], cells2[maccols[0]])
                if item is None or any(x.strip() and j not in (ipcols[0],maccols[0]) for j,x in enumerate(cells2)):
                    valid = False
                    break
                if item not in entries:
                    entries.append(item)
            # 只有表头、JS 动态填充、字段不完整或存在相互冲突的行时，不报 0。
            if (not valid or (entries and empty) or (not entries and not empty)
                    or len(entries) > DIRECT_LIMIT
                    or len({x[0] for x in entries}) != len(entries)
                    or len({x[1] for x in entries}) != len(entries)):
                candidates.append(None)
            else:
                candidates.append(tuple(entries))
            break
    if not candidates or any(c is None for c in candidates):
        return None
    # 重复渲染相同表格不重复计数；多张表冲突则未确认。
    if any(set(c) != set(candidates[0]) for c in candidates[1:]):
        return None
    return candidates[0]


def read_direct_count(root, log):
    """在已核验的控制会话中只发一条实际抓包 GET，不影响原有操作。

    不请求未知管理端点，不执行网页中的代码，不保存或打印响应正文。
    root 参数保留，供原有查询/切换流程调用；设备身份由 read_printer 核验。
    """
    prev_timeout = getattr(_control_route, 'timeout', 8)
    _control_route.timeout = min(prev_timeout, 5)
    try:
        _control_route.client_page_source = ''
        code,data = request('GET', DIRECT_CLIENTS_PAGE)
        log(f'WiFi Direct 客户端设置页 HTTP {code}。')
        sampled = time.strftime('%H:%M:%S')
        if code == 200:
            clients = parse_direct_clients(data)
            if clients is not None:
                n = len(clients)
                local_ip = getattr(_control_route,'client_page_source','') or ''
                if not local_ip and getattr(_control_route,'index',None):
                    local_ip = getattr(_control_route,'source','') or ''
                log(f'WiFi Direct 设备数：{n}/{DIRECT_LIMIT}（EWS 客户端表格，{sampled}，查询时可能包含本机）。')
                return DirectCount(n,sampled,'EWS 客户端表格',clients,local_ip)
            log('EWS 已返回网页，但未识别完整客户端表格；可能需要核对实际 HTML 或动态生成方式。不将缺失数据当作 0 台。')
        else:
            log(f'直连设备数读取未完成（HTTP {code}），不影响原控制功能。')
        return DirectCount(None,sampled)
    except Exception as exc:
        log(f'直连设备数附加查询未完成（{type(exc).__name__}）；不影响原控制功能。')
        return DirectCount(None,time.strftime('%H:%M:%S'))
    finally:
        _control_route.timeout = prev_timeout


def released_local(snapshot):
    """只有已确认恢复且快照中唯一匹配本机，才扣除本次临时连接。"""
    return bool(snapshot is not None and snapshot.count is not None
                and snapshot.count > 0 and snapshot.release_state == 'released'
                and snapshot.local_ip and snapshot.count == len(snapshot.clients)
                and sum(ip == snapshot.local_ip for ip, _ in snapshot.clients) == 1)


def displayed_direct_count(snapshot):
    if snapshot is None or snapshot.count is None:
        return None
    return snapshot.count - int(released_local(snapshot))


def direct_count_display(snapshot):
    if snapshot is None:
        return f'— / {DIRECT_LIMIT}', '尚未查询 · 上限 5 台', 'muted'
    if snapshot.count is None:
        return f'— / {DIRECT_LIMIT}', f'数量未确认 · {snapshot.sampled}', 'muted'
    n = displayed_direct_count(snapshot)
    kind = 'error' if n == DIRECT_LIMIT else 'warn' if n == DIRECT_LIMIT-1 else 'ok'
    if released_local(snapshot):
        detail = f'估计剩余 {DIRECT_LIMIT-n} · 查询时 {snapshot.count}/{DIRECT_LIMIT}\n{snapshot.sampled} · 已扣除本机'
    elif snapshot.release_state == 'released':
        detail = f'查询时剩余 {DIRECT_LIMIT-n} · {snapshot.sampled}\n未匹配本机，未扣减'
    elif snapshot.release_state == 'unconfirmed':
        detail = f'查询时剩余 {DIRECT_LIMIT-n} · {snapshot.sampled}\n本机恢复未确认，未扣减'
    else:
        detail = f'查询时剩余 {DIRECT_LIMIT-n} · {snapshot.sampled}'
    return f'{n} / {DIRECT_LIMIT}', detail, kind



def scan_gui(log, progress=None):
    report_progress(progress, '正在扫描打印机附近 WiFi')
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        code, data = request('GET', NETWORKS)
        log(f'打印机扫描接口 HTTP {code}')
        check_http(code, {200,202})
        if code == 200:
            return network_rows(parse_xml(data))
        time.sleep(2)
    raise RuntimeError('打印机扫描超时。未发送配置。')


def perform_switch(ssid, mode, body, log, status_cb, progress=None):
    # 二次核对身份和当前状态；没有必要时不写入。
    root = read_printer(log)
    if any(associated(r, ssid) for r in infrastructure_rows(root)):
        log('打印机已关联该 WiFi，不再重复发送 PUT。')
        status_cb(status_label(root))
        return 'already'
    acknowledged = False
    report_progress(progress, '正在向打印机发送 WiFi 切换指令')
    try:
        code, _ = request('PUT', ACTIVE, body)
    except (OSError, http.client.HTTPException, ValueError):
        log('PUT 响应不完整，配置是否生效未知；仅继续 GET 查询，不重复写入。')
    else:
        log(f'PUT 返回 HTTP {code}，不代表无线关联成功。')
        check_http(code, {200})
        acknowledged = True
    start = time.monotonic()
    last_state_available = False
    failed_queries = 0
    while time.monotonic()-start < SWITCH_TIMEOUT:
        report_progress(progress, '等待打印机关联目标 WiFi' if not failed_queries else f'打印机切换中，重新查询无线状态（第 {failed_queries} 次）')
        try:
            root = read_printer(log)
            status_cb(status_label(root))
            rows = infrastructure_rows(root)
            last_state_available = bool(rows)
            for r in rows:
                log(f"[{time.monotonic()-start:.0f}s] {r['ssid']!r} | IsConnected={r['connected'] or '?'} | BSSID={r['bssid'] or '?'}")
                if associated(r, ssid):
                    log('打印机无线关联成功。有效 IPv4 地址和实际打印仍需检查。')
                    return 'connected' if acknowledged else 'uncertain'
        except (OSError, http.client.HTTPException, ET.ParseError) as exc:
            last_state_available = False
            failed_queries += 1
            report_progress(progress, f'切换期间通信暂断，等待只读重试（已失败 {failed_queries} 次）')
            log(f'控制通道暂不可用（{transport_error(exc)}），继续只读查询。')
            # 打印机切换外部 WiFi 时，直连的 IPv4 偶尔也可能重新分配。
            # 仅重新读取源地址，不重发 PUT，不修改 Windows 网络。
            index = getattr(_control_route, 'index', None)
            if index:
                try:
                    source, _, description = direct_ipv4_summary(read_direct_ipv4(index))
                    _control_route.source = source
                    log(f'已重新检查控制网卡 IPv4：{description}')
                except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
                    _control_route.source = None
        time.sleep(min(POLL_INTERVAL, max(0, SWITCH_TIMEOUT - (time.monotonic()-start))))
    log('轮询超时：未验证无线关联成功。未自动重发 PUT，也未回滚打印机配置。')
    return 'failed' if last_state_available else 'unreachable'


@dataclass(frozen=True)
class SwitchResult:
    ssid: str
    outcome: str
    credential: str = 'none'  # none / saved / save_failed


@dataclass(frozen=True)
class Feedback:
    status: str
    severity: str  # '' / info / warning / error
    title: str = ''
    message: str = ''


def completion_feedback(kind, result, restore_failed=False):
    """仅生成提示文本，不访问设备、不读写凭据、不调用 Tk。"""
    if kind == 'local_wifi':
        feedback = Feedback('本机无线网络未就绪', 'warning', '请检查本机 WiFi', str(result))
    elif kind == 'association_error':
        feedback = Feedback('本机直连未成功；未发送打印机配置', 'warning', '无法连接打印机 WiFi Direct', str(result) + '\n\n无法连接时也无法通过直连查询当前总设备数。请检查打印机屏幕设备数是否达到 5/5；不要仅凭报错判断已经满员。')
    elif kind == 'dhcp_error':
        feedback = Feedback('无线网卡 DHCP 未就绪，请检查 IPv4 设置', 'warning', '请开启无线网卡自动获取 IP', str(result))
    elif kind == 'control_error':
        feedback = Feedback('打印机控制通道未就绪；未发送配置', 'warning', '无法访问打印机', str(result))
    elif kind == 'error':
        feedback = Feedback('操作未完成，请检查日志', 'error', '操作异常',
                            f'{result}\n\n无法确认本次操作完成。请检查打印机、WiFi Direct 和运行日志。')
    elif not isinstance(result, SwitchResult):
        # 普通查询/扫描成功不弹窗，避免频繁打扰。
        feedback = Feedback(str(result), '')
    else:
        target = f'目标网络：{result.ssid}'
        if result.outcome == 'connected':
            message = (f'{target}\n\n打印机已成功关联目标 WiFi。'
                       '\n\n请核实打印机 IPv4 地址并测试实际打印。')
            status = '无线关联成功；请核实 IPv4 并测试打印'
            severity, title = 'info', 'WiFi 切换成功'
            if result.credential == 'saved':
                message += '\n密码已保存，下次选择该网络时自动填入。'
            elif result.credential == 'save_failed':
                status = '无线关联成功；密码保存失败；请核实 IPv4'
                severity, title = 'warning', 'WiFi 已连接，密码未保存'
                message += '\n\n密码未能保存，请检查 Windows 凭据管理器。'
            feedback = Feedback(status, severity, title, message)
        elif result.outcome == 'already':
            feedback = Feedback('打印机已关联目标网络；实际打印未验证', 'info',
                                '无需重复切换', f'{target}\n\n打印机已连接该 WiFi，无需重复切换。'
                                '\n本次输入的密码未经验证，未新存或覆盖密码。')
        elif result.outcome == 'uncertain':
            feedback = Feedback('已观察到无线关联；配置响应未确认，未保存密码', 'warning',
                                '无线关联已观察到', f'{target}\n\n已查询到打印机关联该网络，但未确认配置请求响应。'
                                '\n未新存或覆盖密码，请核实 IPv4 并测试打印。')
        elif result.outcome == 'failed':
            feedback = Feedback('连接超时；未验证无线关联成功', 'error', 'WiFi 连接失败',
                                f'{target}\n\n在约 {SWITCH_TIMEOUT} 秒内未确认打印机成功连接该 WiFi。'
                                '\n\n可能原因：WiFi 密码错误、认证模式不匹配、路由器限制或信号不稳定。'
                                '\n请检查密码和网络设置后重试。原有已保存的密码未被覆盖。'
                                '\n程序没有自动恢复打印机原 WiFi。')
        elif result.outcome == 'unreachable':
            feedback = Feedback('控制通道不可用或状态未报告；切换结果未确认', 'warning',
                                '无法确认 WiFi 切换结果', f'{target}\n\n轮询超时，打印机控制通道不可用或未返回有效无线状态。'
                                '\n当前无法确认是否切换成功，也不能判断密码是否正确。'
                                '\n请重新连接 WiFi Direct 并查询状态，再决定是否重试。'
                                '\n未新存或覆盖密码，未自动回滚打印机配置。')
        else:
            feedback = Feedback('切换结果未确认', 'warning', '切换结果未确认',
                                f'{target}\n\n请查询打印机状态及运行日志。')
    if restore_failed:
        status = feedback.status + '；本机 WiFi 恢复未确认'
        message = (feedback.message + '\n\n' if feedback.message else '') + (
            '未能确认电脑无线网卡恢复到操作前状态。请在 Windows WiFi 列表检查：若原 WiFi 开关关闭，请将其恢复为关闭；若原来 WLAN 未连接，请确认已断开打印机直连；若原来使用 WiFi，请恢复原网络。若日志显示 IPv4 恢复未确认，请按所示 DHCP 恢复记录核对原静态地址、网关及 DNS。')
        if feedback.severity in ('', 'info'):
            title = (feedback.title + '（本机网络恢复异常）' if feedback.title else '本机网络恢复异常')
            return Feedback(status, 'warning', title, message)
        return Feedback(status, feedback.severity, feedback.title, message)
    return feedback

# ===== V1.2.7 界面显示与只读网络检测 =====
import tkinter.font as tkfont
import json
import subprocess
import ipaddress

APP_VERSION = 'V1.6.0'
from ui_art import BG, CARD, INK, MUTED, LINE, BLUE, GREEN, AMBER, RED
from printer_ui import Dashboard, auto_scroll


def install_checkbutton_indicators(root, style, px):
    """Use DPI-scaled checkmarks rather than the clam theme's cross.

    The images belong to this root and only replace the indicator element;
    ttk retains its original label, keyboard focus, state and command bindings.
    """
    size, gap = max(12, px(18)), px(7)
    samples = 4
    def rgb(hexcolor):
        return tuple(int(hexcolor[i:i+2], 16) for i in (1, 3, 5))

    def rounded_contains(x, y, inset, radius):
        lo, hi = inset, 18 - inset
        if not (lo <= x <= hi and lo <= y <= hi):
            return False
        cx = min(max(x, lo + radius), hi - radius)
        cy = min(max(y, lo + radius), hi - radius)
        return (x-cx)**2 + (y-cy)**2 <= radius**2

    def distance_sq(x, y, a, b):
        dx, dy = b[0]-a[0], b[1]-a[1]
        t = max(0, min(1, ((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy)))
        return (x-a[0]-t*dx)**2 + (y-a[1]-t*dy)**2

    # Cache the coverage masks once for this DPI. Coordinates are in a
    # logical 18x18 square, so the border and tick scale together.
    masks = []
    for j in range(size):
        row = []
        for i in range(size):
            outer = inner = mark = 0
            for sy in range(samples):
                for sx in range(samples):
                    x = (i+(sx+0.5)/samples)*18/size
                    y = (j+(sy+0.5)/samples)*18/size
                    outer += rounded_contains(x, y, 0.75, 2.5)
                    inner += rounded_contains(x, y, 1.85, 1.4)
                    mark += min(distance_sq(x,y,(4.5,9),(7.5,12)),
                                distance_sq(x,y,(7.5,12),(13.4,5.8))) <= 1.13**2
            row.append((outer,inner,mark))
        masks.append(row)

    def make_image(bg, border, fill, tick=None):
        colors = tuple(map(rgb,(bg,border,fill,tick or fill)))
        count = samples*samples
        data = bytearray()
        for row in masks:
            for outer,inner,mark in row:
                mark = min(mark,inner) if tick else 0
                weights = (count-outer,outer-inner,inner-mark,mark)
                data.extend(round(sum(c[k]*w for c,w in zip(colors,weights))/count)
                            for k in range(3))
            data.extend(bytes(colors[0])*gap)
        ppm = f'P6\n{size+gap} {size}\n255\n'.encode('ascii') + bytes(data)
        return tk.PhotoImage(master=root,data=ppm,format='PPM')

    def replace_indicator(layout, element):
        result = []
        for name,opts in layout:
            opts = dict(opts)
            if 'children' in opts:
                opts['children'] = replace_indicator(opts['children'], element)
            if name.endswith('.indicator'):
                name = element
            result.append((name,opts))
        return result

    original = style.layout('TCheckbutton')
    images = []
    for suffix, background, style_name in [('Card',CARD,'TCheckbutton'),
                                           ('Page',BG,'Page.TCheckbutton')]:
        off = make_image(background,'#98A9B9',CARD)
        off_active = make_image(background,BLUE,CARD)
        on = make_image(background,BLUE,BLUE,'#FFFFFF')
        on_active = make_image(background,'#194F96','#194F96','#FFFFFF')
        off_disabled = make_image(background,'#C4CED9','#EDF1F5')
        on_disabled = make_image(background,'#A7B7C8','#A7B7C8','#FFFFFF')
        images.extend((off,off_active,on,on_active,off_disabled,on_disabled))
        element = 'ZYY.'+suffix+'.Checkbutton.indicator'
        style.element_create(element,'image',off,
                             ('disabled','selected',on_disabled),
                             ('disabled',off_disabled),
                             ('selected','active',on_active),
                             ('selected',on),('active',off_active),sticky='')
        style.layout(style_name,replace_indicator(original,element))
    # Tk widgets hold only image names, so keep Python references alive.
    return images


def enable_dpi_awareness():
    """Tk 创建之前设置系统 DPI 感知。EXE 清单也声明相同模式。
    采用 system-aware，避免旧版 Tk 在逐显示器 DPI 变化时控件错位。
    """
    if os.name != 'nt':
        return
    try:
        fn = C.windll.user32.SetProcessDpiAwarenessContext
        fn.argtypes = [P]; fn.restype = C.c_int
        if fn(P(-2)):
            return
    except (AttributeError, OSError):
        pass
    try:
        if C.windll.shcore.SetProcessDpiAwareness(1) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        C.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def configure_dpi(root):
    """按 Windows 实际 DPI 调整 Tk 的 point->pixel 比例，不固定 1.2。"""
    if os.name == 'nt':
        try:
            fn = C.windll.user32.GetDpiForWindow
            fn.argtypes = [P]; fn.restype = D
            dpi = fn(P(root.winfo_id()))
            if 72 <= dpi <= 600:
                root.tk.call('tk', 'scaling', dpi / 72.0)
        except (AttributeError, OSError, tk.TclError):
            pass
    return max(0.75, min(6.25, float(root.tk.call('tk', 'scaling')) * 72 / 96))


def workarea(root):
    w, h = root.winfo_screenwidth(), root.winfo_screenheight()
    if os.name == 'nt':
        try:
            class RECT(C.Structure):
                _fields_ = [(k, C.c_long) for k in ('left','top','right','bottom')]
            rect = RECT()
            fn = C.windll.user32.SystemParametersInfoW
            fn.argtypes = [D,D,P,D]; fn.restype = C.c_int
            if fn(0x0030, 0, C.byref(rect), 0):
                return rect.right - rect.left, rect.bottom - rect.top
        except (AttributeError, OSError):
            pass
    return w, max(250,h-40)


def wired_summary(rows):
    if not isinstance(rows, list):
        raise ValueError('非预期有线网卡数据')
    if not rows:
        return ('未检测到有线网卡', 'Windows 未报告物理以太网适配器', 'muted')
    active = [r for r in rows if r.get('media') == 1 and r.get('oper') == 1]
    if not active:
        if any(r.get('media') == 1 for r in rows):
            return ('网线已连接，网卡未就绪', '请检查 Windows 网络设置', 'warn')
        if all(r.get('media') == 2 or r.get('oper') == 2 for r in rows):
            return ('未连接', '已检测到物理有线网卡', 'muted')
        return ('状态未确认', '已检测到物理有线网卡', 'warn')
    ips = []
    for r in active:
        for raw in r.get('ips') or []:
            try:
                ip = ipaddress.IPv4Address(raw)
                if not (ip.is_unspecified or ip.is_loopback):
                    ips.append(str(ip))
            except (ValueError, TypeError):
                pass
    ips = list(dict.fromkeys(ips))
    normal = [ip for ip in ips if not ipaddress.IPv4Address(ip).is_link_local]
    if normal:
        shown = ' · '.join(normal[:2]) + (' 等' if len(normal)>2 else '')
        return ('已连接', 'IPv4  ' + shown, 'ok')
    if ips:
        return ('已连接，IPv4 待确认', '本地链路地址 ' + ips[0], 'warn')
    return ('已连接，IPv4 未确认', '未报告正常 IPv4；未检测互联网', 'warn')


def read_wired_status():
    """只读物理以太网状态，过滤虚拟网卡，不修改地址或路由。"""
    if os.name != 'nt':
        return ('当前平台不支持', '有线检测仅支持 Windows', 'muted')
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$rows = @(Get-NetAdapter -Physical | Where-Object {$_.InterfaceType -eq 6} | ForEach-Object {
    $a = $_
    $ips = @(Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object {$_.IPAddress})
    [PSCustomObject]@{media=[int]$a.MediaConnectState;oper=[int]$a.InterfaceOperationalStatus;ips=$ips}
})
ConvertTo-Json -InputObject $rows -Depth 4 -Compress
"""
    try:
        exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
        proc = subprocess.run([exe,'-NoLogo','-NoProfile','-NonInteractive','-Command',script],
                              capture_output=True, timeout=8, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if proc.returncode:
            raise RuntimeError('PowerShell 查询未成功')
        return wired_summary(json.loads(proc.stdout.decode('utf-8-sig')))
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError, RuntimeError):
        return ('状态未确认', 'Windows 有线网络查询不可用', 'warn')


def read_wireless_status():
    """仅使用原生 WLAN API 读取状态；不读取系统已保存的 WiFi 密码。"""
    try:
        with WLAN() as wlan:
            interfaces = wlan.interfaces()
            if not interfaces:
                return ('无可用无线网卡', '请检查硬件、驱动及 WLAN 服务', 'warn', None)
            states=[]; kinds=[]; unknown=False
            for iface in interfaces:
                kinds.append(radio_kind(get_radio(wlan, iface)))
                try:
                    states.append(wlan.current(iface))
                except (RuntimeError,OSError):
                    unknown=True
            linked = [c.ssid for c in states if c.state in (1,2) and c.ssid]
            linked = list(dict.fromkeys(linked))
            direct = DIRECT_SSID in linked
            if linked:
                ordinary = [ssid for ssid in linked if ssid != DIRECT_SSID]
                return ('已连接', ' · '.join(linked), 'ok', direct, ordinary[0] if len(ordinary)==1 else '')
            if kinds and all(k in ('software_off','hardware_off','off_unknown') for k in kinds):
                if all(k == 'hardware_off' for k in kinds):
                    return ('WiFi 已关闭', '硬件无线开关关闭，请手动检查', 'warn', False)
                if any(k == 'software_off' for k in kinds):
                    return ('WiFi 已关闭', '可手动打开或授权软件临时开启', 'warn', False)
                return ('WiFi 已关闭', '请检查无线开关及飞行模式', 'warn', False)
            if unknown or not states:
                return ('状态未确认', '无线网卡存在；连接状态读取受限', 'warn', None)
            if all(c.state == 4 for c in states):
                return ('未连接', '无线网卡可用，可按需建立直连', 'muted', False)
            return ('未就绪 / 连接中', '请检查 WLAN 开关或等待状态稳定', 'warn', False)
    except (RuntimeError,OSError):
        return ('无线状态未确认', '请检查 WLAN 驱动、服务及访问权限', 'warn', None)


# ===== 图形界面（Tkinter，Python 标准库） =====
import printer_setup


class DirectStore(CredentialStore):
    @staticmethod
    def target(identity):
        return 'LabPrinterWiFi-OSS/Direct/' + hashlib.sha256(identity.encode()).hexdigest()


def bind_device(profile, key):
    """Called on the UI thread before networking, or while the dashboard is idle."""
    import file_print
    global HOST, BASE, REFERER, EXPECTED_MAC, DIRECT_SSID, DIRECT_PASSWORD, DIRECT_RETRY_PROFILE
    if not key:
        raise RuntimeError('未找到直连凭据，请在连接设置中重新配置。')
    HOST = profile.host
    BASE = 'http://' + HOST
    REFERER = BASE + '/set_config_network_Wireless.html?tab=Networking&menu=NetWireless'
    EXPECTED_MAC, DIRECT_SSID, DIRECT_PASSWORD = profile.mac, profile.ssid, key
    DIRECT_RETRY_PROFILE = 'LabPrinterWiFi OSS ' + profile.mac
    file_print.M477 = profile.queue


class App(Dashboard):
    read_device_snapshot = staticmethod(read_device_snapshot)
    def __init__(self, root, *, load_device=False):
        self.root = root
        self.profile = None
        warning = ''
        if load_device:
            try:
                self.profile = printer_setup.load()
                if self.profile:
                    bind_device(self.profile, DirectStore().read(self.profile.credential))
            except (RuntimeError, OSError):
                warning = '直连信息不可用，请在连接设置中重新配置。'
        self.scale = configure_dpi(root)
        self.px = lambda n: max(1, round(n * self.scale))
        p = self.px
        root.title(f'实验室打印机助手 {APP_VERSION}')
        root.configure(background=BG)
        sw,sh = workarea(root)
        aw,ah = max(300,sw-p(32)),max(240,sh-p(64))
        self.available_height=ah
        root.geometry(f'{min(p(1120),aw)}x{min(p(852),ah)}')
        root.minsize(min(p(880),aw),min(p(540),ah))
        self.events=queue.Queue(); self.busy=False
        self.operation_started=0.0; self.operation_stage=''; self.operation_elapsed=-1
        self.log_window=None; self.log_view=None
        self.rows=[]; self.original_ssid=''
        self.vault=CredentialStore()
        self.selection_id=None; self.restore_credential_after_task=False; self.saved_credential=False
        self.local_text=tk.StringVar(value='尚未操作')
        self.printer_text=tk.StringVar(value='尚未查询')
        self.result_text=tk.StringVar(value='就绪 · 请刷新打印机及 WiFi 列表')
        self.auto=tk.BooleanVar(value=True)
        self.allow_radio=tk.BooleanVar(value=True)
        self.allow_dhcp=tk.BooleanVar(value=True)
        self.allow_temp_profile=tk.BooleanVar(value=True)
        self.password=tk.StringVar(); self.mode=tk.StringVar(value='自动')
        self.target_text=tk.StringVar(value='从左侧选择 WiFi')
        self.reveal=tk.BooleanVar(value=False); self.remember=tk.BooleanVar(value=False)
        self.credential_text=tk.StringVar(value='勾选后，仅在成功切换时保存密码。')
        self.wired_text=tk.StringVar(value='正在检测…'); self.wired_detail=tk.StringVar(value='物理以太网适配器')
        self.wlan_text=tk.StringVar(value='正在检测…'); self.wlan_detail=tk.StringVar(value='Windows WLAN')
        self.control_text=tk.StringVar(value='自动直连 · 结束后恢复')
        self.probe_time=tk.StringVar(value='本机状态自动刷新')
        self.count_text=tk.StringVar(value='等待扫描')
        self.direct_count_snapshot=None
        self.direct_count_stale=False
        self.direct_count_text=tk.StringVar(value='— / 5')
        self.direct_count_detail=tk.StringVar(value='尚未查询 · 上限 5 台')
        self.count_queried_in_task=False
        self.probe_generation=0; self.probe_inflight=False; self.probe_pending=False
        self._layout_job=None
        self.configure_styles(install_checkbutton_indicators)
        self.build_dashboard(APP_VERSION, HOST if EXPECTED_MAC else '未配置', DIRECT_LIMIT)
        if not EXPECTED_MAC:
            self.result_text.set(warning or '打印和扫描可直接使用。管理网络请先配置打印机。')
            self.empty_title.configure(text='尚未配置打印机直连')
            self.empty_tip.configure(text='点击「连接设置」中的「配置打印机」，或直接使用文件打印和扫描。')
        self.update_controls()
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.drain_job=root.after(80,self.drain)
        root.bind('<MouseWheel>',self.on_page_wheel,add='+')
        root.bind('<Button-4>',self.on_page_wheel,add='+'); root.bind('<Button-5>',self.on_page_wheel,add='+')
        self.write_log(f'程序启动 · {APP_VERSION} · 界面缩放 {self.scale*100:.0f}% 。')
        self.write_log('准备检查直连配置，不切换电脑网络。')
        try:
            pending=pending_dhcp_backup()
            if os.name=='nt' and pending.exists():
                self.write_log(f'发现未确认的 DHCP 恢复记录：{pending}。临时 DHCP 功能将拒绝覆盖该记录，请先核对本机原配置。')
        except (RuntimeError,OSError):
            pass
        self.init_job=root.after(200,self.initialize_direct)
        self.probe_job=root.after(400,self.probe_tick)
        self.schedule_layout()

    def schedule_layout(self,_=None):
        if self._layout_job is None:
            self._layout_job=self.root.after_idle(self.fit_content)

    def fit_content(self):
        self._layout_job=None
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
        if w<2 or h<2: return
        self.compact_layout(h < self.px(628))
        minw=self.px(820)
        width=max(w,minw)
        # 允许主区缩放，但至少保留内容实际请求高度；小屏显示滚动条。
        height=max(h,self.main.winfo_reqheight())
        if int(float(self.canvas.itemcget(self.content_id,'width'))) != width or int(float(self.canvas.itemcget(self.content_id,'height'))) != height:
            self.canvas.itemconfigure(self.content_id,width=width,height=height)
        self.canvas.configure(scrollregion=(0,0,width,height))
        if width>w:
            if not self.hscroll.winfo_ismapped(): self.hscroll.grid()
        elif self.hscroll.winfo_ismapped():
            self.hscroll.grid_remove(); self.canvas.xview_moveto(0)
        if height<=h: self.canvas.yview_moveto(0)

    def on_page_wheel(self,e):
        # 列表、日志、输入框保留原有滚动行为，不抢占子控件事件。
        widget=e.widget
        if isinstance(widget,(tk.Text,ttk.Treeview,ttk.Combobox,ttk.Entry,ttk.Scrollbar)) or widget.winfo_toplevel()!=self.root: return
        num=getattr(e,'num',0); delta=getattr(e,'delta',0)
        direction=-1 if num==4 or delta>0 else 1 if num==5 or delta<0 else 0
        if direction and self.canvas.yview()!=(0.0,1.0):
            self.canvas.yview_scroll(direction*3,'units'); return 'break'

    def auto_changed(self):
        self.control_text.set('自动直连 · 结束后恢复' if self.auto.get() else '手动直连模式')
        self.update_controls(); self.request_probe()

    @staticmethod
    def status_style(kind):
        return 'Status'+{'ok':'Ok','warn':'Warn','error':'Error','muted':'Muted'}.get(kind,'Muted')+'.TLabel'

    def request_probe(self):
        if self.busy or self.probe_inflight:
            self.probe_pending=True; return
        self.probe_pending=False; self.probe_inflight=True
        generation=self.probe_generation
        def worker():
            try:
                wired=read_wired_status(); wireless=read_wireless_status()
            except Exception:
                wired=('状态未确认','本机网络查询异常','warn')
                wireless=('状态未确认','本机网络查询异常','warn',None)
            self.post('probe',(generation,wired,wireless))
        threading.Thread(target=worker,daemon=True).start()

    def probe_tick(self):
        self.request_probe()
        self.probe_job=self.root.after(15000,self.probe_tick)

    def apply_probe(self,result):
        generation,wired,wireless=result
        self.probe_inflight=False
        if generation==self.probe_generation and not self.busy:
            self.wired_text.set(wired[0]); self.wired_detail.set(wired[1]); self.wired_label.configure(style=self.status_style(wired[2]))
            self.wlan_text.set(wireless[0]); self.wlan_detail.set(wireless[1]); self.wlan_label.configure(style=self.status_style(wireless[2]))
            direct=wireless[3]
            if direct is True: msg='直连已关联 · 设备可达性未检测'
            elif not self.auto.get(): msg='手动直连模式'
            elif wireless[0]=='WiFi 已关闭': msg='WiFi Direct · 等待本机 WiFi 开启'
            elif direct is False: msg='自动直连 · 结束后恢复'
            else: msg='WiFi Direct · 状态未确认'
            self.control_text.set(msg)
            self.probe_time.set('本机状态更新 '+time.strftime('%H:%M:%S'))
            self.original_ssid=wireless[4] if len(wireless)>4 else ''
            self.local_wired,self.local_direct=wired[2]=='ok',direct is True
            self.paint_printer()
            self.highlight_current()
            self.update_controls(); self.schedule_layout()
        if self.probe_pending or generation!=self.probe_generation:
            if not self.busy: self.request_probe()

    def update_printer_display(self,text):
        self.printer_text.set(text)
        self.printer_style='ok' if text.endswith('·  已关联') else 'warn' if '未关联' in text or '未确认' in text else 'muted'
        self.printer_sampled=time.strftime('%H:%M:%S')
        self.printer_seen=time.monotonic()
        self.paint_printer()
        self.highlight_current(); self.schedule_layout()

    def update_direct_count(self,snapshot):
        self.count_queried_in_task=True
        self.direct_count_snapshot=snapshot
        self.direct_count_stale=False
        self.direct_details_btn.configure(state='normal' if snapshot.count is not None else 'disabled')
        text,detail,kind=direct_count_display(snapshot)
        self.direct_heading.configure(text='直连设备 · 恢复后估计' if released_local(snapshot) else '直连设备 · 快照')
        self.direct_count_text.set(text)
        if released_local(snapshot):
            detail=f"已扣除本机 · 剩余 {DIRECT_LIMIT-displayed_direct_count(snapshot)} · {snapshot.sampled}"
        self.direct_count_detail.set(detail)
        self.direct_count_label.configure(style=self.status_style(kind) if snapshot.count is not None else 'CountUnknown.TLabel')
        color={'ok':GREEN,'warn':AMBER,'error':RED}.get(kind,LINE)
        shown=displayed_direct_count(snapshot)
        for j,segment in enumerate(self.direct_meter):
            segment.configure(background=color if shown is not None and j<shown else LINE)
        self.schedule_layout()

    def finish_direct_count(self,state):
        # Event arrives after this task's snapshot and before its completion event.
        # Never adjust a previous task's snapshot or subtract a second time.
        if not self.count_queried_in_task or self.direct_count_snapshot is None:
            return
        snapshot=replace(self.direct_count_snapshot,release_state=state)
        self.update_direct_count(snapshot)
        if released_local(snapshot):
            self.write_log(f'本机原网络已恢复；查询时 {snapshot.count}/{DIRECT_LIMIT}，扣除已匹配的本机后估计 {displayed_direct_count(snapshot)}/{DIRECT_LIMIT}。非实时计数。')
        elif state=='released' and snapshot.count is not None:
            self.write_log('本机原网络已恢复，但客户端快照未唯一匹配本机；保留原始查询数量。')
        elif state=='unconfirmed' and snapshot.count is not None:
            self.write_log('本机恢复未确认；保留原始客户端数量，不扣减。')

    def mark_direct_count_unavailable(self):
        # 无法直连时不能获取当前总数；保留最近快照，但显式标为旧数据。
        snapshot=self.direct_count_snapshot
        self.direct_count_stale=True
        self.direct_details_btn.configure(state='normal' if snapshot is not None and snapshot.count is not None else 'disabled')
        if snapshot is not None and snapshot.count is not None:
            typ='估计' if released_local(snapshot) else '快照'
            self.direct_count_detail.set(f'本次未读取 · 上次{typ} {snapshot.sampled}')
        else:
            self.direct_count_text.set('— / 5')
            self.direct_count_detail.set('本次未读取 · 请检查直连')
        self.direct_count_label.configure(style='CountUnknown.TLabel')
        for segment in self.direct_meter: segment.configure(background=LINE)
        self.schedule_layout()

    def open_direct_clients(self):
        # 只展示最近的快照，不再次直连，不额外占用名额。
        snapshot=self.direct_count_snapshot
        if snapshot is None or snapshot.count is None:
            messagebox.showinfo('WiFi Direct 连接设备','尚无可确认的客户端列表，请先查询打印机状态。',parent=self.root)
            return
        win=tk.Toplevel(self.root)
        win.title('WiFi Direct 连接设备 · '+APP_VERSION)
        win.transient(self.root)
        win.configure(background=BG)
        p=self.px
        sw,sh=workarea(self.root)
        win.geometry(f'{min(p(620),max(240,sw-p(32)))}x{min(p(432),max(180,sh-p(64)))}')
        outer=ttk.Frame(win,style='Page.TFrame',padding=p(12)); outer.pack(fill='both',expand=True)
        outer.columnconfigure(0,weight=1); outer.rowconfigure(2,weight=1)
        adjusted=released_local(snapshot)
        raw=f'查询时实际列表 {snapshot.count} / {DIRECT_LIMIT}'
        if adjusted:
            raw+=f' · 恢复后估计 {displayed_direct_count(snapshot)} / {DIRECT_LIMIT}'
        ttk.Label(outer,text=raw,style='DialogTitle.TLabel',wraplength=p(550)).grid(row=0,column=0,sticky='ew')
        desc=f'查询时间 {snapshot.sampled} · 查询时剩余 {DIRECT_LIMIT-snapshot.count} 个名额'
        if adjusted:
            desc+=f' · 恢复后估计剩余 {DIRECT_LIMIT-displayed_direct_count(snapshot)} 个'
        elif snapshot.release_state=='released':
            desc+=' · 未匹配本机，未扣减'
        elif snapshot.release_state=='unconfirmed':
            desc+=' · 本机恢复未确认，未扣减'
        if self.direct_count_stale: desc='本次未读取 · 上次快照：'+desc
        ttk.Label(outer,text=desc,style='PageSub.TLabel',wraplength=p(550)).grid(row=1,column=0,sticky='ew',pady=(p(3),p(8)))
        area=self.panel(outer,10,10); area.grid(row=2,column=0,sticky='nsew')
        area.rowconfigure(0,weight=1); area.columnconfigure(0,weight=1)
        tree=ttk.Treeview(area,columns=('ip','mac','note'),show='headings',height=5)
        for key,name,width in (('ip','IP 地址',155),('mac','硬件地址（MAC）',180),('note','备注',100)):
            tree.heading(key,text=name); tree.column(key,width=p(width),minwidth=p(65),anchor='center')
        for ip,mac in snapshot.clients:
            is_local=bool(snapshot.local_ip and ip==snapshot.local_ip)
            note=('本机 · 已恢复' if adjusted else '本机（查询时）') if is_local else ''
            tree.insert('','end',values=(ip,mac,note))
        tree.grid(row=0,column=0,sticky='nsew')
        sb=ttk.Scrollbar(area,orient='vertical',command=tree.yview); sb.grid(row=0,column=1,sticky='ns'); tree.configure(yscrollcommand=auto_scroll(sb))
        hsb=ttk.Scrollbar(area,orient='horizontal',command=tree.xview); hsb.grid(row=1,column=0,sticky='ew'); tree.configure(xscrollcommand=auto_scroll(hsb))
        ttk.Label(outer,text='表格保留打印机原始快照。恢复后估计仅扣除已确认结束临时直连的本机；其他设备可能变化，打印机也可能延迟清理记录。',style='PageSub.TLabel',wraplength=p(550)).grid(row=3,column=0,sticky='ew',pady=(p(8),p(4)))
        ttk.Button(outer,text='关闭',command=win.destroy).grid(row=4,column=0,sticky='e')
        win.bind('<Escape>',lambda e: win.destroy())

    def highlight_current(self):
        # 仅使用最近一次查询结果作展示标记，不用旧状态判断实际切换成功。
        status=self.printer_text.get()
        current=status.rsplit('  ·  ',1)[0] if status.endswith('·  已关联') else None
        for i,row in enumerate(self.rows):
            iid=str(i)
            if not self.tree.exists(iid): continue
            tags=['even' if i%2==0 else 'odd']
            if not infer_mode(row): tags.append('unsupported')
            elif row['ssid']==current: tags.append('current')
            is_current='current' in tags
            color=GREEN if is_current else '#8A96AE' if 'unsupported' in tags else '#5678C7'
            symbol=self.picture('check' if is_current else 'wifi',16,color,gap=10)
            name=row['ssid'] or '（隐藏网络）'
            self.tree.item(iid,tags=tuple(tags),image=symbol,
                           text=name+('   ·   已关联' if is_current else '')+
                           ('   ·   本机' if self.original_ssid and name==self.original_ssid else ''))

    def configure_device(self, parent=None):
        if self.busy or self.device_window or self.print_window or self.scan_window:
            return
        def commit(profile, key):
            if self.busy:
                raise RuntimeError('请等待当前操作完成。')
            printer_setup.save(profile, key, DirectStore())
            bind_device(profile, key)
            self.profile, self.host = profile, profile.host
            self.original_ssid = ''
            self.last_supplies = self.direct_count_snapshot = None
            self.direct_count_text.set('— / 5')
            self.direct_count_detail.set('尚未查询 · 上限 5 台')
            self.printer_text.set('尚未查询')
            self.printer_style, self.printer_sampled = 'muted', ''
            self.paint_printer()
            self.fill_rows([])
            self.empty_title.configure(text='直连信息已保存')
            self.empty_tip.configure(text='点击「刷新 WiFi 列表」读取打印机附近的网络。')
            self.result_text.set('设备已配置。可点击「仅查询状态」核对连接。')
            self.update_controls()
        return printer_setup.edit(self, parent or self.root, self.profile, commit)

    def initialize_direct(self):
        if not EXPECTED_MAC or not DIRECT_PASSWORD:
            return
        try:
            pending=pending_dhcp_backup()
            if os.name=='nt' and pending.exists():
                messagebox.showwarning('发现 DHCP 恢复记录',
                    f'上次临时 DHCP 操作未确认恢复。软件不会自动覆盖现有网络配置。\n\n'
                    f'恢复记录：{pending}\n\n请先按原始静态配置核对 WLAN；临时修改使用 ActiveStore，重启后一般重新加载持久配置。确认网络已恢复后才能手动移除记录。',parent=self.root)
        except (RuntimeError,OSError):
            pass
        if (self.busy or not self.auto.get() or self.settings_window is not None
                or self.print_window is not None or self.device_window is not None or self.scan_window is not None):
            return
        self.launch(lambda: initialize_direct_profile(self.log, self.notify_local),
                    '正在初始化打印机 WiFi Direct 配置……')

    @staticmethod
    def append_log(widget, line):
        widget.configure(state='normal')
        # Tk automatically supplies the final line break. Keep the last visible line for a log entry.
        if widget.index('end-1c') != '1.0':
            widget.insert('end','\n')
        for row in line.removesuffix('\n').splitlines(keepends=True):
            if re.match(r'^\[\d\d:\d\d:\d\d\] ', row):
                widget.insert('end',row[:11],'stamp')
                row=row[11:]
            if any(word in row for word in ('失败','警告','未成功','异常','错误')):
                widget.insert('end',row,'warn')
            elif any(word in row for word in ('已恢复','扫描完成','关联成功','配置就绪')):
                widget.insert('end',row,'ok')
            else:
                widget.insert('end',row)
        widget.see('end-1c')
        widget.configure(state='disabled')

    def write_log(self, msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}\n"
        self.append_log(self.logbox, line)
        if self.log_view is not None and self.log_view.winfo_exists():
            self.append_log(self.log_view, line)
        # 同时输出到启动程序的终端。不写日志文件，不打印 XML 或密码。
        # PyInstaller --windowed 启动时 stdout 可能为 None；GUI 日志仍保留。
        if sys.stdout is not None:
            try:
                print(line, end='', flush=True)
            except (OSError, UnicodeError, ValueError):
                pass

    def open_log(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.lift(); self.log_window.focus_set(); return
        win = tk.Toplevel(self.root)
        self.log_window = win
        win.title(f'完整运行日志 · {APP_VERSION}')
        sw,sh=workarea(self.root)
        aw,ah=max(250,sw-self.px(32)),max(180,sh-self.px(64))
        win.geometry(f'{min(self.px(760),aw)}x{min(self.px(440),ah)}'); win.minsize(min(self.px(420),aw),min(self.px(220),ah))
        outer=ttk.Frame(win,style='Page.TFrame',padding=self.px(16)); outer.pack(fill='both',expand=True)
        tools=ttk.Frame(outer,style='Page.TFrame'); tools.pack(fill='x',pady=(0,self.px(10)))
        ttk.Label(tools,text='运行日志',style='DialogTitle.TLabel').pack(side='left')
        self.button(tools,'关闭',self.close_log).pack(side='right')
        self.full_copy_button=self.button(tools,'复制全部日志',self.copy_log,'Primary.TButton','copy',CARD)
        self.full_copy_button.pack(side='right',padx=self.px(10))
        area=self.panel(outer,12,12); area.pack(fill='both',expand=True)
        self.log_view=self.log_widget(area,10)
        sb=ttk.Scrollbar(area,orient='vertical',command=self.log_view.yview)
        self.log_view.configure(yscrollcommand=sb.set)
        self.log_view.pack(side='left',fill='both',expand=True); sb.pack(side='right',fill='y')
        win.bind('<Escape>',lambda _:self.close_log())
        self.append_log(self.log_view,self.logbox.get('1.0','end'))
        win.protocol('WM_DELETE_WINDOW',self.close_log)

    def copy_log(self):
        text=self.logbox.get('1.0','end')
        self.root.clipboard_clear(); self.root.clipboard_append(text)
        if self.copy_timer:
            self.root.after_cancel(self.copy_timer)
        def copied(done):
            self.copy_button.configure(text='已复制' if done else '复制日志')
            if self.log_view is not None and self.log_view.winfo_exists():
                self.full_copy_button.configure(text='已复制' if done else '复制全部日志')
            self.copy_timer=None
        copied(True)
        self.copy_timer=self.root.after(1800,lambda:copied(False))

    def close_log(self):
        if self.log_window is not None:
            self.log_window.destroy()
        self.log_window=None; self.log_view=None
    def post(self,k,v): self.events.put((k,v))
    def log(self,s): self.post('log',s)
    def notify_local(self,s): self.post('local',s)
    def notify_status(self,s): self.post('printer',s)
    def notify_stage(self,s): self.post('stage',s)
    def toggle_password(self): self.entry.configure(show='' if self.reveal.get() else '•')
    def selected(self):
        ids=self.tree.selection()
        if not ids: return None
        i=int(ids[0]); return self.rows[i] if 0<=i<len(self.rows) else None
    def on_select(self,_=None,force=False):
        if self.busy: return
        row=self.selected()
        ids=self.tree.selection()
        selected_id=ids[0] if ids and row else None
        # 同一行的重复 Tk 事件不能清空正在编辑的密码。
        if not force and selected_id == self.selection_id:
            self.update_controls(); return
        self.selection_id=selected_id
        self.mode.set('自动')
        self.load_password(row)
        self.show_target(row)
        self.update_controls(); self.schedule_layout()

    def show_target(self,row):
        self.target_label.configure(style='Target.TLabel' if row else 'Placeholder.TLabel')
        self.target_text.set((row['ssid'] or '隐藏网络') if row else '从左侧选择 WiFi')
        mode=infer_mode(row) if row else None
        self.mode_note.configure(text=('推荐 '+mode if mode else '暂不支持') if row else '')

    def load_password(self,row):
        # 不允许上一个网络的密码残留到另一个网络。
        self.password.set(''); self.reveal.set(False); self.toggle_password()
        self.remember.set(False); self.saved_credential=False
        if not row or not infer_mode(row):
            self.credential_text.set('选择支持的 WiFi 后自动读取已记忆密码。')
            return
        try:
            saved=self.vault.read(row['ssid'])
        except (RuntimeError,OSError,ValueError):
            self.credential_text.set('无法读取已记忆密码，可手动输入；请检查 Windows 凭据管理器。')
            self.write_log('警告：无法读取本机已记忆密码；可手动输入。')
            return
        if saved is None:
            self.credential_text.set('尚未记忆密码。勾选后将在成功切换时保存。')
        else:
            self.password.set(saved); self.remember.set(True); self.saved_credential=True
            self.credential_text.set('密码已自动填入；修改后可重新保存。')

    def forget_password(self):
        if self.busy: return
        row=self.selected()
        if not row or not infer_mode(row): return
        ssid=row['ssid']
        if not messagebox.askyesno('忘记密码',f'删除本软件为 {ssid!r} 保存的密码？\n不会修改打印机配置或 Windows 自身的 WiFi 配置。',parent=self.root): return
        try:
            self.vault.forget(ssid)
        except (RuntimeError,OSError,ValueError):
            messagebox.showwarning('删除失败','无法删除本机凭据，请检查 Windows 凭据管理器。',parent=self.root)
            return
        self.password.set(''); self.reveal.set(False); self.toggle_password()
        self.remember.set(False); self.saved_credential=False
        self.credential_text.set('已忘记密码，下次需要重新输入。')
        self.write_log(f'已清除 {ssid!r} 的本软件密码记录。')
        self.update_controls()

    def update_controls(self):
        for w in self.buttons: w.configure(state='disabled' if self.busy else 'normal')
        row=self.selected()
        supported=bool(row and infer_mode(row))
        self.mode_box.configure(state='readonly' if supported and not self.busy else 'disabled')
        if not self.busy:
            for w in (self.switch_btn,self.remember_btn,self.forget_btn,self.entry,self.show_btn):
                w.configure(state='normal' if supported else 'disabled')
            self.sync_btn.configure(state='normal' if self.original_ssid and self.rows else 'disabled')
    def fill_rows(self, rows):
        self.tree.delete(*self.tree.get_children()); self.rows=rows; self.selection_id=None
        for i,r in enumerate(rows):
            rec=infer_mode(r)
            self.tree.insert('','end',iid=str(i),values=(r['channel'] or '?',r['signal'] or '?',rec or '暂不支持'),tags=() if rec else ('unsupported',))
        self.load_password(None); self.show_target(None); self.mode.set('自动')
        if rows:
            self.empty.grid_remove()
        else:
            self.empty_title.configure(text='未发现无线网络')
            self.empty_tip.configure(text='请检查路由器的 2.4 GHz WiFi 是否开启，再刷新列表。')
            self.empty.grid()
        self.count_text.set(f'{len(rows)} 条扫描结果'); self.highlight_current(); self.schedule_layout()
    def select_local(self):
        for i,row in enumerate(self.rows):
            if row['ssid']==self.original_ssid and infer_mode(row):
                self.tree.selection_set(str(i)); self.tree.focus(str(i)); self.tree.see(str(i)); self.on_select(); return
        messagebox.showinfo('未找到本机网络','最近一次操作前的本机 WiFi 未出现在打印机可用列表中。若本机通过网线连接，请手动选择对应实验室 WiFi。',parent=self.root)
    def update_operation_progress(self, stage=None):
        if not self.busy:
            return
        if stage is not None and stage != self.operation_stage:
            self.operation_stage = stage
            self.operation_elapsed = -1
        elapsed = max(0, int(time.monotonic()-self.operation_started))
        if elapsed != self.operation_elapsed:
            self.operation_elapsed = elapsed
            self.result_text.set(f'{self.operation_stage} · 已用时 {elapsed} 秒')
            self.schedule_layout()

    def launch(self, task, label):
        if self.busy: return
        self.busy=True
        self.operation_started=time.monotonic(); self.operation_stage=label; self.operation_elapsed=-1
        self.local_text.set('正在检测本机网络……')
        self.count_queried_in_task=False
        self.probe_generation+=1; self.probe_pending=True
        self.wlan_text.set('操作进行中'); self.wlan_detail.set('结束后自动重新检测'); self.wlan_label.configure(style='StatusMuted.TLabel')
        self.control_text.set('直连操作中' if self.auto.get() else '手动模式 · 操作中')
        self.result_label.configure(style='Result.TLabel',image=self.picture('clock',17,BLUE,gap=9))
        self.update_operation_progress(); self.update_controls(); self.progress.configure(mode='indeterminate'); self.progress.start(12)
        def worker():
            try:
                result=task()
            except DirectAssociationError as exc:
                self.post('association_error', str(exc))
            except DHCPConfigurationError as exc:
                self.post('dhcp_error', str(exc))
            except ControlChannelError as exc:
                self.post('control_error', str(exc))
            except LocalWiFiError as exc:
                self.post('local_wifi', str(exc))
            except WLANError as exc:
                self.post('local_wifi' if exc.code in (5,1062,ERROR_RADIO_OFF) else 'error', str(exc))
            except Exception as exc:
                # 不输出请求体、响应体、WiFi 密码或 traceback。
                self.post('error', f'{type(exc).__name__}：{exc}' if isinstance(exc, RuntimeError) else f'{type(exc).__name__}：通信或数据处理异常，请检查连接。')
            else: self.post('done',result)
        threading.Thread(target=worker,daemon=False).start()
    def refresh(self,query_only=False):
        if not EXPECTED_MAC or not DIRECT_PASSWORD:
            self.configure_device()
            return
        auto=self.auto.get(); allow_radio=self.allow_radio.get(); allow_dhcp=self.allow_dhcp.get()
        allow_temp_profile=self.allow_temp_profile.get()
        def task():
            with control_session(auto,self.log,self.notify_local,allow_radio,
                                 report_release=lambda state:self.post('direct_release',state),
                                 progress=self.notify_stage,allow_dhcp=allow_dhcp,
                                 allow_temp_profile=allow_temp_profile) as (root,original):
                self.notify_status(status_label(root)); self.post('original',original)
                if query_only:
                    self.notify_stage('正在读取粉盒余量')
                    supplies=sample_direct_supplies()
                    if supplies:
                        self.post('direct_supplies',supplies)
                if not query_only:
                    rows=scan_gui(self.log,progress=self.notify_stage); self.post('rows',rows); self.log(f'扫描完成：共 {len(rows)} 条网络记录。')
                # 最后读取一次快照，缩短查询与恢复原网络的时间差。
                self.notify_stage('正在读取 WiFi Direct 连接设备数')
                self.post('direct_count',read_direct_count(root,self.log))
            return '状态查询完成' if query_only else '状态查询及扫描完成'
        self.launch(task,'正在连接打印机并查询……')
    def switch(self):
        if self.busy: return
        if not EXPECTED_MAC or not DIRECT_PASSWORD:
            self.configure_device()
            return
        # 选择事件尚未处理时，先更新凭据，避免把上一网络的密码用于新网络。
        ids=self.tree.selection()
        if (ids[0] if ids else None) != self.selection_id:
            self.on_select(force=True)
            return
        row=self.selected(); recommended=infer_mode(row) if row else None
        if not recommended: return
        ssid=row['ssid']; mode=recommended if self.mode.get()=='自动' else self.mode.get(); auto=self.auto.get(); allow_radio=self.allow_radio.get(); allow_dhcp=self.allow_dhcp.get()
        allow_temp_profile=self.allow_temp_profile.get()
        password=self.password.get(); remember=self.remember.get()
        try: body=build_payload(ssid,password,mode)
        except ValueError as exc:
            messagebox.showwarning('输入错误',str(exc),parent=self.root); return
        advice=self.switch_advice(ssid)
        if not messagebox.askyesno('确认切换',f'将打印机切换到 {ssid!r}（{mode}）。\n\n'
                +(advice+'\n\n' if advice else '')+'请确认有权限、没有其他人在打印，并知道如何恢复原网络。\n\n电脑无线网络可能临时断开。继续吗？',
                parent=self.root,default='no'): return
        self.password.set(''); self.reveal.set(False); self.toggle_password()
        self.restore_credential_after_task=True
        def task():
            with control_session(auto,self.log,self.notify_local,allow_radio,
                                 report_release=lambda state:self.post('direct_release',state),
                                 progress=self.notify_stage,allow_dhcp=allow_dhcp,
                                 allow_temp_profile=allow_temp_profile) as (root,original):
                self.notify_status(status_label(root)); self.post('original',original)
                if any(associated(r,ssid) for r in infrastructure_rows(root)):
                    self.log('打印机已关联目标 WiFi，未发送配置；本次输入的密码未验证，不新存或覆盖。')
                    self.notify_stage('正在读取 WiFi Direct 连接设备数')
                    self.post('direct_count',read_direct_count(root,self.log))
                    return SwitchResult(ssid, 'already')
                # 重新扫描，避免使用过时的扫描结果向错误/不兼容网络发送配置。
                current=scan_gui(self.log,progress=self.notify_stage)
                if not any(r['ssid']==ssid and infer_mode(r) for r in current):
                    raise RuntimeError('目标网络已不在打印机可用扫描列表中，未发送配置。请刷新重试。')
                self.log(f'目标 {ssid!r}，认证 {mode}，请求体 {len(body)} 字节。')
                outcome=perform_switch(ssid,mode,body,self.log,self.notify_status,progress=self.notify_stage)
                credential = 'none'
                if outcome=='connected' and remember:
                    try:
                        self.vault.save(ssid,password)
                        credential = 'saved'
                        self.log(f'已安全记忆 {ssid!r} 的密码（本机 Windows 凭据管理器）。')
                    except (RuntimeError,OSError,ValueError):
                        credential = 'save_failed'
                        self.log('警告：打印机已关联，但密码未能保存。请检查 Windows 凭据管理器。')
                elif outcome!='connected' and remember:
                    self.log('本次密码未得到完整验证，未新存或覆盖原有密码。')
                if outcome in ('connected','already','uncertain','failed'):
                    self.notify_stage('正在读取 WiFi Direct 连接设备数')
                    try:
                        count_root=read_printer(self.log)
                        self.post('direct_count',read_direct_count(count_root,self.log))
                    except Exception as exc:
                        self.log(f'直连设备数查询跳过（{type(exc).__name__}）。')
                        self.post('direct_count',DirectCount(None,time.strftime('%H:%M:%S')))
            # 退出 control_session 后，本机网络恢复已经执行或报告异常。
            return SwitchResult(ssid, outcome, credential)
        self.launch(task,'正在切换打印机 WiFi……')
    def drain(self):
        try:
            while True:
                k,v=self.events.get_nowait()
                if k=='log': self.write_log(v)
                elif k=='release_check': self.apply_release(v)
                elif k=='local': self.local_text.set(v)
                elif k=='stage': self.update_operation_progress(v)
                elif k=='printer': self.update_printer_display(v)
                elif k=='direct_supplies':
                    self.last_supplies=(time.monotonic(),time.strftime('%H:%M:%S'),'WiFi Direct',v)
                    self.write_log('已读取粉盒余量，可在“设备状态”中查看。')
                elif k=='direct_count': self.update_direct_count(v)
                elif k=='direct_release': self.finish_direct_count(v)
                elif k=='probe': self.apply_probe(v)
                elif k=='original': self.original_ssid=v
                elif k=='rows': self.fill_rows(v)
                elif k in ('done','error','local_wifi','control_error','association_error','dhcp_error'):
                    self.busy=False; self.progress.stop(); self.progress.configure(mode='determinate',value=0)
                    if k != 'done' or isinstance(v,SwitchResult):
                        if not self.count_queried_in_task: self.mark_direct_count_unavailable()
                    if self.restore_credential_after_task:
                        self.restore_credential_after_task=False
                        self.on_select(force=True)
                    else:
                        self.on_select()
                    self.update_controls()
                    if k in ('error','local_wifi','control_error','association_error','dhcp_error'): self.write_log(v)
                    feedback = completion_feedback(k, v, '恢复未确认' in self.local_text.get())
                    self.result_text.set(feedback.status)
                    color={'info':GREEN,'warning':AMBER,'error':RED}.get(feedback.severity,BLUE)
                    self.result_label.configure(image=self.picture('info' if feedback.severity in ('error','warning') else 'check',17,color,gap=9))
                    self.result_label.configure(style={'info':'ResultOk.TLabel','warning':'ResultWarn.TLabel','error':'ResultError.TLabel'}.get(feedback.severity,'Result.TLabel'))
                    self.control_text.set('操作结束 · 正在核实本机连接')
                    self.request_probe(); self.schedule_layout()
                    if feedback.severity:
                        self.write_log(f'{feedback.title}：{feedback.status}')
                        # 所有弹窗均在 Tk 主线程、结束通信及网络恢复后触发。
                        show = {'info': messagebox.showinfo, 'warning': messagebox.showwarning,
                                'error': messagebox.showerror}[feedback.severity]
                        show(feedback.title, feedback.message, parent=self.root)
        except queue.Empty: pass
        self.update_operation_progress()
        self.drain_job=self.root.after(80,self.drain)
    def close(self):
        if self.scan_window is not None:
            self.scan_window.win.lift()
            return
        if self.device_window is not None:
            self.device_window.win.lift()
            return
        if self.print_window is not None:
            self.print_window.win.lift()
            return
        if self.busy:
            messagebox.showinfo('操作进行中','正在通信或恢复本机网络。请勿关闭程序，以免中断恢复流程。',parent=self.root); return
        self.hide_update_tip()
        for job in (self.init_job,self.probe_job,self.drain_job,self._layout_job,self.copy_timer,self.update_job):
            if job:
                try: self.root.after_cancel(job)
                except tk.TclError: pass
        self.root.destroy()


def main():
    enable_dpi_awareness()
    root=tk.Tk()
    if sys.argv[1:] == ['--check-ui']:
        # Offline build smoke test. Never dispatch the timers for network initialization.
        root.withdraw()
        view=App(root)
        root.update_idletasks()
        from print_ui import PrintWindow
        import file_print
        import tempfile
        from pathlib import Path
        import local_help
        guide=Path(local_help.__file__).with_name(local_help.GUIDE)
        if '使用指南' not in guide.read_text(encoding='utf-8'):
            raise RuntimeError('Missing embedded help')
        if not file_print.worker_path().is_file():
            raise RuntimeError("Missing print worker")
        pane=PrintWindow(view,offline=True)
        from device_ui import DeviceWindow
        status=DeviceWindow(view,pane.win,offline=True)
        status.close()
        with tempfile.TemporaryDirectory() as temp:
            image=Path(temp)/'mark.png'
            view.logo.write(str(image),format='png')
            from scan_ui import ScanWindow
            import scan_pdf
            scan=ScanWindow(view,offline=True)
            for source in ('Flatbed','Feeder'):
                scan.canvas.delete('all')
                scan.guide.draw(source,view.px(440),view.px(320))
                if not scan.canvas.find_withtag(source):
                    raise RuntimeError('Missing scan placement guide')
            result=scan_pdf.write_pdf([(image,8.5,11)]*2,Path(temp)/'sample.pdf',threading.Event())
            import documents
            sample,count=documents.assemble([(result,'2',90),(image,'',0)],Path(temp)/'tool.pdf',True)
            if count!=2 or file_print.preview_page(sample,2,(180,220))['count']!=2:
                raise RuntimeError('Incorrect PDF tools output')
            if file_print.preview_page(result,2,(180,220))['count']!=2:
                raise RuntimeError('Incorrect scan PDF')
            scan.close()
            sheet=(800,1100,16,16,768,1068)
            page=file_print.preview_page(image,1,(300,400),plan=(sheet,'Grayscale','Normal'))
            pane.show_page(page,1)
            photo=pane.strip.images[1]
            if photo.height()!=400 or len(set(photo.get(100,160)))!=1:
                raise RuntimeError('Incorrect paper preview')
        root.update_idletasks()
        pane.close()
        view.close()
        return
    view=App(root, load_device=True)
    view.start_update_checks()
    root.mainloop()

if __name__=='__main__': main()
