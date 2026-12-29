# SPDX-FileCopyrightText: 2026 ZYY
# SPDX-License-Identifier: AGPL-3.0-only
"""Offline release and failure scenarios. Never access GitHub or credentials."""
import hashlib
import unittest
from unittest.mock import patch

from github_release import upload_release


class FakeHub:
    head = 'a'*40
    tag = None
    release = None
    corrupt = False
    uploads = 0
    interrupted = False

    def request(self, method, path, data=None, missing=False):
        if path == '/git/ref/heads/main':
            return {'object': {'sha':self.head}}
        if path == '/git/ref/tags/V1.2.3':
            if not missing and not self.tag:
                raise AssertionError('missing tag')
            return {'object': {'sha':self.tag}} if self.tag else None
        if method == 'GET' and path == '/releases?per_page=100':
            return [self.release] if self.release else []
        if method == 'POST' and path == '/releases':
            if self.release or not data['draft']:
                raise AssertionError('expected a new draft')
            self.release = dict(data, id=42, assets=[], html_url='release')
            return self.release
        if path == '/releases/42/assets?name=LabPrinterWiFi_V1.2.3.exe':
            self.uploads += 1
            asset = dict(state='uploaded',size=len(data),name='LabPrinterWiFi_V1.2.3.exe',
                         digest='sha256:'+hashlib.sha256(data).hexdigest(),browser_download_url='download')
            if self.corrupt:
                asset['size'] += 1
            self.release['assets'].append(asset)
            if self.interrupted:
                raise TimeoutError
            return asset
        if method == 'PATCH' and path == '/releases/42':
            if data['draft'] or data['make_latest']!='true' or len(self.release['assets'])!=1:
                raise AssertionError('publish only after upload')
            self.release.update(data)
            self.tag = self.release['target_commitish']
            return self.release
        if method == 'GET' and path in ('/releases/42','/releases/tags/V1.2.3'):
            return self.release
        raise AssertionError((method,path))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeHub()
        self.digest = hashlib.sha256(b'public').hexdigest()
        self.enterContext(patch('builtins.print'))

    def publish(self, payload=b'public'):
        upload_release(self.api,'V1.2.3','a'*40,payload,self.digest)

    def test_draft_to_latest_and_duplicate(self):
        self.publish()
        self.publish()
        self.assertEqual(self.api.tag,self.api.head)
        self.assertFalse(self.api.release['draft'])
        self.assertEqual(self.api.uploads,1)
        self.assertIn(self.digest,self.api.release['body'])

    def test_conflicting_tag_or_moved_branch(self):
        self.api.tag='b'*40
        with self.assertRaises(RuntimeError):
            self.publish()
        self.api.head,self.api.tag='c'*40,None
        with self.assertRaises(RuntimeError):
            self.publish()
        self.assertIsNone(self.api.release)

    def test_attachment_not_replaced(self):
        self.api.corrupt=True
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                self.publish()
        self.assertTrue(self.api.release['draft'])
        self.assertEqual(self.api.uploads,1)

    def test_interrupted_after_upload(self):
        self.api.interrupted=True
        with self.assertRaises(TimeoutError):
            self.publish()
        self.assertTrue(self.api.release['draft'])
        self.publish()
        self.assertEqual(self.api.uploads,1)
        self.assertFalse(self.api.release['draft'])

    def test_reject_changed_payload(self):
        with self.assertRaises(RuntimeError):
            self.publish(b'different')
        self.assertIsNone(self.api.release)
