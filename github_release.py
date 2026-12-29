# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Publish a verified Windows binary to the official GitHub repository."""
import hashlib
import http.client
import json
import os
import re
import subprocess

PROJECT = 'yangyang1-lab/LabPrinterWiFi'
OWNER = PROJECT.split('/')[0]
SITE = 'https://github.com/' + PROJECT


class GitHub:
    """Use the Git login in memory. Do not follow redirects or expose request headers."""
    def __init__(self):
        result = subprocess.run(
            ['git', 'credential', 'fill'],
            input=f'protocol=https\nhost=github.com\nusername={OWNER}\n\n'.encode(),
            stdout=subprocess.PIPE, timeout=60, check=True,
            env=dict(os.environ, GCM_INTERACTIVE='Never', GIT_TERMINAL_PROMPT='0',
                     GIT_TRACE='0', GCM_TRACE='0'))
        fields = dict(line.split(b'=',1) for line in result.stdout.splitlines() if b'=' in line)
        if not fields.get(b'password'):
            raise RuntimeError('GitHub login unavailable.')
        self._token = fields[b'password'].decode('ascii')
        if self.request('GET','/user', user=True)['login'] != OWNER:
            raise RuntimeError('Wrong GitHub account.')

    def request(self, method, path, data=None, *, user=False, missing=False):
        upload = isinstance(data, bytes)
        host = 'uploads.github.com' if upload else 'api.github.com'
        endpoint = '/user' if user else '/repos/' + PROJECT + path
        headers = {'Authorization': 'Bearer ' + self._token,
                   'Accept': 'application/vnd.github+json',
                   'User-Agent': 'LabPrinterWiFi-releases'}
        if upload:
            headers['Content-Type'] = 'application/octet-stream'
        elif data is not None:
            headers['Content-Type'] = 'application/json'
            data = json.dumps(data, ensure_ascii=False).encode()
        conn = http.client.HTTPSConnection(host, timeout=240 if upload else 35)
        try:
            conn.request(method, endpoint, body=data, headers=headers)
            response = conn.getresponse()
            body = response.read()
            if response.status == 404 and missing:
                return None
            if response.status not in (200, 201):
                raise RuntimeError(f'GitHub {method} {path} failed: HTTP {response.status}')
            return json.loads(body)
        except http.client.HTTPException as e:
            raise RuntimeError('GitHub connection failed. Retry the release.') from e
        finally:
            conn.close()


def release_notes(version, head, name, digest):
    return f"""## 实验室打印机助手 {version}

**[下载 Windows x64 版 · {name}]({SITE}/releases/download/{version}/{name})**

支持 Windows 10 / 11。下载后直接运行，无需安装 Python。程序未签名，可使用下方 SHA-256 核对文件。

**新版提醒**　从 V1.5.3 起，主窗口右下角的「GitHub地址」旁会在发现更新时显示红点。悬停可看新版号，点击红点可前往 GitHub 手动下载。软件不会自动下载安装。

- 打印预设支持按打印机保存常用组合。网络查询后可对比本机与打印机 Wi-Fi，切换前请核对提示。
- 扫描前可勾选「扫描后整理」，支持旋转、调序、追加、增强、查找疑似空白页、删除与撤销。
- 在「工具箱」中进行文件复印、证件正反面排版、PDF 合并与拆分。复印需确认后才会出纸。
- 本地记录默认关闭。开启后保留最近 50 条打印、复印和扫描摘要。
- 使用 HP M477fdw 的网络管理和耗材查询前，请在「连接设置 → 配置打印机」填写自己的设备信息。仅打印或扫描可跳过这一步。

请先安装适用的[设备驱动]({SITE}/blob/{head}/Printer_Driver.txt)。转换 Office 文件需要 Microsoft Office 桌面应用。按 F1 可查看本地使用帮助。

[本版完整源码及构建脚本]({SITE}/archive/{head}.zip) · [AGPL-3.0-only]({SITE}/blob/{head}/LICENSE)

SHA-256  `{digest}`

<!-- LabPrinterWiFi {head} -->"""


def check_asset(asset, name, size, digest):
    if (asset.get('state') != 'uploaded' or asset.get('name') != name or
            asset.get('size') != size or asset.get('digest') != 'sha256:' + digest):
        raise RuntimeError('Release asset does not match the verified EXE. No overwrite performed.')


def upload_release(api, version, head, payload, digest):
    if not re.fullmatch(r'V\d+\.\d+\.\d+',version) or not re.fullmatch('[0-9a-f]{40}',head):
        raise ValueError('Invalid version or commit.')
    if hashlib.sha256(payload).hexdigest() != digest:
        raise RuntimeError('EXE changed since verification.')
    name = f'LabPrinterWiFi_{version}.exe'
    body = release_notes(version, head, name, digest)
    tag_path = '/git/ref/tags/' + version
    def check_tag(required=False):
        tag = api.request('GET', tag_path, missing=not required)
        if tag is not None and tag['object']['sha'] != head:
            raise RuntimeError('Version tag already refers to a different commit.')
    def check_main():
        if api.request('GET', '/git/ref/heads/main')['object']['sha'] != head:
            raise RuntimeError('GitHub main has changed. Check before publishing.')

    check_main()
    check_tag()
    releases = api.request('GET','/releases?per_page=100')
    matches = [r for r in releases if r.get('tag_name') == version]
    if len(matches) > 1:
        raise RuntimeError('Multiple releases for one tag. Review them manually.')
    if matches:
        release = matches[0]
        if (f'<!-- LabPrinterWiFi {head} -->' not in release['body'] or
                release.get('prerelease') or
                (release['draft'] and release.get('target_commitish') != head)):
            raise RuntimeError('Unrecognized release. Leaving it unchanged.')
    else:
        release = api.request('POST','/releases',dict(
            tag_name=version, target_commitish=head, name='LabPrinterWiFi ' + version,
            body=body, draft=True, prerelease=False))
    path = '/releases/' + str(int(release['id']))
    if release['draft']:
        if not release['assets']:
            uploaded = api.request('POST', path + '/assets?name=' + name, payload)
            check_asset(uploaded, name, len(payload), digest)
        draft = api.request('GET', path)
        if (not draft['draft'] or draft['tag_name'] != version or draft['target_commitish'] != head
                or len(draft['assets']) != 1):
            raise RuntimeError('Draft changed during upload.')
        check_asset(draft['assets'][0], name, len(payload), digest)
        check_main()
        check_tag()
        api.request('PATCH',path,dict(draft=False, prerelease=False, make_latest='true', body=body))
    check_tag(required=True)
    live = api.request('GET', '/releases/tags/' + version)
    if (live['id'] != release['id'] or live['draft'] or live['prerelease']
            or len(live['assets']) != 1 or digest not in live['body']):
        raise RuntimeError('Could not confirm the published release.')
    check_asset(live['assets'][0], name, len(payload), digest)
    print('Release:', live['html_url'])
    print('Download:', live['assets'][0]['browser_download_url'])
    print('SHA-256:', digest)
