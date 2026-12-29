# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Anonymous, read-only release lookup. No Tk, Git, account or device access."""
import http.client
import re

PROJECT = 'yangyang1-lab/LabPrinterWiFi'
PROJECT_URL = 'https://github.com/' + PROJECT
DOWNLOADS_URL = PROJECT_URL + '/releases/latest'
LATEST_PATH = '/' + PROJECT + '/releases/latest'
TAG_PATH = '/' + PROJECT + '/releases/tag/'
CHECK_MS = 6 * 60 * 60 * 1000
RETRY_MS = 30 * 60 * 1000


def version_number(tag):
    if not isinstance(tag, str):
        return None
    match = re.fullmatch(r'[vV]?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})', tag)
    return tuple(map(int, match.groups())) if match else None


def available_version(location, current):
    """Only accept a release tag in this exact project. Never visit the redirect."""
    if not isinstance(location, str):
        return None
    path = location.removeprefix('https://github.com')
    if not path.startswith(TAG_PATH):
        return None
    latest = version_number(path[len(TAG_PATH):])
    installed = version_number(current)
    if not latest or not installed:
        return None
    if latest <= installed:
        return ''
    return 'V' + '.'.join(map(str, latest))


def check(current):
    """Use the official latest-release redirect without a GitHub API quota."""
    conn = http.client.HTTPSConnection('github.com', timeout=6)
    try:
        conn.request('HEAD', LATEST_PATH, headers={'User-Agent':'LabPrinterWiFi',
                                                  'Cache-Control':'no-cache'})
        reply = conn.getresponse()
        if reply.status not in (301, 302, 303, 307, 308):
            return None
        return available_version(reply.getheader('Location'), current)
    finally:
        conn.close()


def worker(events, current):
    try:
        version = check(current)
    except (OSError, ValueError, http.client.HTTPException):
        version = None
    events.put(('release_check', version))
